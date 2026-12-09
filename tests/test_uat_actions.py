"""Unit test per aksi: setiap aksi di katalog punya skenario yang harus PASSED dan skenario yang harus FAILED
(dengan pesan error yang sesuai), dijalankan di Chrome sungguhan terhadap halaman "Lab Aksi" lokal.
Tes penjaga memastikan aksi baru di katalog tidak bisa ditambahkan tanpa tes."""
import base64
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import Error as PwError
from playwright.sync_api import sync_playwright

from uat import runner
from uat.actions import REGISTRY, locate
from uat.catalog import ACTIONS

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")

LAB = """<title>Lab Aksi</title><h1>Lab Aksi</h1>
<a href="/page2">Ke Halaman Dua</a> <a href="/tab2" target="_blank">Tab Baru</a>
<button id="btn" class="tombol primer" data-target="kirim" onclick="out.textContent='diklik'">Klik Saya</button>
<div id="dbl" ondblclick="out.textContent='dobel'" style="padding:8px;border:1px solid">Klik Ganda</div>
<p id="out" data-testid="hasil">awal</p>
<label>Nama <input id="nm" placeholder="Nama lengkap"></label>
<label>Ketik <input id="ty" oninput="echo.textContent=this.value"></label><span id="echo"></span>
<label>Kota <select id="kota" onchange="out.textContent='kota:'+this.value"><option>Jakarta</option><option>Bandung</option></select></label>
<label><input type="checkbox" id="cb" onchange="out.textContent='cb:'+this.checked"> Setuju</label>
<div id="menu" onmouseover="sub.hidden=false">Menu<div id="sub" hidden>Submenu Muncul</div></div>
<input id="keys" aria-label="Kolom Tombol" onkeydown="if(event.key==='Enter')out.textContent='enter-ditekan'">
<span id="pos">top</span><script>onscroll=()=>{pos.textContent=scrollY>100?'scrolled':'top'}</script>
<input type="file" id="file" aria-label="Berkas" onchange="fname.textContent=this.files[0].name"><span id="fname"></span>
<div id="src" draggable="true">Seret</div><div id="dst" ondragover="event.preventDefault()" ondrop="event.preventDefault();this.textContent='dijatuhkan'" style="height:40px;border:1px dashed">Tujuan</div>
<button id="openm" onclick="dlg.hidden=false">Buka Modal</button><div id="dlg" role="dialog" hidden>Isi Modal <button aria-label="Close" onclick="dlg.hidden=true">x</button></div>
<img id="ok" src="/img.png" alt="gambar bagus" width="20">
<form id="f1" onsubmit="event.preventDefault();document.title='terkirim'"><input name="req" aria-label="Wajib" required><button type="submit">Kirim</button></form>
<button id="err" onclick="console.error('kesalahan-uji')">Buat Error</button>
<div style="height:2500px"></div><div id="bawah">Dasar Halaman</div>"""

PAGES = {
    "/lab": LAB,
    "/page2": "<title>Halaman Dua</title><h1>Halaman Dua</h1><a href='/lab'>kembali</a>",
    "/tab2": "<title>Tab Baru</title><h1>Isi Tab Baru</h1>",
    "/broken": "<title>Rusak</title><img src='/missing.png' alt='rusak'>",
    "/noimg": "<title>Tanpa Gambar</title><p>tidak ada gambar</p>",
    "/wide": "<title>Lebar</title><div style='width:2000px;height:20px;background:#ccc'>lebar</div>",
    "/fluid": "<title>Cair</title><p>teks yang mengalir mengikuti lebar layar</p>",
    "/status/404": "<title>Hilang</title>tidak ada",
}


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/img.png":
            self.send_response(200); self.send_header("Content-Type", "image/png"); self.end_headers(); self.wfile.write(PNG); return
        body = PAGES.get(path)
        self.send_response(404 if body is None or path.startswith("/status/404") else 200)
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


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        try:
            b = runner.launch(pw, runner.RunConfig())
        except PwError as exc:
            pytest.skip(f"browser tidak tersedia: {exc}")
        yield b
        b.close()


