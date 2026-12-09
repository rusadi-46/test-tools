"""Importer UAT Script dari Excel yang dinamis.

Tidak mengasumsikan satu format. Per sheet:
- mendeteksi baris header dan memetakan kolom lewat alias (bisa di-override manual),
- sheet terstruktur (ada kolom Aksi): baris dikelompokkan per ID UAT, urutan Excel dipertahankan,
- sheet manual (hanya deskripsi + expected): tiap baris jadi satu test case tanpa implementasi aksi,
- sheet lain (matriks harga, ringkasan, dsb.) dilaporkan sebagai tidak dikenali, bukan dibuang diam-diam.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from openpyxl import load_workbook
from pydantic import BaseModel

from .catalog import ACTIONS, is_known, normalize_action

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
HEADER_SCAN_ROWS = 40

FIELD_ALIASES: dict[str, set[str]] = {
    "id": {"id", "uat id", "id uat", "test case id", "tc id", "case id", "kode", "kode uat", "no uat"},
    "name": {"nama", "name", "nama test", "nama test case", "test case name", "judul", "title", "test name"},
    "expected": {"hasil diharapkan", "hasil yang diharapkan", "expected", "expected result",
                 "expected result test", "ekspektasi"},
    "action": {"aksi", "action", "keyword", "perintah"},
    "target": {"target", "locator", "selector", "elemen", "element"},
    "value": {"nilai", "value", "data", "input"},
    "description": {"description & scenario", "description", "deskripsi", "scenario", "skenario",
                    "langkah", "step", "steps", "test step", "langkah pengujian"},
    "section": {"page/section", "page", "section", "halaman", "modul"},
    "feature": {"features", "feature", "fitur"},
    "type": {"type", "tipe", "jenis"},
    "no": {"no", "nomor", "#"},
}
FIELDS = tuple(FIELD_ALIASES)
Kind = Literal["structured", "manual", "unrecognized"]


class Issue(BaseModel):
    level: Literal["error", "warning", "info"]
    message: str
    sheet: str
    row: int | None = None


class Step(BaseModel):
    order: int
    row: int
    action: str | None = None
    raw_action: str | None = None
    target: str = ""
    value: str = ""
    description: str = ""
    implemented: bool = False


class Case(BaseModel):
    code: str
    name: str = ""
    expected: str = ""
    meta: dict[str, str] = {}
    first_row: int
    steps: list[Step] = []


class Column(BaseModel):
    index: int  # 1-based
    header: str


class SheetResult(BaseModel):
    name: str
    kind: Kind
    header_row: int | None = None
    columns: dict[str, Column] = {}
    available_columns: list[Column] = []
    cases: list[Case] = []
    issues: list[Issue] = []
    selected: bool = False


@dataclass
class _Ctx:
    sheet: str
    issues: list[Issue] = field(default_factory=list)

    def add(self, level: str, msg: str, row: int | None = None) -> None:
        self.issues.append(Issue(level=level, message=msg, sheet=self.sheet, row=row))


class ImportError_(ValueError):
    """File tidak valid / tidak aman dibuka."""


def _norm_header(v: str) -> str:
    return re.sub(r"\s+", " ", v.strip().lower())


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return str(v).strip()


def check_file(path: Path) -> None:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ImportError_(f"file terlalu besar (maks {MAX_FILE_BYTES // 1024 // 1024} MB)")
    if path.suffix.lower() != ".xlsx":
        raise ImportError_("hanya file .xlsx yang didukung")
    try:
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNCOMPRESSED_BYTES:
                raise ImportError_("isi file setelah dekompresi terlalu besar")
    except zipfile.BadZipFile as exc:
        raise ImportError_("bukan file .xlsx yang valid") from exc


def _grid(ws) -> list[list[str]]:
    """Baca sheet jadi grid teks; sel hasil merge diisi nilai sel kiri-atas agar baris lanjutan tidak kosong."""
    rows = [[_cell(v) for v in r] for r in ws.iter_rows(values_only=True)]
    for rng in ws.merged_cells.ranges:
        r0, c0 = rng.min_row - 1, rng.min_col - 1
        if r0 >= len(rows) or c0 >= len(rows[r0]):
            continue
        val = rows[r0][c0]
        for r in range(rng.min_row - 1, min(rng.max_row, len(rows))):
            for c in range(rng.min_col - 1, min(rng.max_col, len(rows[r]))):
                rows[r][c] = val
    return rows


def _detect_columns(row: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for idx, text in enumerate(row):
        n = _norm_header(text)
        if not n:
            continue
        for fld, aliases in FIELD_ALIASES.items():
            # prefix hanya untuk field teks panjang, mis. "Expected Result (Artikel Promo)"
            hit = n in aliases or (fld in ("expected", "description")
                                   and any(n.startswith(a + " ") for a in aliases))
            if hit and fld not in found:
                found[fld] = idx
                break
    return found


def _is_header_row(row: list[str]) -> bool:
    """Baris judul kolom yang berulang di tengah sheet (mis. tiap grup) bukan data."""
    cols = _detect_columns(row)
    return len(cols) >= 2 and bool(set(cols) & {"id", "action", "description", "expected", "name"})


def _detect_header(grid: list[list[str]]) -> tuple[int, dict[str, int]] | None:
    best: tuple[int, int, dict[str, int]] | None = None
    for i, row in enumerate(grid[:HEADER_SCAN_ROWS]):
        cols = _detect_columns(row)
        content = set(cols) & {"id", "action", "description", "expected", "name"}
        if len(cols) >= 2 and content and (best is None or len(cols) > best[0]):
            best = (len(cols), i, cols)
    return (best[1], best[2]) if best else None


def _slug(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "-", text.upper()).strip("-") or "SHEET"


def _get(row: list[str], cols: dict[str, int], fld: str) -> str:
    i = cols.get(fld)
    return row[i] if i is not None and i < len(row) else ""


def _parse_structured(grid, hdr: int, cols: dict[str, int], ctx: _Ctx) -> list[Case]:
    cases: list[Case] = []
    by_code: dict[str, Case] = {}
    current: Case | None = None
    order = 0
    for i in range(hdr + 1, len(grid)):
        row, xl = grid[i], i + 1
        if not any(row):
            continue
        if _is_header_row(row):
            ctx.add("info", "baris judul kolom berulang dilewati", xl)
            continue
        cid, action_raw = _get(row, cols, "id"), _get(row, cols, "action")
        target, value = _get(row, cols, "target"), _get(row, cols, "value")
        if cid:
            current = by_code.get(cid)
            if current is None:
                current = Case(code=cid, first_row=xl)
                by_code[cid] = current
                cases.append(current)
            elif current is not cases[-1]:
                ctx.add("warning", f"ID {cid} muncul lagi tidak berurutan; baris digabung ke test case yang sama", xl)
            current.name = current.name or _get(row, cols, "name")
            current.expected = current.expected or _get(row, cols, "expected")
        elif current is None:
            ctx.add("error", "baris tanpa ID dan belum ada test case sebelumnya", xl)
            continue
        if not (action_raw or target or value):
            continue
        order += 1
        step = Step(order=order, row=xl, target=target, value=value, description=_get(row, cols, "description"))
        if not action_raw:
            ctx.add("error", "baris punya target/nilai tetapi aksi kosong", xl)
        else:
            step.raw_action = action_raw
            step.action = normalize_action(action_raw)
            step.implemented = is_known(step.action)
            if not step.implemented:
                ctx.add("warning", f"aksi '{action_raw}' belum ada implementasinya; step tetap diimpor", xl)
            else:
                for need in ACTIONS[step.action].requires:
                    if not getattr(step, need):
                        ctx.add("error", f"aksi '{step.action}' membutuhkan kolom {need} (Target/Nilai) terisi", xl)
        current.steps.append(step)
    return cases


def _parse_manual(grid, hdr: int, cols: dict[str, int], ctx: _Ctx) -> list[Case]:
    cases: list[Case] = []
    seen: dict[str, int] = {}
    prefix = _slug(ctx.sheet)
    meta_fields = ("section", "feature", "type")
    group = ""
    for n, i in enumerate(range(hdr + 1, len(grid)), start=1):
        row, xl = grid[i], i + 1
        desc, expected = _get(row, cols, "description"), _get(row, cols, "expected")
        filled = [c for c in row if c]
        if _is_header_row(row):
            ctx.add("info", "baris judul kolom berulang dilewati", xl)
            continue
        if len(filled) > 2 and len(set(filled)) == 1:  # baris judul grup hasil merge sel
            group = filled[0]
            continue
        if not (desc or expected):
            continue
        no = _get(row, cols, "no") or _get(row, cols, "id") or str(n)
        code = f"{prefix}-{no}"
        seen[code] = seen.get(code, 0) + 1
        if seen[code] > 1:
            ctx.add("warning", f"nomor {no} duplikat; kode diberi akhiran", xl)
            code = f"{code}-{seen[code]}"
        meta = {f: _get(row, cols, f) for f in meta_fields if _get(row, cols, f)}
        if group:
            meta["group"] = group
        name = _get(row, cols, "name") or " — ".join(x for x in (meta.get("feature"), desc[:80]) if x)
        if not name:  # sheet tanpa kolom nama/fitur: pakai sel teks pertama selain nomor
            name = next((c[:80] for c in row if c and c != no and not c.replace(".", "").isdigit()), "")
        case = Case(code=code, name=name, expected=expected, meta=meta, first_row=xl)
        case.steps.append(Step(order=1, row=xl, description=desc))
        cases.append(case)
    if not cases:
        ctx.add("info", "tidak ada baris data dengan Description/Expected terisi")
    ctx.add("info", "format manual: langkah berupa teks bebas, belum ada aksi yang bisa dieksekusi; "
                    "isi aksi/target/nilai lewat editor step")
    return cases


def parse_sheet(ws, override: dict | None = None) -> SheetResult:
    ctx = _Ctx(ws.title)
    grid = _grid(ws)
    override = override or {}
    hdr_idx: int | None = None
    cols: dict[str, int] = {}
    if override.get("header_row"):
        hdr_idx = int(override["header_row"]) - 1
        if not 0 <= hdr_idx < len(grid):
            ctx.add("error", f"header_row {override['header_row']} di luar sheet")
            return SheetResult(name=ws.title, kind="unrecognized", issues=ctx.issues)
        cols = _detect_columns(grid[hdr_idx])
    else:
        found = _detect_header(grid)
        if found:
            hdr_idx, cols = found
    for fld, idx in (override.get("columns") or {}).items():
        if fld not in FIELDS:
            ctx.add("error", f"field mapping '{fld}' tidak dikenal (valid: {', '.join(FIELDS)})")
        elif idx is None:
            cols.pop(fld, None)
        else:
            cols[fld] = int(idx) - 1
    if hdr_idx is None:
        ctx.add("info", "header tidak terdeteksi (bukan tabel UAT?); beri header_row dan columns manual jika perlu")
        return SheetResult(name=ws.title, kind="unrecognized", issues=ctx.issues)

    header = grid[hdr_idx]
    available = [Column(index=i + 1, header=h) for i, h in enumerate(header) if h]
    shown = {f: Column(index=i + 1, header=header[i] if i < len(header) else "") for f, i in cols.items()}
    if "action" in cols:
        kind: Kind = "structured"
        if "id" not in cols:
            ctx.add("error", "kolom ID tidak ditemukan; petakan kolom ID secara manual")
            cases: list[Case] = []
        else:
            cases = _parse_structured(grid, hdr_idx, cols, ctx)
    elif cols.keys() & {"description", "expected"}:
        kind, cases = "manual", _parse_manual(grid, hdr_idx, cols, ctx)
    else:
        ctx.add("info", "tidak ada kolom Aksi, Description, atau Expected; sheet dilewati")
        kind, cases = "unrecognized", []
    return SheetResult(name=ws.title, kind=kind, header_row=hdr_idx + 1, columns=shown,
                       available_columns=available, cases=cases, issues=ctx.issues,
                       selected=bool(cases))


def parse_workbook(path: str | Path, mapping: dict[str, dict] | None = None) -> list[SheetResult]:
    """mapping: {nama_sheet: {"header_row": 7, "columns": {"id": 1, "action": 3}}} (indeks kolom 1-based)."""
    path = Path(path)
    check_file(path)
    wb = load_workbook(path, data_only=True)
    try:
        return [parse_sheet(ws, (mapping or {}).get(ws.title)) for ws in wb.worksheets]
    finally:
        wb.close()
