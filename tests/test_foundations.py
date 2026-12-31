import json
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

from agent.core import detect, ingest
from agent.server import create_server
from agent.settings import Settings
from agent.store import Store


class FoundationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.db'
        self.store = Store(self.path)

    def test_upgrade_restart_and_future_version(self):
        body = dict(machine_id='m', event_id='abc', readings=[dict(sensor='a',value=5)])
        with self.store.transaction() as q:
            ingest(q, body)
            q('DROP TABLE pm_migrations')
        for _ in range(2):
            with Store(self.path).transaction() as q:
                self.assertTrue(ingest(q, body)['replayed'])
                self.assertEqual(q('SELECT count(*) FROM pm_samples').fetchone()[0], 1)
                self.assertEqual(q('SELECT count(*) FROM pm_migrations').fetchone()[0], 4)
        with self.store.transaction() as q:
            q('INSERT INTO pm_migrations VALUES (99)')
        with self.assertRaises(RuntimeError):
            Store(self.path)

    def test_detector_injection(self):
        def alternate(history, value):
            return dict(detect(history, value), severity='high', reason='test', anomaly=True)

        with self.store.transaction() as q:
            body = dict(machine_id='m', readings=[dict(sensor='x', value=1)])
            self.assertTrue(ingest(q, body, alternate)['results'][0]['ticket_id'])

    def test_settings(self):
        secret = 'test-secret'*3
        settings = Settings(ingest_key=secret, admin_key=secret)
        self.assertNotIn(secret, repr(settings))
        with self.assertRaises(RuntimeError):
            settings.check_server(False, 8080)
        with self.assertRaises(ValueError):
            settings.check_server(True, -1)

    def test_error_envelope_and_log(self):
        with create_server(self.store, 0, True) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            conn = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            try:
                with self.assertLogs(level='INFO') as logs:
                    conn.request('GET', '/unknown?secret=hidden')
                    response = conn.getresponse()
                    body = json.loads(response.read())
                    server.shutdown()
                self.assertEqual(response.status, 404)
                self.assertEqual(body['code'], 'not_found')
                self.assertIn('error', body)
                self.assertEqual(body['request_id'], response.getheader('X-Request-ID'))
                self.assertIn(body['request_id'], str(logs.output))
                self.assertNotIn('hidden', str(logs.output))
            finally:
                conn.close()
                server.shutdown()
