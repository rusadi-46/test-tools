"""FastHttpUser (client default scenario) dan mode multi-proses Locust."""
import sqlite3
from http.cookiejar import Cookie, CookieJar

import pytest

from stresstest import runner as runner_mod
from stresstest.config import parse_scenario
from stresstest.payloads import PayloadSource, shard_seq
from stresstest.runner import RunManager, resolve_processes
from stresstest.runtime import proxy_parts, response_cookies, to_fast_kwargs
from tests.test_e2e import stack  # noqa: F401


def _jar(**cookies):
    jar = CookieJar()
    for k, v in cookies.items():
        jar.set_cookie(Cookie(0, k, v, None, False, "x.test", True, False, "/", True, False, None, False, None, None, {}))
    return jar


def test_to_fast_kwargs_merges_session_cookies_and_pops_timeout():
    kw, timeout = to_fast_kwargs({"headers": {"A": "1"}, "timeout": 5, "cookies": {"region": "jkt", "sid": "baru"}},
                                 _jar(sid="lama", lang="id"))
    assert timeout == 5 and "cookies" not in kw and "timeout" not in kw
    assert kw["headers"] == {"A": "1", "Cookie": "sid=baru; lang=id; region=jkt"}  # cookie endpoint menimpa cookie sesi
    kw, timeout = to_fast_kwargs({"headers": {}}, _jar(sid="x"))
    assert kw == {"headers": {}} and timeout is None  # tanpa cookie eksplisit: jar yang mengirim sendiri


def test_proxy_parts():
    assert proxy_parts("http://u%40x:p%3Aw@10.0.0.1:3128") == {
        "proxy_host": "10.0.0.1", "proxy_port": 3128, "proxy_user": "u@x", "proxy_password": "p:w"}
    assert proxy_parts("http://proxy.test")["proxy_port"] == 80
    with pytest.raises(ValueError):
        proxy_parts("bukan-url")


def test_response_cookies_from_set_cookie_headers():
    class Headers:
        def getlist(self, name):
            return ["sid=abc; Path=/; HttpOnly", "region=jkt"] if name == "set-cookie" else []

    class FastResp:
        headers = Headers()

    assert response_cookies(FastResp()) == {"sid": "abc", "region": "jkt"}


def test_resolve_processes(monkeypatch):
    monkeypatch.setattr(runner_mod, "cpu_count", lambda: 4)
    assert [resolve_processes(None, u) for u in (1, 100, 101, 350, 5000)] == [1, 1, 2, 4, 4]
    assert resolve_processes(3, 10) == 3 and resolve_processes(64, 10) == 4  # dibatasi jumlah core


def test_sharding_gives_disjoint_rows_and_seq():
    s = parse_scenario("host: http://x.test\nendpoints:\n  - {name: a, path: /a, payload: {mode: items, items: [{i: 0}, {i: 1}, {i: 2}, {i: 3}]}}\n")
    a, b = PayloadSource(s.endpoints[0].payload), PayloadSource(s.endpoints[0].payload)
    a.shard(0, 2)
    b.shard(1, 2)
    assert [a.next()["i"] for _ in range(2)] == [0, 2] and [b.next()["i"] for _ in range(2)] == [1, 3]
    from stresstest import payloads
    shard_seq(1, 3)
    assert [payloads._builtin("seq") for _ in range(3)] == [2, 5, 8]
    shard_seq(0, 1)


def test_endpoint_timeout_with_fast_client(stack, tmp_path):  # noqa: F811
    s = parse_scenario("""
host: http://127.0.0.1:9101
wait_min: 0.05
wait_max: 0.1
endpoints:
  - {name: lambat, path: /slow, query: {ms: 1500}, timeout: 0.3}
  - {name: cepat, path: /health}
""")
    assert s.http_client == "fast"
    m = RunManager(tmp_path / "runs")
    meta = m.wait(m.start(s, users=2, spawn_rate=2, duration="3s", run_checks_enabled=False), timeout=60)
    rows = {e["name"]: e for e in meta["summary"]["entries"]}
    assert rows["lambat"]["failures"] == rows["lambat"]["requests"] > 0
    assert rows["lambat"]["max"] < 1000  # diputus di 0,3 dtk, bukan menunggu 1,5 dtk
    assert rows["cepat"]["failures"] == 0


def test_multi_process_run_is_aggregated_and_sharded(stack, tmp_path):  # noqa: F811
    s = parse_scenario("""
host: http://127.0.0.1:9101
wait_min: 0.02
wait_max: 0.05
auth:
  type: login
  login:
    path: /login
    body: {username: "{{username}}", password: "{{password}}"}
    token_path: token
    credentials: [{username: alice, password: secret123}, {username: bob, password: secret123}]
endpoints:
  - name: buat
    method: POST
    path: /orders
    auth: false
    payload: {body: {sku: "MP-{{seq}}", qty: 1, user: u}}
    expect_status: [201]
  - {name: kuota, path: /limited, auth: false, throttle_status: [429]}
  - {name: me, path: /me}
""")
    m = RunManager(tmp_path / "runs")
    meta = m.wait(m.start(s, users=4, spawn_rate=4, duration="5s", run_checks_enabled=False, processes=2), timeout=90)
    assert meta["status"] == "finished", meta.get("error")
    assert meta["params"]["processes"] == 2 and meta["params"]["http_client"] == "fast"
    rows = {e["name"]: e for e in meta["summary"]["entries"]}
    assert all(r["failures"] == 0 for r in rows.values()), rows
    # hitungan yang hidup di memori worker harus sampai ke master
    assert rows["kuota"]["throttled"] >= rows["kuota"]["requests"] - 20 > 0
    assert meta["summary"]["auth"]["logins"] >= 4
    # {{seq}} unik antar proses: tidak ada SKU dobel di database
    with sqlite3.connect(stack["db"]) as conn:
        skus = [r[0] for r in conn.execute("SELECT sku FROM orders WHERE sku LIKE 'MP-%'")]
    assert len(skus) == rows["buat"]["requests"] and len(set(skus)) == len(skus)
