import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timezone, timedelta

from .detection import Detector, MIN_HISTORY, detect
from .settings import DEFAULTS
from .statistical import anchored, decide

LEVELS = [None, 'medium', 'high', 'critical']


class Invalid(ValueError):
    status = 400


class Conflict(Invalid):
    status = 409


def iso(dt=None):
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(
        timespec='milliseconds').replace('+00:00', 'Z')


def valid_id(value, limit=50):
    return isinstance(value, str) and len(value) <= limit and re.fullmatch(
        r'[A-Za-z0-9][A-Za-z0-9_.:-]*', value)


def validate(body):
    if not isinstance(body, dict) or not valid_id(body.get('machine_id')):
        raise Invalid('Expected machine_id (1–50 identifier characters)')
    if 'event_id' in body and not valid_id(body['event_id'], 80):
        raise Invalid('Invalid event_id')
    stamp = body.get('ts', iso())
    try:
        dt = datetime.fromisoformat(stamp)
        if dt.tzinfo is None or dt > datetime.now(timezone.utc) + timedelta(minutes=DEFAULTS.future_minutes):
            raise ValueError
        stamp = iso(dt)
    except (TypeError, ValueError, OverflowError):
        raise Invalid('Use an ISO timestamp with timezone, at most five minutes ahead')
    readings = body.get('readings')
    if not isinstance(readings, list) or not 1 <= len(readings) <= DEFAULTS.max_sensors:
        raise Invalid('Expected 1–64 readings')
    seen = set()
    for row in readings:
        if not isinstance(row, dict) or not valid_id(row.get('sensor')) or row['sensor'] in seen:
            raise Invalid('Expected a distinct sensor ID per reading')
        seen.add(row['sensor'])
        value = row.get('value')
        if type(value) not in (int, float) or not -1e15 <= value <= 1e15:
            raise Invalid('Expected a finite number within ±1e15')
        unit = row.get('unit', '')
        if not isinstance(unit, str) or not re.fullmatch(r'[a-zA-Z0-9°%²³µ/._-]{0,20}', unit):
            raise Invalid('Invalid unit')
    return stamp


def ingest(query, body, detector: Detector = detect):
    from .quality import inspect
    stamp = validate(body)
    event = body.get('event_id')
    machine = body['machine_id']
    if event:
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        prior = query('SELECT * FROM pm_batches WHERE event_id=?', event).fetchone()
        if prior:
            if digest != prior['payload_hash']:
                raise Conflict('event_id already used for another payload')
            return dict(json.loads(prior['response']), replayed=True)

    results = []
    for row in body['readings']:
        sensor, value, unit = row['sensor'], row['value'], row.get('unit', '')
        stream = machine, sensor
        normalized, canonical, quality = inspect(query, stream, stamp, value, unit, 'ts' in body)
        if quality and quality['quarantined']:
            results.append(dict(machine_id=machine, sensor_type=sensor, ts=stamp, currentValue=value,
                                unit=unit, reason='quarantined', quality=quality, anomaly=False,
                                samples=0, mean=None, std=None, slope=None, z=None, severity=None,
                                alert_queued=False, ticket_id=None))
            continue
        value, unit = normalized, canonical
        last = query('''SELECT ts,unit FROM pm_samples WHERE machine=? AND sensor=?
                        ORDER BY id DESC LIMIT 1''', *stream).fetchone()
        if last and (last['unit'] != unit or last['ts'] > stamp):
            raise Conflict(f'{sensor} requires consistent units and chronological data')
        policy = quality.pop('detector', None) if quality else None
        if policy and policy['method'] == 'adaptive':
            from .adaptive import score
            result = score(query, stream, body, value, policy, stamp)
        else:
            # Rolling alternatives need the recent alarm sequence to measure persistence.
            condition = '' if policy else 'AND severity IS NULL'
            rows = query(f"""SELECT metric FROM pm_samples WHERE machine=? AND sensor=?
                             {condition} ORDER BY id DESC LIMIT ?""", *stream, DEFAULTS.history).fetchall()
            history = [r['metric'] for r in reversed(rows)]
            if policy and policy['method'] == 'anchored':
                ref = query("""SELECT metric FROM pm_samples WHERE machine=? AND sensor=?
                               ORDER BY id LIMIT 100""", *stream).fetchall()
                result = anchored([r['metric'] for r in ref], history, value, policy)
            else:
                result = decide(history, value, policy) if policy else dict(detector(history, value))
        if quality:
            result['quality'] = quality
        severity = result['severity']
        sample = query('''INSERT INTO pm_samples
            (machine,sensor,unit,ts,metric,reason,severity,baseline,z)
            VALUES (?,?,?,?,?,?,?,?,?)''', *stream, unit, stamp, value, result['reason'],
                       severity, result['mean'], result['z']).lastrowid
        result.update(machine_id=machine, sensor_type=sensor, unit=unit, ts=stamp,
                      ticket_id=None, alert_queued=False)
        if severity:
            record_incident(query, result, sample)
        results.append(result)

    from .groups import score as score_group
    response = dict(event_id=event, replayed=False, results=results)
    advisory = score_group(query, body, results, stamp)
    if advisory:
        response['multivariate'] = advisory
    if event:
        query('INSERT INTO pm_batches VALUES (?,?,?)', event, digest, json.dumps(response))
    return response


