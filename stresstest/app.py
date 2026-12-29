"""API + UI web. Jalankan: python -m stresstest serve"""
from __future__ import annotations

import hmac
import os
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import checks as checks_mod
from . import custom, locustfile_sync, quick
from .quick import QuickSpec
from pydantic import ValidationError

from .config import DbWatchConfig, Scenario, ScenarioError, WatchConfig, parse_scenario
from .connections import Connection, StoreError, get_store, test_connection
from .connections import public as conn_public
from .runner import USERS_PER_PROCESS, RunBusy, RunManager, cpu_count
from .watch import LiveWatch
from uat.api import router as uat_router

ROOT = Path(__file__).resolve().parent.parent
SCENARIO_DIR = ROOT / "scenarios"
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

manager = RunManager(ROOT / "runs")
app = FastAPI(title="TestForge")


class SelectiveGZip(GZipMiddleware):
    """GZip untuk JSON/CSV/JS/CSS. Gambar bukti UAT (PNG/JPEG) sudah terkompresi, jadi dilewati agar CPU tidak terbuang."""

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] == "http" and ("/files/" in path or path.endswith("/image")):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


app.add_middleware(SelectiveGZip, minimum_size=1024, compresslevel=5)  # level 9 default memakan CPU jauh lebih besar untuk selisih ukuran kecil


def require_token(x_api_token: str | None = Header(default=None)) -> None:
    token = os.environ.get("STRESS_API_TOKEN")
    if token and not hmac.compare_digest(x_api_token or "", token):
        raise HTTPException(401, "token API salah atau belum diisi")


api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])


def _parse(text: str) -> Scenario:
    try:
        return parse_scenario(text)
    except ScenarioError as exc:
        raise HTTPException(400, str(exc)) from exc


class ScenarioIn(BaseModel):
    scenario: str


class RunIn(BaseModel):
    scenario: str
    users: int = Field(10, ge=1, le=100_000)
    spawn_rate: float = Field(2, gt=0, le=10_000)
    duration: str = "30s"
    proxy_mode: Literal["none", "proxy", "mixed"] | None = None
    proxy_ratio: float | None = Field(None, ge=0, le=1)
    run_checks: bool = True
    settle_seconds: float = Field(2, ge=0, le=60)
    processes: int | None = Field(None, ge=1, le=256)  # None = otomatis (1 proses per 100 user, maks jumlah core)


class DbIn(BaseModel):
    url: str | None = None
    connection: str | None = None
    query: str
    params: dict = Field(default_factory=dict)


class RedisIn(BaseModel):
    url: str | None = None
    connection: str | None = None
    command: str
    field: str | None = None


@api.get("/example", response_class=PlainTextResponse)
def example() -> str:
    return (SCENARIO_DIR / "demo.yaml").read_text(encoding="utf-8")


@api.get("/scenarios")
def list_scenarios() -> list[str]:
    return sorted(p.stem for p in SCENARIO_DIR.glob("*.yaml"))


@api.get("/scenarios/{name}", response_class=PlainTextResponse)
def get_scenario(name: str) -> str:
    if not NAME_RE.match(name) or not (SCENARIO_DIR / f"{name}.yaml").exists():
        raise HTTPException(404, "scenario tidak ditemukan")
    return (SCENARIO_DIR / f"{name}.yaml").read_text(encoding="utf-8")


@api.put("/scenarios/{name}")
def save_scenario(name: str, body: ScenarioIn) -> dict:
    if not NAME_RE.match(name):
        raise HTTPException(400, "nama hanya boleh huruf, angka, _ dan -")
    _parse(body.scenario)
    (SCENARIO_DIR / f"{name}.yaml").write_text(body.scenario, encoding="utf-8")
    return {"saved": name}


