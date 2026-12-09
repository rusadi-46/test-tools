"""Logika yang dipakai locustfile, dipisah supaya bisa dites tanpa Locust."""
from __future__ import annotations

import json
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import unquote, urlsplit

from .config import AuthConfig, Endpoint, LoginConfig, ProxyConfig, Scenario, expand_env, expand_env_deep
from .payloads import MISSING, get_path, render


def pick_route(cfg: ProxyConfig, n: int, urls: list[str], rr) -> tuple[str, dict[str, str] | None]:
    """Tentukan rute user ke-n: ("direct", None) atau ("proxy", {...}).

    Mode mixed membagi user secara merata sesuai ratio (bukan acak), jadi hasilnya
    bisa diulang dan perbandingan direct vs proxy tetap adil.
    """
    if cfg.mode == "none":
        return "direct", None
    if cfg.mode == "mixed":
        if int((n + 1) * cfg.ratio + 1e-9) <= int(n * cfg.ratio + 1e-9):
            return "direct", None
    url = urls[next(rr) % len(urls)]
    return "proxy", {"http": url, "https": url}


def proxy_parts(url: str) -> dict[str, Any]:
    """URL proxy -> argumen proxy FastHttpSession (host, port, user, password)."""
    p = urlsplit(url)
    if not p.hostname:
        raise ValueError(f"URL proxy tidak valid: {url}")
    return {"proxy_host": p.hostname, "proxy_port": p.port or (443 if p.scheme == "https" else 80),
            "proxy_user": unquote(p.username) if p.username else None,
            "proxy_password": unquote(p.password) if p.password else None}


def to_fast_kwargs(kwargs: dict[str, Any], jar) -> tuple[dict[str, Any], float | None]:
    """Sesuaikan kwargs gaya requests untuk FastHttpSession.

    FastHttpSession tidak punya argumen cookies= dan timeout= per request. Cookie digabung ke header
    Cookie bersama cookie sesi di jar (Set-Cookie dari server), karena header Cookie eksplisit membuat
    jar tidak menambahkan cookie-nya sendiri. Timeout dikembalikan untuk dipasang lewat gevent.Timeout.
    """
    kw = dict(kwargs)
    timeout = kw.pop("timeout", None)
    extra = kw.pop("cookies", None)
    if extra:
        merged = {c.name: c.value for c in jar} | extra
        kw["headers"] = {**kw.get("headers", {}), "Cookie": "; ".join(f"{k}={v}" for k, v in merged.items())}
    return kw, timeout


def response_cookies(resp) -> dict[str, str]:
    """Cookie dari Set-Cookie respons; berlaku untuk respons requests maupun FastHttpUser."""
    ck = getattr(resp, "cookies", None)
    if ck is not None:
        return dict(ck)
    out: dict[str, str] = {}
    headers = getattr(resp, "headers", None)
    for raw in (headers.getlist("set-cookie") if headers is not None and hasattr(headers, "getlist") else []):
        sc = SimpleCookie()
        sc.load(raw)
        out.update({k: m.value for k, m in sc.items()})
    return out


def _apply_body(kwargs: dict[str, Any], body: Any, body_type: str, variables: dict[str, Any]) -> None:
    if body is None:
        return
    data = render(expand_env_deep(body), variables)
    if body_type == "json":
        kwargs["json"] = data
    elif body_type == "form":
        kwargs["data"] = data
    else:
        kwargs["data"] = data if isinstance(data, (str, bytes)) else json.dumps(data)


