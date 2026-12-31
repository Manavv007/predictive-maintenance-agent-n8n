# Predictive Maintenance Agent

[![Maintenance checks](https://github.com/Manavv007/predictive-maintenance-agent-n8n/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/Manavv007/predictive-maintenance-agent-n8n/actions/workflows/checks.yml)

[Quick demo](#try-it-in-a-minute) · [Trigger a ticket](#trigger-a-ticket) · [Docker setup](#run-the-integrated-stack) · [API and scoring](#what-happens-to-a-reading) · [Benchmarks](#benchmarks) · [Reproduce](#reproduce-the-benchmarks) · [Tests](#verification)

Detect unusual machine readings, investigate the trend and track the repair in one place. n8n accepts sensor batches and delivers Telegram notifications. A Python service scores each sensor separately and commits samples, tickets and pending alerts together in MySQL.

![Demo console showing Pump-07 vibration rising to 4.2 mm/s and two active maintenance tickets](docs/dashboard.png)

## Try it in a minute

The demo starts with **480 simulated readings across six machines**, 12 sensor streams and two active tickets. You only need Python 3.12 or newer. If you already have the repository, run just the last command from its root.

```sh
git clone https://github.com/Manavv007/predictive-maintenance-agent-n8n.git
cd predictive-maintenance-agent-n8n
python -m agent.server --demo
```

Open [the dashboard](http://127.0.0.1:8080). On Windows, use `py` if `python` is unavailable. The demo uses temporary SQLite storage, requires no packages or accounts and resets when stopped. It is loopback-only and skips authentication. No messages leave the demo.

1. Inspect **Pump-07 / vibration**. The final reading is 4.2 mm/s. Hover over points to compare readings with the dashed baseline.
2. Select the **Motor-12** ticket to investigate its temperature spike. Acknowledge it, resolve it and check **Include resolved** to see its history.
3. Submit your own data from a second terminal. The dashboard refreshes every ten seconds when idle.

```sh
curl -H "Content-Type: application/json" --data-binary "@postman/sample-payload.json" http://127.0.0.1:8080/v1/ingest
```

In Windows PowerShell, use `curl.exe` in place of `curl`. The [sample payload](postman/sample-payload.json) adds a single reading for MACH-101.

## Trigger a ticket

Keep the demo running. In a second terminal, start `python` (or `py` on Windows), paste the following code and press Enter on a blank line to finish the loop. Each run creates a new machine so you can repeat the experiment.

```python
import json
from urllib.request import Request, urlopen
from uuid import uuid4

machine = "Demo-" + uuid4().hex[:8]
for value in [9, 11] * 5 + [15, 16]:
    body = {"machine_id": machine, "readings": [
        {"sensor": "vibration", "value": value, "unit": "mm/s"}
    ]}
    request = Request("http://127.0.0.1:8080/v1/ingest",
                      data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        result = json.load(response)["results"][0]
    print(machine, value, result["reason"], result["z"],
          result["ticket_id"], result["alert_queued"])
```

Filter **Sensor streams** by the printed machine ID. The baseline is 10 mm/s with a standard deviation of 1 mm/s.

| Input | Expected decision | Ticket effect |
| --- | --- | --- |
| Ten readings alternating between 9 and 11 | `warming_up` | No ticket |
| 15 mm/s | Critical spike, z = 5 | Creates one ticket and queues an alert |
| 16 mm/s | Critical spike, z = 6 | Same ticket ID, two hits, no second alert |

The chart shows the latest value of 16 mm/s. The ticket retains 15 mm/s as the reading that first triggered its highest severity. The demo keeps alerts local.

## Run the integrated stack

Stop the demo with **Ctrl+C** first. Both modes use port 8080.

| Mode | Storage | Access | Alerts |
| --- | --- | --- | --- |
| Python demo | Temporary SQLite | Loopback, no key | Simulated queue |
| Docker Compose | MySQL for telemetry, separate n8n volume | Operator key and ingestion key | Optional Telegram bot through n8n |

**Upgrading an existing installation?** Back up your MySQL data, exported workflows, credentials and n8n encryption key before switching. The new Compose file uses fresh `telemetry` and `automation` volumes. It leaves the old volumes alone. Past readings, tickets and accounts are not imported automatically. Keep your old configuration for rollback. Avoid deleting volumes. The original screenshots in the repository show the earlier workflow.

With Docker Compose v2 and Python installed, run

```sh
python -m agent.configure
docker compose up -d --build --wait
docker compose ps
```

The setup command creates a private, ignored `.env` and refuses to overwrite an existing file. If maintaining your own file, set independent random values for `MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`, `N8N_ENCRYPTION_KEY`, `INGEST_KEY` and `ADMIN_KEY` (use 32 random bytes encoded as hex for each). Keep these backed up privately. Changing the file alone won't rotate stored MySQL passwords or re-encrypt n8n credentials.

- Open [the console](http://127.0.0.1:8080) and enter `ADMIN_KEY`. The key stays in page memory.
- Open [n8n](http://localhost:5678), create the local owner account and import [My workflow.json](My%20workflow.json). The workflow starts inactive.
- Create two **Header Auth** credentials. Both use header name `X-API-Key`. For their values, copy the actual keys from your local `.env`.

| Credential value | Assign to nodes |
| --- | --- |
| INGEST_KEY | Sensor webhook, Score batch |
| ADMIN_KEY | Claim alert, Confirm delivery |

In **Notify maintenance**, configure a Telegram bot credential and replace `REPLACE_WITH_CHAT_ID` with a chat the bot can reach. To run without Telegram, disable **Every minute** before publishing. Pending alerts remain queued for active tickets. Publish the workflow. Docker Compose reads `.env` automatically, but your terminal may still need the key. From the repository root, choose the example for your shell. Both examples read only the generated ingestion key.

**Bash**

```sh
INGEST_KEY=$(sed -n 's/^INGEST_KEY=//p' .env)
curl -H "X-API-Key: $INGEST_KEY" -H "Content-Type: application/json" --data-binary "@postman/sample-payload.json" http://localhost:5678/webhook/pm-ingest
```

**Windows PowerShell**

```powershell
$key = ((Get-Content .env | Where-Object { $_ -match '^INGEST_KEY=' }) -split '=', 2)[1]
curl.exe -H "X-API-Key: $key" -H "Content-Type: application/json" --data-binary "@postman/sample-payload.json" http://localhost:5678/webhook/pm-ingest
```

Use `/webhook-test/pm-ingest` only while listening for a test event in the editor. If the webhook fails, check `docker compose logs agent n8n` and [service health](http://127.0.0.1:8080/health). The agent initializes [its own tables](sql/schema.sql) at startup. n8n stores its internal state separately. MySQL has no published host port.

## What happens to a reading

```mermaid
flowchart TD
  A[Sensor batch] --> B[n8n authenticated webhook]
  B --> C[Validate and score by stream]
  C --> D[(MySQL transaction)]
  D --> E[Webhook response]
  D --> F[Operator dashboard]
  F -->|Acknowledge or resolve| D
  G[n8n minute timer] --> H[Claim pending alert]
  D --> H
  H -->|Ready| I[Telegram]
  I -->|Confirm delivery| D
```

```json
{
  "machine_id": "MACH-101",
  "event_id": "MACH-101-8471",
  "ts": "2026-01-02T10:45:00+05:30",
  "readings": [
    {"sensor": "vibration", "value": 12.6, "unit": "mm/s"},
    {"sensor": "temperature", "value": 62, "unit": "°C"}
  ]
}
```

- Send 1–64 distinct sensors per batch, up to 64 KiB. Identifiers start with a letter or digit and accept ASCII letters, digits, dots, underscores, hyphens and colons. Machine and sensor IDs are case-sensitive, up to 50 characters. Values must be finite JSON numbers within ±10¹⁵.
- Use a globally unique `event_id` (up to 80 characters) for safe retries. Reusing it with the same JSON returns the original decision with `replayed: true`. Reusing it with changed data returns 409. Omitting it records each submission.
- Omit `ts` for server time or use an ISO timestamp with an offset. Times are normalized to UTC milliseconds. Older readings and changes to a stream's unit return 409. Invalid input returns 400. The entire batch rolls back on conflict. Use a new stream ID when changing units.
- The response has one entry per sensor in `results`, including `reason`, `samples`, `mean`, `std`, `z`, `slope`, `anomaly`, `severity`, `ticket_id` and `alert_queued`. A queued alert is not a delivery receipt.

### Scoring and operations

The detector uses up to 100 prior non-anomalous readings per machine and sensor. It excludes the incoming reading. The effective standard deviation is the largest of population standard deviation, 1% of the absolute mean and 1e-9. This keeps flat streams scorable. Absolute z-scores ≥5 are critical and ≥3 are high. Otherwise an EWMA step (α = 0.3) exceeding all of 5% of the absolute mean, 0.6 standard deviations and the noise floor in magnitude is medium.

Repeated anomalies increment the active ticket's hit count. The ticket keeps the first sample at its highest severity. Escalation reopens an acknowledged ticket and queues a new notification. Resolving a ticket stops pending delivery for that ticket. A later anomaly creates another ticket. The worker claims one alert per minute and retries unconfirmed claims after 2, 4, 8 minutes and so on up to 60 minutes. A lost confirmation can cause duplicate delivery.

| Agent endpoint | Access | Purpose |
| --- | --- | --- |
| GET /health | Local | Database connectivity |
| POST /v1/ingest | Ingest | Direct batch API |
| GET /v1/overview | Admin | Latest 100 streams, 40 points each, up to 100 tickets and pending count |
| POST /v1/tickets/{id} | Admin | Send `{"status":"acknowledged"}` or `{"status":"resolved"}` |
| POST /v1/alerts/claim | Admin | Send `{}` to claim the next alert |
| POST /v1/alerts/sent | Admin | Send the returned `lease` in a JSON object after delivery |

**Scope.** This is a local condition-monitoring prototype. It does not estimate remaining useful life. Validate thresholds on labeled equipment history before relying on alerts. Persistent shifts stay outside the baseline, so use a new sensor ID after recalibration. Writes serialize through a database lock and history grows without automatic deletion. Dashboard counts reflect the displayed data. Before external deployment, add a hardened HTTP server, TLS, rate limits, per-user permissions, retention and backups. Pin tested container digests for repeatable deployments.

## Benchmarks

**How well does the agent detect faults, and what happens when the same reading arrives twice?** The December 2026 sandbox evaluation replayed 404,410 public sensor values and tested the local API separately.

| Question | Result | What it means |
|---|---:|---|
| How many fault timestamps did the agent flag? | **80.23% recall** | It caught 10,484 of 13,067 labeled pump fault timestamps. |
| How often did flags match a fault? | **45.61% precision** | More than half of flagged timestamps fell outside labeled faults. |
| How quickly did the API ingest data? | **789 requests/s** | Four local clients, one sensor per request, 10.71 ms p95 latency. |
| What happened during concurrent retries? | **1 write in 500 submissions** | The other 499 requests returned the stored result. |

> [!IMPORTANT]
> Use these alerts for investigation. On a separate healthy pump recording, the agent flagged **5,564 of 9,405 timestamps**. Ticket grouping reduced those flags to five tickets, but an operator would still have received unnecessary work.

Tested [revision 985f12a](https://github.com/Manavv007/predictive-maintenance-agent-n8n/tree/985f12ac108990214a7b2f18ba6cc09f419b513e) with Python 3.12.16 and SQLite. The public datasets were [SKAB pump experiments](https://github.com/waico/SKAB/tree/b2c0d46c2971dcbfe71e26087b6d231998bb91c2/data) and [NAB temperature recordings](https://github.com/numenta/NAB/tree/ea702d75cc2258d9d7dd35ca8e5e2539d71f3140/data/realKnownCause). The measurements cover anomaly detection and local ingestion. They do not establish remaining useful life, production capacity or Telegram delivery.

<details>
<summary><strong>01 · Pump faults, detection delay and ticket quality</strong></summary>

Each of 34 experiments started with a fresh history. The agent processed eight channels in time order, including warm-up. A timestamp counted as flagged if any channel triggered. Replaying the same data through SQLite reproduced the detector counts.

| Ground truth | Flagged | Clear | Total |
|---|---:|---:|---:|
| Fault | 10,484 | 2,583 | 13,067 |
| Normal | 12,504 | 11,830 | 24,334 |
| Total | 22,988 | 14,413 | 37,401 |

| Metric | Estimate | 95% bootstrap interval |
|---|---:|---:|
| Precision | 45.61% | 43.16–47.92% |
| Recall | 80.23% | 73.72–86.25% |
| F1, the harmonic mean of precision and recall | 58.16% | 54.88–61.17% |

Accuracy was 59.66% and the false positive rate was 51.38%. Averaging F1 equally across runs gave 57.25%. The intervals use 10,000 resamples of whole experiments to keep neighboring readings together.

**Timing matters.** A fresh alarm starts when a clear timestamp becomes flagged. An alarm already active at fault onset earns no credit unless a new one starts during the fault. The median delay was **1.5 seconds among 28 detected episodes**. Six episodes had no fresh alarm.

To check how often alarms could overlap faults by chance, we shifted each run’s alarm pattern by a random offset, wrapping around at the end. Across 1,000 repetitions, the high alarm frequency alone produced substantial overlap.

| Time allowed after onset | Observed hits out of 34 | Average after shifting | Central 95% of shifted counts |
|---|---:|---:|---:|
| First 10 samples | 28 | 25.68 | 21–30 |
| First 60 samples | 28 | 27.85 | 23–31 |
| Entire fault | 28 | 33.13 | 32–34 |

These results give little evidence of reliable early warning. An alarm can overlap a fault simply because the detector fires frequently.

**What reached the queue?** No operator resolved tickets during replay. Tickets are per sensor, while the table above counts machine timestamps.

| Action | Total | During labeled faults | Runs with action during a fault |
|---|---:|---:|---:|
| New tickets | 162 | 29 | 19/34 |
| Notifications queued | 282 | 53 | 28/34 |

The separate healthy recording produced five tickets and ten queued notifications. An earlier open ticket can absorb later hits without creating a new ticket.

</details>

<details>
<summary><strong>02 · Seven detection strategies and the cost of fewer alarms</strong></summary>

Only the first row describes the tested repository version. The other six are sandbox experiments. **Healthy flags** counts timestamps in the separate 9,405-sample healthy run. **False starts** counts alarms beginning outside faults in the 34 labeled runs.

| Strategy | Precision | Recall | F1 | Fresh hits | False starts | Healthy flags |
|---|---:|---:|---:|---:|---:|---:|
| **Repository detector** | 45.61% | 80.23% | 58.16% | 28/34 | 5,161 | 5,564 |
| Two sensors at once | 71.17% | 39.60% | 50.88% | 33/34 | 1,407 | 1,082 |
| Four of five machine readings | 58.99% | 69.09% | 63.64% | 28/34 | 1,365 | 3,295 |
| Fixed baseline | 70.97% | 72.09% | 71.53% | 33/34 | 983 | 8,084 |
| Fixed baseline with confirmation | 75.32% | 63.33% | 68.81% | 32/34 | 150 | 7,946 |
| Per-sensor confirmation | **89.92%** | 46.61% | 61.39% | 20/34 | 8 | **56** |
| Shift detection with confirmation | 65.70% | **86.86%** | **74.81%** | 20/34 | 47 | 1,383 |

The fixed baseline uses the first 100 readings, all labeled normal in these runs, and a three-standard-deviation threshold with a scale floor. The final two alternatives freeze a rolling 100-reading reference during active alarms. They check repeated deviations per sensor. The last also checks the sum of recent signed deviations.

**Why keep testing?** The highest F1 came with eight fewer fresh detections. False positive timestamps fell from 12,504 to 5,925, but an alarm that stays active can hide a new fault. Per-sensor confirmation flagged only 0.60% of the healthy recording and missed over half the fault timestamps.

| Experimental strategy | 95% interval for F1 | Paired F1 change vs repository, percentage points |
|---|---:|---:|
| Per-sensor confirmation | 47.24–72.90% | +3.23 (−8.31 to +12.48) |
| Shift detection with confirmation | 69.16–79.98% | +16.65 (+12.17 to +21.07) |

The alternatives used different warm-up rules and were developed after examining these experiments. Independent equipment data is needed before choosing a replacement.

</details>

<details>
<summary><strong>03 · Which sensors triggered the most false alarms?</strong></summary>

Each sensor is compared with the same machine-level labels. A fault may affect only some channels. Multiple sensors can flag the same timestamp.

| Sensor | Precision | Recall | False positive timestamps |
|---|---:|---:|---:|
| Pressure | 37.64% | 45.04% | 9,751 |
| Current | 36.00% | 11.97% | 2,781 |
| Volume flow rate | 80.32% | 40.64% | 1,301 |
| Accelerometer 1 | 78.46% | 15.14% | 543 |
| Accelerometer 2 | 87.77% | 12.90% | 235 |
| Thermocouple | 80.08% | 6.24% | 203 |
| Voltage | 3.85% | 0.02% | 50 |
| Temperature | No flags | 0% | 0 |

Pressure is the first channel to investigate for calibration across normal operating conditions.

</details>

<details>
<summary><strong>04 · Temperature failures and baseline recovery</strong></summary>

This custom audit uses NAB’s [published windows](https://github.com/numenta/NAB/blob/ea702d75cc2258d9d7dd35ca8e5e2539d71f3140/labels/combined_windows.json). The windows allow timing tolerance around reference events. They do not describe exact fault duration. These results are separate from official NAB leaderboard scores.

| Recording | Readings | Flagged | Windows with fresh starts | Starts outside windows | Longest alarm, readings |
|---|---:|---:|---:|---:|---:|
| Machine temperature | 22,695 | 19,778 | 4/4 | 52/60 | 5,732 |
| Ambient temperature | 7,267 | 214 | 1/2 | 42/47 | 46 |

Only two of the four machine windows had an alarm start before the reference time. The detector excludes flagged readings from its baseline, so a sustained shift can leave the reference stuck at an earlier operating level.

| Experiment including flagged readings in history | Total flags | Longest alarm | Alarm starts |
|---|---:|---:|---:|
| Machine | 19,778 → 819 | 5,732 → 27 | 60 → 261 |
| Ambient | 214 → 60 | 46 → 6 | 47 → 32 |

Allowing every reading into the baseline shortened alarms but increased machine alarm starts more than fourfold. Controlled recalibration warrants testing.

</details>

<details>
<summary><strong>05 · API throughput, batching and tail latency</strong></summary>

All **7,400 measured requests** succeeded, carrying 39,600 sensor values. Each case used one machine, 100 warm-up requests and a new local HTTP connection per request. Each client waited for a response before sending its next request. The p95 column shows the time within which 95% of requests completed.

| Sensors/request | Clients | Requests | Requests/s | Values/s | Median ms | p95 ms | p99 ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 1,500 | 707.9 | 708 | 1.29 | 1.77 | 3.65 |
| 1 | 4 | 1,500 | 788.9 | 789 | 3.42 | 10.71 | 55.22 |
| 1 | 16 | 1,500 | 754.6 | 755 | 4.95 | 80.79 | 231.61 |
| 1 | 32 | 1,500 | 739.6 | 740 | 9.98 | 180.57 | 535.49 |
| 8 | 4 | 1,000 | 397.4 | 3,179 | 2.39 | 43.22 | 131.88 |
| 64 | 4 | 400 | 78.7 | 5,037 | 12.10 | 341.67 | 843.83 |

Batching improved values per second. More clients increased the wait for slower requests without improving throughput beyond four clients in this run. A separate 500-request sequential pilot measured 796 requests/s, 1.23 ms median and 1.50 ms p95.

These short, single-host demo runs exclude n8n, MySQL, Telegram and external network latency. They do not measure sustained production capacity.

</details>

<details>
<summary><strong>06 · Retry safety, crash recovery and ticket lifecycle</strong></summary>

| Test | Observed result |
|---|---|
| 500 identical submissions from 16 clients | One original write and 499 replays |
| Same event ID with changed payload | HTTP 409, as expected |
| 20 forced writer exits before commit | All 20 left no partial rows and passed SQLite integrity checks |
| Previously committed event after restart | All 20 retries returned the original decision |
| 100 batches with a conflict on the second reading | All 100 rolled back the first reading |
| 100 consecutive anomalous readings on one stream | One ticket and one queued notification |
| 100 sequential retries | All returned stored results without duplicate readings |
| Severity increased after acknowledgement | Same ticket reopened and a new alert was queued |
| Worker reclaimed an alert | Old lease rejected and new confirmation accepted |
| Ticket resolved and another anomaly arrived | Pending delivery stopped and a new incident opened |

The crash tests terminated a process before commit. Power loss and actual message delivery remain untested.

</details>

<details>
<summary><strong>07 · Synthetic faults, slow drift and healthy noise</strong></summary>

The initial test used 100 runs per scenario with Gaussian noise, 150 healthy readings before each fault and matched random seeds across scenarios. Here σ means the standard deviation of the generated noise. A hit means at least one flag during the fault, including flags that may have started earlier.

| Injected change | Runs with a flag | Median first flagged reading among hits | Flagged fault readings |
|---|---:|---:|---:|
| Sustained +4σ | 100/100 | 1 | 1,604/2,000 |
| Sustained −4σ | 100/100 | 1 | 1,609/2,000 |
| Single +5σ spike | 97/100 | 1 | 97/100 |
| Drift of +0.30σ per reading | 100/100 | 8 | 974/2,000 |
| Drift of +0.06σ per reading | 91/100 | 34 | 366/10,000 |

For the two sustained shifts, the last 50 healthy readings and 20 fault readings per run gave **98.35% precision, 80.33% recall and 88.43% F1**. Accuracy was 93.99% and specificity was 99.46%. Counts were 3,213 true positives, 54 false positives, 787 false negatives and 9,946 true negatives. The two directions reused the same healthy prefixes.

Slow drift illustrates why a single hit can overstate performance. Only 3.66% of degraded readings triggered a flag, and 43 of 100 matched healthy controls also triggered at least once over 100 readings. Only two fault readings across the five scenarios triggered the EWMA rule after the Z-score check.

**Longer healthy runs.** Each noise pattern used 50 streams with 100 warm-up and 1,000 scored readings each, for 220,000 total inputs.

| Healthy signal | Flags per 50,000 scored readings | Alarm starts | Streams with any flag |
|---|---:|---:|---:|
| Gaussian noise | 225 | 223 | 49/50 |
| Correlated noise | 592 | 261 | 50/50 |
| Heavy-tailed noise | 2,026 | 1,938 | 50/50 |
| Cyclic variation | 794 | 751 | 50/50 |

Even a low false positive rate per reading can generate frequent alerts over a long monitoring period.

</details>

## Verification

```sh
python -m unittest -v
node --check agent/app.js
```

The default tests use disposable SQLite databases. Set `TEST_MYSQL=1` only against a fresh isolated test database. The suite exercises queue delivery and writes test records. For browser checks install Playwright, run `python -m playwright install chromium`, then `python -m tests.browser`. The GitHub Actions configuration also checks Compose, runs the suite against MySQL, imports the workflow in n8n and captures a dashboard screenshot. A real Telegram send requires your own bot.

## Reproduce the benchmarks

Run the offline check from the project root with Python 3.12. The next two
commands fetch checksum-pinned SKAB and NAB inputs and compare all seven pump
strategies. They never send notifications.

```sh
python -m benchmarks.run --check
python -m benchmarks.data
python -m benchmarks.compare --all --check
```

Open the printed `report.md` path for the leaderboard, ROC and precision-recall
plots and count changes. See the [benchmark guide](benchmarks/README.md) for
ticket replay, API load tests, dataset adapters and evaluation limits.

## Engineering guide

HTTP authorization, validation of request envelopes and request IDs live in
`agent/server.py`. Application operations use `agent/service.py` for transaction
boundaries. `agent/core.py` owns batch validation, idempotency and tickets.
`agent/detection.py` scores accepted history without database access. To test a
new scorer pass a callable following the Detector protocol to `ingest`. Keep the
existing detector as the default until the alternative passes independent tests.

Settings live in `agent/settings.py`. Successful JSON bodies are unchanged.
API errors keep `error` and add `code` and `request_id`. Match the latter to
the X-Request-ID header and JSON timing logs. The service avoids logging sensor
payloads, credentials and query strings.

The store records applied versions in `pm_migrations`. Version 1 adopts the
existing schema without deleting rows. Keep `sql/schema.sql` as the immutable
first version. Append restart-safe changes to `agent/migrations.py` and test
fresh creation, legacy upgrades, repeat startup and interruption. Back up before
upgrades and use one migration writer. MySQL DDL may commit implicitly.
Restore a verified backup for rollback. Run `python -m unittest -v` before
submitting changes and document any deliberate baseline change.

## Sensor quality

Register a stream with the admin key before enabling quality checks. Unregistered
streams keep their original scoring, unit and ordering rules. The demo accepts
these calls on localhost without keys.

```sh
curl -H "X-API-Key: $ADMIN_KEY" -H "Content-Type: application/json" \
  -d '{"machine_id":"oven","sensor":"probe","unit":"°C","min":0,"max":200,"interval_s":10,"tolerance":0.25,"max_rate":2,"freeze_count":6}' \
  http://127.0.0.1:8080/v1/sensors
curl -H "X-API-Key: $ADMIN_KEY" http://127.0.0.1:8080/v1/quality
```

POST replaces the entire rule set for one machine and sensor. Keep its canonical
unit fixed. Send only machine_id, sensor and unit to remove optional thresholds.
Counters and history survive configuration changes. Configure limits from
verified sensor specifications. These example values are illustrative.

| Setting | Interpretation |
|---|---|
| min, max | Inclusive instrument range in canonical units |
| max_rate | Maximum absolute change per second since the last accepted reading |
| freeze_count | Quarantine from this many consecutive equal accepted/candidate values until the reading changes |
| interval_s, tolerance | Expected seconds between arrivals by sample timestamp, with fractional tolerance (default 25%) |
| reference, max_bias | Optional paired calibration check against a known stable reference, not automatic diagnosis of gradual drift |

Compatible °C/°F, Pa/kPa/bar and mm/s/m/s readings are normalized before
validation. Range, rate, reference, freeze, incompatible units and repeated or
older explicit timestamps quarantine that reading. Use event_id for safe retries.
A replay does not advance counters. Supply explicit timestamps for high-rate data.
Timing gaps and early readings generate warnings without blocking valid values.
Missing status is computed on read using the last observed timestamp or registration
time. There is no background paging worker for sensor issues.

Inspect each ingest result's optional quality.quarantined field. A quarantined
reading returns HTTP 200 with reason quarantined, skips scoring, and creates no
equipment ticket or Telegram alert. Other valid channels can proceed. A batch
error rolls back the entire transaction. Existing malformed payload checks still
reject the batch before quality evaluation. Never use these filters in place of
equipment protection or set them to hide genuine equipment faults.

The dashboard shows active issues and lifetime acceptance percentage (100 times
accepted / submitted, excluding retries). GET /v1/quality returns registered
streams plus the 100 newest sensor incidents, including raw values, units,
timestamps, reasons and a blocked flag. The incident log is independent of
maintenance tickets. Records remain in MySQL or the temporary SQLite demo.

## Phase 3 · Statistical detectors

The existing Z-score/EWMA scorer remains the default. To try one alternative,
include a detector object in the **complete** admin sensor policy. Registration
replaces previous settings, so preserve any quality limits you still need.

```json
{
  "machine_id": "oven",
  "sensor": "probe",
  "unit": "°C",
  "min": 0,
  "max": 200,
  "detector": {"method": "mad", "upper": 1.5, "lower": 1, "min_effect": 2}
}
```

Remove detector from the replacement policy to return to default. The optional
upper and lower multipliers (0.01–100, default 1) scale the method's positive
and negative limits. Higher values reduce sensitivity. The minimum effect
(default 0) is in canonical sensor units. It uses the latest deviation from the
reference median, the recent median for change/consensus, or clipped mean
deviation for anchored. The result includes method, reason, threshold, effect
and evidence_ratio after warm-up. A ratio of 1 crosses the limit, 1.5 is high
and 2 is critical, subject to the effect gate. This ratio is not a probability.

**History matters.** All new methods require 100 quality-approved observations,
including previous equipment alarms. Quarantined readings are excluded. Rolling
methods compare the 80 older points with the latest 20 and the incoming value.
They can adapt to sustained faults. The baseline and scale fields (mean, std)
carry the median and scaled MAD with a 1% floor for these methods. Slope is
least-squares change per sample. Anchored uses the first 100 approved readings
ever stored for the stream, even when activated later. Use it only with verified
commissioning data. Switching methods does not reset tickets or stored readings.

### Pump replay

Run `python -m benchmarks.data --dataset skab` and then
`python -m benchmarks.statistical`. The command writes per-run counts, delays
and 1,000-draw run bootstrap estimates to `.bench/statistical.json`.
Each sensor uses the listed method at its default limits. Any channel can flag
the machine. Healthy flags are out of 9,405 separate healthy timestamps.
Fresh hits require a new alarm during one of 34 fault intervals.

| Method | Statistic | F1 | Fresh hits | Healthy flags |
|---|---|---:|---:|---:|
| Existing default | Accepted-history Z and EWMA | 58.16% | 28 | 5,564 |
| mad | Modified Z, four robust scales | 44.24% | 34 | 3,374 |
| iqr | Quartiles extended by two interquartile ranges | 37.42% | 34 | 1,053 |
| hampel | Local nine-point median and MAD | 40.12% | 34 | 3,929 |
| quantile | Dynamic tail bounds with two-scale margin | 25.38% | 34 | 323 |
| cusum | Two-sided cumulative deviations | 56.12% | 34 | 5,071 |
| ewma | Smoothed deviations with control limits | 52.48% | 34 | 2,897 |
| trend | Standardized linear slope | 51.68% | 34 | 6,892 |
| change | Five-point median shift | 48.33% | 34 | 2,187 |
| consensus | Shift with directional confirmation | 48.08% | 34 | 2,032 |
| anchored | Fixed reference and clipped ten-point mean | 74.32% | 26 | 8,322 |

Anchored reached 65.87% precision and 85.25% recall but flagged 88.48% of
healthy timestamps. Quantile reduced healthy flags at the cost of 15.67% recall.
A method can trigger once in every episode while missing most fault timestamps.
These experiments reuse the development recordings, with different warm-ups.
No alternative yet warrants replacing the default. The earlier offline shift
prototype is a separate algorithm.

## Phase 4 · Operating baselines

Enable the experimental adaptive method by posting a complete sensor policy to
`/v1/sensors` with the admin key. Preserve any existing quality limits.

```json
{"machine_id":"motor","sensor":"temperature","unit":"°C",
 "detector":{"method":"adaptive","idle_pct":15,"high_pct":80}}
```

Send the operating context at the top level of the ingestion batch.

```json
{"machine_id":"motor","load_pct":85,"readings":[{"sensor":"temperature","unit":"°C","value":72}]}
```

* Explicit `operating_state` takes precedence. Options are offline, startup,
  idle, normal, high, shutdown and maintenance. Otherwise zero load means
  offline, positive load below idle_pct means idle and load at or above
  high_pct means high. Missing load defaults to normal. Supply a trustworthy
  load signal. The algorithm cannot infer machine load from temperature alone.
* Each machine, sensor and state starts with 100 quality-approved observations.
  No adaptive alarm fires during learning. Commission only on known healthy
  operation. The initial reference is provisional until reviewed. Returning to
  a state restores its saved history, including across restarts.
* A ten-reading clipped mean detects shifts against a center blending 30 and
  up to 200 accepted values. Center movement is bounded to one commissioning
  standard deviation. Noise scale is bounded to 1–1.5 times the initial scale.
  Shift alarms freeze adaptation. Large individual outliers also stay out of
  the learned history. The recent window still tracks recovery. Upper/lower
  sensitivity multipliers and min_effect are supported. This smoothed detector
  can miss isolated spikes. It is unsuitable for emergency protection.
* Drift is the last 30 observations' mean deviation from commissioning in
  reference standard deviations. After 30 consecutive alarms the dashboard
  requests review. No prolonged shift becomes healthy by timeout.
* The dashboard and admin GET /v1/baselines show per-state references,
  status and the latest 100 calibration actions. Verify marks the current
  reference reviewed. Reset starts a new 100-reading reference after maintenance.
  Neither closes tickets. POST /v1/baselines requires machine_id, sensor,
  operating_state, version and count from the current snapshot, plus action
  (verify or reset), confirmed_healthy=true and a reason. Stale approvals return
  409. Pause ingestion for a stable review on fast streams. Approvals use the
  shared operator key and do not establish individual identity.
* Migration 3 adds state and audit tables. Existing policies are unchanged.
  Changing the method away from adaptive preserves state for later reuse.

### Replay and limitations

Run `python -m benchmarks.data` then `python -m benchmarks.adaptive`.
The output is in `.bench/adaptive.json`. No operating labels were inferred
from fault annotations. All public recordings use one state per stream.

| Metric | Existing default | Adaptive |
|---|---:|---:|
| SKAB F1 | 58.16% | 74.19% |
| Precision | 45.61% | 69.63% |
| Recall | 80.23% | 79.38% |
| Fresh detections | 28/34 | 29/34 |
| Median delay among detections | 1.5 s | 38 s |
| False starts in labeled runs | 5,161 | 41 |
| Healthy timestamps flagged | 5,564/9,405 | 8,165/9,405 |
| Longest NAB machine alarm | 5,732 readings | 699 readings |
| Longest NAB ambient alarm | 46 readings | 136 readings |

A smaller count of alarm starts can hide a prolonged alarm. The longest healthy
alarm lasted 7,938 readings. These results support supervised testing only.
State switching is tested synthetically. Public results do not establish its
benefit on assets with known load changes. The default remains unchanged.

## Phase 5 · Sensor relationships

Use an optional machine group to check whether individually plausible readings
still make sense together. These scores run in parallel with equipment detection.
They do not create tickets, suppress alarms or change the existing scorer.

1. Register each channel and canonical unit with POST /v1/sensors.
2. Create a group with the operator key, using actual sensor IDs in a fixed order.

```sh
curl -H "X-API-Key: $ADMIN_KEY" -H "Content-Type: application/json" \
  -d '{"machine_id":"Pump-01","profile":"pump","sensors":["pressure","flow","current","vibration"]}' \
  http://127.0.0.1:8080/v1/groups
```

3. Submit all selected measurements in one ingestion batch. The first 100 complete
   batches per operating state must represent healthy operation. Monitoring starts
   with batch 101. An absent or quarantined channel skips the group decision and
   clears lag and persistence memory. No stale readings are substituted.
4. Inspect the dashboard or GET /v1/groups with the operator key. The ingestion
   response includes multivariate for configured machines. Group results are
   advisory, including when the existing detector independently opens tickets.

One group per machine accepts 2–12 channels. GET /v1/groups lists suggested names
for pump, motor, fan, compressor, hydraulic and bearing profiles. Omitting sensors
uses the template. Templates do not supply engineering limits. Explicit operating_state
takes priority over load_pct. Group load boundaries are 15% and 80%. Send the
state explicitly when using custom sensor boundaries. Missing context means normal.
Changing a group requires reset=true and its current version. This discards that
machine's group references across states. Equipment history remains intact.

### Reading the diagnostics

* PCA retains at least 90% of commissioning variance. T² measures departures
  along retained components. SPE measures reconstruction error. Sensor residuals
  sum to SPE and help prioritize investigation, without establishing causality.
* Squared Mahalanobis distance uses covariance plus 0.1 times the identity.
  Linear MSET uses the same regularization to reconstruct the standardized
  measurements. These related statistics are not independent votes.
* Pair indices are zero-based positions in sensors. The API exposes Pearson,
  tie-aware Spearman and both one-sample lag correlations. Lag is measured
  between consecutive complete samples within a state, not in seconds.
  Strong linear or lagged relationships (absolute correlation ≥0.8) are checked
  against a four-residual-scale limit. Constant channels have null correlations.
* Each ratio divides the statistic by the larger of a numerical floor and
  1.25 times its maximum commissioning score. These are heuristic thresholds.
  Two exceeded limits or a broken relationship raise an advisory. Four positive
  decisions in the last five set persistent. Review the measurements before acting.

Migration 4 adds pm_groups and pm_vectors. The model stays fixed until an
explicit reset. Review commissioning quality before relying on diagnostics.

### Public pump results

Run `python -m benchmarks.data --dataset skab`, then
`python -m benchmarks.multivariate`. Inspect `.bench/multivariate.json`
for per-run counts and intervals. Warm-up is included. Each stream uses a
single operating state because the recordings have no verified load labels.

| Method | Precision | Recall | F1 | Fresh hits /34 | Healthy flags /9,405 |
|---|---:|---:|---:|---:|---:|
| Hotelling T² | 83.62% | 56.71% | 67.58% | 34 | 4,561 |
| PCA SPE | 56.94% | 52.21% | 54.47% | 31 | 8,720 |
| Squared Mahalanobis | 58.79% | 84.59% | 69.37% | 27 | 8,888 |
| Linear MSET | 57.26% | 66.13% | 61.37% | 28 | 8,929 |
| Combined advisory | 60.55% | 80.90% | 69.26% | 29 | 8,873 |
| Four of five | 62.15% | 75.50% | 68.18% | 27 | 8,831 |

T² produced 466 false starts on labeled runs. Even 34 fresh hits do not
demonstrate early warning. None of these methods beat Phase 4's 74.19% F1.
The high healthy flag counts rule out automatic promotion.
