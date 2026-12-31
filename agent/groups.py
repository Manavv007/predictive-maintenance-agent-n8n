"""Transactional, advisory multivariate scores from complete, synchronized batches."""
import json

from .adaptive import mode
from .core import Invalid, Conflict, valid_id
from .multivariate import assess, fit

PROFILES = {
    'pump': ['pressure','flow','current','vibration'],
    'motor': ['current','rpm','temperature','vibration'],
    'fan': ['rpm','flow','vibration'],
    'compressor': ['pressure','temperature','current'],
    'hydraulic': ['pressure','flow','temperature'],
    'bearing': ['vibration_x','vibration_y','temperature'],
}


def configure(q, body):
    machine = body.get('machine_id')
    profile = body.get('profile','custom')
    if not valid_id(machine) or not isinstance(profile,str) or profile not in (*PROFILES,'custom'):
        raise Invalid('Expected a machine and valid equipment profile')
    names = body.get('sensors', PROFILES.get(profile))
    if (not isinstance(names,list) or not 2 <= len(names) <= 12
            or not all(valid_id(n) for n in names) or len(set(names)) != len(names)):
        raise Invalid('Expected 2 to 12 distinct sensor names')
    units = {}
    for name in names:
        row = q('SELECT unit FROM pm_sensors WHERE machine=? AND sensor=?',machine,name).fetchone()
        if not row:
            raise Invalid(f'Register {name} first')
        units[name] = row['unit']
    old = q('SELECT config FROM pm_groups WHERE machine=?',machine).fetchone()
    version = json.loads(old['config'])['version'] if old else 0
    if version and (body.get('version') != version or body.get('reset') is not True):
        raise Conflict('Replacing a group requires reset=true and its current version')
    config = dict(machine_id=machine,profile=profile,sensors=names,units=units,version=version+1)
    if old:
        q('DELETE FROM pm_vectors WHERE machine=?',machine)
        q('UPDATE pm_groups SET config=? WHERE machine=?',json.dumps(config),machine)
    else:
        q('INSERT INTO pm_groups(machine,config) VALUES (?,?)',machine,json.dumps(config))
    return config


def score(q, body, results, stamp):
    machine = body['machine_id']
    entry = q('SELECT config FROM pm_groups WHERE machine=?',machine).fetchone()
    if not entry:
        return None
    cfg = json.loads(entry['config'])
    names = cfg['sensors']
    state = mode(body,{})
    key = machine,state
    row = q('SELECT payload FROM pm_vectors WHERE machine=? AND mode_id=?',*key).fetchone()
    data = json.loads(row['payload']) if row else dict(rows=[], count=0)
    clean = {r['sensor_type']:r['currentValue'] for r in results
             if not r.get('quality',{}).get('quarantined')}
    missing = [n for n in names if n not in clean]
    report = dict(operating_state=state,version=cfg['version'],ts=stamp,advisory=True)
    if missing:
        data.pop('previous',None)
        data['votes'] = []
        report.update(status='incomplete',unavailable=missing)
    else:
        vector = [clean[n] for n in names]
        data['count'] += 1
        if 'model' not in data:
            data['rows'].append(vector)
            if len(data['rows']) == 100:
                data['model'] = fit(data.pop('rows'))
            report.update(status='commissioning',remaining=100-data['count'])
        else:
            result, data['previous'] = assess(data['model'],vector,data.get('previous'))
            data['votes'] = (data.get('votes',[])+[result['anomaly']])[-5:]
            residual = dict(zip(names,result.pop('residual')))
            broken = [[names[i],names[j],kind] for i,j,kind in result.pop('broken')]
            report.update(result,status='scored',persistent=sum(data['votes'])>=4,
                          broken=broken,residual=residual)
    report['count'] = data['count']
    data['latest'] = report
    if row:
        q('UPDATE pm_vectors SET payload=? WHERE machine=? AND mode_id=?',json.dumps(data),*key)
    else:
        q('INSERT INTO pm_vectors(machine,mode_id,payload) VALUES (?,?,?)',*key,json.dumps(data))
    return report


def overview(q, details=True):
    groups = {r['machine']:json.loads(r['config']) for r in q('SELECT * FROM pm_groups').fetchall()}
    for row in q('SELECT * FROM pm_vectors ORDER BY machine,mode_id').fetchall():
        cfg = groups[row['machine']]
        data = json.loads(row['payload'])
        item = data['latest']
        if details and 'model' in data:
            model = data['model']
            item.update(components=model['k'],limits=model['limits'],pairs=model['pairs'])
        cfg.setdefault('states',[]).append(item)
    return list(groups.values())
