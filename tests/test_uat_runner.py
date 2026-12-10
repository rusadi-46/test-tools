"""Runner + action registry dengan Chrome sungguhan terhadap situs fixture lokal."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error as PwError
from playwright.sync_api import sync_playwright

from stresstest.app import app
from uat import runner, store
from uat.actions import REGISTRY, ActionError, Session, locate, resolve_url, url_pattern
from uat.catalog import ACTIONS
from uat.importer import Case, SheetResult, Step

PAGES = {
    "/": '<title>Beranda</title><h1>Homepage</h1><a href="/services">Layanan</a>'
         '<img src="/ok.png" alt="x"><script>console.error("boom")</script>',
    "/services": '<title>Layanan</title><h1>Halaman Layanan</h1><button id="m" onclick="'
                 "document.getElementById('dlg').hidden=false\">Buka Modal</button>"
                 '<div id="dlg" role="dialog" hidden>Isi modal <button aria-label="Close" onclick="'
                 "document.getElementById('dlg').hidden=true\">x</button></div>"
                 '<form onsubmit="event.preventDefault();document.title=\'terkirim\'">'
                 '<label>Nama <input name="n" required></label><button type="submit">Kirim</button></form>',
}


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ok.png":
            self.send_response(404); self.end_headers(); return
        body = PAGES.get(self.path.split("?")[0])
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
        self.wfile.write((body or "tidak ada").encode())

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        try:
            b = runner.launch(pw, runner.RunConfig())
        except PwError as exc:
            pytest.skip(f"browser tidak tersedia: {exc}")
        yield b
        b.close()


def _case(code, steps):
    return {"id": "c-" + code, "code": code, "name": code, "steps": [
        {"id": f"s{code}{i}", "order": i, "action": a, "target": t, "value": v, "description": ""} for i, (a, t, v) in enumerate(steps, 1)]}


def _run(browser, tmp_path, site, steps, **cfg):
    return runner.run_case(browser, _case("T1", steps), runner.RunConfig(step_timeout_ms=3000, **cfg), site, tmp_path)


# ---------- unit ----------
def test_every_catalog_action_has_implementation():
    assert set(ACTIONS) <= set(REGISTRY)


def test_resolve_url_only_http_and_relative():
    assert resolve_url("http://a.test", "/x") == "http://a.test/x"
    with pytest.raises(ActionError):
        resolve_url("", "file:///etc/passwd")
    with pytest.raises(ActionError):
        resolve_url("http://a.test", "javascript:alert(1)")


def test_url_pattern_path_and_contains():
    assert url_pattern("/services").match("http://h:1/services/?a=1")
    assert not url_pattern("/services").match("http://h:1/services-lain")
    assert url_pattern("/").match("http://h:1/")
    assert url_pattern("example.com").search("https://example.com/x")


def test_locate_rejects_bad_role(browser):
    page = browser.new_page()
    with pytest.raises(ActionError):
        locate(page, "role=button[name")
    with pytest.raises(ActionError):
        locate(page, "  ")
    page.close()


def test_upload_confined_to_dir(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    from uat.actions import _safe_upload
    s = Session(page=None, upload_dir=tmp_path)
    assert _safe_upload(s, "a.txt").endswith("a.txt")
    with pytest.raises(ActionError):
        _safe_upload(s, "../../etc/passwd")


# ---------- browser nyata ----------
def test_full_flow_passes(browser, tmp_path, site):
    res, ev = _run(browser, tmp_path, site, [
        ("buka", "", "/"), ("cek_title", "", "Beranda"), ("cek_status_http", "", "200"), ("cek_url", "", "/"),
        ("klik", "teks=Layanan", ""), ("cek_url", "", "/services"), ("cek_teks", "", "Halaman Layanan"),
        ("klik", "role=button[name=Buka Modal]", ""), ("cek_visible", "css=#dlg", ""), ("close_modal", "", ""),
        ("cek_hidden", "css=#dlg", ""), ("validasi_form", "", "invalid"),
        ("isi_form", "", '{"label=Nama": "Budi"}'), ("validasi_form", "", "valid"),
        ("submit_form", "", ""), ("cek_title", "", "terkirim"), ("screenshot", "", ""),
    ])
    assert res["status"] == runner.PASSED, [r for r in res["steps"] if r["status"] != "PASSED"]
    assert (tmp_path / [e for e in ev if e["kind"] == "screenshot"][0]["path"]).is_file()


def test_step_frames_saved_by_default_and_can_be_disabled(browser, tmp_path, site):
    events = []
    runner.run_case(browser, _case("T1", [("buka", "", "/"), ("cek_title", "", "Beranda")]), runner.RunConfig(step_timeout_ms=3000),
                    site, tmp_path, on_event=events.append)
    ends = [e for e in events if e["type"] == "step_end"]
    assert [e["frame"] for e in ends] == ["frames/T1-001.jpg", "frames/T1-002.jpg"]
    assert all((tmp_path / e["frame"]).stat().st_size > 0 for e in ends)
    assert ends[0]["title"] == "Beranda" and ends[0]["url"].startswith(site)

    off = tmp_path / "off"
    off.mkdir()
    events.clear()
    runner.run_case(browser, _case("T1", [("buka", "", "/")]), runner.RunConfig(step_timeout_ms=3000, step_frames=False), site, off, on_event=events.append)
    assert [e["frame"] for e in events if e["type"] == "step_end"] == [None]
    assert not (off / "frames").exists()


def test_video_recorded_only_when_enabled(browser, tmp_path, site):
    res, ev = _run(browser, tmp_path, site, [("buka", "", "/"), ("cek_title", "", "Beranda")], video=True)
    vids = [e for e in ev if e["kind"] == "video"]
    assert res["status"] == runner.PASSED and [v["path"] for v in vids] == ["videos/T1.webm"]
    assert (tmp_path / vids[0]["path"]).stat().st_size > 0
    assert not (tmp_path / "videos" / "_tmp").exists()  # folder sementara dibersihkan

    off = tmp_path / "off"
    off.mkdir()
    _, ev2 = runner.run_case(browser, _case("T1", [("buka", "", "/")]), runner.RunConfig(step_timeout_ms=3000), site, off)
    assert not any(e["kind"] == "video" for e in ev2) and not (off / "videos").exists()


def test_failure_stops_case_keeps_evidence(browser, tmp_path, site):
    (tmp_path / "screenshots").mkdir()
    res, ev = _run(browser, tmp_path, site, [("buka", "", "/"), ("cek_teks", "", "Tidak Ada Teks Ini"), ("klik", "teks=Layanan", "")])
    assert res["status"] == runner.FAILED
    assert [s["status"] for s in res["steps"]] == ["PASSED", "FAILED", "SKIPPED"]
    assert res["steps"][1]["error"] and "dilewati" in res["steps"][2]["error"]
    assert any(e["kind"] == "screenshot" and e["note"] == "FAILED" for e in ev)
    assert any(e["kind"] == "console" and "boom" in e["note"] for e in ev)  # error console tercatat
    assert any(e["kind"] == "network" and "ok.png" in e["note"] for e in ev)  # HTTP 404 tercatat


def test_unimplemented_step_gives_skipped_case(browser, tmp_path, site):
    res, _ = _run(browser, tmp_path, site, [("", "", ""), ("aksi_ngawur", "", "")])
    assert res["status"] == runner.SKIPPED and all(s["status"] == "SKIPPED" for s in res["steps"])


def test_console_image_and_responsive_checks_detect_problems(browser, tmp_path, site):
    (tmp_path / "screenshots").mkdir()
    for step in [("cek_console", "", ""), ("cek_gambar", "", "")]:
        res, _ = _run(browser, tmp_path, site, [("buka", "", "/"), step])
        assert res["status"] == runner.FAILED, step
    res, _ = _run(browser, tmp_path, site, [("buka", "", "/services"), ("cek_responsive", "", "375x800,1024x768")])
    assert res["status"] == runner.PASSED


def test_file_scheme_blocked(browser, tmp_path, site):
    (tmp_path / "screenshots").mkdir()
    res, _ = _run(browser, tmp_path, site, [("buka", "", "file:///etc/passwd")])
    assert res["status"] == runner.FAILED and "http/https" in res["steps"][0]["error"]


# ---------- penyimpanan + API ----------
@pytest.fixture
def client(tmp_path, monkeypatch):
    store.reset_engine(f"sqlite:///{tmp_path / 'uat.db'}")
    monkeypatch.setattr(runner, "STORAGE", tmp_path / "storage")
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    yield TestClient(app)
    store.reset_engine()


def test_editor_api_and_run_suite_persists(client, site, browser):
    sheet = SheetResult(name="S", kind="manual", cases=[
        Case(code="A", first_row=1, steps=[Step(order=1, row=1, description="manual")])])
    store.save_import("P", site, "f.xlsx", [sheet])
    suite_id = store.list_projects()[0]["suites"][0]["id"]
    case = store.get_suite(suite_id)["cases"][0]

    bad = client.put(f"/api/uat/cases/{case['id']}/steps", json={"steps": [{"action": "klik"}, {"action": "zzz"}]})
    assert bad.status_code == 422 and len(bad.json()["detail"]["errors"]) == 2
    ok = client.put(f"/api/uat/cases/{case['id']}/steps", json={"steps": [
        {"action": "Open", "value": "/"}, {"action": "cek_teks", "value": "Homepage"}]})
    assert ok.status_code == 200
    assert [s["action"] for s in store.get_suite(suite_id)["cases"][0]["steps"]] == ["buka", "cek_teks"]
    assert client.get("/api/uat/actions").json()[0]["name"]

    out = {}
    # Playwright sync API tidak boleh jalan di thread yang event loop-nya sudah dipakai fixture; worker nyata juga thread terpisah
    t = threading.Thread(target=lambda: out.update(id=runner.run_suite(
        suite_id, runner.RunConfig(step_timeout_ms=3000, screenshots="every_step"))))
    t.start(); t.join(60)
    exec_id = out["id"]
    d = client.get(f"/api/uat/executions/{exec_id}").json()
    assert d["status"] == "finished" and d["results"][0]["status"] == "PASSED"
    assert len(d["results"][0]["steps"]) == 2 and d["evidence"]
    shot = next(e for e in d["evidence"] if e["kind"] == "screenshot")
    assert (runner.STORAGE / "projects" / store.get_suite(suite_id)["project_id"] / "executions" / exec_id / shot["path"]).is_file()


# ---------- proxy & cookies ----------
def test_resolve_network_cookies_proxy_env(monkeypatch):
    monkeypatch.setenv("UAT_SESS", "abc123")
    monkeypatch.setenv("UAT_PXPASS", "rahasia")
    net = {"proxy": {"server": "http://px:3128", "username": "u", "password": "${env:UAT_PXPASS}"},
           "cookies": [{"name": "sid", "value": "${env:UAT_SESS}"}]}
    proxy, cookies = runner.resolve_network(net, "https://staging.test/app")
    assert proxy == {"server": "http://px:3128", "username": "u", "password": "rahasia"}
    assert cookies == [{"name": "sid", "value": "abc123", "url": "https://staging.test"}]


def test_resolve_network_empty_and_errors(monkeypatch):
    assert runner.resolve_network({}, "") == (None, [])
    with pytest.raises(ActionError):
        runner.resolve_network({"cookies": [{"name": "a", "value": "b"}]}, "")  # tanpa URL dasar
    with pytest.raises(ActionError):
        runner.resolve_network({"cookies": [{"name": "a", "value": "${env:SECRET_LAIN}"}]}, "http://x.test")  # bukan UAT_


def test_cookie_is_sent_to_site(browser, tmp_path, site):
    seen = []

    class C(H):
        def do_GET(self):
            seen.append(self.headers.get("Cookie", ""))
            super().do_GET()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), C)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        _, cookies = runner.resolve_network({"cookies": [{"name": "sid", "value": "xyz"}]}, url)
        res, _ = runner.run_case(browser, _case("C1", [("buka", "", "/")]), runner.RunConfig(step_timeout_ms=3000),
                                 url, tmp_path, cookies=cookies)
    finally:
        srv.shutdown()
    assert res["status"] == "passed" or res["status"] == "PASSED"
    assert any("sid=xyz" in c for c in seen)
