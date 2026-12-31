"""Point estimates, event detection and run-level uncertainty."""
from collections import Counter
from math import sqrt
from random import Random
from statistics import median


def ratio(n, d):
    return n / d if d else None


def counts(labels, alarms):
    c = Counter(zip(labels, alarms, strict=True))
    return [c[1, 1], c[0, 1], c[1, 0], c[0, 0]]


def metrics(matrix):
    t, f, n, b = matrix
    den = sqrt((t+f)*(t+n)*(b+f)*(b+n))
    return dict(tp=t, fp=f, fn=n, tn=b, precision=ratio(t, t+f), recall=ratio(t, t+n),
                f1=ratio(2*t, 2*t+f+n), specificity=ratio(b, b+f), fpr=ratio(f, b+f),
                mcc=ratio(t*b-f*n, den), accuracy=ratio(t+b, sum(matrix)),
                balanced_accuracy=((t/(t+n)+b/(b+f))/2 if t+n and b+f else None))


def events(times, labels, alarms):
    delays, durations = [], []
    false_starts = 0
    previous = fault = False
    for stamp, label, alarm in zip(times, labels, alarms, strict=True):
        if label and not fault:
            onset = stamp
            delays.append(None)
        if alarm and not previous:
            start = stamp
            if not label:
                false_starts += 1
            elif delays[-1] is None:
                delays[-1] = stamp - onset
        if previous and not alarm:
            durations.append(stamp-start)
        previous, fault = alarm, label
    return dict(delays=delays, false_starts=false_starts, closed_seconds=durations,
                still_active=previous)


def curve(pairs):
    """Tie-aware ROC and precision-recall coordinates for continuous scores."""
    groups = Counter()
    for score, label in pairs:
        groups[score, label] += 1
    pos = sum(label for _, label in pairs)
    neg = len(pairs)-pos
    if not pos or not neg:
        return [], {}
    t = f = 0
    points = [[None, 0, 0, 1]]
    auc = ap = 0
    for score in sorted({s for s, _ in groups}, reverse=True):
        t += groups[score, True]
        f += groups[score, False]
        x, y, p = f/neg, t/pos, t/(t+f)
        _, old_x, old_y, _ = points[-1]
        auc += (x-old_x)*(y+old_y)/2
        ap += (y-old_y)*p
        points.append([score, x, y, p])
    return points, dict(roc_auc=auc, average_precision=ap)


def summarize(runs, seed, repeats):
    matrices = [r['matrix'] for r in runs]
    result = metrics(list(map(sum, zip(*matrices))))
    delays = [d for r in runs for d in r['delays']]
    hits = [d for d in delays if d is not None]
    durations = [d for r in runs for d in r['closed_seconds']]
    false = sum(r['false_starts'] for r in runs)
    seconds = sum(r['seconds'] for r in runs)
    result.update(episodes=len(delays), hits=len(hits), missed=len(delays)-len(hits),
                  median_delay_s=median(hits) if hits else None, false_starts=false,
                  false_starts_per_day=ratio(false*86400, seconds),
                  median_closed_s=median(durations) if durations else None)
    if len(runs) > 1:
        rng = Random(seed)
        draws = []
        for _ in range(repeats):
            sample = rng.choices(matrices, k=len(runs))
            draws.append(metrics(list(map(sum, zip(*sample)))))
        for key in ('precision', 'recall', 'f1'):
            values = sorted(d[key] for d in draws if d[key] is not None)
            if values:
                result[key+'_ci95'] = [values[int(.025*len(values))], values[int(.975*len(values))-1]]
    return result
