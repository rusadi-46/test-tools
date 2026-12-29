"""Locustfile kustom (dijalankan apa adanya) dan fitur engine untuk konversi skenario overquota."""
import subprocess
import sys

import pytest
from fastapi import HTTPException

from stresstest import app as app_mod
from stresstest import custom
from stresstest.checks import evaluate
from stresstest.config import RedisCheck, load_scenario, parse_scenario
from stresstest.payloads import render
from stresstest.runner import ROOT, RunManager
from stresstest.runtime import is_throttled
from tests.test_e2e import stack  # noqa: F401

SAMPLE = '''"""Uji contoh.

Baris kedua petunjuk."""
import os
from locust import HttpUser, tag, task

HOST = os.getenv("LOCUST_HOST", "http://x.test")
QUOTA = int(os.environ.get("SISA_QUOTA", "10"))
TOKEN = os.getenv("API_TOKEN")
DAY = os.getenv("DAY", str(1 + 1))
EMPTY = os.getenv("EMPTY", "")


class U(HttpUser):
    @tag("a", "b")
    @task
    def one(self):
        pass

    @tag("c")
    @task
    def two(self):
        pass
'''


def test_inspect_reads_tags_env_doc_without_executing(tmp_path):
    f = tmp_path / "sample.py"
    f.write_text(SAMPLE + "\nraise SystemExit('tidak boleh dieksekusi')\n", encoding="utf-8")
    info = custom.inspect_file(f)
    assert info["tags"] == ["a", "b", "c"]
    assert [(e["name"], e["default"], e["computed"], e["secret"]) for e in info["env"]] == [
        ("LOCUST_HOST", "http://x.test", False, False), ("SISA_QUOTA", "10", False, False), ("API_TOKEN", None, False, True),
        ("DAY", None, True, False), ("EMPTY", "", False, False)]
    assert info["doc"].startswith("Uji contoh.")


def test_user_locustfile_is_inspectable():
    info = custom.inspect_file(custom.LOCUSTFILE_DIR / "overquota_order.py")
    assert {"quota_rebutan", "limit_user", "n03_bersamaan"} <= set(info["tags"])
    assert {"semua_status", "s13_antar_channel", "tier_rebutan", "n04_callback_dobel"} <= set(info["tags"])
    assert {"CHANNEL", "SISA_QUOTA_AWAL", "TICKET_ID", "QTY_INCLUDE"} <= {e["name"] for e in info["env"]}
    assert len(info["env"]) <= 60  # batas env di POST /api/runs/custom


@pytest.mark.parametrize("tag, kelas", [("quota_rebutan", "OverquotaUser"), ("n04_callback_dobel", "CallbackUser"),
                                        ("semua_status", "StatusUser")])
