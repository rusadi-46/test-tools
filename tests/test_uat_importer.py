"""Importer UAT Excel: format terstruktur, manual, mapping override, validasi, API."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from stresstest.app import app
from uat import store
from uat.importer import Case, ImportError_, SheetResult, Step, parse_workbook


def _wb(tmp_path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Script"
    ws.append(["Judul laporan"])
    ws.append(["ID", "Nama", "Hasil Diharapkan", "Aksi", "Target", "Nilai"])
    ws.append(["UAT-001", "Homepage", "Home tampil", "buka", "", "https://example.com"])
    ws.append(["", "", "", "cek_url", "", "/"])
    ws.append(["", "", "", "Click", "teks=Layanan", ""])
    ws.append(["UAT-002", "Navigasi", "", "aksi_ngawur", "", "x"])
    ws.append(["UAT-002", "", "", "klik", "", ""])  # target wajib kosong -> error
    m = wb.create_sheet("Manual")
    m.append(["No", "Page/Section", "Features", "Description & Scenario", "Type", "Expected Result Test"])
    m.append([1.0, "Ticket List", "Qty", "User klik simbol +", "Positive", "Qty bertambah"])
    m.append([1.0, "Ticket List", "Qty", "User klik simbol -", "Positive", "Qty berkurang"])
    wb.create_sheet("Matriks").append(["Trans Studio", "Harga", 150000])
    p = tmp_path / "u.xlsx"
    wb.save(p)
    return p


def _by_name(sheets):
    return {s.name: s for s in sheets}


def test_structured_grouping_order_and_validation(tmp_path):
    s = _by_name(parse_workbook(_wb(tmp_path)))["Script"]
    assert s.kind == "structured" and s.header_row == 2
    c1, c2 = s.cases
    assert [st.action for st in c1.steps] == ["buka", "cek_url", "klik"]  # "Click" dinormalkan
    assert [st.order for st in c1.steps] == [1, 2, 3]
    assert c1.name == "Homepage" and c1.expected == "Home tampil"
    # aksi tak dikenal tetap diimpor dan ditandai; step kekurangan target jadi error
    assert c2.steps[0].implemented is False
    levels = {(i.level, i.row) for i in s.issues}
    assert ("warning", 6) in levels and ("error", 7) in levels


def test_manual_sheet_keeps_every_case_and_dedupes(tmp_path):
    m = _by_name(parse_workbook(_wb(tmp_path)))["Manual"]
    assert m.kind == "manual" and len(m.cases) == 2
    assert m.cases[0].code == "MANUAL-1" and m.cases[1].code == "MANUAL-1-2"
    assert m.cases[0].meta["section"] == "Ticket List"
    assert m.cases[0].steps[0].implemented is False


def test_unrecognized_sheet_reported_not_selected(tmp_path):
    x = _by_name(parse_workbook(_wb(tmp_path)))["Matriks"]
    assert x.kind == "unrecognized" and not x.selected and x.issues


def test_mapping_override_for_custom_headers(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Beda"
    ws.append(["Kode", "Perintah baru", "Param", "Isi"])
    ws.append(["A1", "buka", "", "https://x.test"])
    p = tmp_path / "b.xlsx"
    wb.save(p)
    assert _by_name(parse_workbook(p))["Beda"].kind == "unrecognized"
    r = parse_workbook(p, {"Beda": {"header_row": 1, "columns": {"id": 1, "action": 2, "value": 4}}})[0]
    assert r.kind == "structured" and r.cases[0].steps[0].value == "https://x.test"


def test_repeated_header_row_is_not_imported_as_case(tmp_path):
    """Judul kolom yang diulang di tengah sheet (per grup) bukan test case."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Manual"
    head = ["No", "Features", "Description & Scenario", "Expected Result"]
    ws.append(head)
    ws.append([1, "Login", "Buka halaman login", "Form tampil"])
    ws.append(head)
    ws.append([2, "Logout", "Klik keluar", "Kembali ke beranda"])
    p = tmp_path / "m.xlsx"
    wb.save(p)
    r = parse_workbook(p)[0]
    assert [c.code for c in r.cases] == ["MANUAL-1", "MANUAL-2"]

    wb = Workbook()
    ws = wb.active
    ws.title = "Auto"
    h2 = ["UAT ID", "Nama", "Aksi", "Target", "Nilai"]
    ws.append(h2)
    ws.append(["T1", "Satu", "buka", "", "/"])
    ws.append(h2)
    ws.append(["T2", "Dua", "buka", "", "/x"])
    p2 = tmp_path / "s.xlsx"
    wb.save(p2)
    r2 = parse_workbook(p2)[0]
    assert [c.code for c in r2.cases] == ["T1", "T2"] and not any(i.level == "error" for i in r2.issues)


def test_rejects_non_xlsx(tmp_path):
    p = tmp_path / "x.xlsx"
    p.write_text("bukan zip")
    with pytest.raises(ImportError_):
        parse_workbook(p)


@pytest.fixture
def client(tmp_path, monkeypatch):
    store.reset_engine(f"sqlite:///{tmp_path / 'uat.db'}")
    monkeypatch.setattr("uat.api.UPLOAD_DIR", tmp_path / "up")
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    yield TestClient(app)
    store.reset_engine()