@api.post("/scenario/validate")
def validate(body: ScenarioIn) -> dict:
    s = _parse(body.scenario)
    from .payloads import PayloadSource

    return {
        "name": s.name, "host": s.host, "flow": s.flow, "proxy": s.proxy.model_dump(),
        "endpoints": [{"name": e.name, "method": e.method, "path": e.path, "weight": e.weight, "enabled": e.enabled,
                       "payload_mode": e.payload.mode, "payload_size": PayloadSource(e.payload).size}
                      for e in s.endpoints],
        "checks": [{"name": c.name, "type": c.type} for c in s.checks],
        "shape": {"type": s.shape.type, "stages": len(s.shape.expand()), "max_users": s.shape.max_users(),
                  "total_seconds": s.shape.total_seconds()},
        "auth": {"type": s.auth.type, "accounts": len(s.auth.login.credentials) if s.auth.login else 0},
        "watch": s.watch.model_dump() if s.watch else None,
        "watch_db": {"queries": [q.name for q in s.watch_db.queries]} if s.watch_db else None,
        "connection_problems": connection_problems(s),
    }


def connection_problems(s: Scenario) -> list[dict]:
    """Profil koneksi yang dirujuk scenario tetapi belum dibuat / beda tipe, agar diperingatkan sebelum run."""
    refs = [(c.connection, c.type, f"cek {c.name}") for c in s.checks if c.connection]
    if s.watch and s.watch.connection:
        refs.append((s.watch.connection, "redis", "Watch Redis"))
    if s.watch_db and s.watch_db.connection:
        refs.append((s.watch_db.connection, "db", "Query DB awal & akhir"))
    have = {c.name: c.type for c in get_store().list()}
    out: dict[str, dict] = {}
    for name, kind, where in refs:
        if have.get(name) == kind:
            continue
        p = out.setdefault(name, {"name": name, "type": kind, "used_in": [],
                                  "problem": "belum dibuat" if name not in have else f"bertipe {have[name]}, bukan {kind}"})
        p["used_in"].append(where)
    return list(out.values())


class DumpIn(BaseModel):
    data: dict


class ProxyTestIn(BaseModel):
    urls: list[str]
    target: str  # URL yang diuji lewat tiap proxy, mis. https://situs-anda.com/health
    timeout: float = Field(8, gt=0, le=60)


@api.post("/scenario/parse")
def parse_raw(body: ScenarioIn) -> dict:
    """YAML/JSON -> objek mentah untuk mengisi form (tanpa validasi penuh, agar draft setengah jadi tetap terbuka)."""
    import yaml

    from .config import load_yaml

    try:
        data = load_yaml(body.scenario)
    except yaml.YAMLError as exc:
        raise HTTPException(400, f"YAML tidak valid: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(400, "scenario harus berupa objek")
    return data


@api.post("/scenario/dump", response_class=PlainTextResponse)
def dump_yaml(body: DumpIn) -> str:
    import yaml

    return yaml.safe_dump(body.data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=100)


@api.post("/proxy/test")
def proxy_test(body: ProxyTestIn) -> list[dict]:
    """Coba target lewat jalur direct dan tiap proxy, supaya proxy yang mati ketahuan sebelum run."""
    import time

    import requests

    from .config import ScenarioError, expand_env

    if not re.match(r"^https?://", body.target):
        raise HTTPException(400, "target harus diawali http:// atau https://")
    routes: list[tuple[str, dict | None]] = [("direct", None)]
    for u in body.urls:
        try:
            real = expand_env(u)
        except ScenarioError as exc:
            raise HTTPException(400, str(exc)) from exc
        routes.append((u, {"http": real, "https": real}))
    out = []
    for label, proxies in routes:
        sess = requests.Session()
        sess.trust_env = False  # direct benar-benar tanpa proxy dari environment
        started = time.perf_counter()
        try:
            r = sess.get(body.target, proxies=proxies, timeout=body.timeout, allow_redirects=False)
            out.append({"route": label, "ok": r.status_code < 500, "status": r.status_code,
                        "ms": round((time.perf_counter() - started) * 1000), "error": None})
        except requests.RequestException as exc:
            out.append({"route": label, "ok": False, "status": None,
                        "ms": round((time.perf_counter() - started) * 1000), "error": f"{type(exc).__name__}: {str(exc)[:400]}"})
    return out


def _apply_overrides(s: Scenario, mode, ratio) -> Scenario:
    if mode is None and ratio is None:
        return s
    data = s.model_dump()
    if mode is not None:
        data["proxy"]["mode"] = mode
    if ratio is not None:
        data["proxy"]["ratio"] = ratio
    try:
        return Scenario.model_validate(data)
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@api.post("/runs")
def start_run(body: RunIn) -> dict:
    s = _apply_overrides(_parse(body.scenario), body.proxy_mode, body.proxy_ratio)
    try:
        run_id = manager.start(s, users=body.users, spawn_rate=body.spawn_rate, duration=body.duration,
                               run_checks_enabled=body.run_checks, settle_seconds=body.settle_seconds,
                               processes=body.processes)
    except RunBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"id": run_id}


