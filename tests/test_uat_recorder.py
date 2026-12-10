"""Recorder: konversi event -> step, rekaman interaksi nyata di Chrome lalu di-replay, manager, flow, dan simpan case."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from stresstest.app import app
from uat import recorder, runner, store
from uat.actions import ActionError, expand_env
from uat.recorder import Recorder
from tests.test_uat_runner import browser  # noqa: F401  (fixture Chrome)

PAGES = {
    "/form": '<title>Daftar</title><h1>Form</h1><form onsubmit="event.preventDefault();location.href=\'/done\'">'
             '<label>Nama <input name="n"></label><label>Kata sandi <input type="password" name="p"></label>'
             '<label>Kota <select name="k"><option>Jakarta</option><option>Bandung</option></select></label>'
             '<label><input type="checkbox" name="s"> Setuju</label><button type="submit">Kirim</button></form>',
    "/frames": '<title>Frame</title><button id="luar">Luar</button><iframe id="bayar" src="/inner"></iframe>'
               '<iframe name="b2" srcdoc="<button>Kembar</button>"></iframe>',
    "/inner": '<title>Dalam</title><label>Kartu <input name="kartu"></label><button>Bayar</button>'
              '<iframe title="dalam" srcdoc="<button>Terdalam</button>"></iframe>',
    # Tiruan kerangka DOM pustaka dropdown (tanpa unduh pustaka): <select> asli disembunyikan, pilihan lewat daftar buatan
    "/dd": '<title>DD</title><div id="out"></div>'
           '<label for="s2">Kota</label><select id="s2" style="position:absolute;clip:rect(0 0 0 0);width:1px;height:1px" class="select2-hidden-accessible" aria-hidden="true">'
           '<option></option><option value="jkt">Jakarta</option><option value="bdg">Bandung</option><option value="bdb">Bandung Barat</option></select>'
           '<span class="select2 select2-container"><span class="select2-selection" role="combobox" onclick="var r=document.getElementById(\'r\');r.hidden=false;r.classList.add(\'select2-container--open\');this.parentNode.classList.add(\'select2-container--open\')">Pilih</span></span>'
           '<span class="select2-container select2-dropdown" id="r" hidden><span class="select2-results"><ul class="select2-results__options">'
           '<li class="select2-results__option" role="option" onmouseup="pick(\'s2\',this)">Jakarta</li>'
           '<li class="select2-results__option" role="option" onmouseup="pick(\'s2\',this)">Bandung</li>'
           '<li class="select2-results__option" role="option" onmouseup="pick(\'s2\',this)">Bandung Barat</li></ul></span></span>'
           '<label for="ch">Jenis</label><select id="ch" style="display:none"><option value="a">Alfa</option><option value="b">Beta</option></select>'
           '<div id="ch_chosen" class="chosen-container"><a class="chosen-single">Alfa</a><ul class="chosen-results"><li class="active-result" onmouseup="pick(\'ch\',this)">Alfa</li>'
           '<li class="active-result" onmouseup="pick(\'ch\',this)">Beta</li></ul></div>'
           '<script>["s2","ch"].forEach(id=>document.getElementById(id).addEventListener("change",e=>{document.getElementById("out").textContent+=id+"="+e.target.value+";"}));function pick(id,li){const s=document.getElementById(id);const o=[...s.options].find(x=>x.text===li.textContent);s.value=o.value;s.dispatchEvent(new Event("change"));'
           'document.getElementById("r").hidden=true;document.querySelectorAll(".select2-container--open").forEach(e=>e.classList.remove("select2-container--open"));}</script>',
    "/done": "<title>Selesai</title><h1>Terima kasih</h1>",
}


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path.split("?")[0])
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
        self.wfile.write((body or "x").encode())

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def C(t, u=True):
    return {"t": t, "u": u}


# ---------- konversi event (tanpa browser) ----------
def test_ingest_builds_steps_prefers_unique_and_flags_ambiguous():
    r = Recorder(base_url="http://h", auto_assert=True)
    r.ingest({"type": "nav", "url": "http://h/"})
    r.ingest({"type": "nav", "url": "http://h/"})  # duplikat diabaikan
    r.ingest({"type": "click", "cands": [C("role=button[name=Kirim]", False), C("teks=Kirim"), C("css=#x")], "label": "Kirim"})
    r.ingest({"type": "click", "cands": [C("role=link[name=A]", False), C("css=a", False)]})
    r.ingest({"type": "nav", "url": "http://h/done?x=1"})
    s = r.snapshot()["steps"]
    assert [(x["action"], x["target"], x["value"]) for x in s] == [
        ("buka", "", "/"), ("klik", "teks=Kirim", ""), ("klik", "role=link[name=A]", ""), ("cek_url", "", "/done")]
    assert s[1]["ambiguous"] is False and s[2]["ambiguous"] is True  # tidak ada kandidat unik -> ditandai
    assert s[1]["alternatives"][0] == "role=button[name=Kirim]"  # strategi lain tersedia untuk dipilih


def test_fill_merges_same_target_and_hides_password():
    r = Recorder(base_url="http://h")
    r.ingest({"type": "nav", "url": "http://h/"})
    for v in ("a", "ab"):
        r.ingest({"type": "fill", "value": v, "cands": [C("label=Nama")], "label": "Nama"})
    r.ingest({"type": "fill", "value": "", "sensitive": True, "password": True, "cands": [C("label=Sandi")]})
    r.ingest({"type": "fill", "value": "", "sensitive": True, "password": False, "cands": [C("label=PIN")]})
    s = r.snapshot()["steps"]
    assert [(x["target"], x["value"]) for x in s[1:]] == [("label=Nama", "ab"), ("label=Sandi", "${env:UAT_PASSWORD}"), ("label=PIN", "${env:UAT_SECRET}")]


def test_snapshot_since_and_auto_assert_off():
    r = Recorder(base_url="http://h", auto_assert=False)
    r.ingest({"type": "nav", "url": "http://h/"})
    r.ingest({"type": "click", "cands": [C("css=b")]})
    r.ingest({"type": "nav", "url": "http://h/next"})
    assert [x["action"] for x in r.snapshot()["steps"]] == ["buka", "klik"]
    assert [x["seq"] for x in r.snapshot(since=1)["steps"]] == [2]
    r.ingest({"type": "fill", "value": "a", "cands": [C("label=N")]})
    last = r.snapshot()["last_seq"]
    r.ingest({"type": "fill", "value": "ab", "cands": [C("label=N")]})  # digabung, tetapi harus terlihat oleh polling berikutnya
    upd = r.snapshot(since=last)["steps"]
    assert len(upd) == 1 and upd[0]["value"] == "ab" and r.snapshot()["total"] == 3


def test_expand_env_is_restricted(monkeypatch):
    monkeypatch.setenv("UAT_PASSWORD", "rahasia")
    monkeypatch.setenv("STRESS_API_TOKEN", "jangan-bocor")
    assert expand_env("p=${env:UAT_PASSWORD}") == "p=rahasia"
    with pytest.raises(ActionError, match="tidak diizinkan"):
        expand_env("${env:STRESS_API_TOKEN}")
    monkeypatch.delenv("UAT_PASSWORD")
    with pytest.raises(ActionError, match="belum di-set"):
        expand_env("${env:UAT_PASSWORD}")


# ---------- rekam interaksi nyata, lalu replay ----------
def test_typed_value_is_recorded_without_blur(browser, site):  # noqa: F811
    """Isian terakhir sebelum perekaman dihentikan (field masih fokus) tidak boleh hilang."""
    rec = Recorder(base_url=site)
    ctx = browser.new_context()
    page = ctx.new_page()
    rec.attach(ctx, page)
    page.goto(site + "/form")
    page.get_by_label("Nama").click()
    page.keyboard.type("Siti")                      # tanpa Tab/klik lain: tidak ada event change
    deadline = time.time() + 5
    while time.time() < deadline and not any(s["action"] == "fill" for s in rec.snapshot()["steps"]):
        time.sleep(0.1)
    ctx.close()
    fills = [s for s in rec.snapshot()["steps"] if s["action"] == "fill"]
    assert [f["value"] for f in fills] == ["Siti"]


def test_interactions_inside_iframes_are_recorded_and_replay(browser, site):  # noqa: F811
    rec = Recorder(base_url=site)
    ctx = browser.new_context()
    page = ctx.new_page()
    rec.attach(ctx, page)
    page.goto(site + "/frames")
    page.get_by_role("button", name="Luar").click()
    inner = page.frame_locator("#bayar")
    inner.get_by_label("Kartu").click()
    page.keyboard.type("4111")
    inner.get_by_role("button", name="Bayar", exact=True).click()
    inner.frame_locator("iframe").get_by_role("button", name="Terdalam").click()
    page.frame_locator("[name=b2]").get_by_role("button", name="Kembar").click()
    deadline = time.time() + 5
    while time.time() < deadline and len([s for s in rec.snapshot()["steps"] if s["action"] != "buka"]) < 5:
        time.sleep(0.1)
    ctx.close()

    got = [(s["action"], s["target"], s["value"]) for s in rec.snapshot()["steps"]]
    assert ("klik", "role=button[name=Luar]", "") in got  # frame utama tidak diberi awalan
    assert ("fill", "frame=iframe#bayar >> role=textbox[name=Kartu]", "4111") in got
    assert ("klik", "frame=iframe#bayar >> role=button[name=Bayar]", "") in got
    assert ("klik", "frame=iframe#bayar >> frame=iframe[title=\"dalam\"] >> role=button[name=Terdalam]", "") in got
    assert ("klik", "frame=iframe[name=\"b2\"] >> role=button[name=Kembar]", "") in got

    import pathlib, tempfile
    case = {"id": "c", "code": "IF", "name": "iframe", "steps": [
        {"id": f"s{i}", "order": i, "action": a_, "target": t, "value": v, "description": ""}
        for i, (a_, t, v) in enumerate([x for x in got if x[0] != "cek_url"], 1)]}
    res, _ = runner.run_case(browser, case, runner.RunConfig(step_timeout_ms=4000), site, pathlib.Path(tempfile.mkdtemp()))
    assert res["status"] == runner.PASSED, [s for s in res["steps"] if s["status"] != "PASSED"]


def test_enhanced_dropdowns_recorded_as_select_with_value_and_replay(browser, site):  # noqa: F811
    """Select2/Chosen: <select> asli tersembunyi dan diubah tanpa event trusted; pilihan harus tetap jadi step select + value."""
    rec = Recorder(base_url=site)
    ctx = browser.new_context()
    page = ctx.new_page()
    rec.attach(ctx, page)
    page.goto(site + "/dd")
    page.locator(".select2-selection").click()
    page.get_by_role("option", name="Bandung", exact=True).click()
    page.locator(".chosen-results li", has_text="Beta").click()
    deadline = time.time() + 5
    while time.time() < deadline and len(rec.snapshot()["steps"]) < 3:
        time.sleep(0.1)
    ctx.close()
    got = [(s["action"], s["target"], s["value"]) for s in rec.snapshot()["steps"]]
    assert got[1:] == [("select", "label=Kota", "Bandung"), ("select", "label=Jenis", "Beta")], got  # tanpa klik pembuka/opsi mentah

    import pathlib, tempfile
    case = {"id": "c", "code": "DD", "name": "dd", "steps": [
        {"id": f"s{i}", "order": i, "action": a_, "target": t, "value": v, "description": ""}
        for i, (a_, t, v) in enumerate(got + [("cek_teks", "", "ch=b;")], 1)]}
    res, _ = runner.run_case(browser, case, runner.RunConfig(step_timeout_ms=4000), site, pathlib.Path(tempfile.mkdtemp()))
    assert res["status"] == runner.PASSED, [s for s in res["steps"] if s["status"] != "PASSED"]


def test_dropdown_recorded_by_internal_value_when_enabled_and_replays(browser, site):  # noqa: F811
    rec = Recorder(base_url=site, select_by_value=True)
    ctx = browser.new_context()
    page = ctx.new_page()
    rec.attach(ctx, page)
    page.goto(site + "/dd")
    page.locator(".select2-selection").click()
    page.get_by_role("option", name="Bandung", exact=True).click()   # Select2 tiruan: opsi Bandung bervalue internal "bdg"
    page.locator(".chosen-results li", has_text="Beta").click()      # Chosen tiruan: Beta bervalue "b"
    deadline = time.time() + 5
    while time.time() < deadline and len(rec.snapshot()["steps"]) < 3:
        time.sleep(0.1)
    ctx.close()
    got = [(s["action"], s["target"], s["value"]) for s in rec.snapshot()["steps"]]
    assert got[1:] == [("select", "label=Kota", "bdg"), ("select", "label=Jenis", "b")], got

    import pathlib, tempfile
    case = {"id": "c", "code": "DV", "name": "dv", "steps": [
        {"id": f"s{i}", "order": i, "action": a_, "target": t, "value": v, "description": ""}
        for i, (a_, t, v) in enumerate(got + [("cek_teks", "", "s2=bdg;ch=b;")], 1)]}
    res, _ = runner.run_case(browser, case, runner.RunConfig(step_timeout_ms=4000), site, pathlib.Path(tempfile.mkdtemp()))
    assert res["status"] == runner.PASSED, [s for s in res["steps"] if s["status"] != "PASSED"]


def test_record_real_interaction_then_replay_passes(browser, site, monkeypatch):  # noqa: F811
    monkeypatch.setenv("UAT_PASSWORD", "sandi-uji")
    rec = Recorder(base_url=site)
    ctx = browser.new_context()
    page = ctx.new_page()
    rec.attach(ctx, page)
    page.goto(site + "/form")
    page.get_by_label("Nama").click()
    page.keyboard.type("Budi")
    page.keyboard.press("Tab")                      # blur -> event change dikirim browser (trusted)
    page.get_by_label("Kata sandi").click()
    page.keyboard.type("sandi-uji")
    page.keyboard.press("Tab")
    page.get_by_label("Kota").focus()
    page.keyboard.press("ArrowDown")                # ganti pilihan lewat keyboard nyata
    page.get_by_label("Setuju").click()
    page.get_by_role("button", name="Kirim").click()
    page.wait_for_url("**/done")
    deadline = time.time() + 5
    while time.time() < deadline and rec.snapshot()["steps"][-1]["action"] != "cek_url":
        time.sleep(0.1)
    ctx.close()

    steps = rec.snapshot()["steps"]
    got = [(s["action"], s["target"], s["value"]) for s in steps]
    assert got[0] == ("buka", "", "/form")
    assert any(a == "fill" and v == "Budi" and t in ("label=Nama", "role=textbox[name=Nama]") for a, t, v in got)
    assert ("fill", "label=Kata sandi", "${env:UAT_PASSWORD}") in got  # password tidak pernah terekam
    assert all("sandi-uji" not in str(s) for s in steps)
    assert ("select", "role=combobox[name=Kota]", "Bandung") in got  # nama tidak tercemar teks opsi
    assert ("check", "label=Setuju", "") in got or ("check", "role=checkbox[name=Setuju]", "") in got
    assert ("klik", "role=button[name=Kirim]", "") in got  # accessible locator didahulukan dari css/xpath
    assert got[-1] == ("cek_url", "", "/done")
    assert not any(s["target"].startswith(("css=", "xpath=")) for s in steps)

    case = {"id": "c", "code": "REC", "name": "rekaman", "steps": [
        {"id": f"s{i}", "order": i, "action": a, "target": t, "value": v, "description": ""} for i, (a, t, v) in enumerate(
            got + [("cek_teks", "", "Terima kasih")], 1)]}
    b = browser
    import tempfile, pathlib
    res, _ = runner.run_case(b, case, runner.RunConfig(step_timeout_ms=4000), site, pathlib.Path(tempfile.mkdtemp()))
    assert res["status"] == runner.PASSED, [s for s in res["steps"] if s["status"] != "PASSED"]


# ---------- manager + API ----------
@pytest.fixture
def client(tmp_path, monkeypatch):
    store.reset_engine(f"sqlite:///{tmp_path / 'uat.db'}")
    monkeypatch.setattr(recorder, "manager", recorder.RecorderManager())
    monkeypatch.setattr("uat.api.recorder.manager", recorder.manager)
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    yield TestClient(app)
    store.reset_engine()


def test_manager_lifecycle_busy_and_stop(client, site):
    m = recorder.manager
    sid = m.start(site + "/form", headed=False)
    for _ in range(100):
        if m.get(sid).status == "recording":
            break
        time.sleep(0.1)
    st = client.get(f"/api/uat/recordings/{sid}").json()
    assert st["status"] == "recording" and st["steps"][0]["action"] == "buka"
    with pytest.raises(recorder.Busy):
        m.start(site + "/form", headed=False)
    assert client.post(f"/api/uat/recordings/{sid}/stop").status_code == 200
    for _ in range(100):
        if m.get(sid).status == "stopped":
            break
        time.sleep(0.1)
    assert m.get(sid).status == "stopped"


def test_start_rejects_non_http_and_unknown_id(client):
    assert client.post("/api/uat/recordings", json={"start_url": "file:///etc/passwd"}).status_code == 400
    assert client.get("/api/uat/recordings/zzz").status_code == 404


def test_launch_failure_is_reported(client, monkeypatch, site):
    monkeypatch.setattr(recorder, "launch", lambda *a: (_ for _ in ()).throw(RuntimeError("tidak ada display")))
    sid = recorder.manager.start(site + "/form")
    for _ in range(50):
        if recorder.manager.get(sid).status == "failed":
            break
        time.sleep(0.1)
    st = client.get(f"/api/uat/recordings/{sid}").json()
    assert st["status"] == "failed" and "tidak ada display" in st["error"]


def test_create_case_new_suite_existing_suite_and_conflicts(client):
    steps = [{"action": "buka", "value": "/form"}, {"action": "klik", "target": "role=button[name=Kirim]"}]
    r = client.post("/api/uat/cases", json={"project_name": "P", "base_url": "http://x", "suite_name": "Rekaman", "code": "REC-1", "name": "Form", "steps": steps})
    assert r.status_code == 200
    assert client.post("/api/uat/cases", json={"suite_id": r.json()["suite_id"], "code": "REC-1", "steps": steps}).status_code == 409
    ok = client.post("/api/uat/cases", json={"suite_id": r.json()["suite_id"], "code": "REC-2", "steps": steps})
    assert ok.status_code == 200
    d = client.get(f"/api/uat/suites/{r.json()['suite_id']}").json()
    assert [c["code"] for c in d["cases"]] == ["REC-1", "REC-2"] and d["base_url"] == "http://x"
    assert client.post("/api/uat/cases", json={"code": "X", "steps": steps}).status_code == 400
    assert client.post("/api/uat/cases", json={"suite_id": "nope", "code": "X", "steps": steps}).status_code == 404
    assert client.post("/api/uat/cases", json={"suite_id": r.json()["suite_id"], "code": "Z", "steps": [{"action": "klik"}]}).status_code == 422


def test_flows_crud_overwrite_and_validation(client):
    steps = [{"action": "buka", "value": "/login"}, {"action": "fill", "target": "label=Email", "value": "a@b.c"}]
    fid = client.post("/api/uat/flows", json={"name": "Login", "steps": steps}).json()["id"]
    assert client.post("/api/uat/flows", json={"name": "Login", "steps": steps[:1]}).json()["id"] == fid  # timpa, bukan duplikat
    fl = client.get("/api/uat/flows").json()
    assert len(fl) == 1 and len(fl[0]["steps"]) == 1
    assert client.post("/api/uat/flows", json={"name": "Bad", "steps": [{"action": "zzz"}]}).status_code == 422
    assert client.delete(f"/api/uat/flows/{fid}").status_code == 200
    assert client.delete(f"/api/uat/flows/{fid}").status_code == 404
