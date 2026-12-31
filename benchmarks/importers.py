"""Prepare local task-specific datasets without treating life or class labels as alarms."""
import argparse
import csv
import hashlib
import json
import math
import statistics
from datetime import datetime
from pathlib import Path


def numeric(values):
    numbers = [float(x) for x in values]
    if not numbers or not all(map(math.isfinite, numbers)):
        raise ValueError('Missing or nonfinite feature')
    return numbers


def waveform(path, xjtu):
    with path.open() as f:
        if xjtu:
            next(f)
        rows = [numeric(r) for r in (csv.reader(f) if xjtu else (line.split() for line in f))]
    if not rows:
        raise ValueError('Empty waveform')
    return [math.sqrt(statistics.fmean(x*x for x in col)) for col in zip(*rows, strict=True)]


def prepare(kind, paths, asset):
    if kind in ('ims','xjtu'):
        xjtu = kind == 'xjtu'
        for path in sorted(paths, key=lambda p: int(p.stem) if xjtu else p.name):
            stamp = int(path.stem) if xjtu else datetime.strptime(path.name, '%Y.%m.%d.%H.%M.%S').isoformat()
            yield asset, stamp, waveform(path, xjtu), None
    elif kind == 'hydraulic':
        signals = sorted(p for p in paths if p.name != 'profile.txt')
        profile, = [p for p in paths if p.name == 'profile.txt']
        if not signals:
            raise ValueError('Supply cycle signals with profile.txt')
        from contextlib import ExitStack
        with ExitStack() as stack:
            files = [stack.enter_context(p.open()) for p in [profile, *signals]]
            for i, (target, *cycles) in enumerate(zip(*files, strict=True)):
                yield asset, i, [statistics.fmean(numeric(s.split())) for s in cycles], numeric(target.split())
    else:
        path, = paths
        with path.open(encoding='utf-8-sig') as stream:
            if kind == 'cmapss':
                for line in stream:
                    unit, cycle, *values = line.split()
                    if len(values) != 24:
                        raise ValueError('Expected three settings and 21 readings')
                    yield f'{asset}-{unit}', int(cycle), numeric(values), None
                return
            reader = csv.DictReader(stream)
            for i, row in enumerate(reader):
                if kind == 'ai4i':
                    keys = ('Air temperature [K]', 'Process temperature [K]', 'Rotational speed [rpm]',
                            'Torque [Nm]', 'Tool wear [min]')
                    yield asset, i, numeric(row[k] for k in keys), int(row['Machine failure'])
                else:
                    stamp = datetime.fromisoformat(row['timestamp']).isoformat()
                    yield asset, stamp, numeric(v for k,v in row.items()
                                                if k not in ('', 'timestamp','Unnamed: 0','index')), None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=('cmapss','ims','xjtu','hydraulic','ai4i','metropt'))
    parser.add_argument('paths', nargs='+', type=Path)
    parser.add_argument('--asset', required=True)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    last = {}
    width = None
    with args.out.open('x', encoding='utf-8') as out:
        try:
            for machine, stamp, values, target in prepare(args.kind, args.paths, args.asset):
                if machine in last and stamp <= last[machine]:
                    raise ValueError('Duplicate or nonchronological input')
                if width is not None and width != len(values):
                    raise ValueError('Channel count changed')
                last[machine], width = stamp, len(values)
                print(json.dumps(dict(machine=machine, time=stamp, features=values, target=target),
                                 allow_nan=False), file=out)
            if not last:
                raise ValueError('No records')
        except Exception:
            out.close()
            args.out.unlink()
            raise
    for path in args.paths:
        with path.open('rb') as stream:
            print(hashlib.file_digest(stream, 'sha256').hexdigest(), path)


if __name__ == '__main__':
    main()