def record_incident(query, result, sample):
    machine, sensor = result['machine_id'], result['sensor_type']
    level, stamp = result['severity'], result['ts']
    ticket = query("""SELECT * FROM pm_incidents WHERE machine=? AND sensor=?
                      AND status!='resolved'""", machine, sensor).fetchone()
    notify = not ticket or LEVELS.index(level) > LEVELS.index(ticket['severity'])
    if ticket:
        key = ticket['id']
        query('''UPDATE pm_incidents SET hits=hits+1,last_seen=?,severity=?,status=?,
                 sample_id=? WHERE id=?''', stamp, level if notify else ticket['severity'],
              'open' if notify else ticket['status'], sample if notify else ticket['sample_id'], key)
    else:
        key = query("""INSERT INTO pm_incidents
            (machine,sensor,opened,last_seen,severity,hits,status,sample_id)
            VALUES (?,?,?,?,?,1,'open',?)""", machine, sensor, stamp, stamp, level, sample).lastrowid
    result.update(ticket_id=key, alert_queued=notify)
    if notify:
        mean = 'n/a' if result['mean'] is None else format(result['mean'], '.4g')
        z = 'n/a' if result['z'] is None else format(result['z'], '.2f')
        message = (f"#{key} {level.upper()} | {machine} / {sensor}\n"
                   f"{result['reason']} at {stamp}\n"
                   f"Value {result['currentValue']} {result['unit']} | "
                   f"baseline {mean} | z {z}")
        query('INSERT INTO pm_alerts (incident_id,message,available) VALUES (?,?,0)', key, message)


def transition(query, key, status):
    if status not in ('acknowledged', 'resolved'):
        raise Invalid('Unknown ticket status')
    resolved = iso() if status == 'resolved' else None
    changed = query("""UPDATE pm_incidents SET status=?, resolved=?
                       WHERE id=? AND status!='resolved' AND status!=?""", status, resolved, key, status)
    if not changed.rowcount:
        raise Conflict('Ticket missing or transition no longer available')
    return dict(ticket_id=key, status=status)


def claim(query):
    now = int(time.time())
    row = query('''SELECT a.id,a.message,a.attempts FROM pm_alerts a
                   JOIN pm_incidents i ON i.id=a.incident_id
                   WHERE a.sent IS NULL AND a.available<=? AND i.status!='resolved'
                   ORDER BY a.id LIMIT 1''', now).fetchone()
    if not row:
        return dict(ready=False)
    token = secrets.token_hex(16)
    delay = min(3600, 120 * 2 ** min(5, row['attempts']))
    query('UPDATE pm_alerts SET lease=?,available=?,attempts=attempts+1 WHERE id=?',
          token, now + delay, row['id'])
    return dict(ready=True, lease=token, message=row['message'])


def delivered(query, token):
    if not isinstance(token, str) or not re.fullmatch('[a-f0-9]{32}', token):
        raise Invalid('Invalid lease')
    if not query('UPDATE pm_alerts SET sent=? WHERE lease=? AND sent IS NULL', iso(), token).rowcount:
        raise Conflict('Lease expired or already confirmed')
    return dict(sent=True)
