"""Uji end-to-end sungguhan: Locust -> (proxy | direct) -> mock API -> SQLite + Redis."""
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from stresstest.config import parse_scenario
from stresstest.runner import ROOT, RunManager

pytestmark = pytest.mark.skipif(not shutil.which("redis-server"), reason="redis-server tidak ada")


def _wait_port(port, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise RuntimeError(f"port {port} tidak naik")


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("e2e")
    db = tmp / "demo.db"
    env = {**os.environ, "DEMO_DB": str(db), "DEMO_REDIS": "redis://127.0.0.1:6399/0", "PYTHONPATH": str(ROOT),
           "DEMO_TOKEN_TTL": "2"}  # token cepat kedaluwarsa agar refresh teruji
    procs = [
        subprocess.Popen(["redis-server", "--port", "6399", "--save", "", "--appendonly", "no", "--dir", str(tmp)], stdout=subprocess.DEVNULL),
        subprocess.Popen([sys.executable, "-m", "demo.mini_proxy", "9102"], cwd=ROOT, env=env),
    ]
    _wait_port(6399)
    procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "demo.mock_api:app", "--port", "9101", "--log-level", "warning"], cwd=ROOT, env=env))
    _wait_port(9101)
    _wait_port(9102)
    yield {"db": db}
    for p in procs:
        p.terminate()
    for p in procs:
        p.wait(timeout=10)


def scenario_text(db, mode):
    return f"""
name: e2e
host: http://127.0.0.1:9101
wait_min: 0.05
wait_max: 0.1
proxy: {{mode: {mode}, ratio: 0.5, urls: ["http://127.0.0.1:9102"]}}
endpoints:
  - {{name: health, path: /health, expect_json: {{status: ok}}}}
  - name: list_items
    path: /items
    weight: 2
    query: {{category: "{{{{category}}}}", page: "{{{{page}}}}"}}
    payload: {{mode: combine, order: random, variables: {{category: [a, b], page: [1, 2, 3]}}}}
    expect_json: {{data.items.0.id: 0}}
  - name: create_order
    method: POST
    path: /orders
    weight: 3
    payload:
      mode: combine
      variables: {{sku: [S1, S2], qty: [1, 2, 3]}}
      body: {{sku: "{{{{sku}}}}", qty: "{{{{qty}}}}", user: "{{{{email}}}}"}}
    expect_status: [201]
  - name: bad_login
    method: POST
    path: /login
    payload: {{mode: none, body: {{username: u, password: wrong}}}}
    expect_status: [401]
checks:
  - {{type: db, name: orders_db, url: "sqlite:///{db}", query: SELECT COUNT(*) FROM orders, expect: {{mode: delta, op: "==", value: "@success:create_order"}}}}
  - {{type: redis, name: orders_redis, url: "redis://127.0.0.1:6399/0", command: GET orders:count, expect: {{mode: delta, op: "==", value: "@success:create_order"}}}}
  - {{type: redis, name: mem, url: "redis://127.0.0.1:6399/0", command: INFO memory, field: used_memory}}
"""


def _via():
    import json

    return json.load(urllib.request.urlopen("http://127.0.0.1:9101/_debug/via", timeout=5))


def _run(tmp_path, db, mode):
    mgr = RunManager(tmp_path / "runs")
    s = parse_scenario(scenario_text(db, mode))
    run_id = mgr.start(s, users=10, spawn_rate=10, duration="6s", settle_seconds=1)
    return mgr.wait(run_id, timeout=60)


def test_direct_run_db_and_redis_consistent(stack, tmp_path):
    before = _via()
    meta = _run(tmp_path, stack["db"], "none")
    assert meta["status"] == "finished", meta.get("error")
    total = meta["summary"]["total"]
    assert total["requests"] > 50 and total["failures"] == 0
    ev = {e["name"]: e for e in meta["checks"]["evaluation"]}
    assert ev["orders_db"]["passed"] is True, ev["orders_db"]
    assert ev["orders_redis"]["passed"] is True, ev["orders_redis"]
    assert meta["checks"]["after"]["mem"]["value"] > 0
    after = _via()
    assert after["proxy"] == before["proxy"] and after["direct"] > before["direct"]  # benar-benar tanpa proxy


def test_mixed_run_splits_stats_and_hits_proxy(stack, tmp_path):
    before = _via()
    meta = _run(tmp_path, stack["db"], "mixed")
    assert meta["status"] == "finished", meta.get("error")
    names = {e["name"] for e in meta["summary"]["entries"]}
    assert "create_order [direct]" in names and "create_order [proxy]" in names
    assert meta["summary"]["total"]["failures"] == 0
    after = _via()
    assert after["proxy"] > before["proxy"] and after["direct"] > before["direct"]
    assert all(e["passed"] for e in meta["checks"]["evaluation"] if e["passed"] is not None)


def test_proxy_down_is_reported_as_failures(stack, tmp_path):
    mgr = RunManager(tmp_path / "runs")
    text = scenario_text(stack["db"], "proxy").replace("9102", "9")  # proxy mati
    run_id = mgr.start(parse_scenario(text), users=3, spawn_rate=3, duration="3s", settle_seconds=0)
    meta = mgr.wait(run_id, timeout=60)
    assert meta["summary"]["total"]["failures"] == meta["summary"]["total"]["requests"] > 0