class CurlIn(BaseModel):
    curl: str = Field(max_length=200_000)


class QuickRunIn(BaseModel):
    spec: QuickSpec
    users: int = Field(10, ge=1, le=100_000)
    spawn_rate: float = Field(2, gt=0, le=10_000)
    duration: str = "30s"
    processes: int | None = Field(None, ge=1, le=256)


def _quick(spec: QuickSpec) -> Scenario:
    try:
        return quick.build_scenario(spec)
    except ScenarioError as exc:
        raise HTTPException(400, str(exc)) from exc


@api.post("/quick/curl")
def quick_curl(body: CurlIn) -> dict:
    """Parse perintah cURL menjadi isi form uji cepat (tidak dijalankan)."""
    try:
        return quick.parse_curl(body.curl)
    except quick.CurlError as exc:
        raise HTTPException(400, str(exc)) from exc


@api.post("/quick/yaml", response_class=PlainTextResponse)
def quick_yaml(spec: QuickSpec) -> str:
    """Scenario YAML dari form uji cepat, untuk dikembangkan jadi multi-endpoint di halaman Scenario."""
    import yaml

    data = _quick(spec).model_dump(mode="json", exclude_defaults=True)
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=100)


@api.post("/runs/quick")
def start_quick_run(body: QuickRunIn) -> dict:
    s = _quick(body.spec)
    try:
        run_id = manager.start(s, users=body.users, spawn_rate=body.spawn_rate, duration=body.duration,
                               run_checks_enabled=False, processes=body.processes)
    except RunBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"id": run_id}


class CustomRunIn(BaseModel):
    file: str
    tags: list[str] = Field(default_factory=list, max_length=20)
    env: dict[str, str] = Field(default_factory=dict, max_length=60)
    users: int = Field(10, ge=1, le=100_000)
    spawn_rate: float = Field(2, gt=0, le=10_000)
    duration: str = "30s"
    watch: WatchConfig | None = None
    watch_db: DbWatchConfig | None = None  # query DB di awal & akhir run
    processes: int = Field(1, ge=1, le=256)  # default 1: state modul locustfile tidak terbagi antar proses


class WatchPreviewIn(BaseModel):
    watch: dict


class LiveWatchIn(WatchPreviewIn):
    minutes: int = Field(30, ge=1, le=480)  # berhenti otomatis, maks 8 jam


live_watch = LiveWatch(Path(os.environ.get("STRESS_DATA_DIR", ROOT / "data")) / "watch_live.json")


def _watch_cfg(raw: dict) -> WatchConfig:
    try:
        return WatchConfig.model_validate(raw)
    except ValidationError as exc:
        raise HTTPException(400, "; ".join(e["msg"] for e in exc.errors())) from exc


@api.get("/watch/live")
def live_watch_status() -> dict:
    return live_watch.status()


@api.post("/watch/live/start")
def live_watch_start(body: LiveWatchIn) -> dict:
    """Pantau key Redis tanpa menjalankan uji beban (mis. saat uji manual atau menunggu callback)."""
    cfg = _watch_cfg(body.watch)
    try:
        url, err = checks_mod.resolve(cfg.url, cfg.connection, "redis"), None
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc
    return live_watch.start(cfg, url, err, body.minutes)


