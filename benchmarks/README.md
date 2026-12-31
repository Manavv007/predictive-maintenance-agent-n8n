# Replaying the detector

Run from the repository root with Python 3.12. The standard library is enough.
The default command runs a seeded, 400-sample offline regression. No API keys, database
server or notifications are involved.

```sh
python -m benchmarks.run --check
python -m benchmarks.data
python -m benchmarks.compare --all --check
python -m benchmarks.report --check
python -m benchmarks.tickets
python -m benchmarks.load
```

Only the second command downloads public files. It uses the exact upstream revisions
in [data.py](data.py) and checks all 39 files against [SHA-256 digests](checksums.txt)
on download and when reading. The upstream datasets are not redistributed. If a cache
file fails verification, move that file out of `.bench/data` and fetch again.
For offline use, copy a previously verified data directory. Respect upstream terms.

| Task | Command |
|---|---|
| Fetch only pump data | `python -m benchmarks.data --dataset skab` |
| Score the application detector on pumps and healthy control | `python -m benchmarks.run --dataset skab --check` |
| Temperature windows in timestamp order | `python -m benchmarks.run --dataset nab --check` |
| Reproduce original file order | `python -m benchmarks.run --dataset nab --source-order --check` |
| Re-render a saved run | `python -m benchmarks.report .bench/results/RUN_DIRECTORY` |

## Reading the output

Each run writes a UTC and revision tagged directory under `.bench/results`. Keep
the JSON for analysis, the Markdown for review, and the CSV/SVG pairs for the ROC
and precision-recall curves. Runs include seed, bootstrap count, input manifest
digest, Python version, wall time, process CPU time and Linux peak resident memory.
A Git revision identifies HEAD. Commit local edits before recording a release run.

* Each SKAB file starts fresh. The eight channels follow the CSV header order.
  A positive timestamp means at least one channel fired. Include warm-up. Do not
  relabel an entire fault when only one point was detected. Keep the healthy run
  separate. Its positive-class metrics are uninformative.
* Each matrix is TP, FP, FN, TN. JSON also includes MCC, balanced accuracy, specificity,
  event misses, time to the first **new** alarm, false starts per observed day and
  closed alarm durations. Open alarms at the end are censored. A flag, a fresh
  alarm, a ticket and an actual notification delivery are different outcomes.
* The curves rank maximum absolute Z across channels. Warm-up contributes zero.
  ROC uses trapezoidal integration, PR uses stepwise average precision. Neither is
  a calibrated probability or an evaluation of the EWMA branch alone.
* Comparisons share the same input streams. Only the current detector runs in
  production code. See [detectors.py](detectors.py) for experimental thresholds.
  The 10,000 bootstrap draws resample entire runs with seed 100, never individual
  timestamps. These are exploratory results on known data. Repeated experiments
  on one rig do not establish generalization to unseen assets.
* NAB uses published windows as timing tolerances. Positive reference lead seconds
  mean the first fresh start occurred before the reference. This is a custom audit,
  not official NAB scoring. The machine file goes from 02:55 back to 02:00 on
  January 7, 2014. Stable sorting is the default. Source order is historical only.
* `tickets` checks the real SQLite ingestion path in one transaction per recording,
  with no operator resolution. `load` measures local demo HTTP only, using 100
  warm-ups per case and 7,400 measured calls plus a separate 500-request retry
  check. It prints JSON. Hardware-dependent timings are excluded from the gate.

## Regression policy

[baseline.json](baseline.json) records TP, FP, FN, TN, fresh episode hits and
false starts, in that order. The table uses the December 2026 README experiment
and the offline smoke fixture. The report lists changed counts before failing
with `--check`. An intentional improvement needs reviewed old and new counts,
including healthy behavior and missed episodes. Never regenerate the baseline
blindly. The existing test workflow discovers the offline unit tests. The replay
workflow checks smoke on PRs, runs public data and ticket checks on main or manual
dispatch, and archives reports for 30 days. Run full replay locally before merging
detector changes. Raw inputs and local runs stay out of Git.

## Additional datasets

The six adapters below prepare **local** inputs for different tasks. Obtain the
original data under applicable terms. These commands do not train forecasting
models or imply validation on the complete corpora. Adapter tests use small format
fixtures. No artificial fault onset or remaining life is inferred.

```sh
python -m benchmarks.importers cmapss train_FD001.txt --asset FD001 --out engines.jsonl
python -m benchmarks.importers ims 2nd_test/2004.* --asset rig2 --out ims.jsonl
python -m benchmarks.importers xjtu Bearing1_1/*.csv --asset B11 --out bearing.jsonl
python -m benchmarks.importers ai4i ai4i2020.csv --asset products --out products.jsonl
python -m benchmarks.importers hydraulic profile.txt PS1.txt PS2.txt --asset rig --out cycles.jsonl
python -m benchmarks.importers metropt MetroPT3.csv --asset compressor --out compressor.jsonl
```

Use a new output path. The importer prints input hashes for the run record.
C-MAPSS keeps unit IDs and cycles, bearing adapters reduce each waveform to
channel RMS, hydraulic inputs use sorted filenames and cycle means, and MetroPT
retains timestamps for later event joins. AI4I uses only five process features,
excluding failure-type columns. Its row index is not machine operating time.
For future supervised work use `data.split(records, held_out_machine, cutoff)`
on comparably timestamped assets before fitting transforms. Do not split windows
from one asset randomly. Respect official train/test partitions when supplied.
