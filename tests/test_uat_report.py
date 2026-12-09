"""Laporan & perbandingan execution (data dibuat langsung di DB; PDF memakai Chrome sungguhan)."""
import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from playwright.sync_api import Error as PwError
from playwright.sync_api import sync_playwright

from stresstest.app import app
from uat import runner, store
from uat.importer import Case, SheetResult, Step

EVIL = "=HYPERLINK(\"http://evil.test\",\"klik\")"


def _step(i, status, err="", action="buka"):
    return {"step_id": f"s{i}", "position": i, "action": action, "target": "", "value": "/", "description": "",
            "status": status, "error": err, "duration_ms": 12, "url": "http://x/"}


def _exec(suite_id, results, tmp_path):
    eid = store.create_execution(suite_id, False)
    ev = runner.make_evidence_dir(store.get_suite(suite_id)["project_id"], eid)
    (ev / "screenshots" / "g.png").write_bytes(b"\x89PNG\r\n\x1a\nxx")
    for case, status, steps, evidence in results:
        store.save_case_result(eid, case, status, 150, steps, evidence)
    store.finish_execution(eid, "finished")
    return eid


@pytest.fixture
def env(tmp_path, monkeypatch):
    store.reset_engine(f"sqlite:///{tmp_path / 'uat.db'}")
    monkeypatch.setattr(runner, "STORAGE", tmp_path / "storage")
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    cases = [Case(code=c, name=n, expected="Harus tampil", first_row=1, steps=[Step(order=1, row=1, action="buka", value="/", implemented=True)])
             for c, n in (("A", "Ok"), ("B", "<script>alert(1)</script>"), ("C", "Manual"))]
    store.save_import("P", "http://x", "f.xlsx", [SheetResult(name="S", kind="structured", cases=cases)])
    sid = store.list_projects()[0]["suites"][0]["id"]
    suite = {c["code"]: c for c in store.get_suite(sid)["cases"]}
    yield TestClient(app), sid, suite, tmp_path
    store.reset_engine()


def _run1(sid, suite, tmp_path, b_status="FAILED"):
    shot = [{"step_id": "s1", "kind": "screenshot", "path": "screenshots/g.png", "note": "FAILED"},
            {"step_id": "s1", "kind": "console", "path": "", "note": "boom"}]
    return _exec(sid, [
        (suite["A"], "PASSED", [_step(1, "PASSED")], []),
        (suite["B"], b_status, [_step(1, "FAILED", EVIL)] if b_status == "FAILED" else [_step(1, "PASSED")], shot if b_status == "FAILED" else []),
        (suite["C"], "SKIPPED", [_step(1, "SKIPPED", "belum ada implementasi", action=None)], []),
    ], tmp_path)


def test_detail_summary_and_pass_rate(env):
    client, sid, suite, tmp = env
    eid = _run1(sid, suite, tmp)
    d = client.get(f"/api/uat/executions/{eid}/detail").json()
    s = d["summary"]
    assert (s["total"], s["passed"], s["failed"], s["skipped"]) == (3, 1, 1, 1)
    assert s["pass_rate"] == 50.0  # skipped tidak dihitung
    b = next(c for c in d["cases"] if c["code"] == "B")
    assert b["actual"].startswith("Step 1 (buka):") and b["console"] == "boom" and b["steps"][0]["images"]
    assert [c["code"] for c in d["failed_cases"]] == ["B"]


def test_frame_evidence_exposed_per_step_but_not_as_attachment(env):
    client, sid, suite, tmp = env
    frame = [{"step_id": "s1", "kind": "frame", "path": "frames/A-001.jpg", "note": "http://x/login\tMasuk"}]
    eid = _exec(sid, [(suite["A"], "PASSED", [_step(1, "PASSED")], frame)], tmp)
    st = client.get(f"/api/uat/executions/{eid}/detail").json()["cases"][0]["steps"][0]
    assert st["frame"] == {"path": "frames/A-001.jpg", "url": "http://x/login", "title": "Masuk"}
    assert st["images"] == []  # frame bukan lampiran laporan (HTML/XLSX/PDF)


def test_video_evidence_exposed_per_case(env):
    client, sid, suite, tmp = env
    vid = [{"step_id": "s1", "kind": "video", "path": "videos/A.webm", "note": ""}]
    eid = _exec(sid, [(suite["A"], "PASSED", [_step(1, "PASSED")], vid)], tmp)
    c = client.get(f"/api/uat/executions/{eid}/detail").json()["cases"][0]
    assert c["video"] == "videos/A.webm" and c["steps"][0]["images"] == []