@api.post("/watch/live/stop")
def live_watch_stop() -> dict:
    live_watch.stop()
    return live_watch.status()


@api.post("/watch/preview")
def watch_preview(body: WatchPreviewIn) -> dict:
    """Resolve key (termasuk pola SCAN berbatas) dan baca nilainya sekali, sebelum run dimulai."""
    from .watch import preview

    cfg = _watch_cfg(body.watch)
    try:
        return preview(cfg, checks_mod.resolve(cfg.url, cfg.connection, "redis"))
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc


@api.get("/system")
def system_info() -> dict:
    """Info mesin penguji untuk pilihan jumlah proses di UI."""
    return {"cpu_count": cpu_count(), "processes_supported": os.name != "nt", "users_per_process": USERS_PER_PROCESS}


@api.get("/locustfiles")
def list_locustfiles() -> list[dict]:
    """Locustfile kustom di folder locustfiles/ beserta tag dan env yang dibaca statis."""
    out = []
    try:
        sources = locustfile_sync.sources()
    except custom.CustomError:  # sources.json rusak: daftar tetap tampil, pesan muncul saat tombol update ditekan
        sources = dict.fromkeys(custom.list_files())
    for name in custom.list_files():
        try:
            out.append(custom.inspect_file(custom.LOCUSTFILE_DIR / name))
        except (SyntaxError, UnicodeDecodeError) as exc:
            out.append({"name": name, "error": f"{type(exc).__name__}: {exc}", "doc": "", "tags": [], "env": []})
        out[-1]["updatable"] = name in sources
    return out


@api.post("/locustfiles/{name}/update")
def update_locustfile(name: str) -> dict:
    """Timpa locustfile dari sumber di locustfiles/sources.json. Tidak menerima isi maupun path dari request."""
    try:
        with manager.idle():
            return locustfile_sync.update(name)
    except RunBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except custom.CustomError as exc:
        raise HTTPException(400, str(exc)) from exc


@api.post("/runs/custom")
def start_custom_run(body: CustomRunIn) -> dict:
    try:
        path = custom.resolve_file(body.file)
        tags, env = custom.validate_tags(body.tags), custom.validate_env(body.env)
        run_id = manager.start_custom(path, tags=tags, env=env, users=body.users, spawn_rate=body.spawn_rate,
                                      duration=body.duration, watch=body.watch, watch_db=body.watch_db,
                                      processes=body.processes)
    except RunBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:  # termasuk CustomError
        raise HTTPException(400, str(exc)) from exc
    return {"id": run_id}


@api.get("/runs")
def runs(limit: int = Query(30, ge=1, le=1000)) -> dict:
    return {"current": manager.current_id(), "history": manager.history(limit),
            "total": sum(1 for _ in manager.runs_dir.glob("*/meta.json"))}


@api.get("/runs/{run_id}")
def get_run(run_id: str, series_since: float | None = Query(None, ge=0)) -> dict:
    """series_since: kirim hanya titik deret waktu live dengan t > nilai ini (klien menggabungkan sendiri)."""
    try:
        run = manager.get(run_id)
    except KeyError:
        raise HTTPException(404, "run tidak ditemukan") from None
    if series_since is not None and run.get("live"):
        run["live"]["series"] = [p for p in run["live"].get("series", []) if p["t"] > series_since]
    return run


@api.delete("/runs/{run_id}")
def delete_run(run_id: str) -> dict:
    try:
        found = manager.delete(run_id)
    except KeyError:
        found = False
    except RunBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    if not found:
        raise HTTPException(404, "run tidak ditemukan")
    return {"deleted": run_id}


@api.post("/runs/stop")
def stop_run() -> dict:
    return {"stopping": manager.stop()}


@api.get("/runs/{run_id}/csv/{kind}")
def run_csv(run_id: str, kind: Literal["stats", "stats_history", "failures", "exceptions"]):
    try:
        d = manager._dir(run_id)
    except KeyError:
        raise HTTPException(404, "run tidak ditemukan") from None
    f = d / f"stats_{kind}.csv"
    if not f.exists():
        raise HTTPException(404, "file belum tersedia")
    return FileResponse(f, filename=f"{run_id}_{kind}.csv")


