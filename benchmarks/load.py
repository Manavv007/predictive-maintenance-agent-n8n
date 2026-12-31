"""Closed-loop local HTTP measurements. Never connects to an external server."""
import json
import math
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agent.server import create_server
from agent.store import Store


def measure(url, sensors, clients, count):
    machine = f'm{clients}-{sensors}'

    def post(i):
        body = dict(machine_id=machine, event_id=f'{machine}-{i}',
                    readings=[dict(sensor=f's{j}', value=10+i%3*.01) for j in range(sensors)])
        request = Request(url, json.dumps(body).encode(), {'Content-Type':'application/json'})
        start = time.perf_counter()
        try:
            with urlopen(request, timeout=12) as response:
                status = 'retry' if json.load(response)['replayed'] else 'ok'
        except HTTPError as exc:
            status = str(exc.code)
        return status, (time.perf_counter()-start)*1000

    for i in range(100):
        if post(i)[0] != 'ok':
            raise RuntimeError('Warm-up failed')
    with ThreadPoolExecutor(clients) as pool:
        start = time.perf_counter()
        results = list(pool.map(post, range(100, 100+count)))
        elapsed = time.perf_counter()-start
        if clients == 16:
            statuses = [s for s,_ in pool.map(post, [count+100]*500)]
            if statuses.count('ok') != 1 or statuses.count('retry') != 499:
                raise RuntimeError('Concurrent replay regression')
    latencies = sorted(ms for status, ms in results if status == 'ok')
    if len(latencies) != count:
        raise RuntimeError(f'Only {len(latencies)} of {count} requests succeeded')
    return dict(clients=clients, sensors=sensors, requests=count, rps=count/elapsed,
                values_per_second=count*sensors/elapsed,
                **{f'p{p}_ms':latencies[math.ceil(count*p/100)-1] for p in (50,95,99)})


def main():
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp)/'test.db')
        with create_server(store, 0, True) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f'http://127.0.0.1:{server.server_port}/v1/ingest'
            try:
                cases = [(1,c,1500) for c in (1,4,16,32)] + [(8,4,1000),(64,4,400)]
                print(json.dumps([measure(url,*case) for case in cases], indent=2))
            finally:
                server.shutdown()


if __name__ == '__main__':
    main()
