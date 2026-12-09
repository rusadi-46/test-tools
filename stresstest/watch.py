"""Pemantau key Redis selama run (mis. sisa quota per tiket).

Dirancang agar ringan untuk Redis target dan server console:
- per sampel hanya satu MGET (dipecah per 100 key), satu koneksi dipakai ulang;
- pola key di-resolve lewat SCAN berbatas (bukan KEYS), di awal lalu tiap rescan_seconds;
- berjalan di thread latar server console, bukan di proses Locust, jadi tidak mengganggu generator beban;
- riwayat di memori dibatasi, file ditulis tiap beberapa detik dalam bentuk ringkas (downsample).
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import redis

from .config import WatchConfig, expand_env
from .payloads import render

MGET_CHUNK = 100
SCAN_COUNT = 1000        # key yang diperiksa Redis per panggilan SCAN
SCAN_MAX_CALLS = 100     # batas panggilan per scan (~100 ribu key diperiksa), agar keyspace besar tidak disapu terus
MAX_POINTS = 3600        # titik per key di memori; lebih dari ini diringkas setengah
VIEW_POINTS = 240        # titik per key yang dikirim ke UI / file
WRITE_EVERY = 5.0        # detik antar penulisan file
SOCKET_TIMEOUT = 2.0


def resolve_keys(templates: list[str]) -> list[str]:
    return [expand_env(str(render(k, {}))) for k in templates]


def scan_pattern(client, pattern: str, limit: int) -> tuple[list[str], bool]:
    """SCAN berbatas. Mengembalikan (key terurut, terpotong?)."""
    found: set[str] = set()
    cursor, calls = 0, 0
    while True:
        cursor, batch = client.scan(cursor=cursor, match=pattern, count=SCAN_COUNT)
        found.update(batch)
        calls += 1
        if len(found) >= limit:
            return sorted(found)[:limit], True
        if cursor == 0:
            return sorted(found), False
        if calls >= SCAN_MAX_CALLS:
            return sorted(found), True


def _num(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _downsample(xs: list, n: int) -> list:
    if len(xs) <= n:
        return list(xs)
    step = len(xs) / n
    out = [xs[int(i * step)] for i in range(n - 1)]
    return out + [xs[-1]]  # titik terakhir selalu ikut


def make_client(url: str):
    return redis.Redis.from_url(url, decode_responses=True, socket_timeout=SOCKET_TIMEOUT,
                                socket_connect_timeout=SOCKET_TIMEOUT)


def preview(cfg: WatchConfig, url: str) -> dict:
    """Resolve key dan baca nilainya sekali, untuk tombol "Tes" di UI."""
    client = make_client(url)
    try:
        keys = resolve_keys(cfg.keys)
        truncated = False
        if cfg.pattern:
            pat = resolve_keys([cfg.pattern])[0]
            scanned, truncated = scan_pattern(client, pat, cfg.max_keys)
            keys = list(dict.fromkeys(keys + scanned))[:cfg.max_keys]
        values = []
        for i in range(0, len(keys), MGET_CHUNK):
            values += client.mget(keys[i:i + MGET_CHUNK])
        return {"keys": [{"key": k, "value": v} for k, v in zip(keys, values)], "truncated": truncated}
    finally:
        client.close()


class RedisWatcher:
    def __init__(self, cfg: WatchConfig, url: str | None, out: Path, url_error: str | None = None):
        self.cfg, self.url, self.out = cfg, url, out
        self.t0 = time.time()
        self.times: list[float] = []
        self.series: dict[str, list[float | None]] = {}
        self.stats: dict[str, dict] = {}
        self.raw: dict[str, str | None] = {}
        self.error: str | None = url_error
        self.errors = 1 if url_error else 0
        self.truncated = False
        self.pattern_resolved: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ----- siklus hidup -----
    def start(self) -> "RedisWatcher":
        if self.url:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        else:
            self._write()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=SOCKET_TIMEOUT * 3 + 2)
        self._write()

    # ----- sampling -----
    def _loop(self) -> None:
        client = make_client(self.url)
        fixed = resolve_keys(self.cfg.keys)
        keys: list[str] = list(fixed)
        next_scan = 0.0
        last_write = 0.0
        delay = self.cfg.interval
        try:
            while True:
                started = time.time()
                try:
                    if self.cfg.pattern and (next_scan == 0.0 or (self.cfg.rescan_seconds and started >= next_scan)):
                        self.pattern_resolved = resolve_keys([self.cfg.pattern])[0]
                        scanned, self.truncated = scan_pattern(client, self.pattern_resolved, self.cfg.max_keys)
                        keys = list(dict.fromkeys(fixed + scanned))[:self.cfg.max_keys]
                        next_scan = started + (self.cfg.rescan_seconds or float("inf"))
                    self._sample(client, keys, started)
                    self.error, delay = None, self.cfg.interval
                except (redis.RedisError, OSError, ValueError) as exc:
                    # Redis bermasalah: catat, lalu perlambat agar tidak menambah beban
                    self.error = f"{type(exc).__name__}: {exc}"
                    self.errors += 1
                    delay = min(delay * 2, 10.0)
                if time.time() - last_write >= WRITE_EVERY:
                    self._write()
                    last_write = time.time()
                if self._stop.wait(max(0.0, delay - (time.time() - started))):
                    break
            try:
                self._sample(client, keys, time.time())  # sampel final setelah run berhenti
            except (redis.RedisError, OSError, ValueError) as exc:
                self.error = f"{type(exc).__name__}: {exc}"
        finally:
            client.close()

    def _sample(self, client, keys: list[str], now: float) -> None:
        values: list[Any] = []
        for i in range(0, len(keys), MGET_CHUNK):
            values += client.mget(keys[i:i + MGET_CHUNK])
        self._record(list(zip(keys, values)), now)

    def _record(self, pairs: list[tuple[str, Any]], now: float) -> None:
        """Simpan satu sampel: (nama key/query, nilai mentah) per item."""
        with self._lock:
            n = len(self.times)
            self.times.append(round(now - self.t0, 1))
            for k, raw in pairs:
                v = _num(raw)
                s = self.series.setdefault(k, [None] * n)  # key yang baru muncul diisi None di belakang
                s.append(v)
                self.raw[k] = None if raw is None else str(raw)[:120]
                st = self.stats.setdefault(k, {"first": v, "min": v, "max": v, "changes": 0, "last": v})
                if st["first"] is None:
                    st["first"] = v
                if v is not None:
                    st["min"] = v if st["min"] is None else min(st["min"], v)
                    st["max"] = v if st["max"] is None else max(st["max"], v)
                    if st["last"] is not None and v != st["last"]:
                        st["changes"] += 1
                    st["last"] = v
            for k, s in self.series.items():  # key yang hilang dari hasil scan tetap sejajar
                if len(s) < len(self.times):
                    s.append(None)
            if len(self.times) > MAX_POINTS:
                self.times = self.times[::2]
                self.series = {k: s[::2] for k, s in self.series.items()}

    # ----- keluaran -----
    def _view(self) -> tuple[list[float], list[dict]]:
        """Deret waktu (diringkas) dan ringkasan per key, key bermasalah/berubah terbanyak di atas."""
        with self._lock:
            idx = _downsample(list(range(len(self.times))), VIEW_POINTS)
            times = [self.times[i] for i in idx]
            below = self.cfg.alert_below
            keys = []
            for k, st in self.stats.items():
                alert = below is not None and st["min"] is not None and st["min"] < below
                delta = None if st["first"] is None or st["last"] is None else st["last"] - st["first"]
                keys.append({"key": k, **st, "delta": delta, "raw": self.raw.get(k), "alert": alert,
                             "series": [self.series[k][i] for i in idx]})
        keys.sort(key=lambda x: (not x["alert"], -abs(x["delta"] or 0), x["key"]))
        return times, keys

    def snapshot(self) -> dict:
        times, keys = self._view()
        return {"config": {"connection": self.cfg.connection, "keys": self.cfg.keys, "pattern": self.cfg.pattern,
                           "pattern_resolved": self.pattern_resolved, "interval": self.cfg.interval,
                           "max_keys": self.cfg.max_keys, "alert_below": self.cfg.alert_below},
                "samples": len(self.times), "times": times, "keys": keys, "truncated": self.truncated,
                "error": self.error, "errors": self.errors,
                "alerts": [k["key"] for k in keys if k["alert"]]}

    def _write(self) -> None:
        tmp = self.out.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.snapshot(), default=str), encoding="utf-8")
        os.replace(tmp, self.out)


class DbWatcher:
    """Query DB read-only selama run (watch_db): dijalankan sekali di awal dan sekali di akhir run saja.

    Tidak ada polling berkala, jadi DB yang sedang diuji hanya menerima dua kali query per item.
    Koneksi dibuka per pengambilan lalu ditutup, tidak ditahan sepanjang run.
    """

    def __init__(self, cfg, url: str | None, out: Path, url_error: str | None = None):
        self.cfg, self.url, self.out = cfg, url, out
        self.t0 = time.time()
        self.error: str | None = url_error
        self.results: dict[str, dict] = {q.name: {"before": None, "after": None} for q in cfg.queries}
        self._stopped = False

    def start(self) -> "DbWatcher":
        if self.url:
            self._take("before")
        self._write()
        return self

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self.url:
            self._take("after")
        self._write()

    def _take(self, phase: str) -> None:
        from sqlalchemy import create_engine
        from sqlalchemy.exc import SQLAlchemyError

        from .checks import read_only_query

        at = round(time.time() - self.t0, 1)
        try:
            engine = create_engine(self.url, poolclass=_null_pool(), connect_args=_db_connect_args(self.url))
        except (SQLAlchemyError, ValueError, ImportError) as exc:  # URL/driver tidak valid
            self.error = self._mask(f"{type(exc).__name__}: {exc}")
            return
        try:
            for q in self.cfg.queries:
                t = time.perf_counter()
                try:
                    with engine.connect() as conn:
                        res = {**read_only_query(conn, q.query, q.params, self.cfg.max_rows), "error": None}
                except (SQLAlchemyError, OSError, ValueError) as exc:
                    res = {"columns": [], "rows": [], "value": None, "error": self._mask(f"{type(exc).__name__}: {exc}")[:300]}
                res["ms"] = round((time.perf_counter() - t) * 1000, 1)
                res["at"] = at
                self.results[q.name][phase] = res
        finally:
            engine.dispose()

    def _mask(self, msg: str) -> str:
        """Pesan error driver bisa memuat URL koneksi; password tidak boleh ikut tersimpan."""
        from sqlalchemy.engine import make_url

        try:
            pw = make_url(self.url).password
        except Exception:  # URL tidak bisa diurai: tidak ada password yang bisa dikenali
            return msg
        return msg.replace(str(pw), "***") if pw else msg

    def snapshot(self) -> dict:
        below = self.cfg.alert_below
        queries = []
        for q in self.cfg.queries:
            r = self.results[q.name]
            b, a = _num((r["before"] or {}).get("value")), _num((r["after"] or {}).get("value"))
            alert = below is not None and any(v is not None and v < below for v in (b, a))
            queries.append({"name": q.name, "query": q.query, "before": r["before"], "after": r["after"],
                            "delta": None if b is None or a is None else a - b, "alert": alert,
                            "error": next((x["error"] for x in (r["after"], r["before"]) if x and x["error"]), None)})
        return {"config": {"connection": self.cfg.connection, "max_rows": self.cfg.max_rows, "alert_below": below},
                "queries": queries, "error": self.error, "alerts": [q["name"] for q in queries if q["alert"]]}

    def _write(self) -> None:
        tmp = self.out.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.snapshot(), default=str), encoding="utf-8")
        os.replace(tmp, self.out)


def _null_pool():
    from sqlalchemy.pool import NullPool

    return NullPool


def _db_connect_args(url: str) -> dict:
    """Batas waktu koneksi agar DB yang lambat tidak menggantung thread pemantau."""
    if url.startswith(("mysql", "mariadb")):
        return {"connect_timeout": 5, "read_timeout": 30}
    if url.startswith("postgresql"):
        return {"connect_timeout": 5}
    return {}


class LiveWatch:
    """Satu pemantau mandiri (tanpa run) di server console.

    Hanya satu yang aktif: memulai yang baru menghentikan yang lama, jadi beban ke Redis tidak menumpuk.
    Berhenti otomatis setelah batas waktu agar pemantau yang terlupa tidak terus membaca Redis.
    """

    def __init__(self, out: Path):
        self.out = out
        self.watcher: RedisWatcher | None = None
        self.started: float | None = None
        self.until: float | None = None
        self.stopped_at: float | None = None
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()

    def start(self, cfg: WatchConfig, url: str | None, url_error: str | None, minutes: int) -> dict:
        with self._lock:
            self._stop_locked()
            self.out.parent.mkdir(parents=True, exist_ok=True)
            self.watcher = RedisWatcher(cfg, url, self.out, url_error=url_error).start()
            self.started, self.stopped_at = time.time(), None
            self.until = self.started + minutes * 60
            self._timer = threading.Timer(minutes * 60, self.stop)
            self._timer.daemon = True
            self._timer.start()
        return self.status()

    def stop(self) -> bool:
        with self._lock:
            return self._stop_locked()

    def _stop_locked(self) -> bool:
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if not self.watcher or self.stopped_at:
            return False
        self.watcher.stop()
        self.stopped_at = time.time()
        return True

    def status(self) -> dict:
        w = self.watcher
        return {"active": bool(w and not self.stopped_at), "started": self.started, "until": self.until,
                "stopped_at": self.stopped_at, "watch": w.snapshot() if w else None}