@pytest.fixture
def run(browser, site, tmp_path):
    """run(steps) -> (hasil case, evidence). Case otomatis dibuka di /lab kecuali steps diawali buka sendiri."""
    up = tmp_path / "uploads"
    up.mkdir()
    (up / "ktp.png").write_bytes(PNG)
    ev = tmp_path / "ev"
    (ev / "screenshots").mkdir(parents=True)
    n = [0]

    def _run(steps, lab=True):
        n[0] += 1
        steps = ([("buka", "", "/lab")] if lab else []) + list(steps)
        case = {"id": "c", "code": f"T{n[0]}", "name": "t", "steps": [
            {"id": f"s{n[0]}-{i}", "order": i, "action": a, "target": t, "value": v, "description": ""} for i, (a, t, v) in enumerate(steps, 1)]}
        cfg = runner.RunConfig(step_timeout_ms=1500, upload_dir=up, baseline_dir=tmp_path / "base")
        return runner.run_case(browser, case, cfg, site, ev)
    _run.ev = ev
    return _run


def S(a, t="", v=""):
    return (a, t, v)


# Skenario yang HARUS lulus per aksi. Setiap skenario membuktikan efek yang terlihat, bukan hanya "tidak error".
OK = {
    "buka": [[S("buka", "", "/page2"), S("cek_title", "", "Halaman Dua")],
             [S("buka", "", "http://127.0.0.1:1")][:0] + [S("cek_teks", "", "Lab Aksi")]],
    "navigate": [[S("navigate", "", "/page2"), S("cek_url", "", "/page2")]],
    "reload": [[S("klik", "css=#btn"), S("cek_teks", "css=#out", "diklik"), S("reload"), S("cek_teks", "css=#out", "awal")]],
    "back": [[S("klik", "teks=Ke Halaman Dua"), S("cek_url", "", "/page2"), S("back"), S("cek_url", "", "/lab")]],
    "forward": [[S("klik", "teks=Ke Halaman Dua"), S("back"), S("forward"), S("cek_url", "", "/page2")]],
    "klik": [[S("klik", "css=#btn"), S("cek_teks", "css=#out", "diklik")],
             [S("klik", "role=button[name=Klik Saya]"), S("cek_teks", "css=#out", "diklik")],
             [S("klik", "xpath=//button[@id='btn']"), S("cek_teks", "css=#out", "diklik")]],
    "double_click": [[S("double_click", "css=#dbl"), S("cek_teks", "css=#out", "dobel")]],
    "fill": [[S("fill", "label=Ketik", "halo dunia"), S("cek_teks", "css=#echo", "halo dunia")],
             [S("fill", "placeholder=Nama lengkap", "Budi"), S("cek_teks", "css=#out", "awal")]],
    "type": [[S("type", "css=#ty", "abc"), S("cek_teks", "css=#echo", "abc")]],
    "select": [[S("select", "label=Kota", "Bandung"), S("cek_teks", "css=#out", "kota:Bandung")]],
    "check": [[S("check", "label=Setuju"), S("cek_teks", "css=#out", "cb:true")]],
    "uncheck": [[S("check", "label=Setuju"), S("uncheck", "label=Setuju"), S("cek_teks", "css=#out", "cb:false")]],
    "hover": [[S("cek_hidden", "css=#sub"), S("hover", "css=#menu"), S("cek_visible", "css=#sub")]],
    "press": [[S("press", "css=#keys", "Enter"), S("cek_teks", "css=#out", "enter-ditekan")],
              [S("klik", "css=#keys"), S("press", "", "Enter"), S("cek_teks", "css=#out", "enter-ditekan")]],
    "scroll": [[S("scroll", "", "bottom"), S("cek_teks", "css=#pos", "scrolled"), S("scroll", "", "top"), S("cek_teks", "css=#pos", "top")],
               [S("scroll", "css=#bawah"), S("cek_teks", "css=#pos", "scrolled")],
               [S("scroll", "", "400"), S("cek_teks", "css=#pos", "scrolled")]],
    "upload_file": [[S("upload_file", "label=Berkas", "ktp.png"), S("cek_teks", "css=#fname", "ktp.png")]],
    "drag_drop": [[S("drag_drop", "css=#src", "css=#dst"), S("cek_teks", "css=#dst", "dijatuhkan")]],
    "cek_url": [[S("cek_url", "", "/lab")], [S("cek_url", "", "127.0.0.1")], [S("cek_url", "", "/lab/")]],
    "cek_teks": [[S("cek_teks", "", "Lab Aksi")], [S("cek_teks", "css=#out", "awal")]],
    "cek_element": [[S("cek_element", "css=#btn")], [S("cek_element", "css=label", "4")]],
    "cek_visible": [[S("cek_visible", "teks=Klik Saya")]],
    "cek_hidden": [[S("cek_hidden", "css=#dlg")], [S("cek_hidden", "css=#tidak-ada")]],
    "cek_title": [[S("cek_title", "", "Lab")]],
    "cek_attribute": [[S("cek_attribute", "teks=Ke Halaman Dua", "href=/page2")], [S("cek_attribute", "css=#nm", "placeholder")]],
    "cek_gambar": [[S("cek_gambar", "css=#ok")], [S("cek_gambar")]],
    "cek_status_http": [[S("cek_status_http", "", "200")], [S("buka", "", "/status/404"), S("cek_status_http", "", "404")]],
    "cek_console": [[S("cek_console")], [S("klik", "css=#err"), S("cek_console", "", "tidak-ada-teks-ini")]],
    "cek_responsive": [[S("buka", "", "/fluid"), S("cek_responsive", "", "320x600,768x1024")]],
    "cek_screenshot": [[S("cek_screenshot", "css=#btn", "tombol")]],  # pertama: baseline dibuat; detail di test_visual_*
    "isi_form": [[S("isi_form", "", '{"label=Nama": "Ani", "label=Kota": "Bandung", "label=Setuju": true}'), S("cek_teks", "css=#out", "cb:true")]],
    "submit_form": [[S("isi_form", "", '{"label=Wajib": "x"}'), S("submit_form", "css=#f1"), S("cek_title", "", "terkirim")]],
    "validasi_form": [[S("validasi_form", "css=#f1", "invalid")],
                      [S("fill", "label=Wajib", "x"), S("validasi_form", "css=#f1", "valid")]],
    "screenshot": [[S("screenshot")]],
    "wait": [[S("wait", "teks=Klik Saya")], [S("wait", "", "networkidle")], [S("wait", "", "50")]],
    "switch_tab": [[S("klik", "teks=Tab Baru"), S("switch_tab", "", "2"), S("cek_title", "", "Tab Baru"), S("switch_tab", "", "/lab"), S("cek_title", "", "Lab Aksi")]],
    "close_modal": [[S("klik", "css=#openm"), S("cek_visible", "css=#dlg"), S("close_modal"), S("cek_hidden", "css=#dlg")],
                    [S("klik", "css=#openm"), S("close_modal", "role=button[name=Close]"), S("cek_hidden", "css=#dlg")]],
}

