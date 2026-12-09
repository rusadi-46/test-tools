"""Laporan execution: struktur data (JSON), HTML (Jinja2), Excel (openpyxl), PDF (Chrome via Playwright), dan perbandingan."""
from __future__ import annotations

import base64
import io
import json
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from openpyxl import Workbook
from playwright.sync_api import sync_playwright

from . import runner, store

_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=select_autoescape(["html"]))
EMBED_MAX_BYTES = 12 * 1024 * 1024  # total screenshot yang di-embed ke HTML/PDF; sisanya hanya disebut path-nya
XLSX_CELL_MAX = 32000


def _label(ms: int) -> str:
    return f"{ms / 1000:.1f} dtk" if ms < 60_000 else f"{ms // 60_000}m {(ms % 60_000) // 1000}s"


def exec_dir(report: dict) -> Path:
    return runner.STORAGE / "projects" / report["project_id"] / "executions" / report["id"]


def _actual(case: dict) -> str:
    if case["status"] == "FAILED":
        st = next(s for s in case["steps"] if s["status"] == "FAILED")
        return f"Step {st['position']} ({st['action']}): {st['error']}"
    if case["status"] == "PASSED":
        return "Semua step lulus"
    if case["status"] == "CANCELLED":
        return "Dihentikan pengguna"
    return "Dilewati: belum ada aksi yang bisa dieksekusi"


def build(execution_id: str) -> dict | None:
    d = store.get_execution(execution_id)
    if d is None:
        return None
    shots: dict[str, list[dict]] = {}  # screenshot biasa + visual_actual/visual_diff
    logs: dict[str, dict[str, str]] = {}
    videos: dict[str, str] = {}  # case_id -> path video webm
    frames: dict[str, dict] = {}  # frame per step untuk pemutar alur; bukan lampiran laporan
    for e in d["evidence"]:
        if e["kind"] == "video":
            videos[e["case_id"]] = e["path"]
        elif e["kind"] == "frame":
            url, _, title = e["note"].partition("\t")
            frames[e["step_id"]] = {"path": e["path"], "url": url, "title": title}
        elif e["kind"] in ("screenshot", "visual_actual", "visual_diff"):
            shots.setdefault(e["step_id"], []).append({"path": e["path"], "note": e["note"], "kind": e["kind"]})
        else:
            logs.setdefault(e["case_id"], {})[e["kind"]] = e["note"]
    for c in d["results"]:
        c["video"] = videos.get(c["case_id"])
        c["actual"] = _actual(c)
        c["duration_label"] = _label(c["duration_ms"])
        c["console"], c["network"] = logs.get(c["case_id"], {}).get("console", ""), logs.get(c["case_id"], {}).get("network", "")
        for s in c["steps"]:
            s["images"] = shots.get(s["step_id"], [])
            s["frame"] = frames.get(s["step_id"])
    cases = d.pop("results")
    d.pop("evidence")
    n = {k: sum(c["status"] == k for c in cases) for k in ("PASSED", "FAILED", "SKIPPED", "CANCELLED")}
    started = datetime.fromisoformat(d["started_at"])
    dur = int(((datetime.fromisoformat(d["finished_at"]) if d["finished_at"] else datetime.now(started.tzinfo)) - started).total_seconds() * 1000)
    executed = n["PASSED"] + n["FAILED"]
    rate = round(n["PASSED"] / executed * 100, 1) if executed else None
    d["cases"] = cases
    d["failed_cases"] = [c for c in cases if c["status"] == "FAILED"]
    d["summary"] = {"total": len(cases), "passed": n["PASSED"], "failed": n["FAILED"], "skipped": n["SKIPPED"],
                    "cancelled": n["CANCELLED"], "pass_rate": rate, "pass_rate_label": f"{rate}%" if rate is not None else "-",
                    "duration_ms": dur, "duration_label": _label(dur)}
    return d


def to_json(report: dict) -> bytes:
    return json.dumps(report, ensure_ascii=False, indent=2).encode()


def to_html(report: dict, embed: bool = True) -> str:
    """Salinan report dipakai agar data base64 tidak bocor ke JSON/Excel."""
    r = json.loads(json.dumps(report))
    base, total = exec_dir(r).resolve(), 0
    for c in r["cases"]:
        for s in c["steps"]:
            for img in s["images"]:
                img["data"] = None
                f = (base / img["path"]).resolve()
                if embed and base in f.parents and f.is_file() and total + f.stat().st_size <= EMBED_MAX_BYTES:
                    img["data"] = base64.b64encode(f.read_bytes()).decode()
                    total += f.stat().st_size
    return _env.get_template("report.html").render(r=r)


