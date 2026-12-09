import json
import urllib.request

import pytest

from stresstest.analysis import stage_report
from stresstest.config import Stage, Thresholds, parse_scenario
from stresstest.runner import RunManager
from stresstest.runtime import auth_headers, build_login_request, check_login_response, pick_credential
from tests.test_e2e import stack  # noqa: F401

BASE = "host: http://x.test\nendpoints: [{name: a, path: /a}]\n"


# ---------- shape ----------
def _shape(yaml_shape):
    return parse_scenario(BASE + "shape:\n" + "".join(f"  {l}\n" for l in yaml_shape.strip().splitlines())).shape


def test_step_expands_cumulatively():
    s = _shape("{type: step, step_users: 10, step_seconds: 30, steps: 4}")
    assert [st.users for st in s.expand()] == [10, 20, 30, 40]
    assert s.total_seconds() == 120 and s.max_users() == 40


def test_ramp_is_monotonic_and_hits_both_ends():
    users = [st.users for st in _shape("{type: ramp, from_users: 5, to_users: 100, seconds: 120}").expand()]
    assert users[0] == 5 and users[-1] == 100 and users == sorted(users)


def test_spike_and_custom_and_constant():
    sp = _shape("{type: spike, base_users: 10, spike_users: 200, base_seconds: 30, spike_seconds: 10, recover_seconds: 30}").expand()
    assert [s.users for s in sp] == [10, 200, 10]
    assert _shape("{type: custom, stages: [{duration: 5, users: 3}, {duration: 5, users: 9, spawn_rate: 2}]}").max_users() == 9
    assert _shape("{type: constant}").expand() == []


def test_shape_requires_its_fields():
    with pytest.raises(Exception, match="step_seconds"):
        _shape("{type: step, step_users: 5, steps: 2}")
    with pytest.raises(Exception, match="stages"):
        _shape("{type: custom}")


def test_stage_report_finds_breakpoint():
    stages = [Stage(duration=10, users=u) for u in (10, 20, 30)]
    series = []
    for t in range(30):
        stage = t // 10
        series.append({"t": t, "rps": 50.0, "fail": [0, 0, 5.0][stage], "p95": [100, 120, 900][stage]})
    rep = stage_report(stages, series, Thresholds())
    assert rep["breakpoint"]["stage"] == 3 and rep["breakpoint"]["users"] == 30
    assert [s["breaking"] for s in rep["stages"]] == [False, False, True]
    assert rep["stages"][0]["fail_pct"] == 0 and rep["stages"][2]["fail_pct"] == 10.0
    assert stage_report(stages, series[:20], Thresholds())["breakpoint"] is None  # tahap 3 tanpa data tidak dituduh patah
    assert stage_report(stages, series, Thresholds(max_fail_pct=50, max_p95_ms=2000))["breakpoint"] is None


# ---------- auth ----------
AUTH_YAML = """
auth:
  type: login
  login:
    path: /login
    body: {username: "{{username}}", password: "{{password}}"}
    token_path: data.token
    credentials: [{username: a, password: "${PW_TEST}"}, {username: b, password: x}]
"""


def test_auth_config_and_login_request(monkeypatch):
    monkeypatch.setenv("PW_TEST", "sekrit")
    s = parse_scenario(BASE + AUTH_YAML)
    lg = s.auth.login
    assert pick_credential(lg, 0) == {"username": "a", "password": "sekrit"}  # ${ENV} diperluas saat dipakai
    assert pick_credential(lg, 3)["username"] == "b"                           # bergiliran
    path, kw = build_login_request(s, pick_credential(lg, 0))
    assert path == "/login" and kw["json"] == {"username": "a", "password": "sekrit"}
    assert auth_headers(s.auth, "T") == {"Authorization": "Bearer T"} and auth_headers(s.auth, None) == {}


def test_auth_validation_errors():
    with pytest.raises(Exception, match="auth.login"):
        parse_scenario(BASE + "auth: {type: login}\n")
    with pytest.raises(Exception, match="credentials"):
        parse_scenario(BASE + "auth: {type: login, login: {path: /l, body: {u: '{{ghost}}'}, credentials: [{username: a}]}}\n")


