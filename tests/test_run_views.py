"""Data untuk tab hasil di halaman Uji Beban: log, CSV exceptions, dan field statistik tambahan."""
import pytest
from fastapi import HTTPException

from stresstest import app as app_mod
from stresstest.config import parse_scenario
from stresstest.runner import RunManager
from tests.test_e2e import stack  # noqa: F401


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    m = RunManager(tmp_path / "runs")
    monkeypatch.setattr(app_mod, "manager", m)
    return m


def test_run_log_returns_tail(mgr):
    d = mgr.runs_dir / "abcdef012345"
    d.mkdir()
    (d / "locust.log").write_text("\n".join(f"baris {i}" for i in range(10)), encoding="utf-8")
    assert app_mod.run_log("abcdef012345", lines=3) == "baris 7\nbaris 8\nbaris 9"


def test_run_log_missing_file_is_empty_and_bad_id_404(mgr):
    (mgr.runs_dir / "abcdef012345").mkdir()
    assert app_mod.run_log("abcdef012345", lines=200) == ""
    with pytest.raises(HTTPException) as exc:
        app_mod.run_log("../etc", lines=10)
    assert exc.value.status_code == 404


def test_run_csv_exceptions(mgr):
    d = mgr.runs_dir / "abcdef012345"
    d.mkdir()
    with pytest.raises(HTTPException) as exc:
        app_mod.run_csv("abcdef012345", "exceptions")
    assert exc.value.status_code == 404  # belum ada file
    (d / "stats_exceptions.csv").write_text("Count,Message\n", encoding="utf-8")
    assert str(app_mod.run_csv("abcdef012345", "exceptions").path).endswith("stats_exceptions.csv")


def test_live_summary_has_locust_ui_fields(stack, tmp_path):  # noqa: F811
    s = parse_scenario("host: http://127.0.0.1:9101\nwait_min: 0.05\nwait_max: 0.1\nendpoints:\n  - {name: health, path: /health}\n")
    m = RunManager(tmp_path / "runs")
    meta = m.wait(m.start(s, users=2, spawn_rate=2, duration="4s", run_checks_enabled=False), timeout=60)
    assert meta["status"] == "finished", meta.get("error")
    sm = meta["summary"]
    e = sm["entries"][0]
    assert {"min", "fail_s", "avg_size"} <= e.keys() and e["avg_size"] > 0
    assert sm["exceptions"] == []
    assert all("p50" in p for p in sm["series"])


@pytest.mark.parametrize("name", ["redis ticket", "redis.ticket", "x" * 65])
def test_save_connection_bad_name_gives_readable_400(name):
    with pytest.raises(app_mod.HTTPException) as exc:
        app_mod.save_connection(name, {"type": "redis", "host": "127.0.0.1"})
    assert exc.value.status_code == 400 and exc.value.detail.startswith("nama koneksi hanya boleh")


def test_delete_run(tmp_path, monkeypatch):
    m = RunManager(tmp_path / "runs")
    monkeypatch.setattr(app_mod, "manager", m)
    d = tmp_path / "runs" / "abcdef123456"
    d.mkdir()
    (d / "meta.json").write_text('{"id": "abcdef123456"}')
    (tmp_path / "lain.txt").write_text("jangan terhapus")
    assert app_mod.delete_run("abcdef123456") == {"deleted": "abcdef123456"} and not d.exists()
    for bad in ["abcdef123456", "../lain.txt", "..", "ABCDEF123456"]:
        with pytest.raises(HTTPException) as exc:
            app_mod.delete_run(bad)
        assert exc.value.status_code == 404
    assert (tmp_path / "lain.txt").exists()


def test_delete_active_run_refused(tmp_path, monkeypatch):
    m = RunManager(tmp_path / "runs")
    monkeypatch.setattr(app_mod, "manager", m)
    (tmp_path / "runs" / "abcdef123456").mkdir()
    m._active = "abcdef123456"
    with pytest.raises(HTTPException) as exc:
        app_mod.delete_run("abcdef123456")
    assert exc.value.status_code == 409 and (tmp_path / "runs" / "abcdef123456").exists()


def test_index_is_revalidated_by_browser():
    """index.html harus dicek ulang browser agar versi CSS/JS (?v=) baru terpakai setelah update."""
    from stresstest.app import index

    r = index()
    assert r.headers["cache-control"] == "no-cache"
    assert "vuexy-theme.css?v=" in open(r.path, encoding="utf-8").read()



CSV_CHECK = """
from locust.stats import RequestStats
from stresstest import livestats
st = RequestStats()
st.total.start_time = 1000.0
e = st.get("/x", "GET")
for rt in (5.4, 6.2, 7.7):
    e.log(rt, 10)
e.log_error(RuntimeError("x"))
st.total.last_request_timestamp = 1010.0
row = livestats.stats_row(e)
assert row["rps_avg"] == round(e.total_rps, 2) == 0.3, row
assert row["fail_s_avg"] == 0.1, row
assert row["p99"] == int(e.get_response_time_percentile(0.99)) == 7 and isinstance(row["p99"], int), row
assert row["p90"] == int(e.get_response_time_percentile(0.90)) and row["p999"] == int(e.get_response_time_percentile(0.999)), row
print("ok")
"""


def test_live_row_matches_locust_csv_definitions():
    """RPS rata-rata = total_rps Locust (kolom Requests/s di CSV); percentile int seperti CSV.

    Dijalankan di subproses: import locust memanggil gevent monkey.patch_all yang mengganggu test lain."""
    import subprocess
    import sys

    from stresstest.runner import ROOT

    r = subprocess.run([sys.executable, "-c", CSV_CHECK], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip().endswith("ok"), r.stderr[-2000:]
