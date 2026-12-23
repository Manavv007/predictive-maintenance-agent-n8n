import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from agent.core import (Conflict, Invalid, claim, delivered, detect, ingest,
                        transition, validate)
from agent.server import create_server
from agent.store import Store, overview


def batch(value=10, **fields):
    return dict({'machine_id': 'P1', 'readings': [
        {'sensor': 'velocity', 'value': value, 'unit': 'mm/s'}]}, **fields)


class Detector(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(detect([10]*9, 99)['reason'], 'warming_up')
        for value, expected in [(13, 'high'), (5, 'critical'), (10, None)]:
            self.assertEqual(detect([9, 11]*5, value)['severity'], expected)
        self.assertEqual(detect([0]*10, 0)['reason'], 'normal')
        self.assertEqual(detect([-10]*10, -10)['reason'], 'normal')
        self.assertEqual(detect([10]*10, 9)['reason'], 'drop')
        self.assertEqual(detect([11, 9]*5, 12.2)['reason'], 'ewma_shift')

    def test_invalid(self):
        for value in ('2', None, True, float('inf'), float('nan'), [], 10**400):
            with self.assertRaises(Invalid):
                validate(batch(value))
        for payload in [None, {}, batch(machine_id="a'b"), batch(ts='2020-01-01'),
                        batch(readings=[]), batch(readings=batch()['readings']*2),
                        batch(event_id=''), batch(ts='2999-01-01T00:00:00Z')]:
            with self.assertRaises(Invalid):
                validate(payload)

    def test_timezone(self):
        self.assertEqual(validate(batch(ts='2025-01-01T05:30:00+05:30')), '2025-01-01T00:00:00.000Z')


class Pipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(None if os.getenv('TEST_MYSQL') else Path(tmp.name)/'test.db')
        self.machine = uuid4().hex
        self.addCleanup(self.cleanup_machine)

    def cleanup_machine(self):
        with self.store.transaction() as q:
            q("""DELETE FROM pm_alerts WHERE incident_id IN
                 (SELECT id FROM pm_incidents WHERE machine=?)""", self.machine)
            q("DELETE FROM pm_incidents WHERE machine=?", self.machine)
            q("DELETE FROM pm_samples WHERE machine=?", self.machine)

    def submit(self, value=10, **fields):
        with self.store.transaction() as q:
            return ingest(q, batch(value, machine_id=self.machine, **fields))

    def warm(self):
        for _ in range(5):
            self.submit(9)
            self.submit(11)

    def test_independent_streams_and_baseline(self):
        self.warm()
        results = self.submit(readings=batch(15)['readings']+[dict(sensor='temp', value=88)])['results']
        self.assertEqual([r['samples'] for r in results], [10, 0])
        self.assertEqual(results[0]['z'], 5)
        self.assertEqual(self.submit(10)['results'][0]['mean'], 10)

    def test_window(self):
        for i in range(105):
            self.submit(9+i%2)
        self.assertEqual(self.submit()['results'][0]['samples'], 100)

    def test_atomic_failure(self):
        self.submit()
        with self.assertRaises(Conflict):
            self.submit(readings=[dict(sensor='other', value=12), dict(sensor='velocity', value=10)])
        with self.assertRaises(Conflict):
            self.submit(ts='2000-01-01T00:00:00Z')
        with self.store.transaction(read=True) as q:
            count = q('SELECT COUNT(*) AS n FROM pm_samples WHERE machine=?', self.machine).fetchone()
            self.assertEqual(count['n'], 1)

    def test_concurrent_replays(self):
        self.warm()
        event = uuid4().hex
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda _: self.submit(15, event_id=event), range(6)))
        self.assertEqual(sum(r['replayed'] for r in results), 5)
        self.assertEqual(len({r['results'][0]['ticket_id'] for r in results}), 1)
        with self.assertRaises(Conflict):
            self.submit(12, event_id=event)

    def test_alert_delivery(self):
        self.warm()
        self.submit(13)
        with self.store.transaction() as q:
            first = claim(q)
            self.assertTrue(first['ready'])
            self.assertFalse(claim(q)['ready'])
            q('UPDATE pm_alerts SET available=0 WHERE lease=?', first['lease'])
            retry = claim(q)
            with self.assertRaises(Conflict):
                delivered(q, first['lease'])
            self.assertTrue(delivered(q, retry['lease'])['sent'])
            self.assertFalse(claim(q)['ready'])

    def test_lifecycle(self):
        self.warm()
        key = self.submit(13)['results'][0]['ticket_id']
        with self.store.transaction() as q:
            transition(q, key, 'acknowledged')
        self.assertFalse(self.submit(14)['results'][0]['alert_queued'])
        self.assertTrue(self.submit(16)['results'][0]['alert_queued'])
        with self.store.transaction() as q:
            ticket = next(t for t in overview(q)['tickets'] if t['id']==key)
            self.assertEqual((ticket['status'],ticket['hits'],ticket['severity']), ('open',3,'critical'))
            transition(q, key, 'resolved')
            with self.assertRaises(Conflict):
                transition(q, key, 'acknowledged')
        self.assertNotEqual(self.submit(16)['results'][0]['ticket_id'], key)

    def test_http(self):
        with patch.dict(os.environ, INGEST_KEY='i'*32, ADMIN_KEY='a'*32):
            server = create_server(self.store, 0, False)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def call(path, key, data=None):
            conn = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            conn.request('GET' if data is None else 'POST', path, json.dumps(data),
                         {'Content-Type':'application/json','X-API-Key': key})
            response = conn.getresponse()
            payload = json.loads(response.read())
            conn.close()
            return response.status, payload

        self.assertEqual(call('/v1/overview', 'i'*32)[0], 401)
        self.assertEqual(call('/v1/overview', 'a'*32)[0], 200)
        self.assertEqual(call('/v1/ingest', '', batch())[0], 401)
        self.assertEqual(call('/v1/ingest', 'i'*32, batch(None))[0], 400)
        data = json.loads(Path('postman/sample-payload.json').read_text())
        self.assertEqual(call('/v1/ingest', 'i'*32, data)[1]['results'][0]['currentValue'], 12.6)

    def test_workflow(self):
        workflow = json.loads(Path('My workflow.json').read_text())
        nodes = {node['name']:node for node in workflow['nodes']}
        self.assertEqual(nodes['Sensor webhook']['parameters']['path'], 'pm-ingest')
        self.assertEqual(nodes['Sensor webhook']['parameters']['authentication'], 'headerAuth')
        for name, edges in workflow['connections'].items():
            self.assertIn(name, nodes)
            for edge in edges['main'][0]:
                self.assertIn(edge['node'], nodes)
        self.assertFalse(any('credentials' in node for node in nodes.values()))
