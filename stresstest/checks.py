"""Cek langsung ke database (read-only) dan Redis (perintah baca saja)."""
from __future__ import annotations

import datetime as dt
import decimal
import re
import shlex
import time
from typing import Any

import redis
from sqlalchemy import create_engine, text

from .config import DbCheck, RedisCheck, expand_env
from .connections import get_store

MAX_ROWS = 50
MAX_ITEMS = 100


class CheckError(ValueError):
    pass


# ---------- database ----------
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|merge|call|exec|execute|copy|vacuum|attach|pragma|set|lock|into)\b",
    re.I,
)


def guard_sql(query: str) -> str:
    """Hanya izinkan satu statement baca. Heuristik; perlindungan utamanya adalah transaksi read-only."""
    q = re.sub(r"/\*.*?\*/", " ", query, flags=re.S)
    q = re.sub(r"--[^\n]*", " ", q).strip().rstrip(";").strip()
    if not q:
        raise CheckError("query kosong")
    if ";" in q:
        raise CheckError("hanya satu statement yang diizinkan")
    if not re.match(r"(select|with|show|explain)\b", q, re.I):
        raise CheckError("query harus diawali SELECT, WITH, SHOW, atau EXPLAIN")
    bad = _FORBIDDEN.search(q)
    if bad:
        raise CheckError(f"kata '{bad.group(1)}' tidak diizinkan di query cek (read-only)")
    return q


def _jsonable(x: Any) -> Any:
    if isinstance(x, decimal.Decimal):
        return int(x) if x == x.to_integral_value() else float(x)
    if isinstance(x, (dt.datetime, dt.date, dt.time)):
        return x.isoformat()
    if isinstance(x, (bytes, bytearray)):
        return bytes(x).decode("utf-8", "replace")
    if isinstance(x, (list, tuple, set)):
        return [_jsonable(i) for i in x]
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if x is None or isinstance(x, (str, int, float, bool)):
        return x
    return str(x)


def read_only_query(conn, query: str, params: dict | None = None, max_rows: int = MAX_ROWS) -> dict:
    """Jalankan satu query baca di koneksi yang sudah terbuka, di dalam transaksi read-only, lalu rollback."""
    q = guard_sql(query)
    dialect = conn.engine.dialect.name
    if dialect == "postgresql":
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
    elif dialect in ("mysql", "mariadb"):
        conn.exec_driver_sql("SET SESSION TRANSACTION READ ONLY")
    elif dialect == "sqlite":
        conn.exec_driver_sql("PRAGMA query_only = ON")
    try:
        res = conn.execute(text(q), params or {})
        cols = list(res.keys())
        rows = [list(r) for r in res.fetchmany(max_rows)]
    finally:
        conn.rollback()
    rows = _jsonable(rows)
    return {"columns": cols, "rows": rows, "value": rows[0][0] if rows and rows[0] else None}


def query_db(url: str, query: str, params: dict | None = None) -> dict:
    guard_sql(query)  # tolak sebelum membuka koneksi
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            return read_only_query(conn, query, params)
    finally:
        engine.dispose()


# ---------- redis ----------
REDIS_ALLOWED = {
    "GET", "MGET", "EXISTS", "TTL", "PTTL", "TYPE", "STRLEN", "LLEN", "LRANGE", "LINDEX",
    "SCARD", "SISMEMBER", "SMEMBERS", "ZCARD", "ZSCORE", "ZRANGE", "ZCOUNT", "HGET", "HGETALL",
    "HLEN", "HMGET", "HEXISTS", "DBSIZE", "INFO", "XLEN", "PING", "SCAN",
}


def guard_redis(command: str) -> list[str]:
    """Pecah perintah dan tolak yang bukan perintah baca; dipakai saat validasi scenario dan saat dijalankan."""
    try:
        parts = shlex.split(command)
    except ValueError as exc:
        raise CheckError(f"command tidak valid: {exc}") from exc
    if not parts:
        raise CheckError("command kosong")
    if parts[0].upper() not in REDIS_ALLOWED:
        raise CheckError(f"perintah {parts[0].upper()} tidak diizinkan (hanya perintah baca: {', '.join(sorted(REDIS_ALLOWED))})")
    return parts


