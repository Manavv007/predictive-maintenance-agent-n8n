"""State-specific monitoring. Never update the reference on a detected shift."""
import json
from math import sqrt

from .core import Conflict, Invalid, iso, valid_id

MODES = ('offline', 'startup', 'idle', 'normal', 'high', 'shutdown', 'maintenance')


def mode(body, policy):
    if 'operating_state' in body:
        state = body['operating_state']
        if state not in MODES:
            raise Invalid('Unknown operating state')
        return state
    load = body.get('load_pct')
    if load is None:
        return 'normal'
    if type(load) not in (float, int) or not 0 <= load <= 100:
        raise Invalid('Expected load_pct between 0 and 100')
    if load == 0:
        return 'offline'
    if load < policy.get('idle_pct', 15):
        return 'idle'
    return 'high' if load >= policy.get('high_pct', 80) else 'normal'


def stats(xs):
    center = sum(xs)/len(xs)
    return center, max(1e-9, abs(center)*.01, sqrt(sum((x-center)**2 for x in xs)/len(xs)))


def fresh():
    return dict(version=1, accepted=[], recent=[], consecutive=0, verified=False, count=0)


def step(s, x, policy):
    """Update only the supplied stream's bounded state. No storage or clock access."""
    h = s['accepted']
    s['count'] += 1
    s['recent'] = (s['recent'] + [x])[-30:]
    result = dict(samples=len(h), currentValue=x, mean=None, std=None, z=None, slope=None,
                  severity=None, anomaly=False, reason='warming_up', method='adaptive',
                  baseline_version=s['version'])
    if len(h) < 100:
        h.append(x)
        if len(h) == 100:
            s['reference'], s['scale'] = stats(h)
        return result
    anchor, sigma = s['reference'], s['scale']
    long, noise = stats(h)
    medium = sum(h[-30:])/30
    center = max(anchor-sigma, min(anchor+sigma, (medium+long)/2))
    scale = min(1.5*sigma, max(sigma, noise))
    z = (x-center)/scale
    short = sum(max(-5., min(5., (v-center)/scale)) for v in s['recent'][-10:])/10
    drift = (sum(s['recent'])/30-anchor)/sigma
    limit = policy.get('upper' if short >= 0 else 'lower', 1)
    alarm = abs(short) >= 1.6*limit and abs(short*scale) >= policy.get('min_effect', 0)
    if alarm:
        s['consecutive'] += 1
    else:
        s['consecutive'] = 0
        if abs(z) <= 3 and abs(x-anchor) <= 4*sigma:
            h.append(x)
            del h[:-200]
    s.update(center=center, drift=drift, alarm=alarm)
    return dict(result, mean=center, std=scale, z=z, slope=medium-long, drift_z=drift,
                severity=('critical' if abs(short) >= 3.2*limit else 'high') if alarm else None,
                anomaly=alarm, reason=('shift_up' if short > 0 else 'shift_down') if alarm else 'normal',
                review_required=s['consecutive'] >= 30)


def score(q, stream, body, value, policy, stamp):
    kind = mode(body, policy)
    key = (*stream, kind)
    row = q('SELECT payload FROM pm_baselines WHERE machine=? AND sensor=? AND mode_id=?', *key).fetchone()
    s = json.loads(row['payload']) if row else fresh()
    result = step(s, value, policy)
    s['last'] = stamp
    if row:
        q('UPDATE pm_baselines SET payload=? WHERE machine=? AND sensor=? AND mode_id=?',
          json.dumps(s), *key)
    else:
        q('INSERT INTO pm_baselines VALUES (?,?,?,?)', *key, json.dumps(s))
    return dict(result, operating_state=kind)


def summary(row):
    s = json.loads(row['payload'])
    return dict(machine_id=row['machine'], sensor=row['sensor'], operating_state=row['mode_id'],
                version=s['version'], count=s['count'], reference=s.get('reference'),
                scale=s.get('scale'), center=s.get('center'), drift_z=s.get('drift'),
                alarm=s.get('alarm',False), review_required=s['consecutive'] >= 30,
                verified=s['verified'], last=s['last'])


def overview(q):
    rows = q('SELECT * FROM pm_baselines ORDER BY machine,sensor,mode_id').fetchall()
    audit = q('SELECT * FROM pm_calibrations ORDER BY id DESC LIMIT 100').fetchall()
    return dict(streams=[summary(r) for r in rows], history=[json.loads(r['payload']) for r in audit])


def approve(q, body):
    machine, sensor, state = (body.get(k) for k in ('machine_id','sensor','operating_state'))
    note = body.get('reason')
    if not valid_id(machine) or not valid_id(sensor) or state not in MODES:
        raise Invalid('Select a registered stream and operating state')
    if not isinstance(note,str) or not note.strip() or len(note)>240 or body.get('confirmed_healthy') is not True:
        raise Invalid('Confirm healthy equipment and supply a reason')
    key = (machine,sensor,state)
    row = q('SELECT * FROM pm_baselines WHERE machine=? AND sensor=? AND mode_id=?', *key).fetchone()
    if not row:
        raise Conflict('No baseline available')
    s = json.loads(row['payload'])
    if any(type(body.get(k)) is not int or body[k] != s[k] for k in ('version','count')):
        raise Conflict('Refresh the baseline before approving')
    if 'reference' not in s:
        raise Conflict('Wait for initial calibration')
    before = summary(row)
    if body.get('action') == 'verify':
        s['verified'] = True
    elif body.get('action') == 'reset':
        s = dict(fresh(), version=s['version'], last=s['last'])
    else:
        raise Invalid('Expected verify or reset')
    s['version'] += 1
    q('UPDATE pm_baselines SET payload=? WHERE machine=? AND sensor=? AND mode_id=?', json.dumps(s), *key)
    audit = dict(before=before, action=body['action'], reason=note, at=iso(), version=s['version'])
    q('INSERT INTO pm_calibrations(payload) VALUES (?)', json.dumps(audit))
    return audit
