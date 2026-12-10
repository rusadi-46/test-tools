"""Recorder: rekam interaksi di Chrome (headed) menjadi step UAT.

Dua lapis: `Recorder` mengubah event mentah dari halaman menjadi step (murni Python, mudah diuji),
`RecorderManager` menjalankan browser di thread worker dan menyediakan state untuk di-poll UI.
Keterbatasan: hanya frame utama (iframe tidak direkam), satu tab, dan drag-drop / hover tidak direkam.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from .actions import resolve_url
from .runner import RunConfig, launch, resolve_network

log = logging.getLogger("uat.recorder")
INJECT = (Path(__file__).parent / "recorder_inject.js").read_text(encoding="utf-8")
PASSWORD_VAR, SECRET_VAR = "${env:UAT_PASSWORD}", "${env:UAT_SECRET}"


class Recorder:
    """Konversi event -> step. Thread-safe: callback browser dan polling UI datang dari thread berbeda."""

    def __init__(self, base_url: str = "", auto_assert: bool = True, select_by_value: bool = False) -> None:
        self.base_url = base_url.rstrip("/")
        self.auto_assert = auto_assert
        self.select_by_value = select_by_value  # dropdown dicatat dengan value internal (bukan teks) bila opsi punya value
        self.steps: list[dict] = []
        self._lock = threading.Lock()
        self._seq = 0
        self._last_url = ""

    # --- API publik ---
    def ingest(self, ev: dict) -> None:
        with self._lock:
            getattr(self, "_on_" + ev["type"], self._ignore)(ev)

    def snapshot(self, since: int = 0) -> dict:
        with self._lock:
            return {"last_seq": self._seq, "steps": [s for s in self.steps if s["seq"] > since], "total": len(self.steps)}

    # --- internal ---
    def _ignore(self, ev) -> None:
        pass

    def _add(self, action: str, target: str = "", value: str = "", desc: str = "", alts: list[str] | None = None, ambiguous: bool = False) -> dict:
        self._seq += 1
        step = {"seq": self._seq, "action": action, "target": target, "value": value, "description": desc,
                "alternatives": alts or [], "ambiguous": ambiguous}
        self.steps.append(step)
        return step

    def _choose(self, ev: dict) -> tuple[str, list[str], bool]:
        cands = ev.get("cands") or []
        if not cands:
            return "", [], True
        pre = ev.get("frame_prefix", "")  # elemen di dalam iframe: target diawali frame=<css iframe> >>
        best = next((c for c in cands if c["u"]), None)
        return pre + (best or cands[0])["t"], [pre + c["t"] for c in cands], best is None

    def _path(self, url: str) -> str:
        """Path relatif bila satu origin dengan base_url; selain itu URL penuh."""
        if self.base_url and url.startswith(self.base_url):
            rest = url[len(self.base_url):]
            return rest if rest.startswith("/") else "/" + rest
        return url

    def _on_nav(self, ev) -> None:
        url = ev["url"]
        if url == self._last_url or not url.startswith(("http://", "https://")):
            return
        self._last_url = url
        if not self.steps:
            self._add("buka", "", self._path(url), "Buka halaman")
        elif self.auto_assert and self.steps[-1]["action"] != "buka":
            p = urlparse(self._path(url))
            self._add("cek_url", "", p.path if not p.scheme else url, "Verifikasi URL setelah navigasi")

    def _on_click(self, ev) -> None:
        t, alts, amb = self._choose(ev)
        self._add("klik", t, "", f"Klik {ev.get('label') or t}", alts, amb)

    def _on_fill(self, ev) -> None:
        t, alts, amb = self._choose(ev)
        value = (PASSWORD_VAR if ev.get("password") else SECRET_VAR) if ev.get("sensitive") else ev.get("value", "")
        last = self.steps[-1] if self.steps else None
        if last and last["action"] == "fill" and last["target"] == t:  # isian ulang pada field yang sama: perbarui saja
            self._seq += 1
            last["value"], last["seq"] = value, self._seq  # seq naik agar polling since tidak melewatkan perubahan
            return
        self._add("fill", t, value, f"Isi {ev.get('label') or t}", alts, amb)

    def _on_select(self, ev) -> None:
        t, alts, amb = self._choose(ev)
        text = ev.get("value", "")
        value = ev.get("optValue") if self.select_by_value and ev.get("optValue") else text
        self._add("select", t, value, f"Pilih {text}", alts, amb)

    def _on_check(self, ev) -> None:
        t, alts, amb = self._choose(ev)
        self._add("check", t, "", f"Centang {ev.get('label') or t}", alts, amb)

    def _on_uncheck(self, ev) -> None:
        t, alts, amb = self._choose(ev)
        self._add("uncheck", t, "", f"Hapus centang {ev.get('label') or t}", alts, amb)

    def _on_press(self, ev) -> None:
        t, alts, amb = self._choose(ev)
        self._add("press", t, ev.get("value", "Enter"), "Tekan Enter", alts, amb)

    def attach(self, context, page) -> None:
        """Pasang perekam pada context. Callback hanya memasukkan event; semua logika ada di ingest()."""
        def on_event(source, payload):
            frame = source["frame"]
            if frame != page.main_frame:
                prefix = _frame_prefix(frame)
                if prefix is None:  # iframe sudah lepas dari DOM: event tanpa awalan frame akan salah sasaran, buang
                    return
                payload = {**payload, "frame_prefix": prefix}
            self.ingest(payload)
        context.expose_binding("__uatRec", on_event)
        context.add_init_script(INJECT)
        page.on("framenavigated", lambda f: self.ingest({"type": "nav", "url": f.url}) if f == page.main_frame else None)


_IFRAME_SELECTOR_JS = r"""el => {
  const q = (v) => v.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  if (el.id) return "iframe#" + CSS.escape(el.id);
  if (el.getAttribute("name")) return `iframe[name="${q(el.getAttribute("name"))}"]`;
  if (el.getAttribute("title")) return `iframe[title="${q(el.getAttribute("title"))}"]`;
  const same = [...el.parentElement.children].filter((e) => e.tagName === "IFRAME");
  return same.length > 1 ? `iframe:nth-of-type(${same.indexOf(el) + 1})` : "iframe";
}"""


def _frame_prefix(frame) -> str | None:
    """Rantai selector iframe dari frame utama sampai `frame`: 'frame=iframe#a >> frame=iframe[name="b"] >> '."""
    parts = []
    while frame.parent_frame is not None:
        try:
            parts.append(frame.frame_element().evaluate(_IFRAME_SELECTOR_JS))
        except Exception:  # iframe sudah hilang dari DOM
            return None
        frame = frame.parent_frame
    return "".join(f"frame={sel} >> " for sel in reversed(parts))


class Busy(Exception):
    """Sudah ada sesi rekam aktif."""


class RecordingSession:
    def __init__(self, sid: str, rec: Recorder) -> None:
        self.id, self.rec = sid, rec
        self.status = "starting"  # starting | recording | stopped | failed
        self.error = ""
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None

    def state(self, since: int = 0) -> dict:
        return {"id": self.id, "status": self.status, "error": self.error, **self.rec.snapshot(since)}


class RecorderManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, RecordingSession] = {}
        self._active: str | None = None

    def get(self, sid: str) -> RecordingSession | None:
        with self._lock:
            return self._sessions.get(sid)

    def active_id(self) -> str | None:
        with self._lock:
            cur = self._sessions.get(self._active) if self._active else None
            return cur.id if cur and cur.status in ("starting", "recording") else None

    def start(self, start_url: str, base_url: str = "", auto_assert: bool = True, headed: bool = True, select_by_value: bool = False,
              network: dict | None = None) -> str:
        url = resolve_url(base_url, start_url)  # hanya http/https
        proxy, cookies = resolve_network(network, base_url or _origin(url))
        with self._lock:
            cur = self._sessions.get(self._active) if self._active else None
            if cur and cur.status in ("starting", "recording"):
                raise Busy(cur.id)
            import uuid
            sid = uuid.uuid4().hex
            sess = RecordingSession(sid, Recorder(base_url or _origin(url), auto_assert, select_by_value))
            self._sessions[sid] = sess
            self._active = sid
        sess.thread = threading.Thread(target=self._work, args=(sess, url, headed, proxy, cookies), name=f"rec-{sid[:8]}", daemon=True)
        sess.thread.start()
        return sid

    def stop(self, sess: RecordingSession) -> None:
        sess.stop_event.set()

    def _work(self, sess: RecordingSession, url: str, headed: bool, proxy: dict | None = None, cookies: list[dict] | None = None) -> None:
        try:
            with sync_playwright() as pw:
                browser = launch(pw, RunConfig(headed=headed), proxy)
                try:
                    ctx = browser.new_context(no_viewport=True) if headed else browser.new_context()
                    if cookies:
                        ctx.add_cookies(cookies)
                    page = ctx.new_page()
                    sess.rec.attach(ctx, page)
                    page.goto(url)
                    sess.status = "recording"
                    while not sess.stop_event.is_set() and not page.is_closed() and browser.is_connected():
                        try:
                            page.wait_for_timeout(250)
                        except PlaywrightError:
                            break  # jendela ditutup pengguna
                finally:
                    browser.close()
            sess.status = "stopped"
        except Exception as exc:  # gagal membuka browser (mis. tanpa display) harus terlihat di UI
            log.exception("recording %s gagal", sess.id)
            sess.status, sess.error = "failed", f"{type(exc).__name__}: {str(exc).splitlines()[0][:300]}"


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


manager = RecorderManager()