# Skenario yang HARUS gagal: (steps, potongan pesan error). Aksi yang tidak punya mode gagal bermakna dikecualikan di NO_FAIL.
BAD = {
    "buka": [([S("buka", "", "javascript:alert(1)")], "http/https"), ([S("buka", "", "file:///etc/passwd")], "http/https"), ([S("buka", "", " ")], "wajib diisi")],
    "navigate": [([S("navigate", "", "ftp://x")], "http/https")],
    "klik": [([S("klik", "css=#tidak-ada")], "Timeout"), ([S("klik", "")], "target kosong")],
    "double_click": [([S("double_click", "css=#tidak-ada")], "Timeout")],
    "fill": [([S("fill", "css=#tidak-ada", "x")], "Timeout"), ([S("fill", "css=#btn", "x")], "")],
    "type": [([S("type", "css=#tidak-ada", "x")], "Timeout")],
    "select": [([S("select", "label=Kota", "Tidak Ada Kota")], "")],
    "check": [([S("check", "css=#tidak-ada")], "Timeout")],
    "uncheck": [([S("uncheck", "css=#tidak-ada")], "Timeout")],
    "hover": [([S("hover", "css=#tidak-ada")], "Timeout")],
    "press": [([S("press", "css=#keys", "")], "wajib diisi"), ([S("press", "css=#tidak-ada", "Enter")], "Timeout")],
    "scroll": [([S("scroll", "", "diagonal")], "top, bottom"), ([S("scroll", "css=#tidak-ada")], "Timeout")],
    "upload_file": [([S("upload_file", "label=Berkas", "../../etc/passwd")], "di dalam direktori upload"),
                    ([S("upload_file", "label=Berkas", "tidak-ada.png")], "tidak ditemukan")],
    "drag_drop": [([S("drag_drop", "css=#src", "")], "wajib diisi")],
    "cek_url": [([S("cek_url", "", "/salah")], ""), ([S("cek_url", "", "")], "wajib diisi")],
    "cek_teks": [([S("cek_teks", "", "Teks Yang Tidak Ada")], ""), ([S("cek_teks", "css=#out", "bukan ini")], "")],
    "cek_element": [([S("cek_element", "css=#tidak-ada")], ""), ([S("cek_element", "css=label", "99")], "")],
    "cek_visible": [([S("cek_visible", "css=#dlg")], ""), ([S("cek_visible", "css=#tidak-ada")], "")],
    "cek_hidden": [([S("cek_hidden", "css=#btn")], "")],
    "cek_title": [([S("cek_title", "", "Judul Lain")], ""), ([S("cek_title", "", "")], "wajib diisi")],
    "cek_attribute": [([S("cek_attribute", "teks=Ke Halaman Dua", "href=/salah")], ""), ([S("cek_attribute", "css=#btn", "href")], ""),
                      ([S("cek_attribute", "css=#btn", "")], "wajib diisi")],
    "cek_gambar": [([S("buka", "", "/broken"), S("cek_gambar")], "gagal dimuat"), ([S("buka", "", "/noimg"), S("cek_gambar")], "tidak ada gambar")],
    "cek_status_http": [([S("cek_status_http", "", "404")], "status HTTP 200"), ([S("buka", "", "/status/404"), S("cek_status_http", "", "200")], "status HTTP 404")],
    "cek_console": [([S("klik", "css=#err"), S("cek_console")], "error console"), ([S("klik", "css=#err"), S("cek_console", "", "kesalahan-uji")], "kesalahan-uji")],
    "cek_responsive": [([S("buka", "", "/wide"), S("cek_responsive", "", "375x800")], "scroll horizontal"),
                       ([S("cek_responsive", "", "lebar")], "viewport tidak valid")],
    "cek_screenshot": [([S("cek_screenshot", "", "")], "wajib diisi"), ([S("cek_screenshot", "", "../x")], "nama baseline"),
                       ([S("cek_screenshot", "", "x,abc")], "bukan angka")],
    "isi_form": [([S("isi_form", "", "bukan json")], "bukan JSON"), ([S("isi_form", "", "[1,2]")], "objek JSON"),
                 ([S("isi_form", "", '{"css=#tidak-ada": "x"}')], "Timeout")],
    "submit_form": [([S("submit_form", "css=#tidak-ada")], "Timeout"), ([S("submit_form", "css=#f1"), S("cek_title", "", "terkirim")], "")],
    "validasi_form": [([S("validasi_form", "css=#f1", "valid")], "tidak valid"), ([S("fill", "label=Wajib", "x"), S("validasi_form", "css=#f1", "invalid")], "semua valid"),
                      ([S("validasi_form", "css=#f1", "mungkin")], "valid atau invalid")],
    "wait": [([S("wait", "css=#tidak-ada")], "Timeout"), ([S("wait")], "butuh Target")],
    "switch_tab": [([S("switch_tab", "", "9")], "tidak ditemukan"), ([S("switch_tab", "", "tidak-ada-url")], "tidak ditemukan")],
    "close_modal": [([S("close_modal")], "Timeout"), ([S("close_modal", "css=#tidak-ada")], "Timeout")],
}
# back/forward/reload tidak punya masukan yang bisa salah; screenshot selalu berhasil bila halaman terbuka.
NO_FAIL = {"reload", "back", "forward", "screenshot"}


