"""API tiruan untuk mencoba aplikasi: menulis order ke SQLite dan menaikkan counter Redis.

  DEMO_DB=demo/demo.db DEMO_REDIS=redis://127.0.0.1:6379/0 uvicorn demo.mock_api:app --port 9000
"""
import asyncio
import os
import sqlite3
import time

import redis
from fastapi import Cookie, FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

DB_PATH = os.environ.get("DEMO_DB", os.path.join(os.path.dirname(__file__), "demo.db"))
REDIS_URL = os.environ.get("DEMO_REDIS", "redis://127.0.0.1:6379/0")

app = FastAPI()
_redis = redis.Redis.from_url(REDIS_URL, decode_responses=True)
_via = {"proxy": 0, "direct": 0}


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT, qty INTEGER, user TEXT, created REAL)")
    return conn


_db().close()


@app.middleware("http")
async def count_route(request: Request, call_next):
    if not request.url.path.startswith("/_debug"):
        _via["proxy" if "mini-proxy" in request.headers.get("via", "") else "direct"] += 1
    return await call_next(request)


class Login(BaseModel):
    username: str
    password: str


class Order(BaseModel):
    sku: str
    qty: int = Field(gt=0)
    user: str


@app.get("/health")
def health():
    return {"status": "ok"}


TOKEN_TTL = float(os.environ.get("DEMO_TOKEN_TTL", "3600"))
_auth = {"ok": 0, "expired": 0, "missing": 0}


@app.post("/login")
def login(body: Login):
    if body.password != "secret123":
        raise HTTPException(401, "kredensial salah")
    return {"token": f"tok-{body.username}.{int(time.time() * 1000)}", "user": body.username}


@app.get("/me")
def me(authorization: str = Header(default="")):
    """Endpoint terlindungi: butuh Bearer token dari /login dan token punya umur (DEMO_TOKEN_TTL detik)."""
    if not authorization.startswith("Bearer tok-"):
        _auth["missing"] += 1
        raise HTTPException(401, "token tidak ada")
    try:
        issued = int(authorization.rsplit(".", 1)[1]) / 1000
    except (IndexError, ValueError):
        raise HTTPException(401, "token rusak") from None
    if time.time() - issued > TOKEN_TTL:
        _auth["expired"] += 1
        raise HTTPException(401, "token kedaluwarsa")
    _auth["ok"] += 1
    return {"user": authorization.split("tok-")[1].split(".")[0]}


@app.post("/session-login")
def session_login(body: Login, response: Response):
    """Login berbasis cookie: server mengirim Set-Cookie sid, tanpa token di body."""
    if body.password != "secret123":
        raise HTTPException(401, "kredensial salah")
    response.set_cookie("sid", f"sess-{body.username}", httponly=True)
    return {"ok": True}


@app.get("/profile")
def profile(sid: str = Cookie(default=""), region: str = Cookie(default="")):
    """Butuh cookie sid (dari /session-login); cookie region opsional dicerminkan."""
    if not sid.startswith("sess-"):
        raise HTTPException(401, "cookie sesi tidak ada")
    return {"user": sid[5:], "region": region}


@app.get("/_debug/auth")
def auth_debug():
    return _auth


@app.get("/items")
def items(category: str = "all", page: int = 1):
    return {"data": {"category": category, "page": page, "items": [{"id": i, "name": f"{category}-{i}"} for i in range(5)]}}


@app.post("/orders", status_code=201)
def create_order(body: Order):
    conn = _db()
    try:
        cur = conn.execute("INSERT INTO orders (sku, qty, user, created) VALUES (?,?,?,?)", (body.sku, body.qty, body.user, time.time()))
        conn.commit()
        order_id = cur.lastrowid
    finally:
        conn.close()
    _redis.incr("orders:count")
    return {"id": order_id}


@app.get("/orders/{order_id}")
def get_order(order_id: int):
    """Untuk menguji alur extract: id dari POST /orders dipakai di sini; id salah = 404."""
    conn = _db()
    try:
        row = conn.execute("SELECT id, sku, qty FROM orders WHERE id = ?", (order_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(404, "order tidak ditemukan")
    return {"id": row[0], "sku": row[1], "qty": row[2]}


_limited = {"n": 0}


@app.get("/limited")
def limited():
    """Meniru kuota: 20 request pertama OK, sesudah itu 429 + Retry-After."""
    _limited["n"] += 1
    if _limited["n"] > 20:
        raise HTTPException(429, "kuota habis", headers={"Retry-After": "5"})
    return {"ok": True, "n": _limited["n"]}


@app.get("/slow")
async def slow(ms: int = 1000):
    """Respons tertunda, untuk menguji timeout per endpoint."""
    await asyncio.sleep(min(ms, 10_000) / 1000)
    return {"slept_ms": ms}


@app.get("/_debug/via")
def via():
    return _via
