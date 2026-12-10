"""Runner UAT: menjalankan test case lewat Playwright dan Chrome, mencatat hasil dan bukti.

Satu browser context baru per test case (terisolasi). Step gagal -> sisa step case itu dilewati, lanjut ke
case berikutnya. Case tanpa step yang bisa dieksekusi berstatus SKIPPED (tidak diam-diam lulus).
"""
from __future__ import annotations

import logging
import os
import shutil
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Playwright, sync_playwright

from . import store
from urllib.parse import urlparse

from .actions import REGISTRY, ActionError, Session, expand_env, run_action
from .catalog import ACTIONS

log = logging.getLogger("uat.runner")
STORAGE = store.ROOT / "storage"
PASSED, FAILED, SKIPPED, CANCELLED = "PASSED", "FAILED", "SKIPPED", "CANCELLED"
SHOT_MODES = ("failure", "every_step", "none")
EVIDENCE_SUBDIRS = ("screenshots", "frames", "videos", "traces", "logs", "reports")


@dataclass
class RunConfig:
    headed: bool = False
    channel: str | None = field(default_factory=lambda: os.environ.get("UAT_BROWSER_CHANNEL", "chrome") or None)
    step_timeout_ms: int = 10_000
    screenshots: str = "failure"
    upload_dir: Path = field(default_factory=lambda: Path(os.environ.get("UAT_UPLOAD_DIR", store.ROOT / "data" / "uat_files")))
    viewport: tuple[int, int] = (1366, 768)
    baseline_dir: Path | None = None  # diisi run_suite: storage/baselines/<project_id>
    live_preview: Path | None = None  # jika diisi, screenshot JPEG terbaru ditulis ke sini setelah tiap step
    video: bool = False  # rekam video webm per case (videos/); baru utuh setelah case selesai, jadi bukan untuk live
    step_frames: bool = True  # simpan frame JPEG kecil tiap step (frames/) agar alur bisa diputar ulang seperti video

    def __post_init__(self):
        if self.screenshots not in SHOT_MODES:
            raise ValueError(f"screenshots harus salah satu dari {SHOT_MODES}")


def resolve_network(network: dict | None, base_url: str) -> tuple[dict | None, list[dict]]:
    """Ubah pengaturan jaringan project jadi (proxy untuk launch, cookies untuk context). Nilai ${env:UAT_*} diisi saat ini juga.
    Cookie dipasang untuk origin URL dasar; tanpa URL dasar cookie tidak bisa dipasang sehingga ditolak, bukan diabaikan diam-diam.
    Chromium melewati proxy untuk localhost/127.0.0.1, jadi URL lokal tetap langsung."""
    network = network or {}
    proxy = None
    if (network.get("proxy") or {}).get("server"):
        px = network["proxy"]
        proxy = {"server": expand_env(px["server"])}
        if px.get("username"):
            proxy["username"] = expand_env(px["username"])
        if px.get("password"):
            proxy["password"] = expand_env(px["password"])
    cookies = []
    if network.get("cookies"):
        u = urlparse(base_url)
        if not (u.scheme and u.netloc):
            raise ActionError("cookie butuh URL dasar project yang valid (http/https)")
        origin = f"{u.scheme}://{u.netloc}"
        cookies = [{"name": c["name"], "value": expand_env(c["value"]), "url": origin} for c in network["cookies"]]
    return proxy, cookies


def launch(pw: Playwright, cfg: RunConfig, proxy: dict | None = None):
    """Chrome via channel; jika tidak terpasang, jatuh ke Chromium bawaan Playwright (dicatat di log)."""
    extra = {"proxy": proxy} if proxy else {}
    if cfg.channel:
        try:
            return pw.chromium.launch(channel=cfg.channel, headless=not cfg.headed, **extra)
        except PlaywrightError as exc:
            log.warning("channel '%s' tidak bisa dibuka (%s); memakai Chromium", cfg.channel, str(exc).splitlines()[0])
    return pw.chromium.launch(headless=not cfg.headed, **extra)


class Cancelled(Exception):
    """Execution dihentikan pengguna."""


class Control:
    """Kendali worker: pause/resume/stop yang diperiksa runner sebelum tiap step."""

    def __init__(self) -> None:
        self._run = threading.Event()
        self._run.set()
        self._stop = threading.Event()

    def pause(self) -> None:
        self._run.clear()

    def resume(self) -> None:
        self._run.set()

    def stop(self) -> None:
        self._stop.set()
        self._run.set()  # bangunkan worker yang sedang paused agar bisa keluar

    @property
    def paused(self) -> bool:
        return not self._run.is_set() and not self._stop.is_set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def checkpoint(self) -> None:
        self._run.wait()  # blok selama paused
        if self._stop.is_set():
            raise Cancelled()


def _first_line(exc: Exception) -> str:
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).strip()
    return (text.splitlines()[0] if text else type(exc).__name__)[:500]


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", s).strip("-")[:60] or "case"