def test_login_token_extraction():
    s = parse_scenario(BASE + AUTH_YAML)
    lg = s.auth.login

    class R:
        def __init__(self, code, body):
            self.status_code, self._b = code, body

        def json(self):
            return self._b

    assert check_login_response(lg, R(200, {"data": {"token": 123}})) == ("123", None)
    assert "token tidak ada" in check_login_response(lg, R(200, {}))[1]
    assert "login gagal" in check_login_response(lg, R(401, {}))[1]


# ---------- end-to-end ----------
def _json(url):
    return json.load(urllib.request.urlopen(url, timeout=5))


def test_step_shape_run_reports_stages(stack, tmp_path):  # noqa: F811
    s = parse_scenario("""
host: http://127.0.0.1:9101
wait_min: 0.05
wait_max: 0.1
shape: {type: step, step_users: 2, step_seconds: 4, steps: 3, spawn_rate: 10}
endpoints:
  - {name: health, path: /health}
""")
    mgr = RunManager(tmp_path / "runs")
    meta = mgr.wait(mgr.start(s, users=999, spawn_rate=1, duration="1s"), timeout=90)  # param run diabaikan
    assert meta["status"] == "finished", meta.get("error")
    assert meta["params"]["users"] == 6 and meta["params"]["shape"]["stages"] == 3
    series = meta["summary"]["series"]
    assert len(series) >= 10 and max(p["users"] for p in series) >= 5
    rep = meta["stage_report"]
    assert [st["users"] for st in rep["stages"]] == [2, 4, 6]
    assert all(st["rps"] for st in rep["stages"]) and meta["summary"]["total"]["failures"] == 0


def test_login_once_then_refresh_on_expired_token(stack, tmp_path):  # noqa: F811
    s = parse_scenario("""
host: http://127.0.0.1:9101
wait_min: 0.1
wait_max: 0.2
auth:
  type: login
  login:
    path: /login
    body: {username: "{{username}}", password: "{{password}}"}
    token_path: token
    credentials: [{username: alice, password: secret123}, {username: bob, password: secret123}]
endpoints:
  - {name: me, path: /me, weight: 3, expect_json: {user: "alice"}, enabled: false}
  - {name: me_any, path: /me, weight: 3}
  - {name: health, path: /health, auth: false}
""")
    mgr = RunManager(tmp_path / "runs")
    meta = mgr.wait(mgr.start(s, users=4, spawn_rate=4, duration="9s", run_checks_enabled=False), timeout=90)
    assert meta["status"] == "finished", meta.get("error")
    auth = meta["summary"]["auth"]
    assert auth["login_failures"] == 0
    assert auth["logins"] > 4                       # login awal 4 user + login ulang setelah token (TTL 2 dtk) habis
    assert auth["refreshes"] >= 1
    assert meta["summary"]["total"]["failures"] == 0  # refresh otomatis: 401 kedaluwarsa tidak terhitung error
    dbg = _json("http://127.0.0.1:9101/_debug/auth")
    assert dbg["ok"] > 0 and dbg["expired"] >= 1 and dbg["missing"] == 0  # token selalu dikirim ke endpoint auth
    names = {e["name"] for e in meta["summary"]["entries"]}
    assert "auth_login" in names and "health" in names


def test_bad_credentials_surface_as_login_failures(stack, tmp_path):  # noqa: F811
    s = parse_scenario("""
host: http://127.0.0.1:9101
wait_min: 0.1
wait_max: 0.2
auth:
  type: login
  login: {path: /login, body: {username: u, password: salah}, token_path: token}
endpoints:
  - {name: me_any, path: /me}
""")
    mgr = RunManager(tmp_path / "runs")
    meta = mgr.wait(mgr.start(s, users=2, spawn_rate=2, duration="6s", run_checks_enabled=False), timeout=90)
    assert meta["summary"]["auth"]["logins"] == 0 and meta["summary"]["auth"]["login_failures"] >= 2
    login = next(e for e in meta["summary"]["entries"] if e["name"] == "auth_login")
    assert login["failures"] == login["requests"] >= 6  # 3 percobaan per user terlihat sebagai gagal
