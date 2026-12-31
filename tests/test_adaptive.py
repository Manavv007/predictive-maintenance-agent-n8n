import tempfile
import unittest
from pathlib import Path

from agent.adaptive import fresh, mode, step
from agent.core import Conflict, Invalid
from agent.service import dispatch
from agent.store import Store


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'adaptive.db'
        self.store = Store(self.path)
        self.policy = dict(machine_id='m', sensor='s', unit='V', max=200,
                           detector=dict(method='adaptive'))
        dispatch(self.store, '/v1/sensors', True, self.policy)

    def send(self, x, **extra):
        body = dict(machine_id='m', readings=[dict(sensor='s', value=x, unit='V')], **extra)
        return dispatch(self.store,'/v1/ingest',True,body)['results'][0]

    def view(self):
        return dispatch(self.store,'/v1/baselines',False)

    def test_states(self):
        self.assertEqual([mode(dict(load_pct=v),{}) for v in (0,10,15,80)],
                         ['offline','idle','normal','high'])
        self.assertEqual(mode(dict(load_pct=90,operating_state='startup'),{}),'startup')
        with self.assertRaises(Invalid):
            self.send(1,load_pct=120)
        with self.assertRaises(Invalid):
            self.send(1,operating_state='unknown')
        self.assertEqual(self.view()['streams'],[])

    def test_switch_and_restart(self):
        for _ in range(100):
            self.send(30,load_pct=30)
            self.send(90,load_pct=90)
        self.store = Store(self.path)
        for _ in range(20):
            self.assertFalse(self.send(90,load_pct=90)['anomaly'])
            self.assertFalse(self.send(30,load_pct=30)['anomaly'])
        self.assertEqual([s['reference'] for s in self.view()['streams']], [90,30])

    def test_fault_freeze_and_return(self):
        state = fresh()
        for _ in range(100):
            step(state,20,{})
        for _ in range(250):
            result = step(state,60,{})
        self.assertTrue(result['review_required'])
        self.assertEqual(state['reference'],20)
        self.assertEqual(set(state['accepted']),{20})
        for _ in range(10):
            result = step(state,20,{})
        self.assertFalse(result['anomaly'])
        self.assertFalse(result['review_required'])

    def test_approval_and_recalibration(self):
        for _ in range(100):
            self.send(20)
        before = self.view()['streams'][0]
        request = dict(before,action='verify',confirmed_healthy=True,reason='meter checked')
        dispatch(self.store,'/v1/baselines',True,request)
        with self.assertRaises(Conflict):
            dispatch(self.store,'/v1/baselines',True,request)
        verified = self.view()['streams'][0]
        self.assertTrue(verified['verified'])
        self.send(20)
        with self.assertRaises(Conflict):
            dispatch(self.store,'/v1/baselines',True,dict(request,version=2))
        request.update(action='reset',version=2,count=101)
        dispatch(self.store,'/v1/baselines',True,request)
        self.assertEqual(self.send(40)['reason'],'warming_up')
        for _ in range(99):
            self.send(40)
        self.assertEqual(self.view()['streams'][0]['reference'],40)
        self.assertEqual(len(self.view()['history']),2)

    def test_quarantine_and_replay(self):
        self.send(250)
        self.assertEqual(self.view()['streams'],[])
        for _ in range(2):
            self.send(50,event_id='unique')
        self.assertEqual(self.view()['streams'][0]['count'],1)
