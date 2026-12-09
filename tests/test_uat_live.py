"""Eksekusi live: kontrol pause/resume/stop yang benar-benar menahan worker, polling event, file bukti."""
import time

import pytest
from fastapi.testclient import TestClient

from stresstest.app import app
from uat import live, runner, store
from uat.importer import Case, SheetResult, Step
from tests.test_uat_runner import H, site  # noqa: F401  (fixture situs lokal)


@pytest.fixture
def env(tmp_path, monkeypatch, site):  # noqa: F811
    store.reset_engine(f"sqlite:///{tmp_path / 'uat.db'}")
    monkeypatch.setattr(runner, "STORAGE", tmp_path / "storage")
    monkeypatch.setattr(live, "manager", live.LiveManager())
    monkeypatch.setattr("uat.api.manager", live.manager)
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    yield TestClient(app), site
    live.manager.stop(live.manager.active()) if live.manager.active() else None
    t = [r.thread for r in live.manager._runs.values() if r.thread]
    [x.join(20) for x in t]
    store.reset_engine()


def _suite(site, n_cases=2, waits=6):
    cases = []
    for i in range(n_cases):
        steps = [Step(order=1, row=1, action="buka", value="/", implemented=True)]
        steps += [Step(order=k + 2, row=1, action="wait", value="300", implemented=True) for k in range(waits)]
        cases.append(Case(code=f"C{i}", name=f"case {i}", first_row=1, steps=steps))
    store.save_import("P", site, "f.xlsx", [SheetResult(name="S", kind="structured", cases=cases)])
    return store.list_projects()[0]["suites"][0]["id"]


def _poll(client, eid, since=0):
    r = client.get(f"/api/uat/executions/{eid}/live", params={"since": since})
    assert r.status_code == 200
    return r.json()


def _wait_for(pred, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("timeout menunggu kondisi")


def _steps_done(d):
    return sum(1 for e in d["events"] if e["type"] == "step_end")


def test_run_to_completion_and_event_stream(env):
    client, site = env
    sid = _suite(site, n_cases=2, waits=1)
    eid = client.post("/api/uat/executions", json={"suite_id": sid, "timeout_ms": 3000}).json()["execution_id"]
    d = _wait_for(lambda: (x := _poll(client, eid))["status"] == "finished" and x)
    types = [e["type"] for e in d["events"]]
    assert types[0] == "execution_start" and types[-1] == "execution_end"
    assert types.count("case_end") == 2
    assert [e["seq"] for e in d["events"]] == list(range(1, len(d["events"]) + 1))
    assert _poll(client, eid, since=d["last_seq"])["events"] == []  # tidak ada event baru
    assert client.get("/api/uat/executions/active").json()["execution_id"] is None
    # preview live ada dan bisa diambil; path traversal ditolak
    assert client.get(f"/api/uat/executions/{eid}/files/live.jpg").status_code == 200
    assert client.get(f"/api/uat/executions/{eid}/files/..%2F..%2Fuat.db").status_code == 404
    assert client.get(f"/api/uat/executions/{eid}/files/../../../uat.db").status_code in (404, 400)


def test_pause_really_blocks_worker_then_resume(env):
    client, site = env
    sid = _suite(site, n_cases=1, waits=6)
    eid = client.post("/api/uat/executions", json={"suite_id": sid, "timeout_ms": 3000}).json()["execution_id"]
    _wait_for(lambda: _steps_done(_poll(client, eid)) >= 2)
    assert client.post(f"/api/uat/executions/{eid}/pause").status_code == 200
    time.sleep(0.8)  # beri waktu step yang sedang berjalan selesai
    frozen = _steps_done(_poll(client, eid))
    time.sleep(1.5)
    d = _poll(client, eid)
    assert d["status"] == "paused" and _steps_done(d) == frozen < 7  # tidak ada step baru selama paused
    assert client.post(f"/api/uat/executions/{eid}/pause").status_code == 409
    assert client.post(f"/api/uat/executions/{eid}/resume").status_code == 200
    d = _wait_for(lambda: (x := _poll(client, eid))["status"] == "finished" and x)
    assert _steps_done(d) == 7


def test_stop_cancels_remaining_and_persists(env):
    client, site = env
    sid = _suite(site, n_cases=3, waits=6)
    eid = client.post("/api/uat/executions", json={"suite_id": sid, "timeout_ms": 3000}).json()["execution_id"]
    _wait_for(lambda: _steps_done(_poll(client, eid)) >= 2)
    assert client.post(f"/api/uat/executions/{eid}/stop").status_code == 200
    d = _wait_for(lambda: (x := _poll(client, eid))["status"] == "stopped" and x)
    assert d["events"][-1] == {**d["events"][-1], "type": "execution_end", "status": "stopped"}
    saved = client.get(f"/api/uat/executions/{eid}").json()
    assert saved["status"] == "stopped"
    assert sorted(r["status"] for r in saved["results"]) == ["CANCELLED"] * 3  # semua case tercatat
    assert all(s["status"] in ("PASSED", "CANCELLED") for r in saved["results"] for s in r["steps"])


def test_only_one_active_execution(env):
    client, site = env
    sid = _suite(site, n_cases=1, waits=6)
    eid = client.post("/api/uat/executions", json={"suite_id": sid, "timeout_ms": 3000}).json()["execution_id"]
    r = client.post("/api/uat/executions", json={"suite_id": sid})
    assert r.status_code == 409 and r.json()["detail"]["active"] == eid
    assert client.get("/api/uat/executions/active").json()["execution_id"] == eid


def test_retry_failed_runs_only_failed_cases(env):
    client, site = env
    ok = Case(code="OK", first_row=1, steps=[Step(order=1, row=1, action="buka", value="/", implemented=True)])
    bad = Case(code="BAD", first_row=1, steps=[Step(order=1, row=1, action="buka", value="/", implemented=True),
                                                Step(order=2, row=1, action="cek_teks", value="tidak ada", implemented=True)])
    store.save_import("P", site, "f.xlsx", [SheetResult(name="S", kind="structured", cases=[ok, bad])])
    sid = store.list_projects()[0]["suites"][0]["id"]
    e1 = client.post("/api/uat/executions", json={"suite_id": sid, "timeout_ms": 1500}).json()["execution_id"]
    _wait_for(lambda: _poll(client, e1)["status"] == "finished")
    e2 = client.post("/api/uat/executions", json={"suite_id": sid, "retry_of": e1, "timeout_ms": 1500}).json()["execution_id"]
    d = _wait_for(lambda: (x := _poll(client, e2))["status"] == "finished" and x)
    assert [c["code"] for c in d["events"][0]["cases"]] == ["BAD"]
    hist = client.get("/api/uat/executions").json()
    assert hist[0]["id"] == e2 and hist[1]["counts"] == {"PASSED": 1, "FAILED": 1}
    assert client.post("/api/uat/executions", json={"suite_id": sid, "retry_of": "x"}).status_code == 400


def test_runner_failure_is_reported_not_silent(env, monkeypatch):
    client, site = env
    sid = _suite(site, n_cases=1, waits=1)
    monkeypatch.setattr("uat.runner.launch", lambda *a: (_ for _ in ()).throw(RuntimeError("chrome hilang")))
    eid = client.post("/api/uat/executions", json={"suite_id": sid}).json()["execution_id"]
    d = _wait_for(lambda: (x := _poll(client, eid))["status"] == "failed" and x)
    assert any(e.get("kind") == "error" and "chrome hilang" in e["text"] for e in d["events"])
    assert client.get(f"/api/uat/executions/{eid}").json()["status"] == "failed"