def to_pdf(report: dict) -> bytes:
    """Cetak HTML laporan lewat Chrome. Semua request jaringan diblokir; laporan sudah self-contained.
    Harus dipanggil dari thread tanpa asyncio loop (endpoint sync FastAPI berjalan di threadpool)."""
    html = to_html(report)
    with sync_playwright() as pw:
        browser = runner.launch(pw, runner.RunConfig())
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            page.set_content(html, wait_until="load")
            return page.pdf(print_background=True, prefer_css_page_size=True)
        finally:
            browser.close()


def _put(ws, row: int, col: int, v) -> None:
    """Isi sel sebagai teks murni: data dari halaman uji / Excel pengguna tidak boleh dieksekusi sebagai formula."""
    c = ws.cell(row=row, column=col)
    if isinstance(v, str):
        c.value = v[:XLSX_CELL_MAX]
        c.data_type = "s"
    else:
        c.value = v


def to_xlsx(report: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ringkasan"
    s = report["summary"]
    rows = [("Project", report["project"]), ("Suite", report["suite"]), ("URL", report["base_url"]), ("Execution ID", report["id"]),
            ("Mulai", report["started_at"]), ("Selesai", report["finished_at"] or "-"), ("Durasi", s["duration_label"]),
            ("Mode", "headed" if report["headed"] else "headless"), ("Status", report["status"]), ("Total", s["total"]),
            ("Passed", s["passed"]), ("Failed", s["failed"]), ("Skipped", s["skipped"]), ("Cancelled", s["cancelled"]),
            ("Pass rate", s["pass_rate_label"])]
    for i, (k, v) in enumerate(rows, 1):
        _put(ws, i, 1, k)
        _put(ws, i, 2, v)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 16, 60
    cs = wb.create_sheet("Test Case")
    heads = ["Kode", "Nama", "Status", "Hasil diharapkan", "Hasil aktual", "Durasi (ms)"]
    for j, h in enumerate(heads, 1):
        _put(cs, 1, j, h)
    for i, c in enumerate(report["cases"], 2):
        for j, v in enumerate([c["code"], c["name"], c["status"], c["expected"], c["actual"], c["duration_ms"]], 1):
            _put(cs, i, j, v)
    st = wb.create_sheet("Step")
    for j, h in enumerate(["Kode", "No", "Aksi", "Target", "Nilai", "Deskripsi", "Status", "Durasi (ms)", "Pesan error", "URL", "Screenshot", "Catatan"], 1):
        _put(st, 1, j, h)
    r = 2
    for c in report["cases"]:
        for x in c["steps"]:
            vals = [c["code"], x["position"], x["action"] or "", x["target"], x["value"], x["description"], x["status"],
                    x["duration_ms"], x["error"], x["url"], ", ".join(i["path"] for i in x["images"]), x["note"]]
            for j, v in enumerate(vals, 1):
                _put(st, r, j, v)
            r += 1
    for sheet, widths in ((cs, (14, 40, 11, 40, 50, 12)), (st, (14, 5, 14, 30, 30, 30, 11, 11, 50, 40, 30, 40))):
        for j, w in enumerate(widths, 1):
            sheet.column_dimensions[chr(64 + j)].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def compare(a_id: str, b_id: str) -> dict | None:
    """Bandingkan dua execution per kode test case. a = pembanding (lama), b = hasil terbaru."""
    a, b = build(a_id), build(b_id)
    if a is None or b is None:
        return None
    ca, cb = {c["code"]: c for c in a["cases"]}, {c["code"]: c for c in b["cases"]}
    rows = []
    for code in list(ca) + [c for c in cb if c not in ca]:
        sa, sb = ca.get(code, {}).get("status"), cb.get(code, {}).get("status")
        if sa and sb:
            change = "same" if sa == sb else "regression" if sa == "PASSED" and sb == "FAILED" else "fixed" if sa == "FAILED" and sb == "PASSED" else "changed"
        else:
            change = "only_a" if sa else "only_b"
        c = cb.get(code) or ca[code]
        rows.append({"code": code, "name": c["name"], "a": sa, "b": sb, "change": change, "b_actual": cb.get(code, {}).get("actual", "")})
    summary = {k: sum(r["change"] == k for r in rows) for k in ("regression", "fixed", "changed", "same", "only_a", "only_b")}
    meta = lambda x: {"id": x["id"], "started_at": x["started_at"], "summary": x["summary"], "suite": x["suite"]}  # noqa: E731
    return {"a": meta(a), "b": meta(b), "summary": summary, "rows": rows}
