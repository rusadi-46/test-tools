"""Locustfile kustom: file .py di folder locustfiles/ yang dijalankan apa adanya.

File hanya bisa ditambahkan dengan menyalinnya ke folder itu (tidak ada upload lewat API),
karena isinya kode Python yang dieksekusi oleh Locust. Pembaruan dari sumber tetap: locustfile_sync.py.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCUSTFILE_DIR = ROOT / "locustfiles"
FILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\.py$")
TAG_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
# env yang bisa mengubah interpreter/runner, bukan konfigurasi test
_ENV_BLOCKED = {"PATH", "HOME", "SHELL", "USER"}
_ENV_BLOCKED_PREFIX = ("LD_", "PYTHON", "STRESS_", "LOCUST_LOCUSTFILE")
_SECRET_NAME = re.compile(r"PASS|TOKEN|SECRET|KEY|AUTH|COOKIE", re.I)


class CustomError(ValueError):
    pass


def list_files() -> list[str]:
    if not LOCUSTFILE_DIR.is_dir():
        return []
    return sorted(p.name for p in LOCUSTFILE_DIR.glob("*.py") if FILE_RE.match(p.name))


def resolve_file(name: str) -> Path:
    if not FILE_RE.match(name or ""):
        raise CustomError("nama file hanya boleh huruf, angka, _ dan -, diakhiri .py")
    path = LOCUSTFILE_DIR / name
    if not path.is_file():
        raise CustomError(f"file {name} tidak ada di folder locustfiles/")
    return path


def _const(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)) else None


def inspect_file(path: Path) -> dict:
    """Baca docstring, @tag(...), dan os.getenv/os.environ.get secara statis (file tidak dieksekusi)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=path.name)
    tags: list[str] = []
    env: dict[str, tuple[int, str | None, bool]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for dec in node.decorator_list:
                fn = dec.func if isinstance(dec, ast.Call) else None
                name = getattr(fn, "id", None) or getattr(fn, "attr", None)
                if name == "tag":
                    tags += [v for v in map(_const, dec.args) if isinstance(v, str) and v not in tags]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
            f = node.func
            is_getenv = f.attr == "getenv" and getattr(f.value, "id", None) == "os"
            is_environ_get = f.attr == "get" and isinstance(f.value, ast.Attribute) and f.value.attr == "environ"
            key = _const(node.args[0])
            if (is_getenv or is_environ_get) and isinstance(key, str) and key not in env:
                default = _const(node.args[1]) if len(node.args) > 1 else None
                # default berupa ekspresi (mis. datetime.now()) tidak bisa dibaca statis, tetapi tetap ada
                computed = len(node.args) > 1 and default is None
                env[key] = (node.lineno, None if default is None else str(default), computed)
    # ast.walk tidak berurutan sesuai sumber; urutkan per baris agar sama dengan urutan di file
    ordered = sorted(env.items(), key=lambda kv: kv[1][0])
    return {"name": path.name, "doc": ast.get_docstring(tree) or "", "tags": tags,
            "env": [{"name": k, "default": d, "computed": c, "secret": bool(_SECRET_NAME.search(k))}
                    for k, (_, d, c) in ordered]}


def validate_tags(tags: list[str]) -> list[str]:
    bad = [t for t in tags if not TAG_RE.match(t)]
    if bad:
        raise CustomError(f"tag tidak valid: {bad}")
    return list(dict.fromkeys(tags))


def validate_env(env: dict[str, str]) -> dict[str, str]:
    out = {}
    for k, v in env.items():
        if not ENV_RE.match(k):
            raise CustomError(f"nama env tidak valid: {k}")
        if k.upper() in _ENV_BLOCKED or k.upper().startswith(_ENV_BLOCKED_PREFIX):
            raise CustomError(f"env {k} tidak boleh diubah dari UI")
        v = str(v)
        if len(v) > 2000 or "\x00" in v:
            raise CustomError(f"nilai env {k} terlalu panjang atau berisi karakter null")
        out[k] = v
    return out


def mask_env(env: dict[str, str]) -> dict[str, str]:
    """Versi env untuk disimpan di meta run: nilai rahasia dan kredensial di URL disamarkan."""
    return {k: "***" if _SECRET_NAME.search(k) else re.sub(r"//[^/@\s]+@", "//***@", v) for k, v in env.items()}


def script_summary(log: str, marker: str = "=== RINGKASAN") -> str | None:
    """Potongan output skrip mulai baris penanda sampai tabel statistik Locust berikutnya."""
    lines = log.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.startswith(marker)]
    if not starts:
        return None
    out = []
    for ln in lines[starts[-1]:starts[-1] + 80]:
        table_rule = bool(ln.strip()) and set(ln.strip()) <= {"-", "|"}
        if out and (ln.startswith(("[20", "Type ", "Response time percentiles", "Error report")) or table_rule):
            break
        out.append(ln)
    return "\n".join(out).rstrip()
