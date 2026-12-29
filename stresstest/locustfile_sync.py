"""Timpa locustfile di locustfiles/ dengan versi terbaru dari file sumbernya.

Lokasi sumber hanya dibaca dari locustfiles/sources.json (path relatif ke root project atau absolut), tidak pernah
dari request, karena isinya kode Python yang dieksekusi. Host, proxy, Redis, dan ticket_id internal di sumber
diganti nilai samaran sebelum ditulis.
"""
from __future__ import annotations

import ast
import ipaddress
import json
import os
import re
from pathlib import Path

from . import custom
from .custom import CustomError

SOURCES_NAME = "sources.json"
PLACEHOLDER_ENV = {"LOCUST_HOST": "https://api-staging.example.com", "PROXY_URL": "http://proxy.example.com:3128", "REDIS_HOST": ""}
FIRST_TICKET_ID = 1001
_TICKET_RE = re.compile(r"""(["']ticket_id["']\s*:\s*)(\d+)""")
_IP_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")
_CREDENTIAL_NAME = re.compile(r"PASS|TOKEN|SECRET", re.I)


def sources() -> dict[str, str]:
    path = custom.LOCUSTFILE_DIR / SOURCES_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise CustomError(f"{SOURCES_NAME} bukan JSON yang valid: {exc}") from exc
    if not isinstance(data, dict) or not all(isinstance(v, str) and v for v in data.values()):
        raise CustomError(f"{SOURCES_NAME} harus berisi objek nama file ke path sumber")
    return data


def _is_internal_ip(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    return ip.is_private and not (ip.is_loopback or ip.is_unspecified)


def sanitize(text: str) -> str:
    """Samarkan nilai internal. Menolak bila masih ada yang tersisa, supaya tidak ikut tersimpan di repo ini."""
    originals = set()
    for name, value in PLACEHOLDER_ENV.items():
        pattern = re.compile(rf"""(getenv\(\s*["']{name}["']\s*,\s*)(["'])(.*?)\2""")
        originals |= {m.group(3) for m in pattern.finditer(text)} - {value, ""}
        text = pattern.sub(lambda m, v=value: f"{m.group(1)}{m.group(2)}{v}{m.group(2)}", text)
    tickets: dict[str, str] = {}
    for m in _TICKET_RE.finditer(text):
        tickets.setdefault(m.group(2), str(FIRST_TICKET_ID + len(tickets)))
    text = _TICKET_RE.sub(lambda m: m.group(1) + tickets[m.group(2)], text)
    # contoh "channel:ticket_id" di petunjuk file
    text = re.sub(r"(?<=[a-z]:)\d+\b", lambda m: tickets.get(m.group(0), m.group(0)), text)

    leftover = [f"baris {n}" for n, line in enumerate(text.splitlines(), 1)
                if any(o in line for o in originals) or any(map(_is_internal_ip, _IP_RE.findall(line)))]
    if leftover:
        raise CustomError(f"sumber masih memuat alamat internal di {', '.join(leftover[:5])}; pindahkan ke env dulu")
    return text


def _validate(path: Path, text: str) -> None:
    try:
        tree = ast.parse(text, filename=path.name)
    except (SyntaxError, ValueError) as exc:
        raise CustomError(f"file sumber tidak valid: {exc}") from exc
    imports = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imports |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    if not any(i.split(".")[0] == "locust" for i in imports):
        raise CustomError("file sumber bukan locustfile (tidak mengimpor locust)")
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", None) in ("getenv", "get") and len(n.args) > 1:
            key, default = custom._const(n.args[0]), custom._const(n.args[1])
            if isinstance(key, str) and key.isupper() and _CREDENTIAL_NAME.search(key) and default:
                raise CustomError(f"env {key} di file sumber punya nilai default; kosongkan dulu agar rahasia tidak ikut tersalin")


def _replace(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def update(name: str, backup_dir: Path | None = None) -> dict:
    """Timpa locustfiles/<name> dari sumbernya. File lama disimpan sebagai <name>.bak di folder data."""
    if not custom.FILE_RE.match(name or ""):
        raise CustomError("nama file hanya boleh huruf, angka, _ dan -, diakhiri .py")
    src = sources().get(name)
    if not src:
        raise CustomError(f"sumber {name} belum diatur di locustfiles/{SOURCES_NAME}")
    source = (custom.LOCUSTFILE_DIR.parent / src).resolve()
    if not source.is_file():
        raise CustomError(f"file sumber tidak ditemukan: {source}")
    target = custom.LOCUSTFILE_DIR / name
    try:
        text = sanitize(source.read_bytes().decode("utf-8"))
        _validate(target, text)
        new, old = text.encode("utf-8"), target.read_bytes() if target.is_file() else None
        if new == old:
            return {"name": name, "changed": False, "tags_added": [], "tags_removed": [], "backup": None}
        try:
            old_tags = custom.inspect_file(target)["tags"] if old is not None else []
        except (SyntaxError, ValueError):  # file lama rusak: justru perlu ditimpa
            old_tags = []
        backup = None
        if old is not None:
            folder = backup_dir or Path(os.environ.get("STRESS_DATA_DIR", custom.ROOT / "data")) / "locustfile-backup"
            folder.mkdir(parents=True, exist_ok=True)
            backup = folder / f"{name}.bak"
            _replace(backup, old)
        _replace(target, new)
    except UnicodeDecodeError as exc:
        raise CustomError("file sumber bukan teks UTF-8") from exc
    except OSError as exc:
        raise CustomError(f"gagal menimpa {name}: {exc.strerror or exc}") from exc
    tags = custom.inspect_file(target)["tags"]
    return {"name": name, "changed": True, "tags_added": [t for t in tags if t not in old_tags],
            "tags_removed": [t for t in old_tags if t not in tags], "backup": str(backup) if backup else None}
