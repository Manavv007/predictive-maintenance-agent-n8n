"""Pure scoring on accepted history ordered oldest first."""
import statistics
from typing import Protocol, Sequence, TypedDict

from .settings import DEFAULTS

MIN_HISTORY = DEFAULTS.warmup


class Decision(TypedDict):
    samples: int
    currentValue: float
    mean: float | None
    std: float | None
    z: float | None
    slope: float | None
    reason: str
    severity: str | None
    anomaly: bool


class Detector(Protocol):
    def __call__(self, history: Sequence[float], value: float) -> Decision: ...


def detect(history: Sequence[float], value: float) -> Decision:
    n = len(history)
    result: Decision = dict(samples=n, currentValue=value, mean=None, std=None, z=None,
                  slope=None, reason='warming_up', severity=None, anomaly=False)
    if n < MIN_HISTORY:
        return result
    mean = statistics.fmean(history)
    std = statistics.pstdev(history)
    delta = value - mean
    previous = history[0]
    for x in history[1:]:
        previous += 0.3 * (x - previous)
    slope = 0.3 * (value - previous)
    floor = max(1e-9, 0.01 * abs(mean))
    z = delta / max(std, floor)
    level, reason = None, 'normal'
    if abs(z) >= 3:
        level, reason = ('critical' if abs(z) >= 5 else 'high'), 'spike' if delta > 0 else 'drop'
    elif abs(slope) > max(0.05 * abs(mean), 0.6 * std, floor):
        level, reason = 'medium', 'ewma_shift'
    result.update(mean=mean, std=std, z=z, slope=slope, severity=level,
                  anomaly=bool(level), reason=reason)
    return result