def test_guard_every_catalog_action_has_ok_and_bad_scenarios():
    assert set(OK) == set(ACTIONS), f"aksi tanpa skenario lulus: {set(ACTIONS) - set(OK)}"
    assert set(BAD) == set(ACTIONS) - NO_FAIL, f"aksi tanpa skenario gagal: {set(ACTIONS) - NO_FAIL - set(BAD)}"
    assert set(REGISTRY) == set(ACTIONS)


@pytest.mark.parametrize("action", sorted(OK))
def test_action_passes_and_has_visible_effect(run, action):
    for steps in OK[action]:
        res, _ = run(steps)
        bad = [(s["position"], s["action"], s["status"], s["error"]) for s in res["steps"] if s["status"] != "PASSED"]
        assert res["status"] == runner.PASSED, f"{action}: {steps} -> {bad}"


@pytest.mark.parametrize("action", sorted(BAD))
def test_action_fails_with_clear_message(run, action):
    for steps, fragment in BAD[action]:
        res, _ = run(steps)
        assert res["status"] == runner.FAILED, f"{action}: {steps} seharusnya gagal"
        failed = next(s for s in res["steps"] if s["status"] == "FAILED")
        assert failed["action"] == action or action in ("submit_form",), f"gagal di step yang salah: {failed}"
        assert failed["error"] and fragment.lower() in failed["error"].lower(), f"{action}: pesan '{failed['error']}' tidak memuat '{fragment}'"


