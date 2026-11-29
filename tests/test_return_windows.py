from copy import deepcopy

import pytest

from redocket.censored_replay.contracts import Paired
from redocket.censored_replay.service import shift_windows, split
from redocket.censored_replay.windows import (
    COVERAGE_TARGET,
    fit_window_plan,
)
from redocket.custody_release.service import read_release, register
from redocket.deposit_manifest.reconcile import canonical
from redocket.engine import plan
from redocket.pallet_custody.service import known_labels, stage
from redocket.settings import GROUPS


def calibration_rows(group, count, residual=0.0):
    return [
        Paired(f"c{idx}", group, 5.0 + residual, 5.0, 5.0, True) for idx in range(count)
    ]


def test_censored_receipt_counts_as_sample_but_never_as_covered():
    # TRAP-62 仍在途的回执计入样本，但不能算作窗口内归还。
    calibration = calibration_rows(GROUPS[0], 20)
    holdout = [
        Paired(f"h{idx}", GROUPS[0], 9.0, 5.0, 5.0, True) for idx in range(4)
    ]
    holdout.append(Paired("hx", GROUPS[0], 5.0, 5.0, 5.0, False))
    plan_ = fit_window_plan(calibration, holdout)
    line = plan_.lines[GROUPS[0]]
    assert line.replay_samples == 5 and line.replay_returns == 4
    assert line.covered == 0 and line.verified_coverage == 0
    assert not line.accepted and "RETURN_WINDOW_UNVERIFIED" in line.reasons


def test_line_without_replay_evidence_or_window_is_manual():
    # 回放凭据不足或校准段定不了窗的线路都不能自动分派。
    calibration = calibration_rows(GROUPS[0], 20)
    thin = fit_window_plan(calibration, calibration_rows(GROUPS[0], 3))
    line = thin.lines[GROUPS[0]]
    assert not line.accepted and line.reasons == ("RETURN_WINDOW_NO_REPLAY",)
    empty = fit_window_plan(calibration_rows(GROUPS[0], 10), [])
    blank = empty.lines[GROUPS[0]]
    assert blank.radius is None and not blank.accepted
    assert "RETURN_WINDOW_UNDEFINED" in blank.reasons
    assert "RETURN_WINDOW_NO_REPLAY" in blank.reasons
    assert empty.lines[GROUPS[1]].own_radius is None


def test_window_target_and_shared_radius_match_replay_convention(report):
    body = report.body
    windows = body["return_windows"]
    assert windows["target"] == COVERAGE_TARGET
    assert windows["shared_radius"] == body["evaluation"]["interval_radius"]
    for group in GROUPS:
        line = windows["lines"][group]
        assert line["accepted"] == (not line["reasons"])
        if line["own_radius"] is None:
            assert line["radius"] == windows["shared_radius"]


def test_unverified_line_goes_manual_without_spending(report):
    # TRAP-63 哪怕全场达标，本线路覆盖不到八成也转人工、不占车位。
    body = report.body
    assert body["evaluation_passed"]
    windows = body["return_windows"]["lines"]
    rejected = {group for group, line in windows.items() if not line["accepted"]}
    assert "同城循环" in rejected
    for row in body["decisions"]:
        if row["cohort"] in rejected and row["status"] != "held":
            assert row["status"] == "manual"
            assert row["low"] is None and row["high"] is None
            reasons = body["row_evidence"][row["case_id"]]["trust_reasons"]
            assert any(note.startswith("RETURN_WINDOW_") for note in reasons)
    allocated = [row for row in body["decisions"] if row["status"] == "allocated"]
    assert allocated and all(
        windows[row["cohort"]]["accepted"] for row in allocated
    )


def test_allocated_cases_carry_the_confirmed_line_window(report):
    body = report.body
    lines = body["return_windows"]["lines"]
    for row in body["decisions"]:
        if row["status"] != "allocated":
            continue
        radius = lines[row["cohort"]]["radius"]
        assert row["low"] == pytest.approx(max(0.0, row["estimate"] - radius), abs=1e-6)
        assert row["high"] == pytest.approx(row["estimate"] + radius, abs=1e-6)


def test_late_receipt_recomputes_shift_window_consistently(packet, report):
    # TRAP-61 截止后确认的晚到回执只重算验收，定窗口径与结果保持一致。
    before = report.body["return_windows"]
    as_of = report.as_of
    bounds = split(as_of)
    intake = stage(packet, as_of)
    labels = known_labels(intake, as_of - 1)
    pending = None
    for obs in intake.observations:
        if not bounds.calibrate_before <= obs.day < bounds.validate_before:
            continue
        label = labels.get(obs.case_id)
        if label and not label.occurred and label.available < as_of - 1:
            pending = obs
            break
    assert pending is not None
    packet["outcomes"].append(
        {
            "case_id": pending.case_id,
            "available": as_of - 1,
            "value": 30.0,
            "occurred": True,
        }
    )
    recomputed = plan(packet)
    repeated = plan(deepcopy(packet))
    after = recomputed.body["return_windows"]
    assert repeated.body["return_windows"] == after
    assert repeated.digest == recomputed.digest != report.digest
    assert after["shared_radius"] == before["shared_radius"]
    for group in GROUPS:
        assert after["lines"][group]["radius"] == before["lines"][group]["radius"]
    line = after["lines"][pending.group]
    previous = before["lines"][pending.group]
    assert line["replay_samples"] == previous["replay_samples"]
    assert line["replay_returns"] == previous["replay_returns"] + 1
    assert line["verified_coverage"] < previous["verified_coverage"]
    assert recomputed.body["model"] == report.body["model"]


def test_window_plan_is_permutation_invariant(packet, report):
    packet["observations"].reverse()
    packet["outcomes"].reverse()
    assert plan(packet).body["return_windows"] == report.body["return_windows"]


def test_business_lock_is_untouched_by_window_gate(report):
    # 押金争议锁照旧：业务锁优先于窗口复核，不因线路未达标而改变。
    body = report.body
    held = [row for row in body["decisions"] if row["status"] == "held"]
    assert held
    assert all(row["reason"] == "BUSINESS_LOCK" for row in held)
    rejected = {
        group
        for group, line in body["return_windows"]["lines"].items()
        if not line["accepted"]
    }
    locked = [row for row in held if row["cohort"] in rejected]
    assert locked
    assert all(
        "押金争议锁或无提货班组" in row["details"]
        and not any(note.startswith("RETURN_WINDOW_") for note in row["details"])
        for row in locked
    )


def test_registration_readback_keeps_confirmed_windows(tmp_path, report):
    # TRAP-64 登记回读沿用试算确认的窗口。
    store = tmp_path / "archive.db"
    saved = register(store, report, 0)
    reread = read_release(store, saved.generation)
    assert canonical(reread.evidence["return_windows"]) == canonical(
        report.body["return_windows"]
    )
    assert canonical(reread.evidence["decisions"]) == canonical(
        report.body["decisions"]
    )


def test_shift_windows_replay_only_validates(learning):
    # 回放段只验收：改动回放段回执不会改变校准段定出的窗。
    intake, fold, _, signals, _, model = learning
    windows = shift_windows(signals, intake, fold, model)
    assert windows.shared_radius is not None
    assert set(windows.lines) == set(GROUPS)
    assert all(
        line.replay_samples >= line.replay_returns for line in windows.lines.values()
    )
