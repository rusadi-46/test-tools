import itertools
import json

import pytest

from stresstest import checks
from stresstest.config import PayloadConfig, ProxyConfig, ScenarioError, parse_scenario
from stresstest.payloads import MISSING, PayloadSource, get_path, render
from stresstest.runtime import build_request, check_response, pick_route

BASE = """
host: http://x.test
endpoints:
  - name: a
    path: /a
"""


def test_render_keeps_type_for_single_token_and_builtins():
    out = render({"n": "{{qty}}", "s": "id-{{qty}}", "u": "{{uuid}}", "r": "{{rand_int:5:5}}"}, {"qty": 3})
    assert out["n"] == 3 and out["s"] == "id-3" and len(out["u"]) == 36 and out["r"] == 5


def test_render_unknown_variable_raises():
    with pytest.raises(ValueError):
        render("{{nope}}", {})


def test_combine_covers_all_combinations_sequentially():
    cfg = PayloadConfig(mode="combine", variables={"a": [1, 2], "b": ["x", "y", "z"]})
    src = PayloadSource(cfg)
    seen = {tuple(sorted(src.next().items())) for _ in range(6)}
    assert src.size == 6 and len(seen) == 6


def test_combine_too_large_falls_back_to_random_sampling():
    cfg = PayloadConfig(mode="combine", variables={"a": list(range(200)), "b": list(range(200))}, max_combinations=100)
    src = PayloadSource(cfg)
    row = src.next()
    assert set(row) == {"a", "b"} and src.size == 40_000


def test_items_sequential_cycles():
    src = PayloadSource(PayloadConfig(mode="items", items=[{"v": 1}, {"v": 2}]))
    assert [src.next()["v"] for _ in range(5)] == [1, 2, 1, 2, 1]


def test_get_path():
    data = {"a": {"b": [10, {"c": 5}]}}
    assert get_path(data, "a.b.1.c") == 5 and get_path(data, "a.x") is MISSING


def test_config_rejects_unknown_variable_and_typos():
    with pytest.raises(ScenarioError, match="tidak didefinisikan"):
        parse_scenario(BASE + "    query: {q: '{{ghost}}'}\n")
    with pytest.raises(ScenarioError):
        parse_scenario(BASE + "    methd: GET\n")  # typo field ditolak


def test_config_proxy_needs_urls_and_endpoint_enabled():
    with pytest.raises(ScenarioError, match="proxy.urls"):
        parse_scenario(BASE + "proxy: {mode: proxy}\n")
    with pytest.raises(ScenarioError, match="enabled"):
        parse_scenario("host: http://x.test\nendpoints:\n  - {name: a, path: /a, enabled: false}\n")


def test_pick_route_mixed_ratio_is_exact():
    cfg = ProxyConfig(mode="mixed", ratio=0.3, urls=["http://p1", "http://p2"])
    rr = itertools.count()
    routes = [pick_route(cfg, n, cfg.urls, rr)[0] for n in range(100)]
    assert routes.count("proxy") == 30
    assert pick_route(ProxyConfig(), 0, [], rr) == ("direct", None)


def test_build_request_and_check_response():
    s = parse_scenario("""
host: http://x.test
headers: {X-Id: '{{uuid}}'}
endpoints:
  - name: o
    method: POST
    path: /o/{{id}}
    payload: {mode: items, items: [{id: 7, qty: 2}], body: {qty: '{{qty}}'}}
    expect_status: [201]
    expect_json: {data.id: 1}
""")
    ep = s.endpoints[0]
    path, kw = build_request(s, ep, {"id": 7, "qty": 2})
    assert path == "/o/7" and kw["json"] == {"qty": 2} and len(kw["headers"]["X-Id"]) == 36

    class R:
        def __init__(self, code, body):
            self.status_code, self.text, self._b = code, json.dumps(body), body

        def json(self):
            return self._b

    assert check_response(ep, R(201, {"data": {"id": 1}})) is None
    assert "status 200" in check_response(ep, R(200, {}))
    assert "tidak ada" in check_response(ep, R(201, {}))


# ---------- checks ----------
@pytest.mark.parametrize("q", ["DELETE FROM t", "SELECT 1; DROP TABLE t", "UPDATE t SET a=1", "SELECT * INTO x FROM t", "", "PRAGMA x"])
def test_sql_guard_blocks_writes(q):
    with pytest.raises(checks.CheckError):
        checks.guard_sql(q)


def test_sql_guard_allows_select_with_comment_and_semicolon():
    assert checks.guard_sql("/* x */ SELECT COUNT(*) FROM t; -- ok").startswith("SELECT")


def test_query_db_sqlite_and_readonly(tmp_path):
    import sqlite3

    db = tmp_path / "t.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t (a INTEGER)")
    c.executemany("INSERT INTO t VALUES (?)", [(1,), (2,), (3,)])
    c.commit()
    c.close()
    out = checks.query_db(f"sqlite:///{db}", "SELECT COUNT(*) AS n FROM t WHERE a >= :m", {"m": 2})
    assert out["value"] == 2 and out["columns"] == ["n"]


def test_redis_allowlist():
    with pytest.raises(checks.CheckError, match="tidak diizinkan"):
        checks.query_redis("redis://127.0.0.1:1", "FLUSHALL")
    with pytest.raises(checks.CheckError):
        checks.query_redis("redis://127.0.0.1:1", "SET a b")


def test_env_expansion_requires_variable(monkeypatch):
    from stresstest.config import ScenarioError, expand_env

    monkeypatch.setenv("DB_PASS", "pw")
    assert expand_env("x:${DB_PASS}@h") == "x:pw@h"
    monkeypatch.delenv("DB_PASS")
    with pytest.raises(ScenarioError):
        expand_env("x:${DB_PASS}@h")


def test_evaluate_delta_with_reference():
    from stresstest.config import DbCheck

    chk = DbCheck(name="c", url="sqlite://", query="select 1", expect={"mode": "delta", "op": "==", "value": "@success:create"})
    counts = checks.endpoint_counts([
        {"name": "create [direct]", "requests": 6, "failures": 1}, {"name": "create [proxy]", "requests": 5, "failures": 0}])
    assert counts["create"] == {"requests": 11, "failures": 1, "success": 10, "throttled": 0}
    ok = checks.evaluate(chk, {"value": 100}, {"value": 110}, counts)
    bad = checks.evaluate(chk, {"value": 100}, {"value": 109}, counts)
    assert ok["passed"] is True and bad["passed"] is False
