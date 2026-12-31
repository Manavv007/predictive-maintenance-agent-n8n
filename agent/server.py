import argparse
import hmac
import json
import logging
import time
from uuid import uuid4
import random
import tempfile
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .core import Invalid, ingest, iso
from .store import Store
from .service import dispatch
from .settings import Settings


def seed(store):
    rng = random.Random(19)
    now = datetime.now(timezone.utc)
    machines = ['Pump-07', 'Motor-12', 'Fan-03', 'Pump-04', 'Mill-02', 'Motor-09']
    with store.transaction() as query:
        for i in range(40):
            for j, machine in enumerate(machines):
                vibration = 2.4 + j * .25 + rng.uniform(-.25, .25)
                temperature = 58 + j + rng.uniform(-2, 2)
                if j == 0 and i >= 37:
                    vibration = [3.1, 3.8, 4.2][i-37]
                if j == 1 and i == 39:
                    temperature = 63.5
                ingest(query, dict(machine_id=machine, ts=iso(now - timedelta(minutes=39-i)),
                                   readings=[dict(sensor='vibration', unit='mm/s', value=round(vibration, 2)),
                                             dict(sensor='temperature', unit='°C', value=round(temperature, 1))]))


class Handler(BaseHTTPRequestHandler):
    def send(self, code, data, mime='application/json'):
        self.status = code
        if code >= 400:
            data.update(code={400: 'invalid_request', 401: 'unauthorized', 403: 'forbidden',
                              404: 'not_found', 409: 'conflict', 413: 'payload_size',
                              415: 'media_type', 503: 'unavailable'}[code],
                        request_id=self.request_id)
        if not isinstance(data, bytes):
            data = json.dumps(data, allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('X-Request-ID', self.request_id)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def handle_api(self):
        path = self.path
        post = self.command == 'POST'
        if not post and path in ('/', '/app.js', '/style.css'):
            name, mime = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
                          '/style.css': ('style.css', 'text/css')}[path]
            return self.send(200, (Path(__file__).parent / name).read_bytes(), mime)
        if not post and path == '/health':
            with self.server.store.transaction(read=True) as q:
                q('SELECT id FROM pm_writer').fetchone()
            return self.send(200, dict(ok=True, demo=self.server.demo))

        if self.server.demo:
            if self.headers.get('Host') not in (f'127.0.0.1:{self.server.server_port}',
                                                f'localhost:{self.server.server_port}'):
                return self.send(403, dict(error='Use localhost'))
        else:
            key = self.server.ingest_key if path == '/v1/ingest' else self.server.admin_key
            if not hmac.compare_digest(self.headers.get('X-API-Key', '').encode(), key.encode()):
                return self.send(401, dict(error='Invalid API key'))
        if post:
            if self.headers.get_content_type() != 'application/json':
                return self.send(415, dict(error='Expected application/json'))
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= self.server.settings.max_bytes:
                return self.send(413, dict(error='Request must be 1–65536 bytes'))
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise Invalid('Expected JSON object')
        result = dispatch(self.server.store, path, post, body if post else None)
        self.send(200, result)

    def log_message(self, format, *args):
        # Avoid logging raw request lines, query strings or headers.
        pass

    def do_GET(self):
        self.request_id = uuid4().hex
        self.status = 500
        start = time.monotonic()
        try:
            self.handle_api()
        except Invalid as exc:
            self.send(exc.status, dict(error=str(exc)))
        except (ValueError, RecursionError):
            self.send(400, dict(error='Malformed request'))
        except Exception:
            logging.exception('Request failed %s', self.request_id)
            self.send(503, dict(error='Service unavailable'))

        finally:
            logging.info(json.dumps(dict(request_id=self.request_id, method=self.command,
                                         status=self.status,
                                         elapsed_ms=round((time.monotonic()-start)*1000, 2))))

    do_POST = do_GET


def create_server(store, port, demo):
    settings = Settings.from_env()
    settings.check_server(demo, port)
    server = ThreadingHTTPServer(('127.0.0.1' if demo else '0.0.0.0', port), Handler)
    server.demo, server.store = demo, store
    server.settings = settings
    server.ingest_key, server.admin_key = settings.ingest_key, settings.admin_key
    return server


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory) / 'demo.db' if args.demo else None)
        if args.demo:
            seed(store)
        with create_server(store, args.port, args.demo) as server:
            print(f'Open http://127.0.0.1:{args.port}', flush=True)
            server.serve_forever()