def test_overquota_class_follows_tag(tag, kelas):
    """UI tidak mengirim nama kelas, jadi file harus memilihnya sendiri dari tag."""
    code = ("import sys; from types import SimpleNamespace as N; sys.path.insert(0, 'locustfiles'); import overquota_order as o; "
            "e = N(parsed_options=N(tags=[sys.argv[1]], user_classes=[]), user_classes=[o.OverquotaUser, o.CallbackUser, o.StatusUser]); "
            "o._pilih_kelas(e); print(*[u.__name__ for u in e.user_classes])")
    out = subprocess.run([sys.executable, "-B", "-c", code, tag], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == [kelas], out.stderr


@pytest.mark.parametrize("name", ["../x.py", "a/b.py", "x.sh", "", "x" * 70 + ".py"])
def test_resolve_file_rejects_bad_names(name):
    with pytest.raises(custom.CustomError):
        custom.resolve_file(name)


@pytest.mark.parametrize("env", [{"PYTHONPATH": "/tmp"}, {"LD_PRELOAD": "x"}, {"STRESS_LIVE_FILE": "/tmp/x"},
                                 {"PATH": "/tmp"}, {"bad-name": "1"}, {"OK": "x\x00"}])
def test_validate_env_blocks_runner_variables(env):
    with pytest.raises(custom.CustomError):
        custom.validate_env(env)


def test_validate_env_and_mask():
    env = custom.validate_env({"CHANNEL": "pwa", "API_TOKEN": "rahasia", "PROXY_URL": "http://u:p@proxy:3128"})
    assert custom.mask_env(env) == {"CHANNEL": "pwa", "API_TOKEN": "***", "PROXY_URL": "http://***@proxy:3128"}


def test_script_summary_stops_before_locust_table():
    log = "x\n=== RINGKASAN TEST ===\nOrder sukses : 3\nHASIL : FAIL\n\nType     Name   # reqs\n-----|-----\n"
    assert custom.script_summary(log) == "=== RINGKASAN TEST ===\nOrder sukses : 3\nHASIL : FAIL"
    assert custom.script_summary("tanpa penanda") is None


def test_api_custom_run_validation(monkeypatch, tmp_path):
    monkeypatch.setattr(custom, "LOCUSTFILE_DIR", tmp_path)
    (tmp_path / "ok.py").write_text(SAMPLE, encoding="utf-8")
    (tmp_path / "rusak.py").write_text("def (:\n", encoding="utf-8")
    listed = {f["name"]: f for f in app_mod.list_locustfiles()}
    assert listed["ok.py"]["tags"] == ["a", "b", "c"] and "SyntaxError" in listed["rusak.py"]["error"]
    for body in ({"file": "../ok.py"}, {"file": "ok.py", "env": {"PYTHONPATH": "x"}},
                 {"file": "ok.py", "tags": ["a b"]}, {"file": "ok.py", "duration": "10x"}):
        with pytest.raises(HTTPException) as exc:
            app_mod.start_custom_run(app_mod.CustomRunIn(**body))
        assert exc.value.status_code == 400


# ---------- fitur engine untuk konversi YAML ----------
class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("bukan json")
        return self._body


def test_throttle_json_matches_body_fields():
    s = parse_scenario("""
host: http://x.test
endpoints:
  - name: order
    method: POST
    path: /order
    throttle_json: {status: [401], message_key: [error_limit_quota, error_limit_quota_reduce]}
""")
    ep = s.endpoints[0]
    assert is_throttled(ep, _Resp(200, {"status": 401, "message_key": "error_limit_quota_reduce"}))
    assert not is_throttled(ep, _Resp(200, {"status": 401, "message_key": "invalid_nik"}))
    assert not is_throttled(ep, _Resp(200, {"status": 200, "order_id": "X"}))
    assert not is_throttled(ep, _Resp(200, None))


def test_negative_success_reference_for_decreasing_counter():
    chk = RedisCheck(name="q", url="redis://x", command="GET k", expect={"mode": "delta", "op": "==", "value": "-@success:order"})
    counts = {"order": {"requests": 10, "failures": 0, "throttled": 6, "success": 4}}
    assert evaluate(chk, {"value": "10"}, {"value": "6"}, counts)["passed"] is True
    assert evaluate(chk, {"value": "10"}, {"value": "5"}, counts)["passed"] is False


def test_today_builtin():
    import time
    assert render("{{today}}", {}) == time.strftime("%Y-%m-%d")


@pytest.mark.parametrize("name", ["overquota_rebutan", "overquota_qty_acak", "overquota_over_request",
                                  "overquota_ktp_valid", "overquota_ktp_invalid"])
def test_converted_overquota_scenarios_are_valid(name):
    s = load_scenario(ROOT / "scenarios" / f"{name}.yaml")
    ep = s.endpoints[0]
    assert ep.path == "/order/stresstest" and ep.throttle_json["message_key"] == ["error_limit_quota", "error_limit_quota_reduce"]
    assert ep.payload.body["transaction_type"] == "redis"


class _KtpResp:
    status_code = 200

    def __init__(self, body):
        self._body, self.text, self.headers = body, str(body), {}

    def json(self):
        return self._body


@pytest.mark.parametrize("name, sukses_ok, nik_ok", [("overquota_ktp_valid", True, False), ("overquota_ktp_invalid", False, True)])
def test_ktp_scenarios_judge_like_locustfile(monkeypatch, name, sukses_ok, nik_ok):
    """Penilaian sama dengan overquota_order.py: valid -> invalid_nik gagal; invalid -> order sukses gagal."""
    from stresstest.runtime import build_request, check_response
    monkeypatch.setenv("NIK_PREFIX_VALID", "3275")
    s = load_scenario(ROOT / "scenarios" / f"{name}.yaml")
    ep = s.endpoints[0]
    nik = build_request(s, ep, {})[1]["json"]["nik"]
    assert len(nik) == 16 and nik.isdigit() and nik.startswith("3275" if name.endswith("valid") and not name.endswith("invalid") else "99")
    assert (check_response(ep, _KtpResp({"status": 200, "order_id": "X"})) is None) is sukses_ok
    assert (check_response(ep, _KtpResp({"status": 401, "message_key": "invalid_nik"})) is None) is nik_ok
    assert is_throttled(ep, _KtpResp({"status": 401, "message_key": "error_limit_quota"}))


# ---------- end-to-end ----------
E2E_FILE = '''"""Locustfile kustom untuk test."""
import os
from locust import HttpUser, between, events, tag, task


class U(HttpUser):
    host = os.getenv("LOCUST_HOST", "http://127.0.0.1:9")
    wait_time = between(0.05, 0.1)

    @tag("sehat")
    @task
    def health(self):
        self.client.get("/health")

    @tag("lain")
    @task
    def other(self):
        self.client.get("/tidak-ada")


@events.quitting.add_listener
def _ringkasan(environment, **kw):
    print("=== RINGKASAN TEST ===")
    print("HASIL : FAIL")
    environment.process_exit_code = int(os.getenv("EXIT_CODE", "0"))
'''


def test_custom_run_end_to_end(stack, tmp_path):  # noqa: F811
    f = tmp_path / "kustom.py"
    f.write_text(E2E_FILE, encoding="utf-8")
    m = RunManager(tmp_path / "runs")
    rid = m.start_custom(f, tags=["sehat"], env={"LOCUST_HOST": "http://127.0.0.1:9101", "EXIT_CODE": "1"},
                         users=2, spawn_rate=2, duration="4s")
    meta = m.wait(rid, timeout=60)
    assert meta["status"] == "finished", meta.get("error")
    assert meta["mode"] == "locustfile" and meta["exit_code"] == 1
    assert meta["params"]["tags"] == ["sehat"] and meta["params"]["host"] == "http://127.0.0.1:9101"
    names = {e["name"] for e in meta["summary"]["entries"]}
    assert names == {"/health"}  # tag "lain" tidak ikut jalan
    assert meta["summary"]["total"]["failures"] == 0 and meta["summary"]["series"]
    assert meta["script_summary"].startswith("=== RINGKASAN TEST ===") and "HASIL : FAIL" in meta["script_summary"]


def test_custom_run_with_watch_db(stack, tmp_path):  # noqa: F811
    """Mode Locustfile juga menjalankan query DB di awal dan di akhir run."""
    from stresstest.config import DbWatchConfig

    f = tmp_path / "kustom.py"
    f.write_text(E2E_FILE, encoding="utf-8")
    cfg = DbWatchConfig.model_validate({"url": f"sqlite:///{stack['db']}",
                                        "queries": [{"name": "orders", "query": "SELECT COUNT(*) FROM orders"}]})
    m = RunManager(tmp_path / "runs")
    rid = m.start_custom(f, tags=["sehat"], env={"LOCUST_HOST": "http://127.0.0.1:9101"}, users=1, spawn_rate=1,
                         duration="2s", watch_db=cfg, settle_seconds=0.2)
    meta = m.wait(rid, timeout=60)
    assert meta["status"] == "finished", meta.get("error")
    q = meta["watch_db"]["queries"][0]
    assert q["before"]["error"] is None and q["after"]["error"] is None
    assert q["delta"] == 0  # tag "sehat" hanya GET /health, tidak membuat order
    assert q["before"]["at"] < q["after"]["at"]


def test_custom_run_api_accepts_watch_db():
    body = app_mod.CustomRunIn(file="x.py", watch_db={"connection": "db_ticket", "queries": [{"name": "q", "query": "SELECT 1"}]})
    assert body.watch_db.queries[0].name == "q"
    with pytest.raises(ValueError):
        app_mod.CustomRunIn(file="x.py", watch_db={"connection": "db_ticket", "queries": [{"name": "q", "query": "DELETE FROM t"}]})
