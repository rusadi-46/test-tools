import pytest

from stresstest.config import parse_scenario
from stresstest.resources import ResourceMonitor, summarize
from stresstest.runner import RunManager
from stresstest.runtime import build_request
from tests.test_e2e import stack  # noqa: F401


def test_cookies_merge_and_render_in_request():
    s = parse_scenario("""
host: http://x.test
cookies: {region: id, consent: "1"}
endpoints:
  - {name: a, path: /a, cookies: {region: "{{r}}"}, payload: {mode: items, items: [{r: sg}]}}
""")
    _, kw = build_request(s, s.endpoints[0], {"r": "sg"})
    assert kw["cookies"] == {"region": "sg", "consent": "1"}  # cookie endpoint menimpa cookie scenario


def test_cookie_with_unknown_variable_rejected():
    with pytest.raises(Exception, match="tidak didefinisikan"):
        parse_scenario("host: http://x.test\nendpoints: [{name: a, path: /a, cookies: {k: '{{nope}}'}}]\n")


def test_session_cookie_login_and_sequence_flow(stack, tmp_path):  # noqa: F811
    s = parse_scenario("""
host: http://127.0.0.1:9101
flow: sequence
auth:
  type: login
  login:
    path: /session-login
    body: {username: "{{username}}", password: "{{password}}"}
    expect_cookie: [sid]
    credentials: [{username: alice, password: secret123}]
endpoints:
  - {name: health, path: /health, auth: false}
  - {name: profile, path: /profile, cookies: {region: id}}
  - {name: items, path: /items}
""")
    mgr = RunManager(tmp_path / "runs")
    meta = mgr.wait(mgr.start(s, users=3, spawn_rate=3, duration="5s", run_checks_enabled=False), timeout=90)
    assert meta["status"] == "finished", meta.get("error")
    ent = {e["name"]: e for e in meta["summary"]["entries"]}
    assert meta["summary"]["total"]["failures"] == 0 and ent["profile"]["requests"] > 0
    assert abs(ent["health"]["requests"] - ent["profile"]["requests"]) <= 3  # urutan: tiap user melewati semua langkah
    res = meta["resources"]
    from stresstest.report import build_html, build_markdown
    page = build_html(mgr.get(meta["id"]))
    assert "Laporan Stress Test" in page and "profile" in page and "Sumber daya mesin penguji" in page and "<svg" in page and "cdn" not in page
    assert "| profile |" in build_markdown(mgr.get(meta["id"]))
    assert res["info"]["cpu_count"] >= 1 and res["summary"]["cpu"]["max"] >= 0 and res["summary"]["proc_mem_mb"]["max"] > 0


def test_resource_warnings():
    hot = [{"cpu": 95, "mem": 50, "mem_used_mb": 1, "disk": 95, "disk_read_mbs": 0, "disk_write_mbs": 0,
            "net_tx_kbs": 0, "net_rx_kbs": 0, "proc_cpu": 90, "proc_mem_mb": 10}]
    w = summarize(hot)["warnings"]
    assert len(w) == 2 and "CPU" in w[0] and "Disk" in w[1]
    assert summarize([])["warnings"] == []