def test_report_snapshot_survives_step_edit(env):
    client, sid, suite, tmp = env
    eid = _run1(sid, suite, tmp)
    store.replace_steps(suite["A"]["id"], [])  # step lama dihapus; laporan lama tetap utuh
    d = client.get(f"/api/uat/executions/{eid}/detail").json()
    assert next(c for c in d["cases"] if c["code"] == "A")["steps"][0]["action"] == "buka"


def test_html_escapes_and_embeds_screenshot(env):
    client, sid, suite, tmp = env
    eid = _run1(sid, suite, tmp)
    r = client.get(f"/api/uat/executions/{eid}/report?format=html")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert "<script>alert(1)</script>" not in r.text and "&lt;script&gt;" in r.text
    assert "data:image/png;base64," in r.text
    assert (tmp / "storage").exists() and list((tmp / "storage").rglob("laporan.html"))


def test_json_and_xlsx_exports_and_formula_neutralised(env):
    client, sid, suite, tmp = env
    eid = _run1(sid, suite, tmp)
    j = client.get(f"/api/uat/executions/{eid}/report?format=json").json()
    assert j["summary"]["failed"] == 1
    x = client.get(f"/api/uat/executions/{eid}/report?format=xlsx")
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Ringkasan", "Test Case", "Step"]
    cell = next(c for row in wb["Step"].iter_rows() for c in row if c.value == EVIL)
    assert cell.data_type == "s"  # teks murni, bukan formula
    assert wb["Test Case"]["C2"].value == "PASSED"


def test_pdf_export_with_real_chrome(env):
    client, sid, suite, tmp = env
    eid = _run1(sid, suite, tmp)
    with sync_playwright() as pw:
        try:
            runner.launch(pw, runner.RunConfig()).close()
        except PwError as exc:
            pytest.skip(f"browser tidak tersedia: {exc}")
    r = client.get(f"/api/uat/executions/{eid}/report?format=pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and len(r.content) > 2000


def test_running_execution_has_no_report_and_unknown_404(env):
    client, sid, suite, tmp = env
    eid = store.create_execution(sid, False)
    assert client.get(f"/api/uat/executions/{eid}/report?format=json").status_code == 409
    assert client.get("/api/uat/executions/nope/report?format=json").status_code == 404
    assert client.get(f"/api/uat/executions/{eid}/report?format=exe").status_code == 422


def test_compare_flags_regression_and_fix(env):
    client, sid, suite, tmp = env
    old = _run1(sid, suite, tmp, b_status="PASSED")
    new = _run1(sid, suite, tmp, b_status="FAILED")
    d = client.get("/api/uat/compare", params={"a": old, "b": new}).json()
    by = {r["code"]: r["change"] for r in d["rows"]}
    assert by == {"A": "same", "B": "regression", "C": "same"} and d["summary"]["regression"] == 1
    back = client.get("/api/uat/compare", params={"a": new, "b": old}).json()
    assert {r["code"]: r["change"] for r in back["rows"]}["B"] == "fixed"
    assert client.get("/api/uat/compare", params={"a": old, "b": "x"}).status_code == 404


def test_case_history(env):
    client, sid, suite, tmp = env
    _run1(sid, suite, tmp, b_status="PASSED")
    _run1(sid, suite, tmp)
    h = client.get(f"/api/uat/cases/{suite['B']['id']}/results").json()
    assert [x["status"] for x in h] == ["FAILED", "PASSED"]  # terbaru dulu


def test_old_database_gets_missing_columns_without_losing_rows(tmp_path):
    """DB buatan versi lama (tanpa kolom note di uat_step_results) harus dimigrasi otomatis, data lama tetap ada."""
    import sqlite3

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE uat_step_results (id VARCHAR(36) NOT NULL, case_result_id VARCHAR(36) NOT NULL, step_id VARCHAR(36) NOT NULL, "
                "position INTEGER NOT NULL, action VARCHAR(100), target TEXT NOT NULL, value TEXT NOT NULL, description TEXT NOT NULL, "
                "status VARCHAR(20) NOT NULL, error TEXT NOT NULL, duration_ms INTEGER NOT NULL, url TEXT NOT NULL, PRIMARY KEY (id))")
    con.execute("INSERT INTO uat_step_results VALUES ('r1','c1','s1',1,'buka','','','','PASSED','',5,'u')")
    con.commit(); con.close()
    store.reset_engine(f"sqlite:///{db}")
    try:
        with store.Session(store.engine()) as s:
            row = s.get(store.StepResultRow, "r1")
            assert row.status == "PASSED" and row.note == ""  # baris lama utuh, kolom baru berisi default
            s.add(store.StepResultRow(id="r2", case_result_id="c1", step_id="s2", position=2, target="", value="", description="",
                                      status="PASSED", error="", note="baseline dibuat", duration_ms=1, url=""))
            s.commit()
            assert s.get(store.StepResultRow, "r2").note == "baseline dibuat"
    finally:
        store.reset_engine()
