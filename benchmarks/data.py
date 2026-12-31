"""Pin external inputs. Only the explicit fetch command uses the network."""
import argparse
import csv
import hashlib
import json
import math
import random
from datetime import datetime
from pathlib import Path
from urllib.request import urlopen

CACHE = Path('.bench/data')
MANIFEST = Path(__file__).with_name('checksums.txt')
HASHES = {name: digest for digest, name in (line.split() for line in MANIFEST.read_text().splitlines())}
SKAB = 'waico/SKAB/b2c0d46c2971dcbfe71e26087b6d231998bb91c2'
NAB = 'numenta/NAB/ea702d75cc2258d9d7dd35ca8e5e2539d71f3140'
TEMPS = ('ambient', 'machine')
PUMPS = tuple(sorted(Path(k).stem for k in HASHES if '_' in k))


def source(name):
    if name.endswith('.json'):
        return NAB + '/labels/combined_' + name
    if Path(name).stem in TEMPS:
        return NAB + '/data/realKnownCause/' + Path(name).stem + '_temperature_system_failure.csv'
    return SKAB + '/data/' + name.replace('_', '/').replace('healthy', 'anomaly-free/anomaly-free')


def verify(name, data):
    if hashlib.sha256(data).hexdigest() != HASHES[name]:
        raise ValueError(f'Checksum mismatch for {name}')


def fetch(dataset):
    CACHE.mkdir(parents=True, exist_ok=True)
    for name in HASHES:
        path = CACHE / name
        if dataset != 'all' and not source(name).lower().startswith(
                'waico/' if dataset == 'skab' else 'numenta/'):
            continue
        if path.exists():
            verify(name, path.read_bytes())
            continue
        with urlopen('https://raw.githubusercontent.com/' + source(name), timeout=60) as response:
            data = response.read()
        verify(name, data)
        path.write_bytes(data)


def read(name):
    path = CACHE / name
    if not path.exists():
        raise FileNotFoundError(f'{name} missing. Run python -m benchmarks.data')
    data = path.read_bytes()
    verify(name, data)
    return data.decode().splitlines()


def load(name, source_order=False):
    if name == 'smoke':
        rng = random.Random(71)
        for i in range(400):
            fault = 150 <= i < 170 or 300 <= i < 360
            yield i, [rng.gauss(10 + 5 * fault, 1), rng.gauss(10, 1)], fault
        return
    temp = name in TEMPS
    rows = csv.reader(read(name + '.csv'), delimiter=',' if temp else ';')
    next(rows)
    if temp:
        key = f'realKnownCause/{name}_temperature_system_failure.csv'
        windows = json.loads('\n'.join(read('windows.json')))[key]
    if temp and not source_order:
        rows = sorted(rows, key=lambda row: row[0])
    last = None
    for row in rows:
        stamp = datetime.fromisoformat(row[0])
        if last and stamp < last and not source_order:
            raise ValueError(f'Out of order in {name}')
        last = stamp
        values = list(map(float, row[1:2 if temp else 9]))
        if len(values) != (1 if temp else 8) or not all(map(math.isfinite, values)):
            raise ValueError(f'Bad sample in {name}')
        fault = (any(a[:19] <= row[0] <= b[:19] for a, b in windows) if temp
                 else name != 'healthy' and bool(float(row[9])))
        yield (stamp - datetime(1970, 1, 1)).total_seconds(), values, fault


def split(records, key, cut):
    """Group by physical asset before fitting. Preserve time order within each side."""
    records = sorted(records, key=lambda r: r['time'])
    train = [r for r in records if r['machine'] != key and r['time'] < cut]
    test = [r for r in records if r['machine'] == key and r['time'] >= cut]
    if not train or not test:
        raise ValueError('Need distinct assets and a nonempty chronological holdout')
    return train, test


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset', choices=['all', 'skab', 'nab'], default='all')
    fetch(parser.parse_args().dataset)