def query_redis(url: str, command: str, field: str | None = None) -> dict:
    parts = guard_redis(command)
    client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=5, socket_connect_timeout=5)
    try:
        raw = _jsonable(client.execute_command(*parts))
    finally:
        client.close()
    if field is not None:
        if not isinstance(raw, dict) or field not in raw:
            raise CheckError(f"field '{field}' tidak ada di hasil")
        value: Any = raw[field]
    elif isinstance(raw, (list, dict)):
        value = len(raw)
    else:
        value = raw
    if isinstance(raw, list) and len(raw) > MAX_ITEMS:
        raw = raw[:MAX_ITEMS]
    elif isinstance(raw, dict) and len(raw) > MAX_ITEMS:
        raw = dict(list(raw.items())[:MAX_ITEMS])
    return {"result": raw, "value": value}


def resolve(url: str | None, connection: str | None, kind: str) -> str:
    """URL final dari profil koneksi (menu Koneksi DB & Redis) atau dari url mentah (${ENV} diperluas)."""
    if connection:
        return get_store().url_for(connection, kind)
    if url:
        return expand_env(url)
    raise CheckError("isi url atau pilih koneksi")


# ---------- jalankan + evaluasi ----------
def run_check(check: DbCheck | RedisCheck) -> dict:
    started = time.perf_counter()
    out: dict[str, Any] = {"name": check.name, "type": check.type, "error": None, "value": None}
    try:
        url = resolve(check.url, check.connection, check.type)
        if isinstance(check, DbCheck):
            out.update(query_db(url, check.query, check.params))
        else:
            out.update(query_redis(url, expand_env(check.command), check.field))
    except Exception as exc:  # error koneksi/driver apa pun dilaporkan per check, bukan menggagalkan semuanya
        out["error"] = f"{type(exc).__name__}: {exc}"
    out["ms"] = round((time.perf_counter() - started) * 1000, 1)
    return out


def run_checks(checks: list) -> dict[str, dict]:
    return {c.name: run_check(c) for c in checks}


