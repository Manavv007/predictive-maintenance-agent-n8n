import math
import tempfile
import unittest
from pathlib import Path

from agent.core import Invalid
from agent.service import dispatch
from agent.statistical import METHODS, decide, anchored
from agent.store import Store


class StatisticalTests(unittest.TestCase):
    def test_flat_and_warmup(self):
        for method in METHODS:
            policy = dict(method=method)
            self.assertEqual(decide([1]*99, 99, policy)['reason'], 'warming_up')
            for x in (0, -20, 200):
                result = decide([x]*100, x, policy)
                self.assertFalse(result['anomaly'])
                self.assertTrue(math.isfinite(result['evidence_ratio']))

    def test_asymmetric_and_effect(self):
        cfg = dict(method='mad', upper=2, lower=1)
        self.assertFalse(decide([100]*100,105,cfg)['anomaly'])
        self.assertTrue(decide([100]*100,95,cfg)['anomaly'])
        self.assertFalse(decide([100]*100,95,cfg | dict(min_effect=6))['anomaly'])

    def test_directions(self):
        for sign in (-1,1):
            for method in METHODS:
                h = [100]*100
                x = 100+10*sign
                if method == 'trend':
                    h[-20:] = [100+i*sign for i in range(20)]
                    x = 100+20*sign
                elif method in ('cusum','ewma','change','consensus'):
                    h[-4:] = [x]*4
                r = decide(h,x,dict(method=method))
                self.assertEqual(r['reason'],method+('_up' if sign>0 else '_down'))
        self.assertTrue(anchored([10]*100,[15]*9,15,dict(method='anchored'))['anomaly'])

    def test_policy_ingestion(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d)/'test.db')
            cfg = dict(machine_id='m',sensor='v',unit='V',max=200)
            for detector in ({'method':'unknown'}, {'method':'mad','lower':0}, {'method':'mad','upper':True}):
                with self.assertRaises(Invalid):
                    dispatch(store,'/v1/sensors',True,cfg | dict(detector=detector))
            dispatch(store,'/v1/sensors',True,cfg | dict(detector={'method':'mad'}))

            def send(x):
                return dispatch(store,'/v1/ingest',True,dict(machine_id='m',readings=[
                    dict(sensor='v',unit='V',value=x)]))['results'][0]

            for _ in range(100):
                self.assertEqual(send(100)['reason'],'warming_up')
            self.assertEqual(send(201)['reason'],'quarantined')
            self.assertTrue(send(110)['ticket_id'])
            dispatch(store,'/v1/sensors',True,cfg | dict(detector={'method':'anchored'}))
            self.assertEqual(send(100)['mean'],100)
            self.assertTrue(send(100)['method']=='anchored')
