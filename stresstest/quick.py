"""Uji cepat 1 endpoint: rakit scenario dari form sederhana atau perintah cURL.

Perintah cURL hanya di-parse sebagai teks (shlex), tidak pernah dijalankan.
"""
from __future__ import annotations

import base64
import json
import re
import shlex
from typing import Any, Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import BaseModel, Field, ValidationError, field_validator

from .config import Scenario, ScenarioError, _format

# opsi cURL yang membawa argumen tetapi tidak relevan untuk uji beban
_SKIP_WITH_ARG = {"-o", "--output", "-w", "--write-out", "-m", "--max-time", "--connect-timeout", "-A", "--user-agent",
                  "-e", "--referer", "--retry", "-x", "--proxy", "-c", "--cookie-jar", "--resolve", "--cacert", "--cert",
                  "--key", "-T", "--upload-file", "-F", "--form"}
_DATA_OPTS = {"-d", "--data", "--data-raw", "--data-binary", "--data-ascii", "--data-urlencode", "--json"}
_DROP_HEADERS = {"content-length", "host", "connection", "accept-encoding"}


class CurlError(ValueError):
    pass


def parse_curl(text: str) -> dict[str, Any]:
    """Ubah perintah cURL (mis. "Copy as cURL" dari browser) menjadi field form uji cepat."""
    # gabungkan baris lanjutan gaya bash (\\) dan cmd Windows (^)
    flat = re.sub(r"[\\^]\r?\n", " ", text.strip())
    try:
        args = shlex.split(flat)
    except ValueError as exc:
        raise CurlError(f"perintah cURL tidak bisa dibaca: {exc}") from exc
    if not args or args[0] != "curl":
        raise CurlError("teks harus diawali 'curl'")
    out: dict[str, Any] = {"method": None, "url": None, "headers": {}, "cookies": {}, "body": None,
                           "body_type": "json", "verify_tls": True}
    data_parts: list[str] = []
    is_json_flag = False
    it = iter(args[1:])
    for a in it:
        if a in ("-X", "--request"):
            out["method"] = next(it, "GET").upper()
        elif a in ("-H", "--header"):
            k, sep, v = next(it, "").partition(":")
            if sep and k.strip().lower() not in _DROP_HEADERS:
                if k.strip().lower() == "cookie":
                    out["cookies"].update(_cookies(v))
                else:
                    out["headers"][k.strip()] = v.strip()
        elif a in ("-b", "--cookie"):
            out["cookies"].update(_cookies(next(it, "")))
        elif a in _DATA_OPTS:
            data_parts.append(next(it, ""))
            is_json_flag = is_json_flag or a == "--json"
        elif a in ("-u", "--user"):
            out["headers"]["Authorization"] = "Basic " + base64.b64encode(next(it, "").encode()).decode()
        elif a in ("-k", "--insecure"):
            out["verify_tls"] = False
        elif a == "--url":
            out["url"] = next(it, None)
        elif a in _SKIP_WITH_ARG:
            next(it, None)
        elif a.startswith("-"):
            continue  # --compressed, -L, -s, -i, dll.
        elif out["url"] is None:
            out["url"] = a
    if not out["url"]:
        raise CurlError("URL tidak ditemukan di perintah cURL")
    if data_parts:
        body = "&".join(data_parts)
        ctype = next((v for k, v in out["headers"].items() if k.lower() == "content-type"), "")
        if is_json_flag or "json" in ctype or _is_json(body):
            out["body_type"] = "json"
            out["body"] = json.dumps(json.loads(body), indent=2, ensure_ascii=False) if _is_json(body) else body
        elif "x-www-form-urlencoded" in ctype or (not ctype and "=" in body):
            out["body_type"] = "form"
            out["body"] = json.dumps(dict(parse_qsl(body, keep_blank_values=True)), indent=2, ensure_ascii=False)
        else:
            out["body_type"], out["body"] = "raw", body
        out["method"] = out["method"] or "POST"
    out["method"] = out["method"] or "GET"
    return out


def _cookies(raw: str) -> dict[str, str]:
    pairs = (p.strip().partition("=") for p in raw.split(";"))
    return {k: v for k, sep, v in pairs if k and sep}


def _is_json(s: str) -> bool:
    try:
        json.loads(s)
    except ValueError:
        return False
    return True


class QuickSpec(BaseModel):
    """Isi form uji cepat 1 endpoint."""

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"] = "GET"
    url: str = Field(max_length=4000)
    headers: dict[str, str] = Field(default_factory=dict, max_length=50)
    cookies: dict[str, str] = Field(default_factory=dict, max_length=50)
    body: str | None = Field(None, max_length=200_000)
    body_type: Literal["json", "form", "raw"] = "json"
    expect_status: list[int] = Field(default_factory=list, max_length=20)
    proxy: str | None = Field(None, max_length=500)
    verify_tls: bool = True
    timeout: float = Field(30, gt=0, le=300)
    max_fail_pct: float | None = Field(None, ge=0)
    max_p95_ms: float | None = Field(None, gt=0)

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip()
        if not re.match(r"^https?://[^/\s]+", v):
            raise ValueError("URL harus lengkap, diawali http:// atau https://")
        return v


def build_scenario(spec: QuickSpec) -> Scenario:
    """Rakit scenario 1 endpoint. Error validasi dikembalikan sebagai ScenarioError berbahasa Indonesia."""
    parts = urlsplit(spec.url)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    body: Any = None
    if spec.body and spec.body.strip():
        if spec.body_type in ("json", "form"):
            try:
                body = json.loads(spec.body)
            except ValueError as exc:
                hint = "JSON" if spec.body_type == "json" else "objek JSON {\"field\": \"nilai\"}"
                raise ScenarioError(f"body harus {hint} yang valid: {exc}") from exc
        else:
            body = spec.body
    seg = re.sub(r"[^A-Za-z0-9_.-]+", "_", parts.path.strip("/").split("/")[-1] if parts.path.strip("/") else "root")
    data: dict[str, Any] = {
        "name": "uji_cepat",
        "host": f"{parts.scheme}://{parts.netloc}",
        "verify_tls": spec.verify_tls,
        "cookies": spec.cookies,
        "thresholds": {"max_fail_pct": spec.max_fail_pct, "max_p95_ms": spec.max_p95_ms},
        "proxy": {"mode": "proxy", "urls": [spec.proxy.strip()]} if spec.proxy and spec.proxy.strip() else {"mode": "none"},
        "endpoints": [{
            "name": f"{spec.method.lower()}_{seg}"[:60], "method": spec.method, "path": path,
            "headers": spec.headers, "timeout": spec.timeout, "expect_status": spec.expect_status,
            "payload": {"mode": "none", "body_type": spec.body_type, "body": body},
        }],
    }
    try:
        return Scenario.model_validate(data)
    except ValidationError as exc:
        raise ScenarioError(_format(exc)) from exc
