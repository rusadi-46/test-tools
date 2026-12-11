"""Penghematan resource server: gzip selektif, deret waktu inkremental, query UAT tanpa N+1, SQLite WAL."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from stresstest import app as app_mod
from stresstest.runner import RunManager
from uat import store
from uat.importer import Case, SheetResult, Step


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "manager", RunManager(tmp_path / "runs"))
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    return TestClient(app_mod.app)


def _make_run(mgr, series):
    d = mgr.runs_dir / "abcdef012345"
    d.mkdir()
    (d / "meta.json").write_text(json.dumps({"id": "abcdef012345", "status": "running"}), encoding="utf-8")
    (d / "live.json").write_text(json.dumps({"final": False, "series": series}), encoding="utf-8")


def test_run_series_since_returns_only_new_points(client):
    _make_run(app_mod.manager, [{"t": float(i), "rps": 1} for i in range(1, 6)])
    assert len(client.get("/api/runs/abcdef012345").json()["live"]["series"]) == 5
    part = client.get("/api/runs/abcdef012345", params={"series_since": 3}).json()["live"]["series"]
    assert [p["t"] for p in part] == [4.0, 5.0]
    assert client.get("/api/runs/abcdef012345", params={"series_since": -1}).status_code == 422


def test_json_is_gzipped(client):
    _make_run(app_mod.manager, [{"t": float(i), "rps": 1, "eps": {"GET /x": [1, 0, 5]}} for i in range(200)])
    r = client.get("/api/runs/abcdef012345", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip" and len(r.json()["live"]["series"]) == 200


def test_gzip_skips_evidence_images():
    from fastapi import FastAPI
    from fastapi.responses import Response

    mini = FastAPI()
    mini.add_middleware(app_mod.SelectiveGZip, minimum_size=1024)
    for path in ("/api/uat/executions/e/files/a.png", "/api/uat/baselines/p/n/image", "/api/other"):
        mini.add_api_route(path, lambda: Response(b"x" * 5000, media_type="application/octet-stream"))
    c = TestClient(mini)
    enc = {p: c.get(p, headers={"Accept-Encoding": "gzip"}).headers.get("content-encoding")
           for p in ("/api/uat/executions/e/files/a.png", "/api/uat/baselines/p/n/image", "/api/other")}
    assert enc == {"/api/uat/executions/e/files/a.png": None, "/api/uat/baselines/p/n/image": None, "/api/other": "gzip"}


@pytest.fixture
def db(tmp_path):
    store.reset_engine(f"sqlite:///{tmp_path / 'uat.db'}")
    yield
    store.reset_engine()


def _import(n_cases):
    cases = [Case(code=f"C{i}", name=f"c{i}", first_row=1, steps=[Step(order=1, row=1, action="buka", value="/", implemented=True)])
             for i in range(n_cases)]
    store.save_import("P", "http://x.test", "f.xlsx", [SheetResult(name="S", kind="structured", cases=cases)])


def test_sqlite_uses_wal(db):
    with store.engine().connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"


def test_sqlite_wal_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("UAT_SQLITE_WAL", "0")
    store.reset_engine(f"sqlite:///{tmp_path / 'nowal.db'}")
    try:
        with store.engine().connect() as c:
            assert c.execute(text("PRAGMA journal_mode")).scalar() != "wal"
    finally:
        store.reset_engine()


def test_list_projects_counts_cases_without_loading_them(db):
    _import(30)
    stmts = []
    event.listen(store.engine(), "before_cursor_execute", lambda *a: stmts.append(a[2]))
    p = store.list_projects()[0]
    assert p["suites"][0]["cases"] == 30
    assert not any("FROM uat_test_cases" in q and "count" not in q.lower() for q in stmts)


def test_list_executions_counts_and_constant_query_count(db):
    _import(3)
    sid = store.list_projects()[0]["suites"][0]["id"]
    suite = store.get_suite(sid)
    for _ in range(4):
        eid = store.create_execution(sid, False)
        for i, c in enumerate(suite["cases"]):
            store.save_case_result(eid, c, "PASSED" if i else "FAILED", 1, [], [])
        store.finish_execution(eid, "finished")
    stmts = []
    event.listen(store.engine(), "before_cursor_execute", lambda *a: stmts.append(a[2]))
    out = store.list_executions(20)
    assert len(out) == 4 and all(e["counts"] == {"FAILED": 1, "PASSED": 2} for e in out)
    assert out[0]["project"] == "P" and out[0]["suite"] == "S"
    assert len(stmts) <= 2  # tidak tumbuh per execution
    stmts.clear()
    store.get_suite(sid)
    assert len(stmts) <= 4  # suite + cases + steps, bukan satu query per case
