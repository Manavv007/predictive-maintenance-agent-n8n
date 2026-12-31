"""Causal synchronized replay, 100 commissioning rows per independent run."""
import json
from pathlib import Path

from agent.multivariate import fit, assess
from .data import PUMPS, load
from .metrics import counts, events, summarize


def replay(name):
    rows = list(load(name))
    times, vectors, labels = zip(*rows)
    if any(labels[:100]):
        raise ValueError('Contaminated commissioning period')
    model = fit(vectors[:100])
    previous = None
    flags = {k:[False]*100 for k in (*model['limits'],'consensus','persistent')}
    for vector in vectors[100:]:
        r, previous = assess(model,vector,previous)
        for k,v in r['ratios'].items():
            flags[k].append(v>=1)
        flags['consensus'].append(r['anomaly'])
        flags['persistent'].append(sum(flags['consensus'][-5:])>=4)
    return {k:dict(matrix=counts(labels,p),seconds=times[-1]-times[0],**events(times,labels,p))
            for k,p in flags.items()}


if __name__ == '__main__':
    runs = {n:replay(n) for n in (*PUMPS,'healthy')}
    board = {}
    for k,control in runs['healthy'].items():
        s = summarize([runs[n][k] for n in PUMPS],100,10000)
        s['healthy_flags'] = control['matrix'][1]
        board[k] = s
        print(k,*[round(s[m],4) for m in ('precision','recall','f1','hits','false_starts','healthy_flags')])
    Path('.bench/multivariate.json').write_text(json.dumps(dict(board=board,runs=runs),indent=2))
