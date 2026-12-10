"""Endpoint impor UAT. Dipasang di app utama (token API mengikuti app)."""
from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path
from urllib.parse import urlparse

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from . import recorder, visual
from . import report as report_mod
from .actions import ActionError
from . import runner, store
from .live import Busy, manager
from .catalog import ACTIONS, is_known, normalize_action
from .importer import MAX_FILE_BYTES, ImportError_, SheetResult, parse_workbook

UPLOAD_DIR = store.ROOT / "data" / "uat_uploads"
UUID_RE = re.compile(r"^[0-9a-f]{32}$")
PREVIEW_CASES = 20

router = APIRouter(prefix="/uat")


class ImportIn(BaseModel):
    mapping: dict[str, dict] = Field(default_factory=dict)
    sheets: list[str] | None = None  # None = semua sheet yang terdeteksi


class CommitIn(ImportIn):
    project_name: str = Field(min_length=1, max_length=200)
    base_url: str = Field("", max_length=500)
    force: bool = False  # tetap simpan walau ada issue level error


def _upload_path(upload_id: str) -> Path:
    if not UUID_RE.match(upload_id):
        raise HTTPException(404, "upload tidak ditemukan")
    p = UPLOAD_DIR / f"{upload_id}.xlsx"
    if not p.exists():
        raise HTTPException(404, "upload tidak ditemukan")
    return p


def _parse(upload_id: str, body: ImportIn) -> list[SheetResult]:
    path = _upload_path(upload_id)
    try:
        sheets = parse_workbook(path, body.mapping)
    except ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # openpyxl melempar beragam error untuk file rusak
        raise HTTPException(400, f"file Excel tidak bisa dibaca: {type(exc).__name__}") from exc
    if body.sheets is not None:
        for sh in sheets:
            sh.selected = sh.name in body.sheets
    return sheets


def _preview(sheets: list[SheetResult]) -> list[dict]:
    out = []
    for sh in sheets:
        d = sh.model_dump(exclude={"cases"})
        d["case_count"] = len(sh.cases)
        d["step_count"] = sum(len(c.steps) for c in sh.cases)
        d["unimplemented_steps"] = sum(1 for c in sh.cases for st in c.steps if not st.implemented)
        d["sample_cases"] = [c.model_dump() for c in sh.cases[:PREVIEW_CASES]]
        out.append(d)
    return out