def _num(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _compare(op: str, left: Any, right: Any) -> bool:
    if op == "contains":
        return str(right) in str(left)
    ln, rn = _num(left), _num(right)
    if ln is not None and rn is not None:
        left, right = ln, rn
    elif op not in ("==", "!="):
        raise CheckError("operator pembanding angka butuh nilai numerik")
    if op == "==":
        return left == right
    if op == "!=":
        return left != right
    if op == ">":
        return left > right
    if op == ">=":
        return left >= right
    if op == "<":
        return left < right
    return left <= right


def endpoint_counts(entries: list[dict]) -> dict[str, dict[str, int]]:
    """Gabungkan baris stats per endpoint (suffix [direct]/[proxy] dibuang)."""
    out: dict[str, dict[str, int]] = {}
    for e in entries:
        base = re.sub(r" \[(direct|proxy)\]$", "", e["name"])
        c = out.setdefault(base, {"requests": 0, "failures": 0, "success": 0, "throttled": 0})
        throttled = e.get("throttled", 0)
        c["requests"] += e["requests"]
        c["failures"] += e["failures"]
        c["throttled"] += throttled
        c["success"] += e["requests"] - e["failures"] - throttled  # throttled (429) bukan request yang diproses
    return out


def evaluate_slo(th, total: dict | None) -> list[dict]:
    if not total or not total.get("requests"):
        return []
    fail_pct = total["failures"] / total["requests"] * 100
    rules = (
        (f"SLO: gagal ≤ {th.max_fail_pct}%", th.max_fail_pct, fail_pct, "%"),
        (f"SLO: p95 ≤ {th.max_p95_ms} ms", th.max_p95_ms, total["p95"], " ms"),
        (f"SLO: rata-rata ≤ {th.max_avg_ms} ms", th.max_avg_ms, total["avg"], " ms"),
    )
    return [{"name": n, "passed": actual <= limit, "detail": f"aktual {actual:.1f}{unit}"}
            for n, limit, actual, unit in rules if limit is not None]


def evaluate_endpoint_slo(endpoints, entries: list[dict] | None) -> list[dict]:
    """SLO per endpoint. Baris [direct]/[proxy] digabung: p95 diambil yang terburuk, rata-rata ditimbang jumlah request."""
    targets = [e for e in endpoints if e.enabled and e.slo]
    if not targets:
        return []
    agg: dict[str, dict] = {}
    for e in entries or []:
        base = re.sub(r" \[(direct|proxy)\]$", "", e["name"])
        a = agg.setdefault(base, {"requests": 0, "failures": 0, "p95": 0.0, "avg_sum": 0.0})
        a["requests"] += e["requests"]
        a["failures"] += e["failures"]
        a["p95"] = max(a["p95"], e.get("p95") or 0)
        a["avg_sum"] += (e.get("avg") or 0) * e["requests"]
    out = []
    for ep in targets:
        a, th = agg.get(ep.name), ep.slo
        rules = ((f"gagal ≤ {th.max_fail_pct}%", th.max_fail_pct), (f"p95 ≤ {th.max_p95_ms} ms", th.max_p95_ms),
                 (f"rata-rata ≤ {th.max_avg_ms} ms", th.max_avg_ms))
        for label, limit in rules:
            if limit is None:
                continue
            name = f"SLO {ep.name}: {label}"
            if not a or not a["requests"]:
                out.append({"name": name, "passed": False, "detail": "tidak ada request ke endpoint ini"})
                continue
            actual, unit = {"gagal": (a["failures"] / a["requests"] * 100, "%"), "p95": (a["p95"], " ms"),
                            "rata-rata": (a["avg_sum"] / a["requests"], " ms")}[label.split(" ")[0]]
            out.append({"name": name, "passed": actual <= limit, "detail": f"aktual {actual:.1f}{unit}"})
    return out


def _resolve_ref(value: Any, counts: dict[str, dict[str, int]]) -> Any:
    # "-@success:x" = negatif, untuk delta counter yang turun (mis. sisa quota di Redis)
    if isinstance(value, str) and value.lstrip("-").startswith("@"):
        sign = -1 if value.startswith("-") else 1
        kind, _, ep = value.lstrip("-")[1:].partition(":")
        if kind not in ("requests", "success", "failures", "throttled") or ep not in counts:
            raise CheckError(f"referensi '{value}' tidak dikenal")
        return sign * counts[ep][kind]
    return value


def evaluate(check: DbCheck | RedisCheck, before: dict | None, after: dict | None, counts: dict) -> dict:
    res: dict[str, Any] = {"name": check.name, "passed": None, "detail": ""}
    if check.expect is None:
        res["detail"] = "tanpa expect"
        return res
    ex = check.expect
    try:
        if not after or after.get("error"):
            raise CheckError("hasil cek sesudah test tidak tersedia")
        if ex.mode == "delta":
            if not before or before.get("error"):
                raise CheckError("hasil cek sebelum test tidak tersedia")
            # key/baris yang belum ada (None) dianggap 0 agar counter yang baru dibuat tetap bisa dihitung
            b, a = (_num(0 if v is None else v) for v in (before["value"], after["value"]))
            if a is None or b is None:
                raise CheckError("delta butuh nilai numerik")
            actual: Any = a - b
        else:
            actual = after["value"]
        want = _resolve_ref(ex.value, counts)
        res["passed"] = _compare(ex.op, actual, want)
        res["detail"] = f"{ex.mode}={actual} {ex.op} {want}"
    except CheckError as exc:
        res["detail"] = str(exc)
    return res