# ---------- perilaku khusus ----------
def test_screenshot_action_always_saves_evidence(run):
    res, ev = run([S("screenshot")])
    shot = [e for e in ev if e["kind"] == "screenshot"]
    assert shot and (run.ev / shot[0]["path"]).stat().st_size > 100


def test_cek_responsive_saves_screenshot_per_viewport(run):
    res, ev = run([S("buka", "", "/fluid"), S("cek_responsive", "", "320x600,768x1024")], lab=False)
    names = sorted(e["note"] for e in ev if e["note"].startswith("viewport"))
    assert res["status"] == runner.PASSED and names == ["viewport 320x600", "viewport 768x1024"]
    assert all((run.ev / e["path"]).is_file() for e in ev if e["kind"] == "screenshot")


def test_cek_responsive_restores_original_viewport(run):
    res, _ = run([S("buka", "", "/fluid"), S("cek_responsive", "", "320x600"), S("cek_responsive", "", "320x600")], lab=False)
    assert res["status"] == runner.PASSED


@pytest.mark.parametrize("target", ["teks=Klik Saya", "role=button[name=Klik Saya]", "label=Ketik", "placeholder=Nama lengkap",
                                    "testid=hasil", "alt=gambar bagus", "css=#btn", "xpath=//button[@id='btn']", "#btn"])
def test_every_locator_strategy_resolves(browser, site, target):
    page = browser.new_page()
    page.goto(site + "/lab")
    assert locate(page, target, first=False).count() >= 1
    page.close()


def test_failed_step_marks_rest_skipped_and_screenshots(run):
    res, ev = run([S("klik", "css=#tidak-ada"), S("cek_teks", "", "Lab")])
    assert [s["status"] for s in res["steps"]] == ["PASSED", "FAILED", "SKIPPED"]
    assert any(e["kind"] == "screenshot" and e["note"] == "FAILED" for e in ev)


def test_notes_returned_by_actions_are_recorded(run):
    res, _ = run([S("cek_screenshot", "css=#btn", "catatan")])
    assert "baseline 'catatan' dibuat" in res["steps"][1]["note"]


@pytest.mark.parametrize("target,expected", [
    ("role=button[name=Klik Saya]", 1),
    ('role=button[name="Klik Saya"]', 1),               # nama boleh dikutip
    ("role=button[data-target]", 1),                    # atribut HTML sebagai filter
    ("role=button[data-target=kirim]", 1),
    ('role=button[data-target="kirim"]', 1),
    ("role=button[name=Klik Saya][data-target]", 1),    # gabungan nama + atribut
    ("role=button[data-target=lain]", 0),               # atribut ada tapi nilainya beda
    ("role=button.tombol", 1),                          # class tanpa id
    ("role=button.tombol.primer", 1),
    ("role=button[class=tombol primer]", 1),
    ("role=button[class=tidak-ada]", 0),
    ("role=button#btn", 1),
    ("role=button[id=btn]", 1),
    ("role=button.tombol[name=Klik Saya]", 1),
    ("role=button[disabled]", 0),                       # status aksesibilitas
    ("role=link", 2),
])
def test_role_locator_accepts_name_state_and_attribute_filters(browser, site, target, expected):
    page = browser.new_page()
    page.goto(site + "/lab")
    assert locate(page, target, first=False).count() == expected
    page.close()


@pytest.mark.parametrize("bad", ["role=button[name", "role=button]", "role=button[]", "role=button[1abc]", "role=button name=x", "role=[name=x]"])
def test_role_locator_rejects_malformed_with_clear_message(browser, site, bad):
    from uat.actions import ActionError
    page = browser.new_page()
    page.goto(site + "/lab")
    with pytest.raises(ActionError, match="format role tidak valid"):
        locate(page, bad)
    page.close()


def test_klik_with_role_attribute_target_works_end_to_end(run):
    res, _ = run([S("klik", "role=button[data-target]"), S("cek_teks", "css=#out", "diklik")])
    assert res["status"] == runner.PASSED


