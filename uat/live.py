"""Eksekusi UAT di thread worker + log event bernomor urut yang di-poll UI (tanpa WebSocket).

Satu execution aktif pada satu waktu: mencegah dua worker mengendalikan browser yang sama dan membuat
pause/stop tidak ambigu. Klien memanggil GET /live?since=<seq> dan menyusun state dari event.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from . import store
from .runner import Control, RunConfig, make_evidence_dir, run_suite

log = logging.getLogger("uat.live")
MAX_EVENTS = 5000
KEEP_FINISHED = 5
TERMINAL = {"finished", "stopped", "failed"}


class Busy(Exception):
    """Sudah ada execution yang aktif."""


@dataclass
class LiveExecution:
    id: str
    status: str = "running"  # running | paused | stopping | finished | stopped | failed
    control: Control = field(default_factory=Control)
    events: list[dict] = field(default_factory=list)
    dropped: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)
    thread: threading.Thread | None = None

    def push(self, ev: dict) -> None:
        with self.lock:
            ev = {**ev, "seq": self.dropped + len(self.events) + 1, "ts": time.time()}
            self.events.append(ev)
            if len(self.events) > MAX_EVENTS:  # buang log terlama saja; event struktur tetap utuh
                excess, kept, removed = len(self.events) - MAX_EVENTS, [], 0
                for e in self.events:
                    if e["type"] == "log" and removed < excess:
                        removed += 1
                    else:
                        kept.append(e)
                self.events, self.dropped = kept, self.dropped + removed

    def since(self, seq: int) -> dict:
        with self.lock:
            evs = [e for e in self.events if e["seq"] > seq]
            last = self.events[-1]["seq"] if self.events else 0
            return {"id": self.id, "status": self.status, "last_seq": last, "events": evs}


class LiveManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, LiveExecution] = {}
        self._active: str | None = None

    def active(self) -> LiveExecution | None:
        with self._lock:
            run = self._runs.get(self._active) if self._active else None
            return run if run and run.status not in TERMINAL else None

    def get(self, exec_id: str) -> LiveExecution | None:
        with self._lock:
            return self._runs.get(exec_id)

    def start(self, suite_id: str, cfg: RunConfig, case_ids: list[str] | None = None) -> str:
        suite = store.get_suite(suite_id)
        if suite is None:
            raise ValueError("suite tidak ditemukan")
        cases = [c for c in suite["cases"] if not case_ids or c["id"] in case_ids]
        if not cases:
            raise ValueError("tidak ada test case untuk dijalankan")
        with self._lock:
            cur = self._runs.get(self._active) if self._active else None
            if cur and cur.status not in TERMINAL:
                raise Busy(cur.id)
            exec_id = store.create_execution(suite_id, cfg.headed)
            run = LiveExecution(id=exec_id)
            self._runs[exec_id] = run
            self._active = exec_id
            for old in [k for k, v in self._runs.items() if v.status in TERMINAL][:-KEEP_FINISHED]:
                del self._runs[old]
        make_evidence_dir(suite["project_id"], exec_id)
        run.push({"type": "execution_start", "execution_id": exec_id, "suite_id": suite_id, "suite": suite["name"], "base_url": suite["base_url"],
                  "headed": cfg.headed, "cases": [
                      {"id": c["id"], "code": c["code"], "name": c["name"], "expected": c["expected"],
                       "steps": [{k: st[k] for k in ("id", "order", "action", "target", "value", "description")} for st in c["steps"]]}
                      for c in cases]})
        run.thread = threading.Thread(target=self._work, args=(run, suite_id, cfg, [c["id"] for c in cases]),
                                      name=f"uat-{exec_id[:8]}", daemon=True)
        run.thread.start()
        return exec_id

    def _work(self, run: LiveExecution, suite_id: str, cfg: RunConfig, case_ids: list[str]) -> None:
        final = "finished"
        try:
            run_suite(suite_id, cfg, case_ids, on_event=run.push, control=run.control, exec_id=run.id)
            if run.control.stopped:
                final = "stopped"
        except Exception as exc:  # browser tidak bisa dibuka / crash: tampilkan ke UI, jangan hilang diam-diam
            log.exception("execution %s gagal", run.id)
            final = "failed"
            run.push({"type": "log", "kind": "error", "text": f"runner berhenti: {type(exc).__name__}: {str(exc).splitlines()[0][:300]}"})
        run.status = final
        run.push({"type": "execution_end", "status": final})

    def pause(self, run: LiveExecution) -> bool:
        if run.status != "running":
            return False
        run.control.pause()
        run.status = "paused"
        run.push({"type": "status", "status": "paused"})
        return True

    def resume(self, run: LiveExecution) -> bool:
        if run.status != "paused":
            return False
        run.control.resume()
        run.status = "running"
        run.push({"type": "status", "status": "running"})
        return True

    def stop(self, run: LiveExecution) -> bool:
        if run.status not in ("running", "paused"):
            return False
        run.status = "stopping"
        run.control.stop()
        run.push({"type": "status", "status": "stopping"})
        return True


manager = LiveManager()
