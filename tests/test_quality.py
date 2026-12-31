import tempfile
import unittest
from pathlib import Path

from agent.core import Invalid, Conflict, ingest
from agent.quality import overview, register
from agent.service import dispatch
from agent.store import Store


class QualityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name)/'q.db')
        self.cfg = dict(machine_id='oven', sensor='probe', unit='°C', min=0, max=100,
                        interval_s=10, freeze_count=3, max_rate=1)
        dispatch(self.store, '/v1/sensors', True, self.cfg)

    def send(self, sec, x, unit='°C', **kw):
        return dispatch(self.store, '/v1/ingest', True, dict(
            machine_id='oven', ts=f'2020-01-01T00:00:{sec:02d}Z',
            readings=[dict(sensor='probe', unit=unit, value=x)], **kw))['results'][0]

    def test_normalization_and_recovery(self):
        self.assertEqual(self.send(0, 68, '°F')['currentValue'],20)
        self.send(10,20)
        result = self.send(20,20,event_id='once')
        self.assertEqual(result['quality']['issues'],['frozen'])
        self.assertEqual(self.send(20,20,event_id='once'),result)
        self.assertEqual(self.send(30,21)['samples'],2)
        data = dispatch(self.store, '/v1/quality', False)
        self.assertEqual(len(data['incidents']),1)
        self.assertEqual(data['streams'][0]['score'],75)

    def test_exclusion(self):
        self.send(0,10)
        for sec,x,unit,reason in [(10,200,'°C','out_of_range'),(20,70,'°C','rate_exceeded'),
                                  (30,2,'bar','unit_mismatch'),(15,12,'°C','out_of_order'),
                                  (30,12,'°C','duplicate_time')]:
            r = self.send(sec,x,unit)
            self.assertIn(reason,r['quality']['issues'])
            self.assertTrue(r['quality']['quarantined'])
        with self.store.transaction() as q:
            for table,n in [('pm_samples',1),('pm_incidents',0),('pm_alerts',0),('pm_quality',5)]:
                self.assertEqual(q('SELECT count(*) FROM '+table).fetchone()[0],n)

    def test_timing(self):
        self.send(0,10)
        self.assertEqual(self.send(5,11)['quality']['issues'],['too_fast'])
        self.assertEqual(self.send(30,12)['quality']['issues'],['gap'])
        with self.store.transaction() as q:
            self.assertIn('missing',overview(q,'2020-01-01T00:00:44Z')['streams'][0]['issues'])
        self.assertEqual(self.send(40,13)['quality']['issues'],[])

    def test_reference_and_config(self):
        for extra in [dict(min=105),dict(reference=20),dict(interval_s=0),dict(bogus=1)]:
            with self.assertRaises(Invalid):
                dispatch(self.store,'/v1/sensors',True,self.cfg | extra)
        with self.assertRaises(Conflict):
            dispatch(self.store,'/v1/sensors',True,self.cfg | dict(unit='bar'))
        dispatch(self.store,'/v1/sensors',True,self.cfg | dict(reference=20,max_bias=2))
        self.assertEqual(self.send(0,23)['quality']['issues'],['reference_deviation'])

    def test_rollback(self):
        with self.assertRaises(RuntimeError):
            with self.store.transaction() as q:
                ingest(q,dict(machine_id='oven',readings=[dict(sensor='probe',unit='°C',value=101)]))
                raise RuntimeError()
        self.assertFalse(dispatch(self.store,'/v1/quality',False)['incidents'])