# ---------- variasi penulisan yang lazim di script Excel ----------
VARIANTS_OK = [
    ("Teks=Klik Saya", "klik", "Teks=Klik Saya", ""), ("ROLE=Button[name=Klik Saya]", "klik", "ROLE=Button[name=Klik Saya]", ""),
    ("CSS=#btn", "klik", "CSS=#btn", ""), ("spasi di sekitar target", "klik", "  css=#btn  ", ""),
    ("spasi di sekitar =", "klik", "css = #btn", ""), ("teks = ...", "klik", "teks = Klik Saya", ""),
    ("xpath tanpa awalan", "klik", "//button[@id='btn']", ""), ("xpath berkurung", "klik", "(//button)[1]", ""),
    ("id=", "klik", "id=btn", ""), ("name=", "fill", "name=req", "x"), ("class=", "klik", "class=tombol", ""),
    ("class= banyak", "klik", "class=tombol primer", ""), ("css tanpa awalan", "klik", "button.tombol", ""),
    ("press huruf kecil", "press", "css=#keys", "enter"), ("press kapital", "press", "css=#keys", "ENTER"),
    ("press kombinasi", "press", "css=#keys", "ctrl+a"), ("scroll Bottom", "scroll", "", "Bottom"), ("scroll ' bottom '", "scroll", "", " bottom "),
    ("scroll px", "scroll", "", "300px"), ("wait ms", "wait", "", "100ms"), ("wait detik", "wait", "", "1s"),
    ("wait NetworkIdle", "wait", "", "NetworkIdle"), ("wait spasi", "wait", "", " 50 "),
    ("status '200 OK'", "cek_status_http", "", "200 OK"), ("status ' 200 '", "cek_status_http", "", " 200 "),
    ("validasi kapital", "validasi_form", "css=#f1", "INVALID"), ("cek_element spasi", "cek_element", "css=#btn", " 1 "),
    ("atribut dengan spasi", "cek_attribute", "teks=Ke Halaman Dua", "href = /page2"), ("atribut dikutip", "cek_attribute", "teks=Ke Halaman Dua", 'href="/page2"'),
    ("cek_url URL penuh", "cek_url", "", "{site}/lab"), ("buka URL penuh", "buka", "", "{site}/page2"), ("buka dengan query", "buka", "", "/lab?x=1"),
    ("buka spasi", "buka", "", " /page2 "), ("cek_teks spasi", "cek_teks", "", " Lab Aksi "), ("cek_title tak peka huruf", "cek_title", "", "lab aksi"),
    ("cek_teks tak peka huruf", "cek_teks", "", "LAB AKSI"), ("responsive X kapital", "cek_responsive", "", "375X800"),
    ("responsive dengan spasi", "cek_responsive", "", "375x800, 768x1024"), ("upload spasi", "upload_file", "label=Berkas", " ktp.png "),
    ("isi_form JSON multibaris", "isi_form", "", '{\n "label=Nama": "Ani"\n}'),
]


@pytest.mark.parametrize("desc,action,target,value", VARIANTS_OK, ids=[v[0] for v in VARIANTS_OK])
def test_common_spreadsheet_variants_work(run, site, desc, action, target, value):
    res, _ = run([S(action, target, value.replace("{site}", site))])
    bad = [(s["action"], s["error"]) for s in res["steps"] if s["status"] != "PASSED"]
    assert res["status"] == runner.PASSED, bad


def test_missing_required_field_gives_clear_message_not_timeout(run):
    res, _ = run([S("select", "label=Kota", "")])
    err = next(s["error"] for s in res["steps"] if s["status"] == "FAILED")
    assert "Nilai wajib diisi untuk aksi 'select'" in err
    res, _ = run([S("klik", "", "")])
    assert "target kosong" in next(s["error"] for s in res["steps"] if s["status"] == "FAILED")


@pytest.mark.parametrize("raw,canon", [("Klik", "klik"), ("KLIK", "klik"), (" klik ", "klik"), ("click", "klik"), ("open", "buka"), ("goto", "buka"),
    ("isi", "fill"), ("ketik", "type"), ("pilih", "select"), ("centang", "check"), ("tekan", "press"), ("tunggu", "wait"), ("verify_text", "cek_teks"),
    ("tampil", "cek_visible"), ("submit", "submit_form"), ("double click", "double_click"), ("double-click", "double_click"), ("Cek URL", "cek_url"),
    ("tutup modal", "close_modal"), ("ganti tab", "switch_tab")])
def test_action_name_normalization(raw, canon):
    from uat.catalog import is_known, normalize_action
    assert normalize_action(raw) == canon and is_known(canon)


@pytest.mark.parametrize("bad,msg", [("200 OK", None), ("abc", "kode HTTP"), ("", "wajib diisi")])
def test_status_value_parsing(run, bad, msg):
    res, _ = run([S("cek_status_http", "", bad)])
    if msg is None:
        assert res["status"] == runner.PASSED
    else:
        assert msg in next(s["error"] for s in res["steps"] if s["status"] == "FAILED")
