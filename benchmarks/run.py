"""Reproducible, offline detector replay. One independent history per run and channel."""
import argparse
import csv
import hashlib
import json
import os
import sys
import platform
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .data import MANIFEST, PUMPS, TEMPS, load, read
from .detectors import predict
from .metrics import counts, curve, events, summarize

SETS = {'skab': PUMPS, 'healthy': ('healthy',), 'smoke': ('smoke',),
        **{k: (k,) for k in TEMPS}}


def revision():
    if os.getenv('GITHUB_SHA'):
        return os.environ['GITHUB_SHA']
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return 'unknown'


def evaluate(names, compare, source_order, seed, repeats):
    runs = defaultdict(list)
    pairs = []
    for name in names:
        rows = list(load(name, source_order))
        times, _, labels = zip(*rows)
        predictions, scores, channels = zip(*predict(rows, compare))
        pairs.extend(zip(scores, labels))
        if name in TEMPS:
            from datetime import datetime
            references = json.loads('\n'.join(read('labels.json')))[
                f'realKnownCause/{name}_temperature_system_failure.csv']
            onsets = [times[i] for i, flag in enumerate(labels) if flag and not (i and labels[i-1])]
        for key in predictions[0]:
            flags = [p[key] for p in predictions]
            record = dict(name=name, matrix=counts(labels, flags), seconds=times[-1]-times[0],
                          **events(times, labels, flags))
            if name in TEMPS:
                record['reference_lead_s'] = [
                    None if delay is None else
                    (datetime.fromisoformat(ref)-datetime(1970,1,1)).total_seconds()-onset-delay
                    for ref, onset, delay in zip(references, onsets, record['delays'], strict=True)]
            if key == 'current':
                record['channels'] = [counts(labels, c) for c in zip(*channels)]
            runs[key].append(record)
    board = {k: summarize(v, seed, repeats) for k, v in runs.items()}
    points, ranking = curve(pairs)
    return dict(board=board, runs=runs, z_ranking=ranking), points


def main(compare=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', choices=['all','skab','nab','healthy','smoke'],
                        default='all' if compare else 'smoke')
    parser.add_argument('--all', action='store_const', const='all', dest='dataset')
    parser.add_argument('--source-order', action='store_true')
    parser.add_argument('--seed', type=int, default=100)
    parser.add_argument('--bootstrap', type=int, default=10000)
    parser.add_argument('--out', type=Path, default=Path('.bench/results'))
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.bootstrap < 100:
        parser.error('Use at least 100 bootstrap draws')
    datasets = {'all': ['skab', 'healthy', *TEMPS], 'nab': TEMPS,
                'skab': ['skab', 'healthy']}.get(args.dataset, [args.dataset])
    now = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    sha = revision()
    out = args.out / (now + '-' + sha[:10])
    out.mkdir(parents=True)
    result = dict(revision=sha, utc=now, python=platform.python_version(), seed=args.seed,
                  bootstrap=args.bootstrap, source_order=args.source_order,
                  manifest=hashlib.sha256(MANIFEST.read_bytes()).hexdigest(), datasets={})
    start = time.perf_counter()
    cpu = time.process_time()
    for key in datasets:
        data, points = evaluate(SETS[key], compare and key in ('skab','healthy','smoke'),
                                args.source_order, args.seed, args.bootstrap)
        result['datasets'][key] = data
        if points:
            from .plot import plot
            plot(points, out / (key + '-curves.svg'))
            with (out / (key + '-curves.csv')).open('w', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(['absolute_z', 'false_positive_rate', 'recall', 'precision'])
                writer.writerows(points)
        print(key, data['board']['current'], flush=True)
    result['elapsed_s'] = time.perf_counter()-start
    result['cpu_s'] = time.process_time()-cpu
    if sys.platform.startswith('linux'):
        import resource
        result['peak_rss_kib'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    (out/'results.json').write_text(json.dumps(result, allow_nan=False, indent=2))
    from .report import render
    render(out, result, args.check)


if __name__ == '__main__':
    main()
