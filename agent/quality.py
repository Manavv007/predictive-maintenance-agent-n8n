"""Opt-in stream policies. All changes share the caller's transaction."""
import json
from datetime import datetime

from .statistical import METHODS
from .core import Invalid, Conflict, iso, valid_id, validate


def elapsed(end, start):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def register(q, body):
    machine, sensor, unit = (body.get(k) for k in ('machine_id', 'sensor', 'unit'))
    if not valid_id(machine) or not valid_id(sensor) or not unit:
        raise Invalid('Expected machine_id, sensor and unit')
    validate(dict(machine_id=machine, readings=[dict(sensor=sensor, unit=unit, value=0)]))
    fields = {'min', 'max', 'interval_s', 'max_rate', 'freeze_count', 'tolerance', 'reference', 'max_bias'}
    if body.keys() - fields - {'machine_id', 'sensor', 'unit', 'detector'}:
        raise Invalid('Unknown sensor setting')
    cfg = {k: body[k] for k in fields if k in body}
    for key, value in cfg.items():
        if type(value) not in (int, float) or not -1e15 <= value <= 1e15:
            raise Invalid('Invalid numeric setting')
        if key in ('interval_s','max_rate','max_bias') and value <= 0:
            raise Invalid('Interval and rate must be positive')
        if key == 'freeze_count' and (type(value) != int or value < 2):
            raise Invalid('freeze_count must be an integer >= 2')
        if key == 'tolerance' and not 0 <= value < 1:
            raise Invalid('Expected fractional tolerance in [0,1)')
    if cfg.get('min', -1e15) >= cfg.get('max', 1e15):
        raise Invalid('Invalid range')
    if ('reference' in cfg) != ('max_bias' in cfg):
        raise Invalid('Supply both reference and max_bias')
    if 'detector' in body:
        policy = body['detector']
        extra = set()
        if isinstance(policy, dict) and policy.get('method') == 'adaptive':
            extra = {'idle_pct','high_pct'}
            idle, high = policy.get('idle_pct',15), policy.get('high_pct',80)
            if not all(type(v) in (int,float) for v in (idle,high)) or not 0 < idle < high <= 100:
                raise Invalid('Expected 0 < idle_pct < high_pct <= 100')
        if (not isinstance(policy, dict) or policy.get('method') not in METHODS + ('anchored','adaptive')
                or policy.keys() - extra - {'method','upper','lower','min_effect'}):
            raise Invalid('Invalid statistical detector')
        for k in ('upper','lower','min_effect'):
            v = policy.get(k, 1)
            if type(v) not in (int,float) or not (0 <= v <= 1e15 if k == 'min_effect' else .01 <= v <= 100):
                raise Invalid('Invalid detector limit')
        cfg['detector'] = policy
    prev = q('SELECT * FROM pm_sensors WHERE machine=? AND sensor=?', machine, sensor).fetchone()
    last = q('SELECT unit,ts,metric FROM pm_samples WHERE machine=? AND sensor=? ORDER BY id DESC LIMIT 1',
             machine, sensor).fetchone()
    if any(row and row['unit'] != unit for row in (prev,last)):
        raise Conflict('Canonical unit cannot change')
    if prev:
        q('UPDATE pm_sensors SET policy=? WHERE machine=? AND sensor=?', json.dumps(cfg), machine, sensor)
    else:
        state = dict(registered=iso(), total=0, rejected=0, consecutive=0)
        if last:
            state.update(seen=last['ts'], good=last['ts'], value=last['metric'], consecutive=1)
        q('INSERT INTO pm_sensors(machine,sensor,unit,policy,stats) VALUES (?,?,?,?,?)',
          machine, sensor, unit, json.dumps(cfg), json.dumps(state))
    return dict(machine_id=machine, sensor=sensor, unit=unit, policy=cfg)


def normalize(value, source, target):
    if source == target:
        return value
    if source == '°F' and target == '°C':
        return (value-32)*5/9
    if source == '°C' and target == '°F':
        return value*9/5+32
    for scales in ({'Pa':1, 'kPa':1000, 'bar':100000}, {'mm/s':1, 'm/s':1000}):
        if source in scales and target in scales:
            return value*scales[source]/scales[target]
    return None


def inspect(q, stream, stamp, value, unit, explicit):
    row = q('SELECT * FROM pm_sensors WHERE machine=? AND sensor=?', *stream).fetchone()
    if not row:
        return value, unit, None
    cfg, s = json.loads(row['policy']), json.loads(row['stats'])
    x = normalize(value, unit, row['unit'])
    issues = []
    dt = elapsed(stamp, s['seen']) if 'seen' in s else None
    stale = dt is not None and (dt < 0 or (explicit and dt == 0))
    interval = cfg.get('interval_s')
    if stale:
        issues.append('duplicate_time' if not dt else 'out_of_order')
    elif interval and dt is not None and abs(dt-interval) > interval*cfg.get('tolerance', .25):
        issues.append('gap' if dt > interval else 'too_fast')
    if x is None:
        issues.append('unit_mismatch')
    elif not cfg.get('min', -1e15) <= x <= cfg.get('max', 1e15):
        issues.append('out_of_range')
    elif 'reference' in cfg and abs(x-cfg['reference']) > cfg['max_bias']:
        issues.append('reference_deviation')
    elif not stale:
        age = elapsed(stamp, s['good']) if 'good' in s else None
        if age is not None and 'max_rate' in cfg and abs(x-s['value']) > cfg['max_rate']*age:
            issues.append('rate_exceeded')
        if ('freeze_count' in cfg and x == s.get('value')
                and s['consecutive']+1 >= cfg['freeze_count']):
            issues.append('frozen')
    blocked = any(i not in ('gap','too_fast') for i in issues)
    s['total'] += 1
    s['rejected'] += int(blocked)
    if not stale:
        s['seen'] = stamp
    if not blocked:
        count = s['consecutive']+1 if x == s.get('value') else 1
        s.update(value=x, good=stamp, consecutive=count)
    s['issues'] = issues
    q('UPDATE pm_sensors SET stats=? WHERE machine=? AND sensor=?', json.dumps(s), *stream)
    if issues:
        q('''INSERT INTO pm_quality(machine,sensor,ts,raw_value,unit,reasons,blocked)
             VALUES (?,?,?,?,?,?,?)''', *stream, stamp, value, unit, ','.join(issues), int(blocked))
    quality = dict(quarantined=blocked, issues=issues)
    if not blocked and 'detector' in cfg:
        quality['detector'] = cfg['detector']
    return x, row['unit'], quality


def overview(q, now=None):
    now = now or iso()
    streams = []
    for row in q('SELECT * FROM pm_sensors ORDER BY machine,sensor').fetchall():
        cfg, s = json.loads(row['policy']), json.loads(row['stats'])
        issues = s.get('issues', [])
        interval = cfg.get('interval_s')
        if interval and elapsed(now, s.get('seen', s['registered'])) > interval*(1+cfg.get('tolerance', .25)):
            issues.append('missing')
        score = round(100*(1-s['rejected']/s['total']), 2) if s['total'] else None
        s['issues'] = issues
        streams.append(dict(machine=row['machine'], sensor=row['sensor'], unit=row['unit'],
                            policy=cfg, score=score, **s))
    events = q('SELECT * FROM pm_quality ORDER BY id DESC LIMIT 100').fetchall()
    return dict(streams=streams, incidents=[dict(e) for e in events])
