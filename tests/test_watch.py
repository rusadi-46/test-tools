"""Watch Redis: validasi konfigurasi, SCAN berbatas, sampling, dan integrasi ke run."""
import threading
import time

import pytest
import redis

from stresstest import app as app_mod
from stresstest.config import WatchConfig, parse_scenario
from stresstest.report import build_html, build_markdown
from stresstest.runner import RunManager
from stresstest.watch import LiveWatch, RedisWatcher, preview, scan_pattern
from tests.test_e2e import stack  # noqa: F401

URL = "redis://127.0.0.1:6399/0"


@pytest.fixture
def r(stack):  # noqa: F811
    c = redis.Redis.from_url(URL, decode_responses=True)
    for k in c.scan_iter("wt:*"):
        c.delete(k)
    yield c
    for k in c.scan_iter("wt:*"):
        c.delete(k)
    c.close()


def test_config_validation():
    with pytest.raises(ValueError, match="keys"):
        WatchConfig(connection="x")
    with pytest.raises(ValueError, match="salah satu"):
        WatchConfig(keys=["a"])
    with pytest.raises(ValueError, match="today"):
        WatchConfig(url=URL, keys=["q_{{uuid}}"])
    with pytest.raises(ValueError):
        WatchConfig(url=URL, keys=["a"], interval=0.2)  # minimal 1 dtk agar Redis tidak dibebani
    w = WatchConfig(url=URL, keys=["  a ", ""], pattern="q_{{today_compact}}_*")
    assert w.keys == ["a"] and w.alert_below == 0


def test_scan_pattern_is_bounded(r):
    for i in range(30):
        r.set(f"wt:scan:{i:02d}", i)
    keys, truncated = scan_pattern(r, "wt:scan:*", 10)
    assert len(keys) == 10 and truncated
    keys, truncated = scan_pattern(r, "wt:scan:*", 50)
    assert len(keys) == 30 and not truncated


def test_preview_resolves_templates_and_pattern(r, monkeypatch):
    monkeypatch.setenv("WT_KEY", "wt:env")
    r.set("wt:env", "7")
    r.set(f"wt:day:{time.strftime('%Y%m%d')}", "3")
    out = preview(WatchConfig(url=URL, keys=["${WT_KEY}", "wt:tidak_ada"], pattern="wt:day:{{today_compact}}"), URL)
    assert out["keys"] == [{"key": "wt:env", "value": "7"}, {"key": "wt:tidak_ada", "value": None},
                           {"key": f"wt:day:{time.strftime('%Y%m%d')}", "value": "3"}]


def test_watcher_records_series_and_flags_negative(r, tmp_path):
    r.set("wt:quota", 2)
    w = RedisWatcher(WatchConfig(url=URL, keys=["wt:quota", "wt:teks"], interval=1), URL, tmp_path / "watch.json").start()
    r.set("wt:teks", "bukan-angka")
    time.sleep(1.3)
    r.decr("wt:quota", 3)  # oversell: 2 -> -1
    time.sleep(1.2)
    w.stop()
    snap = w.snapshot()
    q = next(k for k in snap["keys"] if k["key"] == "wt:quota")
    t = next(k for k in snap["keys"] if k["key"] == "wt:teks")
    assert (q["first"], q["last"], q["min"], q["delta"], q["alert"]) == (2, -1, -1, -3, True)
    assert snap["alerts"] == ["wt:quota"] and snap["keys"][0]["key"] == "wt:quota"  # key bermasalah di atas
    assert t["last"] is None and t["raw"] == "bukan-angka" and not t["alert"]
    assert snap["samples"] >= 3 and len(q["series"]) == len(snap["times"])
    assert (tmp_path / "watch.json").exists()


def test_watcher_unreachable_redis_backs_off(tmp_path):
    cfg = WatchConfig(url="redis://127.0.0.1:1/0", keys=["a"], interval=1)
    w = RedisWatcher(cfg, "redis://127.0.0.1:1/0", tmp_path / "watch.json").start()
    time.sleep(1.5)
    w.stop()
    snap = w.snapshot()
    assert snap["samples"] == 0 and "ConnectionError" in snap["error"] and snap["errors"] <= 3


