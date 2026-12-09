"""Query DB di awal dan di akhir run (watch_db)."""
import sqlite3

import pytest
from pydantic import ValidationError

from stresstest.config import DbWatchConfig, parse_scenario
from stresstest.report import build_html, build_markdown
from stresstest.runner import RunManager
from stresstest.watch import DbWatcher
from tests.test_e2e import stack  # noqa: F401


def _db(tmp_path, n=0):
    path = tmp_path / "t.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, qty INT)")
    con.executemany("INSERT INTO orders (status, qty) VALUES (?, ?)", [("paid", 1)] * n)
    con.commit()
    con.close()
    return path


def _insert(path, rows):
    con = sqlite3.connect(path)
    con.executemany("INSERT INTO orders (status, qty) VALUES (?, ?)", rows)
    con.commit()
    con.close()


def _cfg(path, **kw):
    return DbWatchConfig.model_validate({
        "url": f"sqlite:///{path}",
        "queries": [{"name": "jumlah", "query": "SELECT COUNT(*) AS n, COALESCE(SUM(qty), 0) AS qty FROM orders"},
                    {"name": "per_status", "query": "SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY status"}], **kw})


@pytest.mark.parametrize("bad", [
    {"queries": [{"name": "x", "query": "UPDATE orders SET qty = 0"}]},
    {"queries": [{"name": "x", "query": "SELECT 1; DELETE FROM orders"}]},
    {"queries": [{"name": "x", "query": "SELECT 1"}, {"name": "x", "query": "SELECT 2"}]},
    {"queries": []},
    {"queries": [{"name": "x", "query": "SELECT 1"}], "interval": 5},  # tidak ada polling, jadi interval ditolak
])
def test_config_rejects_writes_duplicates_and_interval(bad):
    with pytest.raises(ValidationError):
        DbWatchConfig.model_validate({"url": "sqlite://", **bad})


def test_queries_only_at_start_and_end(tmp_path, monkeypatch):
    path = _db(tmp_path, 3)
    calls = []
    import stresstest.checks as checks

    orig = checks.read_only_query
    monkeypatch.setattr(checks, "read_only_query", lambda *a, **k: calls.append(1) or orig(*a, **k))
    w = DbWatcher(_cfg(path), f"sqlite:///{path}", tmp_path / "watch_db.json").start()
    assert len(calls) == 2  # awal: satu kali per query
    _insert(path, [("paid", 2), ("failed", 1)])
    w.stop()
    w.stop()  # dipanggil ulang dari finally runner: tidak query lagi
    assert len(calls) == 4
    q = {x["name"]: x for x in w.snapshot()["queries"]}
    assert (q["jumlah"]["before"]["value"], q["jumlah"]["after"]["value"], q["jumlah"]["delta"]) == (3, 5, 2)
    assert q["jumlah"]["after"]["columns"] == ["n", "qty"] and q["jumlah"]["after"]["rows"] == [[5, 6]]
    assert q["per_status"]["before"]["rows"] == [["paid", 3]]
    assert q["per_status"]["after"]["rows"] == [["failed", 1], ["paid", 4]]
    assert q["per_status"]["delta"] is None  # nilai teks: tidak ada selisih
    assert (tmp_path / "watch_db.json").exists()


def test_query_error_is_reported_per_query(tmp_path):
    path = _db(tmp_path)
    cfg = DbWatchConfig.model_validate({"url": f"sqlite:///{path}", "alert_below": 1,
                                        "queries": [{"name": "salah", "query": "SELECT COUNT(*) FROM tidak_ada"},
                                                    {"name": "benar", "query": "SELECT COUNT(*) FROM orders"}]})
    w = DbWatcher(cfg, f"sqlite:///{path}", tmp_path / "w.json").start()
    w.stop()
    snap = w.snapshot()
    q = {x["name"]: x for x in snap["queries"]}
    assert "tidak_ada" in q["salah"]["error"] and q["benar"]["error"] is None
    assert q["benar"]["alert"] is True and snap["alerts"] == ["benar"]  # 0 < alert_below 1


