"""Extract nilai respons antar endpoint, SLO per endpoint, dan uji cepat 1 endpoint (form / cURL)."""
import pytest
from fastapi import HTTPException

from stresstest import app as app_mod
from stresstest.checks import evaluate_endpoint_slo
from stresstest.config import ScenarioError, parse_scenario
from stresstest.quick import CurlError, QuickSpec, build_scenario, parse_curl
from stresstest.runner import RunManager
from stresstest.runtime import extract_values, missing_vars
from tests.test_e2e import stack  # noqa: F401

BASE = "host: http://x.test\nendpoints:\n"


class _Resp:
    def __init__(self, body=None, headers=None, cookies=None):
        self._body, self.headers, self.cookies = body, headers or {}, cookies or {}

    def json(self):
        if self._body is None:
            raise ValueError("bukan json")
        return self._body


# ---------- extract ----------
def test_extract_variable_can_be_used_by_other_endpoint():
    s = parse_scenario(BASE + """  - {name: create, method: POST, path: /orders, extract: {order_id: data.id}}
  - {name: get, path: "/orders/{{order_id}}"}
""")
    assert s.endpoints[1].used_vars() == {"order_id"}


@pytest.mark.parametrize("eps, msg", [
    ("  - {name: get, path: '/orders/{{order_id}}'}\n", "tidak didefinisikan"),
    ("  - {name: a, path: /a, extract: {uuid: data.id}}\n", "tidak valid"),
    ("  - {name: a, path: /a, extract: {'1x': data.id}}\n", "tidak valid"),
    ("  - {name: a, path: /a, extract: {x: 'header:'}}\n", "sumber extract"),
    ("  - {name: a, path: /a, extract: {sku: data.id}, payload: {mode: items, items: [{sku: A}]}}\n", "sudah dipakai di payload"),
])
def test_extract_validation(eps, msg):
    with pytest.raises(ScenarioError, match=msg):
        parse_scenario(BASE + eps)


def test_extract_values_sources_and_failures():
    ep = parse_scenario(BASE + "  - {name: a, path: /a, extract: {oid: data.items.0.id, rid: 'header:X-Req', sid: 'cookie:sid'}}\n").endpoints[0]
    vals, problem = extract_values(ep, _Resp({"data": {"items": [{"id": 7}]}}, {"X-Req": "r1"}, {"sid": "s1"}))
    assert problem is None and vals == {"oid": 7, "rid": "r1", "sid": "s1"}
    _, problem = extract_values(ep, _Resp({"data": {"items": []}}, {"X-Req": "r1"}, {"sid": "s1"}))
    assert problem.startswith("extract oid")
    _, problem = extract_values(ep, _Resp(None))
    assert "bukan JSON" in problem
    assert missing_vars(["oid", "rid"], {"oid": 1}) == ["rid"]


# ---------- SLO per endpoint ----------
def test_endpoint_slo_merges_routes_and_flags_missing():
    s = parse_scenario(BASE + """  - {name: fast, path: /f, slo: {max_p95_ms: 100, max_fail_pct: 1}}
  - {name: slow, path: /s, slo: {max_avg_ms: 50}}
  - {name: never, path: /n, slo: {max_p95_ms: 100}}
  - {name: free, path: /x}
""")
    entries = [{"name": "fast [direct]", "requests": 90, "failures": 0, "p95": 80, "avg": 40},
               {"name": "fast [proxy]", "requests": 10, "failures": 2, "p95": 150, "avg": 90},
               {"name": "slow", "requests": 10, "failures": 0, "p95": 70, "avg": 60}]
    res = {r["name"]: r for r in evaluate_endpoint_slo(s.endpoints, entries)}
    assert res["SLO fast: p95 ≤ 100.0 ms"]["passed"] is False  # p95 terburuk antar rute: 150
    assert res["SLO fast: gagal ≤ 1.0%"]["passed"] is False and "2.0%" in res["SLO fast: gagal ≤ 1.0%"]["detail"]
    assert res["SLO slow: rata-rata ≤ 50.0 ms"]["passed"] is False
    assert res["SLO never: p95 ≤ 100.0 ms"] == {"name": "SLO never: p95 ≤ 100.0 ms", "passed": False,
                                                "detail": "tidak ada request ke endpoint ini"}
    assert not any(n.startswith("SLO free") for n in res)


