from dataclasses import dataclass

from ..route_age.contracts import Signal


@dataclass(frozen=True)
class Folds:
    train_before: int
    calibrate_before: int
    validate_before: int
    snapshot: int


@dataclass(frozen=True)
class Paired:
    case_id: str
    group: str
    actual: float
    predicted: float
    incumbent: float
    occurred: bool


@dataclass(frozen=True)
class Assessment:
    calibration: tuple[tuple[float, float], ...]
    radius: float | None
    test_passed: bool
    report: dict


@dataclass(frozen=True)
class ScoreCard:
    signal: Signal
    estimate: float
    prior: float
    lower: float | None
    upper: float | None


@dataclass(frozen=True)
class LineWindow:
    group: str
    radius: float | None
    own_radius: float | None
    calibration_returns: int
    replay_samples: int
    replay_returns: int
    covered: int
    verified_coverage: float | None
    accepted: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class WindowPlan:
    target: float
    shared_radius: float | None
    lines: dict[str, LineWindow]
