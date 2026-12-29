"""Kunci run tidak boleh macet saat disk gagal ditulis; Riwayat bisa memuat lebih dari 30 run."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from stresstest import app as app_mod
from stresstest.config import parse_scenario
from stresstest.runner import RunManager

SCENARIO = "host: http://x.test\nendpoints: [{name: a, path: /a}]\n"


def _disk_penuh(*_args):
    raise OSError("disk penuh")


def test_start_gagal_menyimpan_tidak_mengunci_run(tmp_path, monkeypatch):
    mgr = RunManager(tmp_path / "runs")
    monkeypatch.setattr(mgr, "_save", _disk_penuh)
    with pytest.raises(OSError):
        mgr.start(parse_scenario(SCENARIO), users=1, spawn_rate=1, duration="1s")
    assert mgr.current_id() is None
    assert list((tmp_path / "runs").iterdir()) == []


def test_start_custom_gagal_menyimpan_tidak_mengunci_run(tmp_path, monkeypatch):
    mgr = RunManager(tmp_path / "runs")
    monkeypatch.setattr(mgr, "_save", _disk_penuh)
    with pytest.raises(OSError):
        mgr.start_custom(tmp_path / "a.py", tags=[], env={}, users=1, spawn_rate=1, duration="1s")
    assert mgr.current_id() is None


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("custom", [False, True])
def test_worker_gagal_menyimpan_hasil_tetap_melepas_kunci(tmp_path, monkeypatch, custom):
    mgr = RunManager(tmp_path / "runs")
    asli = mgr._save

    def hanya_antrean(run_id, meta):
        if meta["status"] != "queued":
            _disk_penuh()
        asli(run_id, meta)

    monkeypatch.setattr(mgr, "_save", hanya_antrean)
    monkeypatch.setattr(mgr, "_exec", lambda *a: 0)
    if custom:
        mgr.start_custom(tmp_path / "a.py", tags=[], env={}, users=1, spawn_rate=1, duration="1s")
    else:
        mgr.start(parse_scenario(SCENARIO), users=1, spawn_rate=1, duration="1s", run_checks_enabled=False)
    batas = time.time() + 10
    while mgr.current_id() and time.time() < batas:
        time.sleep(0.05)
    assert mgr.current_id() is None


def test_api_riwayat_bisa_memuat_lebih_banyak(tmp_path, monkeypatch):
    mgr = RunManager(tmp_path / "runs")
    for i in range(35):
        d = tmp_path / "runs" / f"{i:012x}"
        d.mkdir()
        (d / "meta.json").write_text(json.dumps({"id": d.name, "started_at": i}), encoding="utf-8")
    monkeypatch.setattr(app_mod, "manager", mgr)
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    client = TestClient(app_mod.app)

    awal = client.get("/api/runs").json()
    semua = client.get("/api/runs?limit=100").json()
    assert (len(awal["history"]), awal["total"]) == (30, 35)
    assert (len(semua["history"]), semua["total"]) == (35, 35)
    assert client.get("/api/runs?limit=0").status_code == 422