# ---------- uji cepat ----------
def test_parse_curl_browser_copy():
    c = parse_curl("""curl 'https://api.test/order?x=1' \\
  -H 'Content-Type: application/json' -H 'Authorization: Bearer abc' -H 'Content-Length: 9' \\
  -H 'Cookie: sid=1; t=2' --data-raw '{"qty":1}' --compressed -k""")
    assert c["method"] == "POST" and c["url"] == "https://api.test/order?x=1" and c["body_type"] == "json"
    assert c["headers"] == {"Content-Type": "application/json", "Authorization": "Bearer abc"}
    assert c["cookies"] == {"sid": "1", "t": "2"} and c["verify_tls"] is False


def test_parse_curl_variants():
    assert parse_curl("curl https://a.test/x")["method"] == "GET"
    raw = parse_curl("curl https://a.test/x -H 'Content-Type: text/plain' -d halo")
    assert (raw["method"], raw["body_type"], raw["body"]) == ("POST", "raw", "halo")
    form = parse_curl("curl -X PUT https://a.test/x -d 'a=1&b=2' -u user:pw")
    assert form["method"] == "PUT" and form["body_type"] == "form" and '"a": "1"' in form["body"]
    assert form["headers"]["Authorization"] == "Basic dXNlcjpwdw=="
    win = parse_curl('curl "https://a.test/x" ^\n  --json "{\\"a\\":1}"')
    assert win["method"] == "POST" and win["body_type"] == "json"
    for bad in ("wget https://a.test", "curl -H 'A: b'", "curl 'https://a.test"):
        with pytest.raises(CurlError):
            parse_curl(bad)


def test_build_quick_scenario():
    s = build_scenario(QuickSpec(method="POST", url="https://api.test/v1/order/stresstest?debug=1", body='{"q": "{{rand_int:1:3}}"}',
                                 proxy="http://10.0.0.1:3128", expect_status=[200], max_p95_ms=500))
    ep = s.endpoints[0]
    assert s.host == "https://api.test" and ep.path == "/v1/order/stresstest?debug=1" and ep.name == "post_stresstest"
    assert s.proxy.mode == "proxy" and s.proxy.urls == ["http://10.0.0.1:3128"] and s.thresholds.max_p95_ms == 500
    assert ep.payload.body == {"q": "{{rand_int:1:3}}"} and ep.expect_status == [200]
    with pytest.raises(ScenarioError, match="body harus JSON"):
        build_scenario(QuickSpec(method="POST", url="https://api.test/x", body="{rusak"))
    with pytest.raises(ValueError, match="URL harus lengkap"):
        QuickSpec(url="api.test/x")


def test_quick_api_errors_are_400():
    with pytest.raises(HTTPException) as exc:
        app_mod.quick_curl(app_mod.CurlIn(curl="bukan curl"))
    assert exc.value.status_code == 400
    with pytest.raises(HTTPException) as exc:
        app_mod.quick_yaml(QuickSpec(url="https://a.test/x", body="{", body_type="json"))
    assert exc.value.status_code == 400
    assert "name: uji_cepat" in app_mod.quick_yaml(QuickSpec(url="https://a.test/x"))


# ---------- end-to-end ----------
def test_sequence_flow_with_extract_end_to_end(stack, tmp_path):  # noqa: F811
    s = parse_scenario("""
host: http://127.0.0.1:9101
flow: sequence
wait_min: 0.05
wait_max: 0.1
endpoints:
  - name: create
    method: POST
    path: /orders
    payload: {body: {sku: "S-{{seq}}", qty: 1, user: u}}
    extract: {order_id: id}
    slo: {max_fail_pct: 0}
  - {name: get, path: "/orders/{{order_id}}", expect_json: {qty: 1}, slo: {max_fail_pct: 0}}
  - {name: broken, path: /health, extract: {nope: data.tidak_ada}}
  - {name: needs_nope, path: "/items?category={{nope}}"}
""")
    m = RunManager(tmp_path / "runs")
    meta = m.wait(m.start(s, users=3, spawn_rate=3, duration="4s", run_checks_enabled=False), timeout=60)
    assert meta["status"] == "finished", meta.get("error")
    rows = {e["name"]: e for e in meta["summary"]["entries"]}
    assert rows["create"]["requests"] > 0 and rows["create"]["failures"] == 0
    assert rows["get"]["requests"] > 0 and rows["get"]["failures"] == 0  # id hasil extract valid (bukan 404)
    assert rows["broken"]["failures"] == rows["broken"]["requests"] > 0
    assert rows["needs_nope"]["failures"] == rows["needs_nope"]["requests"] > 0  # tidak dikirim, dicatat gagal
    errs = " ".join(e["error"] for e in meta["summary"]["errors"])
    assert "extract nope" in errs and "variabel ['nope'] belum ada" in errs
    slo = {r["name"]: r["passed"] for r in meta["slo"]}
    assert slo == {"SLO create: gagal ≤ 0.0%": True, "SLO get: gagal ≤ 0.0%": True}


