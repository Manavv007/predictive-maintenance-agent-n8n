"""Bounded, causal screening on quality-approved observations, including past alarms."""
from math import sqrt
from statistics import median

METHODS = ('mad', 'iqr', 'hampel', 'quantile', 'cusum', 'ewma', 'trend', 'change', 'consensus')


def evidence(history, value):
    # Keep the recent observations out of the 80-sample reference.
    ref = sorted(history[-100:-20])
    tail = history[-20:] + [value]
    center = median(ref)
    floor = max(1e-9, abs(center)*.01)
    sigma = max(floor, 1.4826*median([abs(x-center) for x in ref]))
    q1, q3 = ref[19], ref[60]
    spread = max(q3-q1, floor)
    local = tail[-10:-1]
    loc = median(local)
    scale = max(floor, 1.4826*median([abs(x-loc) for x in local]))
    positive = negative = average = 0.
    z = [(x-center)/sigma for x in tail]
    for v in z:
        v = max(-4., min(4., v))
        positive = max(0., positive+v-.5)
        negative = min(0., negative+v+.5)
        average = .2*v + .8*average
    slope = sum((i-10)*x for i,x in enumerate(tail))/770
    shift = median(z[-5:])
    scores = {
        'mad': z[-1]/4,
        'hampel': (value-loc)/(4*scale),
        'iqr': (value-min(q3,max(q1,value)))/(2*spread),
        'quantile': (value-min(ref[-3],max(ref[2],value)))/(2*sigma),
        'cusum': (positive if positive >= -negative else negative)/10,
        'ewma': average/(4*sqrt(.2/1.8)),
        'trend': slope*sqrt(770)/(5*sigma),
        'change': shift/2,
    }
    # Require a sustained shift and confirmation in the same direction.
    confirmation = max((abs(scores[k]) for k in ('cusum','ewma','trend')
                        if scores[k]*shift > 0), default=0.)
    scores['consensus'] = max(-confirmation, min(confirmation, scores['change']))
    return center, sigma, slope, scores


def decide(history, value, policy):
    method = policy['method']
    result = dict(samples=len(history), currentValue=value, mean=None, std=None, z=None,
                  slope=None, reason='warming_up', severity=None, anomaly=False, method=method)
    if len(history) < 100:
        return result
    center, scale, slope, scores = evidence(history, value)
    score = scores[method]
    threshold = policy.get('upper' if score >= 0 else 'lower', 1.)
    ratio = abs(score)/threshold
    effect = abs(value-center)
    if method in ('change','consensus'):
        effect = abs(median(history[-4:]+[value])-center)
    active = ratio >= 1 and effect >= policy.get('min_effect', 0)
    severity = ('critical' if ratio >= 2 else 'high' if ratio >= 1.5 else 'medium') if active else None
    direction = 'up' if score > 0 else 'down'
    return dict(result, mean=center, std=scale, z=(value-center)/scale, slope=slope,
                reason=f'{method}_{direction}' if active else 'normal', severity=severity,
                anomaly=active, evidence_ratio=ratio, threshold=threshold, effect=effect)


def anchored(reference, recent, value, policy):
    """Fixed commissioning reference plus a short, clipped mean shift."""
    if len(reference) < 100:
        return decide(reference, value, policy)
    mean = sum(reference)/100
    scale = max(1e-9, .01*abs(mean), sqrt(sum((x-mean)**2 for x in reference)/100))
    z = (value-mean)/scale
    window = recent[-9:]+[value]
    effect = sum(max(-5*scale, min(5*scale, x-mean)) for x in window)/len(window)
    threshold = policy.get('upper' if effect >= 0 else 'lower', 1.)
    ratio = abs(effect)/(2*scale*threshold)
    active = ratio >= 1 and abs(effect) >= policy.get('min_effect', 0)
    severity = ('critical' if ratio >= 2 else 'high' if ratio >= 1.5 else 'medium') if active else None
    return dict(samples=100, currentValue=value, mean=mean, std=scale, z=z, slope=None,
                method='anchored', anomaly=active, severity=severity, effect=abs(effect),
                threshold=threshold, evidence_ratio=ratio,
                reason=('anchored_up' if effect > 0 else 'anchored_down') if active else 'normal')
