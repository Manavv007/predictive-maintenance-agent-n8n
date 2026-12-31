"""Compare default statistical limits on identical time-ordered observations."""
import json
from pathlib import Path

from agent.statistical import METHODS, anchored, evidence

from .data import PUMPS, load
from .metrics import counts, events, summarize

ALL = METHODS + ('anchored',)


def replay(rows):
    histories = [[] for _ in rows[0][1]]
    refs = list(zip(*(row[1] for row in rows[:100])))
    flags = {key: [] for key in ALL}
    for _, values, _ in rows:
        active = set()
        for h, x, ref in zip(histories, values, refs, strict=True):
            if len(h) == 100:
                if anchored(ref, h, x, {'method':'anchored'})['anomaly']:
                    active.add('anchored')
                scores = evidence(h, x)[-1]
                active.update(k for k, score in scores.items() if abs(score) >= 1)
                h.pop(0)
            h.append(x)
        for k in ALL:
            flags[k].append(k in active)
    times, _, labels = zip(*rows)
    return {k: dict(matrix=counts(labels,p), seconds=times[-1]-times[0],
                    **events(times,labels,p)) for k,p in flags.items()}


def main():
    trials = {k:replay(list(load(k))) for k in (*PUMPS,'healthy')}
    summary = {}
    for k in ALL:
        s = summarize([trials[n][k] for n in PUMPS],100,1000)
        s['healthy_flags'] = trials['healthy'][k]['matrix'][1]
        print(k,round(s['f1'],4),s['hits'],s['false_starts'],s['healthy_flags'])
        summary[k] = s
    Path('.bench/statistical.json').write_text(json.dumps(dict(summary=summary,runs=trials),indent=2))


if __name__ == '__main__':
    main()
