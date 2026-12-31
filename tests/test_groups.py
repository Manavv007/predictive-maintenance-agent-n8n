import tempfile
import unittest
from pathlib import Path

from agent.core import Conflict, Invalid
from agent.multivariate import assess, eigen, fit, ranks
from agent.service import dispatch
from agent.store import Store


class GroupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'groups.db'
        self.store = Store(self.path)
        for sensor in ('a','b'):
            self.post('sensors', sensor=sensor, unit='V', max=100)
        self.post('groups', sensors=['a','b'])

    def post(self, path, **args):
        return dispatch(self.store,'/v1/'+path,True,dict(machine_id='m',**args))

    def sample(self, a, b, **args):
        return self.post('ingest', readings=[dict(sensor='b',value=b,unit='V'),
                                             dict(sensor='a',value=a,unit='V')], **args)['multivariate']

    def test_math(self):
        self.assertEqual(ranks([4,2,2]),[2,.5,.5])
        a,b = eigen([[2,1],[1,2]])
        self.assertAlmostEqual(a[0],3)
        self.assertAlmostEqual(b[0],1)
        model = fit([[1,1]]*100)
        self.assertIsNone(model['pairs'][0]['pearson'])
        self.assertFalse(assess(model,[1,1],None)[0]['anomaly'])

    def test_independent_states_and_replay(self):
        self.assertEqual(self.sample(101,10)['unavailable'],['a'])
        for i in range(100):
            r = self.sample(50+i%10,50+i%10)
        self.assertEqual(r['remaining'],0)
        self.store = Store(self.path)
        self.assertEqual(self.sample(53,53,load_pct=90)['remaining'],99)
        self.assertFalse(self.sample(53,53)['anomaly'])
        result = self.sample(50,59,event_id='same')
        self.assertTrue(result['broken'])
        self.assertEqual(result,self.sample(50,59,event_id='same'))
        for _ in range(3):
            result = self.sample(50,59)
        self.assertTrue(result['persistent'])
        self.assertEqual(result['count'],105)
        self.assertEqual(dispatch(self.store,'/v1/overview',False)['tickets'],[])
        pair = dispatch(self.store,'/v1/groups',False)['groups'][0]['states'][-1]['pairs'][0]
        self.assertAlmostEqual(pair['spearman'],1)
        self.assertAlmostEqual(pair['pearson'],1)

    def test_reset_and_validation(self):
        with self.assertRaises(Invalid):
            self.post('groups', sensors=['a','a'])
        with self.assertRaises(Conflict):
            self.post('groups', sensors=['a','b'])
        self.sample(1,2)
        self.post('groups', sensors=['a','b'], version=1, reset=True)
        self.assertEqual(self.sample(1,2)['count'],1)
