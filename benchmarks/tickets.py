"""Replay industrial pump streams into disposable SQLite databases."""
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from agent.core import ingest
from agent.store import Store
from .data import PUMPS, load
from .metrics import counts


def replay(name):
    labels, alarms, alerts, tickets = [], [], [], {}
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp)/'replay.db')
        with store.transaction() as query:
            for stamp, values, fault in load(name):
                body = dict(machine_id=name, ts=datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                            readings=[dict(sensor=f's{i}', value=x) for i,x in enumerate(values)])
                results = ingest(query, body)['results']
                labels.append(fault)
                alarms.append(any(r['anomaly'] for r in results))
                for r in results:
                    if r['alert_queued']:
                        alerts.append(fault)
                        tickets.setdefault(r['ticket_id'], fault)
    return dict(matrix=counts(labels, alarms), tickets=len(tickets), during=sum(tickets.values()),
                alerts=len(alerts), alerts_during=sum(alerts))


if __name__ == '__main__':
    result = {name: replay(name) for name in PUMPS}
    totals = [sum(row[k] for row in result.values()) for k in ('tickets','during','alerts','alerts_during')]
    matrix = list(map(sum, zip(*(row['matrix'] for row in result.values()))))
    healthy = replay('healthy')
    print(json.dumps(dict(runs=result, totals=totals, matrix=matrix, healthy=healthy), indent=2))
    if (totals != [162,29,282,53] or matrix != [10484,12504,2583,11830]
            or healthy != dict(matrix=[0,5564,0,3841], tickets=5, during=0, alerts=10, alerts_during=0)):
        raise SystemExit('Ticket baseline changed')