def make_evidence_dir(project_id: str, execution_id: str) -> Path:
    base = STORAGE / "projects" / project_id / "executions" / execution_id
    for sub in EVIDENCE_SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def run_case(browser, case: dict, cfg: RunConfig, base_url: str, evidence_dir: Path,
             on_event: Callable[[dict], None] = lambda e: None,
             control: Control | None = None, cookies: list[dict] | None = None) -> tuple[dict, list[dict]]:
    """Return (hasil case, daftar evidence). Hasil: {status, duration_ms, steps:[...]} sesuai kolom tabel."""
    vid_opts = {}
    if cfg.video:
        (evidence_dir / "videos").mkdir(parents=True, exist_ok=True)
        vid_opts = {"record_video_dir": str(evidence_dir / "videos" / "_tmp"),
                    "record_video_size": {"width": 1024, "height": round(1024 * cfg.viewport[1] / cfg.viewport[0])}}
    ctx = browser.new_context(viewport={"width": cfg.viewport[0], "height": cfg.viewport[1]}, **vid_opts)
    if cookies:
        ctx.add_cookies(cookies)
    page = ctx.new_page()
    page.set_default_timeout(cfg.step_timeout_ms)
    sess = Session(page=page, base_url=base_url, timeout_ms=cfg.step_timeout_ms,
                   upload_dir=cfg.upload_dir, evidence_dir=evidence_dir, baseline_dir=cfg.baseline_dir)
    def _console(m):
        if m.type == "error":
            sess.console_errors.append(m.text)
            on_event({"type": "log", "kind": "console", "case_id": case["id"], "text": m.text[:500]})

    def _net(text):
        sess.network_failures.append(text)
        on_event({"type": "log", "kind": "network", "case_id": case["id"], "text": text[:500]})

    page.on("console", _console)
    page.on("requestfailed", lambda r: _net(f"{r.method} {r.url}: {r.failure}"))
    page.on("response", lambda r: _net(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)

    t_case = time.monotonic()
    results: list[dict] = []
    evidence: list[dict] = []
    failed = cancelled = False
    executed = 0
    on_event({"type": "case_start", "case_id": case["id"], "code": case["code"]})
    for st in case["steps"]:
        row = {"step_id": st["id"], "position": st["order"], "action": st["action"], "target": st["target"],
               "value": st["value"], "description": st["description"], "status": SKIPPED,
               "error": "", "note": "", "duration_ms": 0, "url": ""}
        if not cancelled and control is not None:
            try:
                control.checkpoint()
            except Cancelled:
                cancelled = True
        if cancelled:
            row["status"], row["error"] = CANCELLED, "dihentikan pengguna"
        elif failed:
            row["error"] = "dilewati: step sebelumnya gagal"
        elif not st["action"] or st["action"] not in REGISTRY:
            row["error"] = "belum ada implementasi aksi (isi Aksi/Target/Nilai di editor step)"
        else:
            on_event({"type": "step_start", "case_id": case["id"], "step_id": st["id"], "action": st["action"],
                      "target": st["target"], "value": st["value"]})
            t0 = time.monotonic()
            try:
                sess.tag = f"{_slug(case['code'])}-{st['order']:03d}"
                row["note"] = run_action(sess, st["action"], st["target"], st["value"]) or ""
                row["status"] = PASSED
                executed += 1
            except (ActionError, AssertionError, PlaywrightError) as exc:
                row["status"], row["error"], failed = FAILED, _first_line(exc), True
                executed += 1
            except Exception as exc:  # bug runner/aksi: tetap dicatat sebagai gagal, jangan menghentikan execution
                log.exception("kesalahan tak terduga pada step %s", st["id"])
                row["status"], row["error"], failed = FAILED, f"{type(exc).__name__}: {_first_line(exc)}", True
                executed += 1
            row["duration_ms"] = int((time.monotonic() - t0) * 1000)
            try:
                row["url"] = sess.page.url
            except PlaywrightError:
                pass
            shot = None
            for ex in sess.extra_evidence:
                evidence.append({"step_id": st["id"], **ex})
            sess.extra_evidence.clear()
            want_shot = (cfg.screenshots == "every_step" or st["action"] == "screenshot"
                         or (row["status"] == FAILED and cfg.screenshots != "none"))
            if want_shot:
                rel = f"screenshots/{_slug(case['code'])}-{st['order']:03d}.png"
                try:
                    sess.page.screenshot(path=str(evidence_dir / rel))
                    evidence.append({"step_id": st["id"], "kind": "screenshot", "path": rel, "note": row["status"]})
                    shot = rel
                except PlaywrightError as exc:
                    log.warning("screenshot gagal: %s", _first_line(exc))
            live, frame, title = False, None, ""
            if cfg.step_frames or cfg.live_preview is not None:
                try:
                    title = sess.page.title()
                    target = evidence_dir / f"frames/{_slug(case['code'])}-{st['order']:03d}.jpg" if cfg.step_frames else cfg.live_preview
                    target.parent.mkdir(parents=True, exist_ok=True)
                    sess.page.screenshot(path=str(target), type="jpeg", quality=60)
                    if cfg.step_frames:
                        frame = target.relative_to(evidence_dir).as_posix()
                        evidence.append({"step_id": st["id"], "kind": "frame", "path": frame, "note": f"{row.get('url', '')}\t{title}"[:480]})
                        if cfg.live_preview is not None:
                            shutil.copyfile(target, cfg.live_preview)
                    live = cfg.live_preview is not None
                except (PlaywrightError, OSError):
                    pass  # halaman sedang berpindah/tertutup; frame berikutnya akan menyusul
            on_event({"type": "step_end", "case_id": case["id"], "step_id": st["id"], "preview": live, "shot": shot,
                      "frame": frame, "title": title, **row})
        results.append(row)

    last_step = case["steps"][-1]["id"] if case["steps"] else ""
    if sess.console_errors:
        evidence.append({"step_id": last_step, "kind": "console", "path": "", "note": "\n".join(sess.console_errors)[:20000]})
    if sess.network_failures:
        evidence.append({"step_id": last_step, "kind": "network", "path": "", "note": "\n".join(sess.network_failures)[:20000]})
    video_path = page.video.path() if cfg.video and page.video else None
    ctx.close()  # video baru ditulis lengkap saat context ditutup
    if video_path:
        try:
            rel = f"videos/{_slug(case['code'])}.webm"
            shutil.move(video_path, evidence_dir / rel)
            evidence.append({"step_id": last_step, "kind": "video", "path": rel, "note": ""})
            shutil.rmtree(evidence_dir / "videos" / "_tmp", ignore_errors=True)
        except (OSError, PlaywrightError) as exc:
            log.warning("video gagal disimpan: %s", _first_line(exc))
    if failed:
        status = FAILED
    elif cancelled:
        status = CANCELLED
    elif results and all(r["status"] == PASSED for r in results):
        status = PASSED
    else:
        status = SKIPPED  # ada step belum diimplementasi / tidak ada step: jangan dianggap lulus
    out = {"status": status, "duration_ms": int((time.monotonic() - t_case) * 1000), "steps": results}
    on_event({"type": "case_end", "case_id": case["id"], "status": status})
    return out, evidence


def run_suite(suite_id: str, cfg: RunConfig | None = None, case_ids: list[str] | None = None,
              on_event: Callable[[dict], None] = lambda e: None, control: Control | None = None,
              exec_id: str | None = None) -> str:
    """Jalankan suite (atau subset case) dan simpan hasil ke database. Return execution_id.
    Harus dipanggil dari thread yang tidak punya asyncio loop aktif (Playwright sync API)."""
    cfg = cfg or RunConfig()
    suite = store.get_suite(suite_id)
    if suite is None:
        raise ValueError("suite tidak ditemukan")
    cases = [c for c in suite["cases"] if not case_ids or c["id"] in case_ids]
    exec_id = exec_id or store.create_execution(suite_id, cfg.headed)
    ev_dir = make_evidence_dir(suite["project_id"], exec_id)
    cfg.baseline_dir = STORAGE / "baselines" / suite["project_id"]
    if cfg.live_preview is None and control is not None:
        cfg.live_preview = ev_dir / "live.jpg"
    status = "finished"
    try:
        proxy, cookies = resolve_network(store.get_project_network(suite["project_id"]), suite["base_url"])
        with sync_playwright() as pw:
            browser = launch(pw, cfg, proxy)
            try:
                for case in cases:
                    if control is not None and control.stopped:
                        status = "stopped"
                        store.save_case_result(exec_id, case, CANCELLED, 0, [
                            {"step_id": st["id"], "position": st["order"], "action": st["action"], "target": st["target"],
                             "value": st["value"], "description": st["description"], "status": CANCELLED,
                             "error": "dihentikan pengguna", "note": "", "duration_ms": 0, "url": ""} for st in case["steps"]], [])
                        on_event({"type": "case_end", "case_id": case["id"], "status": CANCELLED})
                        continue
                    res, evidence = run_case(browser, case, cfg, suite["base_url"], ev_dir, on_event, control, cookies)
                    store.save_case_result(exec_id, case, res["status"], res["duration_ms"], res["steps"], evidence)
                    if control is not None and control.stopped:
                        status = "stopped"
            finally:
                browser.close()
    except Exception:
        status = "failed"  # browser crash / gagal launch: execution ditandai gagal, hasil case sebelumnya tetap tersimpan
        log.exception("execution %s berhenti karena error runner", exec_id)
        raise
    finally:
        store.finish_execution(exec_id, status)
    return exec_id