def build_request(scenario: Scenario, ep: Endpoint, variables: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    path = render(expand_env(ep.path), variables)
    headers = {str(k): str(v) for k, v in render(expand_env_deep({**scenario.headers, **ep.headers}), variables).items()}
    kwargs: dict[str, Any] = {"headers": headers, "timeout": ep.timeout}
    ck = {**scenario.cookies, **ep.cookies}
    if ck:
        kwargs["cookies"] = {str(k): str(v) for k, v in render({k: expand_env(v) if isinstance(v, str) else v for k, v in ck.items()}, variables).items()}
    if ep.query:
        kwargs["params"] = render(expand_env_deep(ep.query), variables)
    _apply_body(kwargs, ep.payload.body, ep.payload.body_type, variables)
    return path, kwargs


def is_throttled(ep: Endpoint, resp) -> bool:
    """Respons dianggap kena kuota bila status HTTP ada di throttle_status, atau body JSON cocok dengan throttle_json."""
    if resp.status_code in ep.throttle_status:
        return True
    if not ep.throttle_json:
        return False
    try:
        data = resp.json()
    except ValueError:
        return False
    return all(get_path(data, path) in allowed for path, allowed in ep.throttle_json.items())


def _status_problem(expect_status: list[int], status: int) -> str | None:
    if expect_status:
        return None if status in expect_status else f"status {status}, diharapkan {expect_status}"
    return f"status {status}" if status >= 400 else None


def check_response(ep: Endpoint, resp) -> str | None:
    """Kembalikan pesan masalah, atau None jika respons sesuai harapan."""
    problem = _status_problem(ep.expect_status, resp.status_code)
    if problem:
        return problem
    if ep.expect_text and ep.expect_text not in resp.text:
        return f"teks '{ep.expect_text}' tidak ada di respons"
    if ep.expect_json:
        try:
            data = resp.json()
        except ValueError:
            return "respons bukan JSON"
        for path, want in ep.expect_json.items():
            got = get_path(data, path)
            if got is MISSING:
                return f"field {path} tidak ada"
            if got != want:
                return f"{path}={got!r}, diharapkan {want!r}"
    return None


def extract_values(ep: Endpoint, resp) -> tuple[dict[str, Any], str | None]:
    """Ambil nilai extract dari respons sukses. Kembalikan (nilai, masalah); masalah != None berarti gagal."""
    if not ep.extract:
        return {}, None
    out: dict[str, Any] = {}
    data: Any = MISSING
    for var, src in ep.extract.items():
        kind, _, key = src.partition(":") if src.startswith(("json:", "header:", "cookie:")) else ("json", "", src)
        if kind == "header":
            val = resp.headers.get(key)
        elif kind == "cookie":
            val = response_cookies(resp).get(key)
        else:
            if data is MISSING:
                try:
                    data = resp.json()
                except ValueError:
                    return {}, f"extract {var}: respons bukan JSON"
            val = get_path(data, key)
            val = None if val is MISSING else val
        if val is None or val == "":
            return {}, f"extract {var}: '{src}' tidak ada di respons"
        out[var] = val
    return out, None


def missing_vars(needed: list[str], user_vars: dict[str, Any]) -> list[str]:
    """Variabel hasil extract yang dibutuhkan endpoint tetapi belum dimiliki user ini."""
    return [v for v in needed if v not in user_vars]


# ---------- autentikasi ----------
def pick_credential(lg: LoginConfig, n: int) -> dict[str, Any]:
    """Akun untuk user ke-n (bergiliran); nilai ${ENV} diperluas saat dipakai."""
    if not lg.credentials:
        return {}
    cred = lg.credentials[n % len(lg.credentials)]
    return {k: expand_env(v) if isinstance(v, str) else v for k, v in cred.items()}


def build_login_request(scenario: Scenario, cred: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    lg = scenario.auth.login
    headers = {str(k): str(v) for k, v in render(expand_env_deep({**scenario.headers, **lg.headers}), cred).items()}
    kwargs: dict[str, Any] = {"headers": headers, "timeout": lg.timeout}
    _apply_body(kwargs, lg.body, lg.body_type, cred)
    return render(expand_env(lg.path), cred), kwargs


def check_login_response(lg: LoginConfig, resp) -> tuple[str | None, str | None]:
    """(token, masalah). token None tanpa masalah = login sukses dan memakai cookie sesi."""
    problem = _status_problem(lg.expect_status, resp.status_code)
    if problem:
        return None, f"login gagal: {problem}"
    missing = [c for c in lg.expect_cookie if c not in response_cookies(resp)]
    if missing:
        return None, f"login: cookie {missing} tidak diset server"
    if not lg.token_path:
        return None, None
    try:
        data = resp.json()
    except ValueError:
        return None, "login: respons bukan JSON"
    token = get_path(data, lg.token_path)
    if token is MISSING or token in (None, ""):
        return None, f"login: token tidak ada di '{lg.token_path}'"
    return str(token), None


def auth_headers(auth: AuthConfig, token: str | None) -> dict[str, str]:
    return {auth.header: f"{auth.prefix}{token}"} if token else {}
