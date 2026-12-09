import json

import pytest
from fastapi.testclient import TestClient

from stresstest import connections
from stresstest.app import app
from stresstest.checks import evaluate_slo
from stresstest.config import Thresholds, parse_scenario
from stresstest.connections import Connection, ConnectionStore, StoreError, build_url, public
from stresstest.runner import RunManager
from tests.test_e2e import stack  # noqa: F401  (fixture: redis + mock API + proxy)


@pytest.fixture
def store(tmp_path):
    connections.configure(tmp_path / "connections.json")
    yield connections.get_store()
    connections.configure(None)


def test_build_url_variants():
    pg = Connection(name="a", type="db", engine="postgresql", host="db.local", database="app", username="u", password="p@ss/word")
    assert build_url(pg) == "postgresql+psycopg2://u:p%40ss%2Fword@db.local:5432/app"
    my = Connection(name="b", type="db", engine="mysql", host="h", port=3307, database="d", username="u", password="x")
    assert build_url(my).startswith("mysql+pymysql://u:x@h:3307/d")
    rd = Connection(name="c", type="redis", host="r", password="s3", database="2", tls=True)
    assert build_url(rd) == "rediss://:s3@r:6379/2"
    assert build_url(Connection(name="d", type="db", engine="sqlite", database="/tmp/x.db")) == "sqlite:////tmp/x.db"


def test_connection_validation():
    with pytest.raises(ValueError):
        Connection(name="x", type="db", engine="postgresql", host="h", database="")
    with pytest.raises(ValueError):
        Connection(name="bad name!", type="redis")
    with pytest.raises(ValueError):
        Connection(name="x", type="redis", database="abc")


def test_store_keeps_password_when_blank_and_hides_it(store, monkeypatch):
    store.save(Connection(name="main", type="db", engine="postgresql", host="h", database="d", username="u", password="rahasia"))
    store.save(Connection(name="main", type="db", engine="postgresql", host="h2", database="d", username="u"))  # password kosong
    c = store.get("main")
    assert c.host == "h2" and c.password == "rahasia"
    assert "password" not in public(c) and public(c)["has_password"] is True
    assert oct(store.path.stat().st_mode & 0o777) == "0o600"
    monkeypatch.setenv("PW_ENV", "dari-env")
    store.save(Connection(name="envc", type="redis", password_env="PW_ENV"))
    assert ":dari-env@" in build_url(store.get("envc"))
    monkeypatch.delenv("PW_ENV")
    with pytest.raises(StoreError):
        build_url(store.get("envc"))
    with pytest.raises(StoreError, match="bertipe"):
        store.url_for("main", "redis")


def test_connection_api_never_returns_password_and_tests_sqlite(store, tmp_path):
    c = TestClient(app)
    db = tmp_path / "t.db"
    r = c.put("/api/connections/lite", json={"type": "db", "engine": "sqlite", "database": str(db), "password": "x"})
    assert r.status_code == 200
    listed = c.get("/api/connections").json()
    assert listed[0]["name"] == "lite" and "password" not in listed[0] and listed[0]["has_password"] is True
    t = c.post("/api/connections/test", json={"conn": {"name": "lite", "type": "db", "engine": "sqlite", "database": str(db)}}).json()
    assert t["ok"] is True and "SQLite" not in t.get("error", "") and t["server"]
    bad = c.post("/api/connections/test", json={"conn": {"name": "x", "type": "redis", "host": "127.0.0.1", "port": 1}}).json()
    assert bad["ok"] is False
    assert c.put("/api/connections/x", json={"type": "db", "engine": "postgresql", "host": "h"}).status_code == 400
    assert c.delete("/api/connections/lite").status_code == 200 and c.delete("/api/connections/lite").status_code == 404


def test_check_needs_exactly_one_target():
    base = "host: http://x.test\nendpoints: [{name: a, path: /a}]\nchecks:\n  - {type: redis, name: r, command: PING%s}\n"
    with pytest.raises(Exception, match="salah satu"):
        parse_scenario(base % "")
    with pytest.raises(Exception, match="salah satu"):
        parse_scenario(base % ", url: redis://h, connection: c")
    assert parse_scenario(base % ", connection: c").checks[0].connection == "c"


def test_slo_evaluation():
    total = {"requests": 100, "failures": 3, "p95": 400, "avg": 120}
    res = evaluate_slo(Thresholds(max_fail_pct=2, max_p95_ms=500), total)
    assert [r["passed"] for r in res] == [False, True]
    assert evaluate_slo(Thresholds(), total) == []


def test_form_roundtrip_parse_and_dump():
    c = TestClient(app)
    text = c.get("/api/example").text
    data = c.post("/api/scenario/parse", json={"scenario": text}).json()
    dumped = c.post("/api/scenario/dump", json={"data": data}).text
    assert parse_scenario(dumped).model_dump() == parse_scenario(text).model_dump()  # YAML kunci aman (tanpa on/off ambigu)


def test_throttle_detection_slo_and_connection_checks(stack, store, tmp_path):  # noqa: F811
    store.save(Connection(name="redis_e2e", type="redis", host="127.0.0.1", port=6399))
    store.save(Connection(name="db_e2e", type="db", engine="sqlite", database=str(stack["db"])))
    s = parse_scenario(f"""
name: quota
host: http://127.0.0.1:9101
wait_min: 0.05
wait_max: 0.1
thresholds: {{max_fail_pct: 1, max_p95_ms: 100000}}
endpoints:
  - {{name: quota_probe, path: /limited, weight: 4, throttle_status: [429]}}
  - name: create_order
    method: POST
    path: /orders
    payload: {{mode: none, body: {{sku: S, qty: 1, user: u}}}}
    expect_status: [201]
checks:
  - {{type: db, name: orders_db, connection: db_e2e, query: SELECT COUNT(*) FROM orders, expect: {{mode: delta, op: "==", value: "@success:create_order"}}}}
  - {{type: redis, name: orders_redis, connection: redis_e2e, command: GET orders:count, expect: {{mode: delta, op: "==", value: "@success:create_order"}}}}
""")
    mgr = RunManager(tmp_path / "runs")
    meta = mgr.wait(mgr.start(s, users=5, spawn_rate=5, duration="5s", settle_seconds=1), timeout=60)
    assert meta["status"] == "finished", meta.get("error")
    probe = next(e for e in meta["summary"]["entries"] if e["name"] == "quota_probe")
    assert probe["throttled"] > 0 and probe["failures"] == 0           # 429 bukan error
    assert 10 <= probe["first_throttle_after"] <= 20                    # kuota mock = 20 request
    assert probe["retry_after"] == "5"
    assert all(r["passed"] for r in meta["slo"]) and len(meta["slo"]) == 2
    assert all(e["passed"] for e in meta["checks"]["evaluation"]), meta["checks"]["evaluation"]
    assert "secret" not in json.dumps(meta)