def test_watch_preview_api_rejects_bad_config():
    with pytest.raises(app_mod.HTTPException) as exc:
        app_mod.watch_preview(app_mod.WatchPreviewIn(watch={"url": URL}))
    assert exc.value.status_code == 400


def test_run_with_watch_end_to_end(stack, r, tmp_path):  # noqa: F811
    r.set("wt:run", 100)
    s = parse_scenario(f"""
host: http://127.0.0.1:9101
wait_min: 0.05
wait_max: 0.1
endpoints:
  - {{name: health, path: /health}}
watch: {{url: "{URL}", keys: [wt:run], pattern: "wt:run*", interval: 1}}
""")
    m = RunManager(tmp_path / "runs")
    rid = m.start(s, users=2, spawn_rate=2, duration="3s", run_checks_enabled=False)
    time.sleep(2)
    r.decr("wt:run", 5)
    meta = m.wait(rid, timeout=60)
    assert meta["status"] == "finished", meta.get("error")
    k = meta["watch"]["keys"][0]
    assert k["key"] == "wt:run" and k["first"] == 100 and k["last"] == 95 and not k["alert"]
    assert len(meta["watch"]["keys"]) == 1  # key persis dan hasil pola tidak digandakan
    assert "Watch Redis" in build_html(meta) and "`wt:run`" in build_markdown(meta)


def test_run_with_missing_connection_still_runs(stack, tmp_path):  # noqa: F811
    s = parse_scenario("""
host: http://127.0.0.1:9101
endpoints:
  - {name: health, path: /health}
watch: {connection: profil_tidak_ada, keys: [x]}
""")
    m = RunManager(tmp_path / "runs")
    meta = m.wait(m.start(s, users=1, spawn_rate=1, duration="2s", run_checks_enabled=False), timeout=60)
    assert meta["status"] == "finished" and meta["watch"]["samples"] == 0 and meta["watch"]["error"]


def test_live_watch_start_replace_stop(r, tmp_path):
    lw = LiveWatch(tmp_path / "sub" / "live.json")
    assert lw.status() == {"active": False, "started": None, "until": None, "stopped_at": None, "watch": None}
    r.set("wt:live", 5)
    st = lw.start(WatchConfig(url=URL, keys=["wt:live"]), URL, None, minutes=1)
    assert st["active"] and st["until"] - st["started"] == 60
    first = lw.watcher
    lw.start(WatchConfig(url=URL, keys=["wt:live"]), URL, None, minutes=1)  # yang lama dihentikan, tidak menumpuk
    assert first._stop.is_set() and lw.watcher is not first
    time.sleep(1.2)
    r.decr("wt:live", 6)
    time.sleep(1.2)
    assert lw.stop() and not lw.stop()
    st = lw.status()
    k = st["watch"]["keys"][0]
    assert not st["active"] and st["stopped_at"] and (k["first"], k["last"], k["alert"]) == (5, -1, True)
    assert (tmp_path / "sub" / "live.json").exists()


def test_live_watch_auto_stops(r, tmp_path, monkeypatch):
    real_timer = threading.Timer
    monkeypatch.setattr("stresstest.watch.threading.Timer", lambda sec, fn: real_timer(0.2, fn))  # batas waktu dipercepat
    lw = LiveWatch(tmp_path / "live.json")
    lw.start(WatchConfig(url=URL, keys=["wt:x"]), URL, None, minutes=1)
    deadline = time.time() + 8
    while lw.status()["active"] and time.time() < deadline:
        time.sleep(0.1)
    assert not lw.status()["active"] and lw.status()["stopped_at"]


def test_live_watch_api_validation_and_bad_connection():
    with pytest.raises(app_mod.HTTPException) as exc:
        app_mod.live_watch_start(app_mod.LiveWatchIn(watch={"url": URL}))
    assert exc.value.status_code == 400
    with pytest.raises(app_mod.HTTPException) as exc:
        app_mod.live_watch_start(app_mod.LiveWatchIn(watch={"connection": "profil_tidak_ada", "keys": ["a"]}))
    assert exc.value.status_code == 400
    with pytest.raises(ValueError):
        app_mod.LiveWatchIn(watch={}, minutes=0)