def test_quick_run_end_to_end(stack, tmp_path, monkeypatch):  # noqa: F811
    m = RunManager(tmp_path / "runs")
    monkeypatch.setattr(app_mod, "manager", m)
    spec = parse_curl("curl 'http://127.0.0.1:9101/items?category=x' -H 'Accept: application/json'")
    rid = app_mod.start_quick_run(app_mod.QuickRunIn(spec=QuickSpec(**spec, expect_status=[200]), users=2, spawn_rate=2,
                                                     duration="3s"))["id"]
    meta = m.wait(rid, timeout=60)
    assert meta["status"] == "finished" and meta["name"] == "uji_cepat"
    row = meta["summary"]["entries"][0]
    assert row["name"] == "get_items" and row["requests"] > 0 and row["failures"] == 0


def test_endpoints_with_different_config_reported_separately(stack, tmp_path):  # noqa: F811
    """Endpoint dengan cookie dan endpoint GET biasa dalam satu run: cookie tidak bocor, hasil & grafik per endpoint."""
    s = parse_scenario("""
host: http://127.0.0.1:9101
wait_min: 0.05
wait_max: 0.1
endpoints:
  - name: profil_cookie
    path: /profile
    cookies: {sid: sess-budi, region: jkt}
    expect_json: {user: budi, region: jkt}
  - {name: profil_tanpa_cookie, path: /profile, expect_status: [401]}
  - {name: katalog, path: /items, query: {category: buku}, expect_json: {data.category: buku}, weight: 2}
""")
    m = RunManager(tmp_path / "runs")
    meta = m.wait(m.start(s, users=3, spawn_rate=3, duration="4s", run_checks_enabled=False), timeout=60)
    assert meta["status"] == "finished", meta.get("error")
    rows = {e["name"]: e for e in meta["summary"]["entries"]}
    assert set(rows) == {"profil_cookie", "profil_tanpa_cookie", "katalog"}
    assert all(r["requests"] > 0 and r["failures"] == 0 for r in rows.values()), rows
    eps = set().union(*(p.get("eps", {}) for p in meta["summary"]["series"]))
    assert eps == {"GET profil_cookie", "GET profil_tanpa_cookie", "GET katalog"}


def test_env_expanded_in_headers_path_query_and_body(monkeypatch):
    from stresstest.runtime import build_login_request, build_request
    monkeypatch.setenv("API_TOKEN", "rahasia")
    monkeypatch.setenv("NIK_PREFIX", "3275")
    s = parse_scenario("""
host: http://x.test
headers: {Authorization: "Bearer ${API_TOKEN}"}
auth:
  type: login
  login: {path: /login, headers: {X-Key: "${API_TOKEN}"}, body: {u: "${NIK_PREFIX}"}}
endpoints:
  - name: a
    path: /p/${NIK_PREFIX}
    query: {k: "${NIK_PREFIX}"}
    payload: {body: {nik: "${NIK_PREFIX}{{seq}}", n: 1}}
""")
    path, kw = build_request(s, s.endpoints[0], {})
    assert path == "/p/3275" and kw["params"] == {"k": "3275"} and kw["headers"]["Authorization"] == "Bearer rahasia"
    assert kw["json"]["nik"].startswith("3275") and kw["json"]["n"] == 1
    lpath, lkw = build_login_request(s, {})
    assert lkw["headers"]["X-Key"] == "rahasia" and lkw["json"] == {"u": "3275"}


def test_missing_env_reported_before_run(monkeypatch):
    from stresstest.config import missing_env
    monkeypatch.delenv("TIDAK_ADA_X", raising=False)
    s = parse_scenario("host: http://x.test\nendpoints:\n  - {name: a, path: /a, headers: {T: '${TIDAK_ADA_X}'}}\n")
    assert missing_env(s) == ["TIDAK_ADA_X"]
    s2 = parse_scenario("host: http://x.test\nendpoints:\n  - {name: a, path: /a}\nchecks:\n"
                        "  - {type: redis, name: q, url: 'redis://x', command: 'GET ${TIDAK_ADA_X}'}\n")
    assert missing_env(s2) == ["TIDAK_ADA_X"] and missing_env(s2, include_checks=False) == []
