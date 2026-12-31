"""Rebuild the latest Markdown report or one specific results directory."""
import argparse
import json
from pathlib import Path

FIELDS = ('tp', 'fp', 'fn', 'tn', 'hits', 'false_starts')


def snapshot(result):
    return {name: {method: [row[k] for k in FIELDS] for method, row in data['board'].items()}
            for name, data in result['datasets'].items()}


def percent(value):
    return '—' if value is None else f'{value:.2%}'


def render(out, result, check):
    baseline = json.loads(Path(__file__).with_name('baseline.json').read_text())
    diffs = []
    lines = ['# Detector replay', '', f"Revision `{result['revision']}` · {result['utc']}",
             '', 'Current uses the application detector. All other rows are offline experiments.',
             'Fresh hits count clear-to-alarm transitions inside a labeled episode.',
             'Healthy runs have no positive class. Use false positive rate there.', '']
    for name, methods in snapshot(result).items():
        data = result['datasets'][name]
        lines.extend([f'## {name}', '', '| Method | Precision | Recall | F1 | FPR | Fresh hits | False starts |',
                      '|---|---:|---:|---:|---:|---:|---:|'])
        for method in sorted(methods, key=lambda k: -(data['board'][k]['f1'] or 0)):
            row = data['board'][method]
            rates = [percent(row[k]) for k in ('precision','recall','f1','fpr')]
            if not row['episodes']:
                rates[:3] = ['—']*3
            lines.append(f"| {method} | {' | '.join(rates)} | {row['hits']}/{row['episodes']} | {row['false_starts']} |")
            expected = baseline.get(name, {}).get(method)
            if expected != methods[method]:
                diffs.append(f'{name}/{method} expected {expected}, observed {methods[method]}')
        lines.append('')
        row = data['board']['current']
        if 'f1_ci95' in row:
            lines.extend(['Current F1, 95% run bootstrap interval ' +
                          ' to '.join(map(percent, row['f1_ci95'])), ''])
        if row['median_delay_s'] is not None:
            lines.extend([f"Median delay among fresh hits {row['median_delay_s']:.1f} seconds.", ''])
        if data['z_ranking']:
            lines.extend(['Maximum absolute Z ranking · ' + ' · '.join(
                f'{k} {v:.4f}' for k,v in data['z_ranking'].items()),
                f'[ROC and PR coordinates]({name}-curves.csv)', ''])
            if (out/f'{name}-curves.svg').exists():
                lines.extend([f'![ROC and precision-recall curves]({name}-curves.svg)', ''])
    lines += ['## Baseline check', '', 'Order is TP, FP, FN, TN, fresh hits, false starts.', '']
    lines += ['- ' + diff for diff in diffs] or ['All evaluated counts match.']
    (out/'report.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(out/'report.md')
    if diffs and check:
        raise SystemExit('\n'.join(diffs))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    path = args.directory or max(Path('.bench/results').glob('*/results.json'), default=None)
    if not path:
        parser.error('Run python -m benchmarks.run first')
    root = path if args.directory else path.parent
    render(root, json.loads((root/'results.json').read_text()), args.check)
