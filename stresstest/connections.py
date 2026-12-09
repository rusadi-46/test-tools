"""Profil koneksi database/Redis yang disimpan lokal.

Password tidak pernah dikirim balik ke UI. Alternatifnya, isi `password_env` dengan nama environment
variable sehingga password tidak ditulis ke disk sama sekali.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import redis
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parent.parent
DRIVERS = {"postgresql": "postgresql+psycopg2", "mysql": "mysql+pymysql", "sqlite": "sqlite"}
DEFAULT_PORTS = {"postgresql": 5432, "mysql": 3306}
VERSION_SQL = {"postgresql": "SELECT version()", "mysql": "SELECT version()", "sqlite": "SELECT sqlite_version()"}


class StoreError(ValueError):
    pass


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    type: Literal["db", "redis"]
    engine: Literal["postgresql", "mysql", "sqlite"] = "postgresql"  # hanya untuk type=db
    host: str = "127.0.0.1"
    port: int | None = Field(None, ge=1, le=65535)
    database: str = ""  # db: nama database / path SQLite; redis: nomor DB
    username: str = ""
    password: str = ""
    password_env: str = Field("", pattern=r"^([A-Za-z_][A-Za-z0-9_]*)?$")
    tls: bool = False

    @model_validator(mode="after")
    def _check(self):
        if self.type == "redis":
            if self.database and not self.database.isdigit():
                raise ValueError("nomor DB Redis harus angka")
            if not self.host:
                raise ValueError("host wajib diisi")
        elif self.engine == "sqlite":
            if not self.database:
                raise ValueError("path file SQLite wajib diisi")
        else:
            if not self.host or not self.database:
                raise ValueError("host dan nama database wajib diisi")
            if self.tls and self.engine == "mysql":
                raise ValueError("TLS MySQL belum didukung lewat form; pakai URL manual di check")
        return self


def effective_password(c: Connection) -> str:
    if c.password_env:
        if c.password_env not in os.environ:
            raise StoreError(f"environment variable {c.password_env} belum di-set")
        return os.environ[c.password_env]
    return c.password


def build_url(c: Connection) -> str:
    pw = effective_password(c)
    if c.type == "redis":
        auth = f"{quote(c.username, safe='')}:{quote(pw, safe='')}@" if (c.username or pw) else ""
        return f"{'rediss' if c.tls else 'redis'}://{auth}{c.host}:{c.port or 6379}/{c.database or 0}"
    if c.engine == "sqlite":
        return f"sqlite:///{c.database}"
    query = {"sslmode": "require"} if (c.tls and c.engine == "postgresql") else {}
    return URL.create(DRIVERS[c.engine], username=c.username or None, password=pw or None, host=c.host,
                      port=c.port or DEFAULT_PORTS[c.engine], database=c.database, query=query).render_as_string(hide_password=False)


def public(c: Connection) -> dict[str, Any]:
    d = c.model_dump(exclude={"password"})
    d["has_password"] = bool(c.password)
    return d


class ConnectionStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def list(self) -> list[Connection]:
        with self._lock:
            return [Connection(**v) for _, v in sorted(self._read().items())]

    def get(self, name: str) -> Connection:
        with self._lock:
            raw = self._read().get(name)
        if raw is None:
            raise StoreError(f"koneksi '{name}' tidak ditemukan (buat di menu Koneksi DB & Redis)")
        return Connection(**raw)

    def save(self, conn: Connection) -> None:
        with self._lock:
            data = self._read()
            old = data.get(conn.name)
            if old and not conn.password and not conn.password_env:
                conn = conn.model_copy(update={"password": old.get("password", "")})  # kosong = pertahankan
            data[conn.name] = conn.model_dump()
            self._write(data)

    def delete(self, name: str) -> bool:
        with self._lock:
            data = self._read()
            existed = data.pop(name, None) is not None
            self._write(data)
        return existed

    def url_for(self, name: str, kind: str) -> str:
        c = self.get(name)
        if c.type != kind:
            raise StoreError(f"koneksi '{name}' bertipe {c.type}, bukan {kind}")
        return build_url(c)


_store: ConnectionStore | None = None


def configure(path: Path | None) -> None:
    global _store
    _store = ConnectionStore(path) if path else None


def get_store() -> ConnectionStore:
    global _store
    if _store is None:
        base = Path(os.environ.get("STRESS_DATA_DIR", ROOT / "data"))
        _store = ConnectionStore(base / "connections.json")
    return _store


def test_connection(conn: Connection) -> dict:
    """Coba konek dan baca versi server. Password disamarkan dari pesan error."""
    started = time.perf_counter()
    pw = ""
    try:
        pw = effective_password(conn)
        url = build_url(conn)
        if conn.type == "redis":
            client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=5, socket_connect_timeout=5)
            try:
                client.ping()
                server = f"Redis {client.info('server').get('redis_version', '?')}"
            finally:
                client.close()
        else:
            args = {"connect_timeout": 5} if conn.engine in ("postgresql", "mysql") else {}
            engine = create_engine(url, connect_args=args)
            try:
                with engine.connect() as cx:
                    server = str(cx.execute(text(VERSION_SQL[conn.engine])).scalar())
            finally:
                engine.dispose()
        return {"ok": True, "server": server[:120], "ms": round((time.perf_counter() - started) * 1000)}
    except Exception as exc:
        msg = f"{type(exc).__name__}: {str(exc)[:300]}"
        return {"ok": False, "error": msg.replace(pw, "***") if pw else msg, "ms": round((time.perf_counter() - started) * 1000)}