def test_api_upload_preview_commit(client, tmp_path):
    data = _wb(tmp_path).read_bytes()
    r = client.post("/api/uat/imports?filename=u.xlsx", content=data)
    assert r.status_code == 200
    up = r.json()
    assert {s["name"] for s in up["sheets"] if s["selected"]} == {"Script", "Manual"}
    # ada error di sheet Script -> commit ditolak tanpa force
    body = {"project_name": "P", "sheets": ["Script", "Manual"]}
    assert client.post(f"/api/uat/imports/{up['upload_id']}/commit", json=body).status_code == 409
    ok = client.post(f"/api/uat/imports/{up['upload_id']}/commit", json={**body, "sheets": ["Manual"]})
    assert ok.status_code == 200 and ok.json()["cases"] == 2
    proj = client.get("/api/uat/projects").json()[0]
    suite = client.get(f"/api/uat/suites/{proj['suites'][0]['id']}").json()
    assert [c["code"] for c in suite["cases"]] == ["MANUAL-1", "MANUAL-1-2"]


def test_api_rejects_bad_upload_and_traversal(client):
    assert client.post("/api/uat/imports", content=b"halo").status_code == 400
    assert client.post("/api/uat/imports/../x/preview", json={}).status_code in (404, 405)
    assert client.post("/api/uat/imports/" + "z" * 32 + "/preview", json={}).status_code == 404


REAL = Path("/home/detikcom/Downloads/uat_script.xlsx")


@pytest.mark.skipif(not REAL.exists(), reason="contoh uat_script.xlsx tidak ada")
def test_real_workbook_smoke():
    sheets = parse_workbook(REAL)
    manual = [s for s in sheets if s.kind == "manual"]
    assert manual and sum(len(s.cases) for s in manual) > 100


def test_api_project_network_roundtrip_and_validation(client):
    pid = store.save_import("PN", "http://a.test", "x.xlsx", [])["project_id"]
    net = {"proxy": {"server": "http://px:3128", "username": "", "password": ""},
           "cookies": [{"name": "sid", "value": "${env:UAT_S}"}]}
    assert client.put(f"/api/uat/projects/{pid}/network", json=net).status_code == 200
    assert client.get("/api/uat/projects").json()[0]["network"]["cookies"][0]["name"] == "sid"
    bad_proxy = {"proxy": {"server": "ftp://x"}, "cookies": []}
    assert client.put(f"/api/uat/projects/{pid}/network", json=bad_proxy).status_code == 400
    bad_cookie = {"cookies": [{"name": "a b", "value": "1"}]}
    assert client.put(f"/api/uat/projects/{pid}/network", json=bad_cookie).status_code == 422
    assert client.put("/api/uat/projects/nope/network", json=net).status_code == 404


def _seed_with_run(client, monkeypatch, tmp_path, name):
    from uat import runner
    monkeypatch.setattr(runner, "STORAGE", tmp_path / "storage")
    sh = SheetResult(name="S1", kind="structured", cases=[Case(first_row=1, code="C1", name="n", expected="", steps=[Step(order=1, row=1, action="buka", target="", value="/", description="", implemented=True)], meta={})])
    pid = store.save_import(name, "http://a.test", "x.xlsx", [sh])["project_id"]
    suite = store.get_suite(client.get("/api/uat/projects").json()[0]["suites"][0]["id"])
    eid = store.create_execution(suite["id"], False)
    ev = runner.make_evidence_dir(pid, eid)
    (ev / "screenshots" / "a.png").write_bytes(b"x")
    case = suite["cases"][0]
    store.save_case_result(eid, case, "PASSED", 1, [{"step_id": case["steps"][0]["id"], "position": 1, "action": "buka", "target": "", "value": "/",
                                                     "description": "", "status": "PASSED", "error": "", "note": "", "duration_ms": 1, "url": ""}],
                           [{"step_id": case["steps"][0]["id"], "kind": "screenshot", "path": "screenshots/a.png", "note": ""}])
    store.finish_execution(eid, "finished")
    return pid, suite["id"], eid, ev


def test_api_delete_suite_removes_runs_and_files(client, monkeypatch, tmp_path):
    pid, sid, eid, ev = _seed_with_run(client, monkeypatch, tmp_path, "D1")
    r = client.delete(f"/api/uat/suites/{sid}")
    assert r.status_code == 200 and r.json()["executions"] == 1
    assert store.get_execution(eid) is None and not ev.exists()
    assert client.get("/api/uat/projects").json()[0]["suites"] == []  # project tetap ada
    assert client.delete(f"/api/uat/suites/{sid}").status_code == 404


def test_api_delete_project_removes_everything(client, monkeypatch, tmp_path):
    pid, sid, eid, ev = _seed_with_run(client, monkeypatch, tmp_path, "D2")
    assert client.delete(f"/api/uat/projects/{pid}").status_code == 200
    assert client.get("/api/uat/projects").json() == [] and store.get_execution(eid) is None
    assert not (tmp_path / "storage" / "projects" / pid).exists()
    assert client.delete(f"/api/uat/projects/{pid}").status_code == 404
