"""Causal alternatives used only during replay. Do not pass labels to this module."""
import math
import statistics
from collections import deque

from agent.detection import detect
from agent.settings import DEFAULTS


class Channel:
    def __init__(self, detector=detect):
        self.detector = detector
        self.history = []
        self.initial = []
        self.fixed = None
        self.refs = [deque(maxlen=100) for _ in range(2)]
        self.votes = [deque(maxlen=5) for _ in range(2)]
        self.active = [False, False]

    def step(self, value, compare):
        result = self.detector(self.history, value)
        if not result['anomaly']:
            self.history.append(value)
            del self.history[:-DEFAULTS.history]
        if not compare:
            return result, False, False, False
        if len(self.initial) < 100:
            self.initial.append(value)
            for ref in self.refs:
                ref.append(value)
            return result, False, False, False
        if self.fixed is None:
            mean = statistics.mean(self.initial)
            self.fixed = mean, max(1e-9, .01 * abs(mean), statistics.pstdev(self.initial))
        mean, scale = self.fixed
        fixed = abs(value - mean) >= 3 * scale
        for i, (ref, votes) in enumerate(zip(self.refs, self.votes)):
            mean = sum(ref) / len(ref)
            scale = max(1e-9, .01 * abs(mean),
                        math.sqrt(sum((x - mean)**2 for x in ref) / len(ref)))
            votes.append((value - mean) / scale)
            spikes = sum(abs(z) >= 3 for z in votes)
            if spikes >= 4 or (i and abs(sum(votes)) >= 10):
                self.active[i] = True
            elif spikes <= 1 and (not i or abs(sum(votes)) < 5):
                self.active[i] = False
            if not self.active[i]:
                ref.append(value)
        return result, fixed, *self.active


def predict(rows, compare=False):
    channels = [Channel() for _ in rows[0][1]]
    recent, fixed = deque(maxlen=5), deque(maxlen=5)
    for _, values, _ in rows:
        results, flags, persistent, shift = zip(*(
            c.step(x, compare) for c, x in zip(channels, values, strict=True)))
        votes = sum(r['anomaly'] for r in results)
        # Continuous absolute Z is a diagnostic ranking, not a probability.
        score = max(abs(r['z'] or 0) for r in results)
        alarms = {'current': votes > 0}
        if compare:
            recent.append(votes > 0)
            fixed.append(any(flags))
            alarms.update(two_sensors=votes >= 2, four_of_five=sum(recent) >= 4,
                          fixed=fixed[-1], fixed_confirmed=fixed[-1] and sum(fixed) >= 4,
                          persistent=any(persistent), shift=any(shift))
        yield alarms, score, [r['anomaly'] for r in results]