@api.get("/runs/{run_id}/log", response_class=PlainTextResponse)
def run_log(run_id: str, lines: int = Query(200, ge=1, le=2000)) -> str:
    """Ekor locust.log, setara tab Logs di UI Locust."""
    try:
        f = manager._dir(run_id) / "locust.log"
    except KeyError:
        raise HTTPException(404, "run tidak ditemukan") from None
    if not f.exists():
        return ""
    return "\n".join(f.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])


@api.get("/runs/{run_id}/report")
def run_report(run_id: str, format: Literal["html", "md", "json"] = "html"):
    """Laporan lengkap satu run: html (mandiri, siap dicetak/dibagikan), md, atau json mentah."""
    from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

    from .report import build_html, build_markdown
    try:
        run = manager.get(run_id)
    except KeyError:
        raise HTTPException(404, "run tidak ditemukan") from None
    if format == "json":
        return JSONResponse(run, headers={"Content-Disposition": f'attachment; filename="{run_id}_report.json"'})
    if format == "md":
        return PlainTextResponse(build_markdown(run), headers={"Content-Disposition": f'attachment; filename="{run_id}_report.md"'})
    return HTMLResponse(build_html(run), headers={"Content-Disposition": f'attachment; filename="{run_id}_report.html"'})


@api.post("/checks/run")
def run_scenario_checks(body: ScenarioIn) -> dict:
    s = _parse(body.scenario)
    return checks_mod.run_checks(s.checks)


@api.post("/checks/db")
def adhoc_db(body: DbIn) -> dict:
    try:
        return checks_mod.query_db(checks_mod.resolve(body.url, body.connection, "db"), body.query, body.params)
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc


@api.post("/checks/redis")
def adhoc_redis(body: RedisIn) -> dict:
    try:
        return checks_mod.query_redis(checks_mod.resolve(body.url, body.connection, "redis"), body.command, body.field)
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc


# ---------- koneksi DB / Redis ----------
class ConnTestIn(BaseModel):
    conn: dict


def _conn(name: str, body: dict, borrow_password: bool = False) -> Connection:
    data = {**body, "name": name}
    if borrow_password and not data.get("password") and not data.get("password_env"):
        try:
            data["password"] = get_store().get(name).password  # tes dari form tanpa mengetik ulang password
        except StoreError:
            pass
    try:
        return Connection(**data)
    except ValidationError as exc:
        raise HTTPException(400, "; ".join(_conn_error(e) for e in exc.errors())) from exc
    except TypeError as exc:
        raise HTTPException(400, str(exc)) from exc


def _conn_error(e: dict) -> str:
    field = ".".join(str(x) for x in e["loc"])
    if field == "name" and e["type"] == "string_pattern_mismatch":
        return "nama koneksi hanya boleh huruf, angka, _ dan - (tanpa spasi/titik), maks 64 karakter"
    return f"{field}: {e['msg']}"


@api.get("/connections")
def list_connections() -> list[dict]:
    return [conn_public(c) for c in get_store().list()]


@api.put("/connections/{name}")
def save_connection(name: str, body: dict) -> dict:
    conn = _conn(name, body)
    get_store().save(conn)
    return {"saved": name}


@api.delete("/connections/{name}")
def delete_connection(name: str) -> dict:
    if not get_store().delete(name):
        raise HTTPException(404, "koneksi tidak ditemukan")
    return {"deleted": name}


@api.post("/connections/test")
def test_conn(body: ConnTestIn) -> dict:
    name = str(body.conn.get("name") or "tes")
    return test_connection(_conn(name, {k: v for k, v in body.conn.items() if k != "name"}, borrow_password=True))


app.include_router(api)
app.include_router(uat_router, prefix="/api", dependencies=[Depends(require_token)])
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/", include_in_schema=False)
def index():
    # no-cache: browser wajib cek ulang ke server, agar tautan CSS/JS bervers (?v=) yang baru langsung terpakai
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})
