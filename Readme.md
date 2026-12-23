# Predictive Maintenance Agent

[![Maintenance checks](https://github.com/Manavv007/predictive-maintenance-agent-n8n/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/Manavv007/predictive-maintenance-agent-n8n/actions/workflows/checks.yml)

[Quick demo](#try-it-in-a-minute) · [Trigger a ticket](#trigger-a-ticket) · [Docker setup](#run-the-integrated-stack) · [API and scoring](#what-happens-to-a-reading) · [Tests](#verification)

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

## Verification

```sh
python -m unittest -v
node --check agent/app.js
```

The default tests use disposable SQLite databases. Set `TEST_MYSQL=1` only against a fresh isolated test database. The suite exercises queue delivery and writes test records. For browser checks install Playwright, run `python -m playwright install chromium`, then `python -m tests.browser`. The GitHub Actions configuration also checks Compose, runs the suite against MySQL, imports the workflow in n8n and captures a dashboard screenshot. A real Telegram send requires your own bot.
