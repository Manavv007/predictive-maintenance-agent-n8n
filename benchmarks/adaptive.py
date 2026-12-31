"""Compare the adaptive and existing detectors with no external state labels."""
import json
from pathlib import Path

from agent.adaptive import fresh, step
from .data import load, PUMPS, TEMPS
from .metrics import counts, events, summarize


def replay(name):
    rows = list(load(name))
    states = [fresh() for _ in rows[0][1]]
    alarms = []
    for _, values, _ in rows:
        flags = [step(s, x, {})['anomaly'] for s,x in zip(states, values, strict=True)]
        alarms.append(any(flags))
    times, _, labels = zip(*rows)
    longest = run = 0
    for flag in alarms:
        run = run+1 if flag else 0
        longest = max(longest,run)
    return dict(name=name, longest=longest, matrix=counts(labels,alarms),
                seconds=times[-1]-times[0], **events(times,labels,alarms))


if __name__ == '__main__':
    runs = [replay(k) for k in PUMPS]
    result = dict(skab=summarize(runs,100,10000), runs=runs)
    print(result['skab'])
    for k in ('healthy', *TEMPS):
        r = result[k] = replay(k)
        print(k,r['matrix'],r['longest'],r['false_starts'])
    Path('.bench/adaptive.json').write_text(json.dumps(result,indent=2))
