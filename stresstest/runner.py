"""Mengelola satu run Locust: cek sebelum, jalankan, cek sesudah, simpan hasil."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import math

from .analysis import stage_report
from .checks import endpoint_counts, evaluate, evaluate_endpoint_slo, evaluate_slo, run_checks
from .config import Scenario, missing_env
from .resources import ResourceMonitor

ROOT = Path(__file__).resolve().parent.parent
LOCUSTFILE = Path(__file__).resolve().parent / "locustfile.py"
LIVE_PLUGIN = Path(__file__).resolve().parent / "live_plugin.py"
DURATION_RE = re.compile(r"^(\d+[hms])+$|^\d+$")
USERS_PER_PROCESS = 100  # mode otomatis: 1 proses worker per 100 user


def cpu_count() -> int:
    return os.cpu_count() or 1


def resolve_processes(requested: int | None, users: int) -> int:
    """Jumlah proses Locust. None = otomatis (1 per 100 user, maks jumlah core). Windows tidak mendukung --processes."""
    if os.name == "nt":
        return 1
    n = math.ceil(users / USERS_PER_PROCESS) if requested is None else requested
    return max(1, min(n, cpu_count()))


def _process_args(n: int) -> list[str]:
    return ["--processes", str(n)] if n > 1 else []


class RunBusy(RuntimeError):
    pass


class RunManager:
    def __init__(self, runs_dir: Path):
        self.runs_dir = Path(runs_dir)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._active: str | None = None
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()

    # ----- penyimpanan -----
    def _dir(self, run_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{12}", run_id):
            raise KeyError(run_id)
        return self.runs_dir / run_id

    def _save(self, run_id: str, meta: dict) -> None:
        d = self._dir(run_id)
        tmp = d / "meta.json.tmp"
        tmp.write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, d / "meta.json")

    def get(self, run_id: str) -> dict:
        d = self._dir(run_id)
        if not (d / "meta.json").exists():
            raise KeyError(run_id)
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        live = d / "live.json"
        meta["live"] = json.loads(live.read_text(encoding="utf-8")) if live.exists() else None
        for key, fname in (("watch", "watch.json"), ("watch_db", "watch_db.json")):
            meta[key] = None
            wf = d / fname
            if wf.exists():
                try:
                    meta[key] = json.loads(wf.read_text(encoding="utf-8"))
                except ValueError:  # file sedang ditulis
                    pass
        res = d / "resources.json"
        try:
            meta["resources"] = json.loads(res.read_text(encoding="utf-8")) if res.exists() else None
        except ValueError:  # file sedang ditulis
            meta["resources"] = None
        return meta

    def current_id(self) -> str | None:
        return self._active

    def delete(self, run_id: str) -> bool:
        """Hapus folder run. Run yang sedang berjalan tidak boleh dihapus."""
        d = self._dir(run_id)  # validasi id: hanya 12 hex, tidak bisa keluar dari runs_dir
        with self._lock:
            if run_id == self._active:
                raise RunBusy(f"run {run_id} masih berjalan, hentikan dulu")
            if not d.is_dir():
                return False
            shutil.rmtree(d)
        return True

    def history(self, limit: int = 30) -> list[dict]:
        items = []
        for p in self.runs_dir.glob("*/meta.json"):
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            total = (m.get("summary") or {}).get("total") or {}
            items.append({k: m.get(k) for k in ("id", "name", "status", "started_at", "finished_at", "params")} | {
                "requests": total.get("requests"), "failures": total.get("failures"), "p95": total.get("p95"),
            })
        return sorted(items, key=lambda i: i["started_at"] or 0, reverse=True)[:limit]

    # ----- kontrol -----
    def start(self, scenario: Scenario, *, users: int, spawn_rate: float, duration: str,
              run_checks_enabled: bool = True, settle_seconds: float = 2.0, processes: int | None = None) -> str:
        stages = scenario.shape.expand()
        if stages:  # pola beban mengatur users, laju spawn, dan durasi
            users, spawn_rate = scenario.shape.max_users(), scenario.shape.spawn_rate
            duration = f"{math.ceil(scenario.shape.total_seconds()) + 3}s"
        if not DURATION_RE.match(duration):
            raise ValueError("duration harus seperti 30s, 5m, 1h30m, atau angka detik")
        if users < 1 or spawn_rate <= 0:
            raise ValueError("users harus >= 1 dan spawn_rate > 0")
        missing = missing_env(scenario, include_checks=run_checks_enabled)
        if missing:
            raise ValueError(f"environment variable {missing} dipakai scenario tetapi belum di-set; "
                             "set lalu restart server console")
        nproc = resolve_processes(processes, users)
        run_id = self._claim()
        with self._releasing(run_id):
            d = self._dir(run_id)
            d.mkdir(parents=True)
            (d / "scenario.json").write_text(scenario.model_dump_json(indent=2), encoding="utf-8")
            meta = {
                "id": run_id, "name": scenario.name, "status": "queued", "started_at": time.time(),
                "finished_at": None, "error": None,
                "params": {"users": users, "spawn_rate": spawn_rate, "duration": duration,
                           "proxy_mode": scenario.proxy.mode, "proxy_ratio": scenario.proxy.ratio,
                           "host": scenario.host, "checks": run_checks_enabled, "processes": nproc,
                           "http_client": scenario.http_client,
                           "shape": {"type": scenario.shape.type, "total_seconds": scenario.shape.total_seconds(),
                                     "max_users": scenario.shape.max_users(), "stages": len(stages)}},
                "checks": {"before": None, "after": None, "evaluation": []},
                "summary": None,
                "slo": [],
                "stage_report": None,
            }
            self._save(run_id, meta)
            threading.Thread(target=self._worker, args=(run_id, scenario, meta, users, spawn_rate, duration,
                                                        run_checks_enabled, settle_seconds, nproc), daemon=True).start()
        return run_id

    def start_custom(self, path: Path, *, tags: list[str], env: dict[str, str], users: int, spawn_rate: float,
                     duration: str, watch=None, settle_seconds: float = 2.0, processes: int = 1,
                     watch_db=None) -> str:
        """Jalankan locustfile kustom apa adanya; statistik live disuntikkan lewat live_plugin."""
        from .custom import mask_env

        if not DURATION_RE.match(duration):
            raise ValueError("duration harus seperti 30s, 5m, 1h30m, atau angka detik")
        if users < 1 or spawn_rate <= 0:
            raise ValueError("users harus >= 1 dan spawn_rate > 0")
        # locustfile kustom sering menyimpan hitungan di variabel modul (mis. ringkasan akhir); karena itu
        # multi-proses hanya bila diminta eksplisit, tidak otomatis
        nproc = resolve_processes(processes, users)
        run_id = self._claim()
        with self._releasing(run_id):
            d = self._dir(run_id)
            d.mkdir(parents=True)
            meta = {
                "id": run_id, "name": path.stem, "mode": "locustfile", "status": "queued", "started_at": time.time(),
                "finished_at": None, "error": None, "exit_code": None, "script_summary": None,
                "params": {"users": users, "spawn_rate": spawn_rate, "duration": duration, "proxy_mode": "-",
                           "proxy_ratio": None, "host": env.get("LOCUST_HOST") or "(dari locustfile)", "checks": False,
                           "shape": {"type": "constant", "total_seconds": 0, "max_users": 0, "stages": 0},
                           "file": path.name, "tags": tags, "env": mask_env(env), "processes": nproc},
                "checks": {"before": None, "after": None, "evaluation": []},
                "summary": None, "slo": [], "stage_report": None,
            }
            self._save(run_id, meta)
            cmd = [sys.executable, "-m", "locust", "-f", f"{LIVE_PLUGIN},{path}", "--headless", "-u", str(users),
                   "-r", str(spawn_rate), "-t", duration, "--csv", str(d / "stats"), "--csv-full-history",
                   "--stop-timeout", "5", "--only-summary",
                   # exit code hanya dari skrip (environment.process_exit_code), bukan karena ada request gagal
                   "--exit-code-on-error", "0", *_process_args(nproc)]
            if tags:
                cmd += ["--tags", *tags]
            threading.Thread(target=self._custom_worker, args=(run_id, meta, cmd, env, watch, watch_db, settle_seconds),
                             daemon=True).start()
        return run_id

    @contextmanager
    def idle(self):
        """Tahan run baru selama blok berjalan; RunBusy bila ada run aktif."""
        with self._lock:
            if self._active:
                raise RunBusy(f"run {self._active} masih berjalan, tunggu selesai atau hentikan dulu")
            yield

    @contextmanager
    def _releasing(self, run_id: str):
        """Persiapan run yang gagal (mis. disk penuh) harus melepas kunci, kalau tidak semua run berikutnya ditolak."""
        try:
            yield
        except BaseException:
            shutil.rmtree(self._dir(run_id), ignore_errors=True)
            self._active = None
            raise

    def _claim(self) -> str:
        with self._lock:
            if self._active:
                raise RunBusy(f"run {self._active} masih berjalan")
            run_id = uuid.uuid4().hex[:12]
            self._active = run_id
            self._stop.clear()
        return run_id

    def _custom_worker(self, run_id, meta, cmd, env, watch, watch_db, settle):
        from .custom import script_summary

        d = self._dir(run_id)
        watcher = db_watcher = None
        try:
            meta["status"] = "running"
            self._save(run_id, meta)
            watcher = self._start_watch(d, watch)
            db_watcher = self._start_watch(d, watch_db, "db")  # query "awal" sebelum beban dimulai
            self._mon = ResourceMonitor(d / "resources.json", ROOT).start()
            try:
                meta["exit_code"] = self._exec(d, cmd, env)
            finally:
                self._mon.stop()
            log = (d / "locust.log").read_text(encoding="utf-8", errors="replace")
            meta["script_summary"] = script_summary(log)
            live = self._read_live(d)
            meta["summary"] = live and {"total": live["total"], "entries": live["entries"], "errors": live["errors"],
                                        "auth": None, "series": live.get("series", []),
                                        "exceptions": live.get("exceptions", [])}
            meta["status"] = "stopped" if self._stop.is_set() else "finished"
        except Exception as exc:
            meta["status"] = "failed"
            meta["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if watcher or db_watcher:
                if meta["status"] != "failed" and not self._stop.is_set():
                    time.sleep(settle)  # beri waktu update quota/order terakhir sebelum sampel final
                for w in (watcher, db_watcher):
                    if w:
                        w.stop()
            meta["finished_at"] = time.time()
            try:
                self._save(run_id, meta)
            finally:
                self._proc = None
                self._active = None

    @staticmethod
    def _start_watch(d: Path, cfg, kind: str = "redis"):
        """Mulai pemantau Redis (watch.json) atau query DB (watch_db.json) bila dikonfigurasi.

        Gagal resolve koneksi dicatat di file hasilnya, run tetap jalan.
        """
        if cfg is None:
            return None
        from .checks import resolve
        from .watch import DbWatcher, RedisWatcher

        try:
            url, err = resolve(cfg.url, cfg.connection, kind), None
        except Exception as exc:  # profil koneksi tidak ada / env belum di-set
            url, err = None, f"{type(exc).__name__}: {exc}"
        cls, name = (DbWatcher, "watch_db.json") if kind == "db" else (RedisWatcher, "watch.json")
        return cls(cfg, url, d / name, url_error=err).start()

    def stop(self) -> bool:
        if not self._active:
            return False
        self._stop.set()
        proc = self._proc
        if proc and proc.poll() is None:
            proc.send_signal(signal.SIGINT)  # Locust berhenti rapi dan menulis snapshot + CSV akhir
        return True

    def wait(self, run_id: str, timeout: float | None = None) -> dict:
        end = None if timeout is None else time.time() + timeout
        while self._active == run_id:
            if end and time.time() > end:
                raise TimeoutError(run_id)
            time.sleep(0.3)
        return self.get(run_id)

    # ----- worker -----
    def _worker(self, run_id, scenario, meta, users, spawn_rate, duration, do_checks, settle, nproc=1):
        d = self._dir(run_id)
        watcher = db_watcher = None
        try:
            if do_checks and scenario.checks:
                meta["status"] = "checking_before"
                self._save(run_id, meta)
                meta["checks"]["before"] = run_checks(scenario.checks)
            if not self._stop.is_set():
                meta["status"] = "running"
                self._save(run_id, meta)
                watcher = self._start_watch(d, scenario.watch)
                db_watcher = self._start_watch(d, scenario.watch_db, "db")
                self._mon = ResourceMonitor(d / "resources.json", ROOT).start()
                try:
                    self._run_locust(run_id, d, scenario, users, spawn_rate, duration, nproc)
                finally:
                    self._mon.stop()
            live = self._read_live(d)
            meta["summary"] = live and {"total": live["total"], "entries": live["entries"], "errors": live["errors"],
                                        "auth": live.get("auth"), "series": live.get("series", []),
                                        "exceptions": live.get("exceptions", [])}
            meta["slo"] = (evaluate_slo(scenario.thresholds, live and live["total"])
                           + evaluate_endpoint_slo(scenario.endpoints, live and live["entries"]))
            stages = scenario.shape.expand()
            meta["stage_report"] = stage_report(stages, live.get("series", []), scenario.thresholds) if stages and live else None
            if do_checks and scenario.checks:
                meta["status"] = "checking_after"
                self._save(run_id, meta)
                time.sleep(settle)
                meta["checks"]["after"] = run_checks(scenario.checks)
                counts = endpoint_counts(live["entries"]) if live else {}
                meta["checks"]["evaluation"] = [
                    evaluate(c, (meta["checks"]["before"] or {}).get(c.name), meta["checks"]["after"].get(c.name), counts)
                    for c in scenario.checks
                ]
            if db_watcher:  # query DB "akhir": setelah settle agar order terakhir sudah tercatat
                if not (do_checks and scenario.checks):
                    meta["status"] = "checking_after"
                    self._save(run_id, meta)
                    time.sleep(settle)
                db_watcher.stop()
            meta["status"] = "stopped" if self._stop.is_set() else "finished"
        except Exception as exc:
            meta["status"] = "failed"
            meta["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            # dihentikan setelah cek sesudah, agar nilai akhir (setelah settle) ikut terekam;
            # DbWatcher.stop aman dipanggil ulang (query akhir hanya sekali)
            for w in (watcher, db_watcher):
                if w:
                    w.stop()
            meta["finished_at"] = time.time()
            try:
                self._save(run_id, meta)
            finally:
                self._proc = None
                self._active = None

    @staticmethod
    def _read_live(d: Path) -> dict | None:
        p = d / "live.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def _run_locust(self, run_id, d, scenario, users, spawn_rate, duration, nproc=1):
        cmd = [sys.executable, "-m", "locust", "-f", str(LOCUSTFILE), "--headless", "-u", str(users),
               "-r", str(spawn_rate), "-t", duration, "--host", scenario.host, "--csv", str(d / "stats"),
               "--csv-full-history", "--stop-timeout", "5", "--only-summary", "--exit-code-on-error", "0",
               *_process_args(nproc)]
        self._exec(d, cmd, {"STRESS_SCENARIO": str(d / "scenario.json"), "STRESS_PROCESSES": str(nproc)})

    def _exec(self, d: Path, cmd: list[str], extra_env: dict[str, str]) -> int:
        """Jalankan proses Locust, tunggu selesai, kembalikan exit code.

        Exit code bukan 0 tanpa snapshot final berarti Locust gagal start (bukan sekadar hasil test buruk).
        """
        env = os.environ.copy()
        env.update(extra_env)
        env.update(STRESS_LIVE_FILE=str(d / "live.json"),
                   PYTHONPATH=str(ROOT) + os.pathsep + env.get("PYTHONPATH", ""))
        with open(d / "locust.log", "wb") as log:
            self._proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            if getattr(self, "_mon", None):
                self._mon.pid = self._proc.pid
            proc = self._proc
            if self._stop.is_set():
                proc.send_signal(signal.SIGINT)
            try:
                proc.wait()
            except BaseException:
                proc.kill()
                raise
        live = self._read_live(d)
        if proc.returncode != 0 and not (live and live.get("final")):
            tail = (d / "locust.log").read_text(errors="replace")[-800:]
            raise RuntimeError(f"Locust keluar dengan kode {proc.returncode}: {tail}")
        return proc.returncode