def test_missing_connection_recorded_without_query(tmp_path):
    w = DbWatcher(_cfg(_db(tmp_path)), None, tmp_path / "w.json", url_error="StoreError: koneksi tidak ada").start()
    w.stop()
    snap = w.snapshot()
    assert snap["error"].startswith("StoreError") and snap["queries"][0]["before"] is None


def test_error_message_masks_password(tmp_path):
    w = DbWatcher(_cfg(_db(tmp_path)), "postgresql://u:s3cr3t@127.0.0.1:1/db", tmp_path / "w.json")
    assert w._mask("gagal konek postgresql://u:s3cr3t@127.0.0.1") == "gagal konek postgresql://u:***@127.0.0.1"


def test_run_with_watch_db_end_to_end(stack, tmp_path):  # noqa: F811
    s = parse_scenario(f"""
name: e2e_watch_db
host: http://127.0.0.1:9101
wait_min: 0.05
wait_max: 0.1
endpoints:
  - name: create_order
    method: POST
    path: /orders
    payload: {{mode: none, body: {{sku: S1, qty: 1, user: a@b.c}}}}
    expect_status: [201]
watch_db:
  url: "sqlite:///{stack['db']}"
  queries:
    - {{name: orders, query: "SELECT COUNT(*) FROM orders"}}
""")
    m = RunManager(tmp_path / "runs")
    meta = m.wait(m.start(s, users=3, spawn_rate=3, duration="4s", settle_seconds=1), timeout=60)
    assert meta["status"] == "finished", meta.get("error")
    q = meta["watch_db"]["queries"][0]
    ok = meta["summary"]["total"]["requests"] - meta["summary"]["total"]["failures"]
    assert q["delta"] == ok > 0  # selisih awal -> akhir = semua order sukses
    assert q["before"]["at"] < q["after"]["at"]
    assert "Query DB awal &amp; akhir run" in build_html(meta) and "| orders |" in build_markdown(meta)


def test_validate_reports_missing_or_wrong_type_connections(tmp_path):
    """Profil yang dirujuk tapi belum dibuat diperingatkan sebelum run (bukan baru error di hasil cek)."""
    from stresstest import app as app_mod
    from stresstest import connections

    connections.configure(tmp_path / "connections.json")
    try:
        connections.get_store().save(connections.Connection(name="redis_ticket", type="redis"))
        connections.get_store().save(connections.Connection(name="salah_tipe", type="redis"))
        v = app_mod.validate(app_mod.ScenarioIn(scenario="""
host: http://x.test
endpoints: [{name: a, path: /}]
checks:
  - {type: redis, name: ok, connection: redis_ticket, command: GET k}
  - {type: db, name: q1, connection: db_ticket, query: SELECT 1}
  - {type: db, name: q2, connection: salah_tipe, query: SELECT 1}
watch: {connection: redis_ticket, keys: [k]}
watch_db: {connection: db_ticket, queries: [{name: n, query: SELECT 1}]}
"""))
        probs = {p["name"]: p for p in v["connection_problems"]}
        assert set(probs) == {"db_ticket", "salah_tipe"}  # redis_ticket ada dan tipenya cocok
        assert probs["db_ticket"]["problem"] == "belum dibuat"
        assert probs["db_ticket"]["used_in"] == ["cek q1", "Query DB awal & akhir"]
        assert probs["salah_tipe"]["problem"] == "bertipe redis, bukan db"
    finally:
        connections.configure(None)


def test_adhoc_db_query_supports_params(tmp_path):
    from stresstest import app as app_mod

    path = _db(tmp_path, 2)
    _insert(path, [("failed", 5)])
    r = app_mod.adhoc_db(app_mod.DbIn(url=f"sqlite:///{path}", query="SELECT COUNT(*) FROM orders WHERE status = :s",
                                      params={"s": "paid"}))
    assert r["value"] == 2