@router.post("/imports")
async def upload(request: Request, filename: str = Query("uat.xlsx", max_length=200)) -> dict:
    """Body = isi file .xlsx mentah. Disimpan dengan nama acak di server."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, f"file terlalu besar (maks {MAX_FILE_BYTES // 1024 // 1024} MB)")
    if not data.startswith(b"PK"):
        raise HTTPException(400, "bukan file .xlsx yang valid")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    upload_id = uuid.uuid4().hex
    path = UPLOAD_DIR / f"{upload_id}.xlsx"
    path.write_bytes(data)
    sheets = _parse(upload_id, ImportIn())
    return {"upload_id": upload_id, "filename": Path(filename).name, "sheets": _preview(sheets)}


@router.post("/imports/{upload_id}/preview")
def preview(upload_id: str, body: ImportIn) -> dict:
    return {"sheets": _preview(_parse(upload_id, body))}


@router.post("/imports/{upload_id}/commit")
def commit(upload_id: str, body: CommitIn, filename: str = Query("", max_length=200)) -> dict:
    sheets = [s for s in _parse(upload_id, body) if s.selected and s.cases]
    if not sheets:
        raise HTTPException(400, "tidak ada sheet bernilai untuk disimpan")
    errors = [i.model_dump() for s in sheets for i in s.issues if i.level == "error"]
    if errors and not body.force:
        raise HTTPException(409, {"message": "ada error format; perbaiki mapping atau kirim force=true",
                                  "errors": errors[:50]})
    return store.save_import(body.project_name, body.base_url, Path(filename).name, sheets)


@router.get("/projects")
def projects() -> list[dict]:
    return store.list_projects()


class ProxyIn(BaseModel):
    server: str = Field("", max_length=500)
    username: str = Field("", max_length=300)
    password: str = Field("", max_length=300)  # disarankan ${env:UAT_PROXY_PASSWORD}


class CookieIn(BaseModel):
    name: str = Field(min_length=1, max_length=200, pattern=r"^[^\s=;,]+$")
    value: str = Field(max_length=4000)  # disarankan ${env:UAT_...} untuk cookie sesi


class NetworkIn(BaseModel):
    proxy: ProxyIn = ProxyIn()
    cookies: list[CookieIn] = Field(default_factory=list, max_length=50)


@router.put("/projects/{project_id}/network")
def put_network(project_id: str, body: NetworkIn) -> dict:
    if body.proxy.server and urlparse(body.proxy.server).scheme not in ("http", "https", "socks5"):
        raise HTTPException(400, "proxy harus berformat http://host:port, https://host:port, atau socks5://host:port")
    net = {"proxy": body.proxy.model_dump() if body.proxy.server else {}, "cookies": [c.model_dump() for c in body.cookies]}
    if not store.set_project_network(project_id, net):
        raise HTTPException(404, "project tidak ditemukan")
    return net


def _ensure_not_running(suite_ids: list[str]) -> None:
    run = manager.active()
    ex = store.get_execution(run.id) if run else None
    if ex and ex["suite_id"] in suite_ids:
        raise HTTPException(409, "masih ada execution yang berjalan untuk data ini; hentikan dulu")


def _remove_evidence(project_id: str, execution_ids: list[str], whole_project: bool = False) -> None:
    base = runner.STORAGE / "projects" / project_id
    if whole_project:
        shutil.rmtree(base, ignore_errors=True)
        shutil.rmtree(runner.STORAGE / "baselines" / project_id, ignore_errors=True)
        return
    for eid in execution_ids:
        shutil.rmtree(base / "executions" / eid, ignore_errors=True)


@router.delete("/suites/{suite_id}")
def delete_suite(suite_id: str) -> dict:
    scope = store.suite_scope(suite_id)
    if scope is None:
        raise HTTPException(404, "suite tidak ditemukan")
    _ensure_not_running(scope["suite_ids"])
    res = store.delete_suite(suite_id)
    _remove_evidence(res["project_id"], res["execution_ids"])
    return {"deleted": suite_id, "executions": len(res["execution_ids"])}


@router.delete("/projects/{project_id}")
def delete_project(project_id: str) -> dict:
    scope = store.project_scope(project_id)
    if scope is None:
        raise HTTPException(404, "project tidak ditemukan")
    _ensure_not_running(scope["suite_ids"])
    res = store.delete_project(project_id)
    _remove_evidence(project_id, res["execution_ids"], whole_project=True)
    return {"deleted": project_id, "executions": len(res["execution_ids"])}


@router.get("/suites/{suite_id}")
def suite(suite_id: str) -> dict:
    d = store.get_suite(suite_id)
    if d is None:
        raise HTTPException(404, "suite tidak ditemukan")
    return d


class StepIn(BaseModel):
    action: str = Field("", max_length=100)
    target: str = Field("", max_length=2000)
    value: str = Field("", max_length=5000)
    description: str = Field("", max_length=5000)
    row: int | None = None


class StepsIn(BaseModel):
    steps: list[StepIn] = Field(max_length=500)


@router.get("/actions")
def actions() -> list[dict]:
    return [{"name": a.name, "group": a.group, "requires": list(a.requires), "help": a.help, "example": a.example}
            for a in ACTIONS.values()]


def _validate_steps(steps: list[StepIn]) -> list[dict]:
    """Aksi tak dikenal ditolak di editor (beda dengan impor yang tetap menyimpannya)."""
    rows, errors = [], []
    for i, st in enumerate(steps, 1):
        raw = st.action.strip()
        if not raw:  # baris hanya deskripsi (belum diimplementasi)
            rows.append({**st.model_dump(), "action": None, "raw_action": None, "implemented": False})
            continue
        act = normalize_action(raw)
        if not is_known(act):
            errors.append(f"step {i}: aksi '{raw}' tidak dikenal")
            continue
        errors += [f"step {i}: aksi '{act}' membutuhkan {need}" for need in ACTIONS[act].requires if not getattr(st, need).strip()]
        rows.append({**st.model_dump(), "action": act, "raw_action": raw, "implemented": True})
    if errors:
        raise HTTPException(422, {"message": "step tidak valid", "errors": errors})
    return rows


@router.put("/cases/{case_id}/steps")
def put_steps(case_id: str, body: StepsIn) -> dict:
    rows = _validate_steps(body.steps)
    if not store.replace_steps(case_id, rows):
        raise HTTPException(404, "test case tidak ditemukan")
    return {"steps": len(rows)}


class CaseIn(BaseModel):
    suite_id: str | None = None
    project_name: str = Field("", max_length=200)
    base_url: str = Field("", max_length=500)
    suite_name: str = Field("", max_length=200)
    code: str = Field(min_length=1, max_length=200)
    name: str = Field("", max_length=1000)
    steps: list[StepIn] = Field(max_length=500)


@router.post("/cases")
def create_case(body: CaseIn) -> dict:
    """Buat test case baru (mis. dari Recorder) di suite yang ada atau suite baru."""
    if not body.suite_id and not (body.project_name.strip() and body.suite_name.strip()):
        raise HTTPException(400, "isi suite_id, atau project_name dan suite_name untuk suite baru")
    rows = _validate_steps(body.steps)
    try:
        r = store.add_case(body.suite_id, body.project_name.strip(), body.base_url.strip(), body.suite_name.strip(),
                           body.code.strip(), body.name.strip(), rows)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if r is None:
        raise HTTPException(404, "suite tidak ditemukan")
    return r


class FlowIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    steps: list[StepIn] = Field(min_length=1, max_length=500)


@router.get("/flows")
def flows() -> list[dict]:
    return store.list_flows()


@router.post("/flows")
def save_flow(body: FlowIn) -> dict:
    rows = _validate_steps(body.steps)
    clean = [{k: r[k] for k in ("action", "target", "value", "description")} for r in rows]
    return {"id": store.save_flow(body.name.strip(), clean)}


@router.delete("/flows/{flow_id}")
def delete_flow(flow_id: str) -> dict:
    if not store.delete_flow(flow_id):
        raise HTTPException(404, "flow tidak ditemukan")
    return {"deleted": flow_id}


class RecordIn(BaseModel):
    start_url: str = Field(min_length=1, max_length=2000)
    base_url: str = Field("", max_length=500)
    auto_assert: bool = True
    select_by_value: bool = False
    project_id: str | None = None  # bila diisi, proxy dan cookies project dipakai saat merekam


@router.post("/recordings")
def start_recording(body: RecordIn) -> dict:
    try:
        return {"recording_id": recorder.manager.start(body.start_url, body.base_url, body.auto_assert, select_by_value=body.select_by_value,
                                           network=store.get_project_network(body.project_id) if body.project_id else None)}
    except recorder.Busy as exc:
        raise HTTPException(409, {"message": "masih ada sesi rekam aktif", "active": str(exc)}) from exc
    except ActionError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/recordings/{rid}")
def recording(rid: str, since: int = Query(0, ge=0)) -> dict:
    sess = recorder.manager.get(rid)
    if sess is None:
        raise HTTPException(404, "sesi rekam tidak ditemukan")
    return sess.state(since)


@router.post("/recordings/{rid}/stop")
def stop_recording(rid: str) -> dict:
    sess = recorder.manager.get(rid)
    if sess is None:
        raise HTTPException(404, "sesi rekam tidak ditemukan")
    recorder.manager.stop(sess)
    return {"status": "stopping"}


@router.get("/executions/active")
def active_execution() -> dict:
    run = manager.active()
    return {"execution_id": run.id if run else None}


@router.get("/compare")
def compare(a: str, b: str) -> dict:
    d = report_mod.compare(a, b)
    if d is None:
        raise HTTPException(404, "execution tidak ditemukan")
    return d


@router.get("/cases/{case_id}/results")
def case_results(case_id: str) -> list[dict]:
    return store.case_history(case_id)


@router.get("/executions/{execution_id}/detail")
def execution_detail(execution_id: str) -> dict:
    d = report_mod.build(execution_id)
    if d is None:
        raise HTTPException(404, "execution tidak ditemukan")
    return d


REPORT_TYPES = {"json": "application/json", "html": "text/html; charset=utf-8", "xlsx":
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}


@router.get("/executions/{execution_id}/report")
def execution_report(execution_id: str, format: Literal["json", "html", "xlsx", "pdf"] = "html") -> Response:
    d = report_mod.build(execution_id)
    if d is None:
        raise HTTPException(404, "execution tidak ditemukan")
    if d["status"] == "running":
        raise HTTPException(409, "execution masih berjalan; laporan tersedia setelah selesai")
    body = {"json": report_mod.to_json, "html": lambda r: report_mod.to_html(r).encode(),
            "xlsx": report_mod.to_xlsx, "pdf": report_mod.to_pdf}[format](d)
    reports = report_mod.exec_dir(d) / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / f"laporan.{format}").write_bytes(body)
    return Response(body, media_type=REPORT_TYPES[format],
                    headers={"Content-Disposition": f'attachment; filename="uat-{execution_id[:8]}.{format}"'})


@router.get("/executions/{execution_id}")
def execution(execution_id: str) -> dict:
    d = store.get_execution(execution_id)
    if d is None:
        raise HTTPException(404, "execution tidak ditemukan")
    return d


class StartIn(BaseModel):
    suite_id: str
    case_ids: list[str] | None = None
    retry_of: str | None = None  # execution_id: jalankan ulang hanya case yang FAILED di sana
    headed: bool = False
    screenshots: Literal["failure", "every_step", "none"] = "failure"
    timeout_ms: int = Field(10_000, ge=500, le=120_000)
    step_frames: bool = True
    video: bool = False


@router.post("/executions")
def start_execution(body: StartIn) -> dict:
    case_ids = body.case_ids
    if body.retry_of:
        case_ids = store.failed_case_ids(body.retry_of)
        if not case_ids:
            raise HTTPException(400, "execution tersebut tidak punya test case FAILED")
    cfg = runner.RunConfig(headed=body.headed, screenshots=body.screenshots, step_timeout_ms=body.timeout_ms,
                           step_frames=body.step_frames, video=body.video)
    try:
        return {"execution_id": manager.start(body.suite_id, cfg, case_ids)}
    except Busy as exc:
        raise HTTPException(409, {"message": "masih ada execution yang berjalan", "active": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/executions")
def executions(limit: int = Query(20, ge=1, le=100)) -> list[dict]:
    return store.list_executions(limit)


@router.get("/executions/{execution_id}/live")
def live(execution_id: str, since: int = Query(0, ge=0)) -> dict:
    run = manager.get(execution_id)
    if run is None:
        raise HTTPException(404, "execution tidak ada di memori (sudah lama selesai); lihat riwayat")
    return run.since(since)


@router.post("/executions/{execution_id}/{op}")
def control(execution_id: str, op: Literal["pause", "resume", "stop"]) -> dict:
    run = manager.get(execution_id)
    if run is None:
        raise HTTPException(404, "execution tidak aktif")
    if not getattr(manager, op)(run):
        raise HTTPException(409, f"tidak bisa {op} saat status {run.status}")
    return {"status": run.status}


@router.get("/executions/{execution_id}/files/{path:path}")
def execution_file(execution_id: str, path: str):
    pid = store.execution_project_id(execution_id)
    if pid is None:
        raise HTTPException(404, "execution tidak ditemukan")
    base = (runner.STORAGE / "projects" / pid / "executions" / execution_id).resolve()
    target = (base / path).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(404, "file tidak ditemukan")
    return FileResponse(target, headers={"Cache-Control": "no-store"})


# ---------- baseline visual ----------
PID_RE = re.compile(r"^[0-9a-f-]{36}$")


def _baseline_dir(project_id: str) -> Path:
    if not PID_RE.match(project_id):
        raise HTTPException(404, "project tidak ditemukan")
    return runner.STORAGE / "baselines" / project_id


def _baseline_file(project_id: str, name: str) -> Path:
    if not visual.valid_name(name):
        raise HTTPException(404, "baseline tidak ditemukan")
    p = visual.baseline_path(_baseline_dir(project_id), name)
    if not p.is_file():
        raise HTTPException(404, "baseline tidak ditemukan")
    return p


@router.get("/baselines")
def baselines() -> list[dict]:
    out = []
    for proj in store.list_projects():
        d = runner.STORAGE / "baselines" / proj["id"]
        for f in sorted(d.glob("*.png")) if d.is_dir() else []:
            st = f.stat()
            out.append({"project_id": proj["id"], "project": proj["name"], "name": f.stem, "size": st.st_size, "updated": st.st_mtime})
    return out


@router.get("/baselines/{project_id}/{name}/image")
def baseline_image(project_id: str, name: str):
    return FileResponse(_baseline_file(project_id, name), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.delete("/baselines/{project_id}/{name}")
def delete_baseline(project_id: str, name: str) -> dict:
    _baseline_file(project_id, name).unlink()
    return {"deleted": name}


@router.post("/executions/{execution_id}/steps/{step_id}/approve-baseline")
def approve_baseline(execution_id: str, step_id: str) -> dict:
    """Jadikan screenshot 'actual' dari step yang gagal sebagai baseline baru (perubahan tampilan disetujui)."""
    pid = store.execution_project_id(execution_id)
    found = store.visual_actual(execution_id, step_id) if pid else None
    if not found:
        raise HTTPException(404, "step ini tidak punya hasil visual untuk disetujui")
    name, rel = found
    src = (runner.STORAGE / "projects" / pid / "executions" / execution_id / rel).resolve()
    if not src.is_file() or not visual.valid_name(name):
        raise HTTPException(404, "file hasil visual tidak ditemukan")
    dst = visual.baseline_path(_baseline_dir(pid), name)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(src.read_bytes())
    return {"baseline": name}


@router.get("/overview")
def overview() -> dict:
    run = manager.active()
    return {**store.overview(), "active_execution": run.id if run else None,
            "baselines": sum(1 for _ in (runner.STORAGE / "baselines").glob("*/*.png")),
            "recording": recorder.manager.active_id()}
