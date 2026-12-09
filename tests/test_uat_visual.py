"""Visual regression: perbandingan gambar, cek_screenshot (baseline dibuat / cocok / berbeda), dan API baseline."""
import io
import threading

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from stresstest.app import app
from uat import runner, store, visual
from uat.importer import Case, SheetResult, Step
from tests.test_uat_actions import PNG, H, S, browser, run, site  # noqa: F401  (fixture & helper bersama)


def _png(color, size=(40, 30), dot=None):
    im = Image.new("RGB", size, color)
    if dot:
        im.putpixel(dot, (0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# ---------- perbandingan gambar ----------
def test_compare_identical_is_zero_and_no_diff_image():
    d = visual.compare(_png("white"), _png("white"))
    assert d.ratio_pct == 0 and d.diff_png is None and not d.size_mismatch


def test_compare_detects_changed_pixels_and_marks_them():
    d = visual.compare(_png("white"), _png("white", dot=(5, 5)))
    assert d.ratio_pct == pytest.approx(100 / 1200, rel=0.01)  # 1 dari 1200 piksel
    marked = Image.open(io.BytesIO(d.diff_png)).convert("RGB")
    assert marked.getpixel((5, 5)) == (234, 84, 85)  # piksel berbeda disorot merah


def test_compare_ignores_tiny_antialiasing_noise():
    d = visual.compare(_png((200, 200, 200)), _png((205, 200, 200)))  # selisih 5 < ambang noise
    assert d.ratio_pct == 0


def test_compare_size_mismatch_reported():
    d = visual.compare(_png("white", (40, 30)), _png("white", (41, 30)))
    assert d.size_mismatch and d.ratio_pct == 100 and "ukuran berbeda" in d.detail


@pytest.mark.parametrize("name,ok", [("beranda", True), ("a-b_C9", True), ("../x", False), ("a/b", False), ("", False), ("x" * 81, False), ("a b", False)])
def test_baseline_name_validation(name, ok):
    assert visual.valid_name(name) is ok


# ---------- cek_screenshot lewat runner ----------
def test_first_run_creates_baseline_second_matches_third_differs(run, tmp_path):
    shot = [S("cek_screenshot", "css=#out", "kotak")]
    r1, _ = run(shot)
    assert r1["status"] == runner.PASSED and "baseline 'kotak' dibuat" in r1["steps"][1]["note"]
    assert (tmp_path / "base" / "kotak.png").is_file()
    r2, _ = run(shot)
    assert r2["status"] == runner.PASSED and "cocok" in r2["steps"][1]["note"]
    r3, ev = run([S("klik", "css=#btn"), *shot])  # teks #out berubah -> tampilan berbeda
    failed = next(s for s in r3["steps"] if s["status"] == "FAILED")
    assert r3["status"] == runner.FAILED and failed["action"] == "cek_screenshot" and "berbeda" in failed["error"]
    kinds = {e["kind"] for e in ev}
    assert {"visual_actual", "visual_diff"} <= kinds
    for e in ev:
        if e["kind"].startswith("visual"):
            assert e["note"] == "kotak" and (run.ev / e["path"]).is_file()


def test_tolerance_allows_small_difference(run):
    run([S("cek_screenshot", "css=#out", "toleran")])
    r, _ = run([S("klik", "css=#btn"), S("cek_screenshot", "css=#out", "toleran,100")])  # toleransi 100% -> lolos
    assert r["status"] == runner.PASSED
    r, _ = run([S("klik", "css=#btn"), S("cek_screenshot", "css=#out", "toleran,0")])
    assert r["status"] == runner.FAILED


def test_full_page_screenshot_without_target(run):
    r, _ = run([S("buka", "", "/fluid"), S("cek_screenshot", "", "halaman")], lab=False)
    assert r["status"] == runner.PASSED
    r, _ = run([S("buka", "", "/fluid"), S("cek_screenshot", "", "halaman")], lab=False)
    assert "cocok" in r["steps"][1]["note"]


# ---------- API: setujui baseline, daftar, gambar, hapus ----------
@pytest.fixture
def client(tmp_path, monkeypatch):
    store.reset_engine(f"sqlite:///{tmp_path / 'uat.db'}")
    monkeypatch.setattr(runner, "STORAGE", tmp_path / "storage")
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    yield TestClient(app)
    store.reset_engine()


def _suite(site, name, steps):
    case = Case(code=name, first_row=1, steps=[Step(order=i, row=1, action=a, target=t, value=v, implemented=True)
                                               for i, (a, t, v) in enumerate(steps, 1)])
    store.save_import("P", site, "f.xlsx", [SheetResult(name=name, kind="structured", cases=[case])])
    return next(s["id"] for p in store.list_projects() for s in p["suites"] if s["name"] == name)


def _exec(suite_id):
    out = {}
    t = threading.Thread(target=lambda: out.update(id=runner.run_suite(suite_id, runner.RunConfig(step_timeout_ms=1500))))
    t.start(); t.join(60)
    return out["id"]


def test_approve_baseline_flow_and_baseline_api(client, site):
    base = [S("buka", "", "/lab"), S("cek_screenshot", "css=#out", "approve1")]
    e1 = _exec(_suite(site, "A", base))                                  # membuat baseline
    sid_b = _suite(site, "B", [S("buka", "", "/lab"), S("klik", "css=#btn"), S("cek_screenshot", "css=#out", "approve1")])
    e2 = _exec(sid_b)                                                    # tampilan berubah -> FAILED
    d = client.get(f"/api/uat/executions/{e2}/detail").json()
    step = d["cases"][0]["steps"][2]
    assert d["cases"][0]["status"] == "FAILED" and any(i["kind"] == "visual_diff" for i in step["images"])

    lst = client.get("/api/uat/baselines").json()
    assert [b["name"] for b in lst] == ["approve1"]
    pid = lst[0]["project_id"]
    old = client.get(f"/api/uat/baselines/{pid}/approve1/image")
    assert old.status_code == 200 and old.content.startswith(b"\x89PNG")

    ok = client.post(f"/api/uat/executions/{e2}/steps/{step['step_id']}/approve-baseline")
    assert ok.status_code == 200 and ok.json() == {"baseline": "approve1"}
    assert client.get(f"/api/uat/baselines/{pid}/approve1/image").content != old.content  # baseline diganti
    assert _exec(sid_b) and client.get(f"/api/uat/executions/{_exec(sid_b)}/detail").json()["cases"][0]["status"] == "PASSED"

    assert client.post(f"/api/uat/executions/{e1}/steps/{d['cases'][0]['steps'][0]['step_id']}/approve-baseline").status_code == 404
    assert client.delete(f"/api/uat/baselines/{pid}/approve1").status_code == 200
    assert client.get("/api/uat/baselines").json() == []


def test_baseline_api_rejects_traversal(client):
    assert client.get("/api/uat/baselines/not-a-uuid/x/image").status_code == 404
    pid = "0" * 8 + "-0000-0000-0000-" + "0" * 12
    assert client.get(f"/api/uat/baselines/{pid}/..%2Fsecret/image").status_code == 404
    assert client.delete(f"/api/uat/baselines/{pid}/nama-tidak-ada").status_code == 404


# ---------- ringkasan (halaman beranda UAT) ----------
def test_overview_counts_ready_vs_todo_and_last_run(client, site):
    ov = client.get("/api/uat/overview").json()
    assert ov["projects"] == ov["cases"] == ov["executions"] == 0 and ov["last"] is None and ov["active_execution"] is None
    ready = Case(code="R", first_row=1, steps=[Step(order=1, row=1, action="buka", value="/lab", implemented=True)])
    todo = Case(code="T", first_row=1, steps=[Step(order=1, row=1, description="manual")])
    empty = Case(code="E", first_row=1, steps=[])
    mixed = Case(code="M", first_row=1, steps=[Step(order=1, row=1, action="buka", value="/", implemented=True), Step(order=2, row=1, description="manual")])
    store.save_import("P", site, "f.xlsx", [SheetResult(name="S", kind="structured", cases=[ready, todo, empty, mixed])])
    ov = client.get("/api/uat/overview").json()
    assert (ov["projects"], ov["suites"], ov["cases"], ov["ready"], ov["todo"]) == (1, 1, 4, 1, 3)  # hanya R yang siap
    sid = store.list_projects()[0]["suites"][0]["id"]
    e = _exec(sid)
    last = client.get("/api/uat/overview").json()["last"]
    assert last["id"] == e and last["counts"].get("PASSED") == 1 and last["pass_rate"] == 100.0
