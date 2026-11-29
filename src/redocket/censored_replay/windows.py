from collections import defaultdict

from ..settings import GROUPS, TARGET
from .contracts import LineWindow, WindowPlan
from .evaluation import percentile


COVERAGE_TARGET = 0.80
# 与回放门槛一致：校准段已回空样本不足时全线路定不了窗。
MIN_CALIBRATION = 16
# 线路自有残差定窗的最少已回空样本，不足的线路沿用共享窗，避免小样本压窄。
MIN_LINE_RETURNS = 16
# 线路回放凭据的最少样本（仍在途的回执计入），不足则覆盖分辨率判不了八成。
MIN_REPLAY_EVIDENCE = 5


def fit_window_plan(calibration, holdout, target=COVERAGE_TARGET) -> WindowPlan:
    """校准段定窗、回放段只验收；仍在途回执计入样本但不算作窗口内归还。"""
    occurred = [row for row in calibration if row.occurred]
    shared = None
    if TARGET not in {"binary", "anomaly"} and len(calibration) >= MIN_CALIBRATION:
        shared = percentile(
            [abs(row.actual - row.predicted) for row in occurred], target
        )
    residuals = defaultdict(list)
    for row in occurred:
        residuals[row.group].append(abs(row.actual - row.predicted))
    replay = defaultdict(list)
    for row in holdout:
        replay[row.group].append(row)
    lines = {}
    for group in GROUPS:
        own = (
            percentile(residuals[group], target)
            if len(residuals[group]) >= MIN_LINE_RETURNS
            else None
        )
        radius = own if own is not None else shared
        rows = replay[group]
        observed = [row for row in rows if row.occurred]
        covered = sum(
            1
            for row in observed
            if radius is not None and abs(row.actual - row.predicted) <= radius
        )
        verified = covered / len(observed) if observed else None
        reasons = []
        if radius is None:
            reasons.append("RETURN_WINDOW_UNDEFINED")
        if len(rows) < MIN_REPLAY_EVIDENCE:
            reasons.append("RETURN_WINDOW_NO_REPLAY")
        elif verified is None or verified < target:
            reasons.append("RETURN_WINDOW_UNVERIFIED")
        lines[group] = LineWindow(
            group,
            radius,
            own,
            len(residuals[group]),
            len(rows),
            len(observed),
            covered,
            verified,
            not reasons,
            tuple(reasons),
        )
    return WindowPlan(target, shared, lines)


def window_bounds(plan: WindowPlan, group: str, estimate: float):
    line = plan.lines.get(group)
    if line is None or line.radius is None:
        return None, None
    return max(0.0, estimate - line.radius), estimate + line.radius
