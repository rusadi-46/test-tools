"""Template payload dan sumber data (items / kombinasi variabel)."""
from __future__ import annotations

import itertools
import math
import random
import re
import string
import time
import uuid
from typing import Any

BUILTINS = {"uuid", "now", "now_ms", "seq", "rand_int", "rand_str", "email", "today", "today_compact"}
_TOKEN = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_seq = itertools.count(1)
MISSING = object()


def _rand_str(n: int = 8) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))


def _builtin(expr: str) -> Any:
    name, *args = expr.split(":")
    if name == "uuid":
        return str(uuid.uuid4())
    if name == "now":
        return int(time.time())
    if name == "today":
        return time.strftime("%Y-%m-%d")
    if name == "today_compact":
        return time.strftime("%Y%m%d")
    if name == "now_ms":
        return int(time.time() * 1000)
    if name == "seq":
        return next(_seq)
    if name == "rand_int":
        lo, hi = (int(args[0]), int(args[1])) if len(args) == 2 else (0, 1_000_000)
        return random.randint(lo, hi)
    if name == "rand_str":
        return _rand_str(int(args[0]) if args else 8)
    if name == "email":
        return f"user_{_rand_str()}@example.test"
    raise ValueError(f"variabel tidak dikenal: {expr}")


def _resolve(expr: str, variables: dict[str, Any]) -> Any:
    return variables[expr] if expr in variables else _builtin(expr)


def find_tokens(value: Any) -> set[str]:
    if isinstance(value, str):
        return {m.group(1) for m in _TOKEN.finditer(value)}
    if isinstance(value, list):
        return set().union(*(find_tokens(v) for v in value)) if value else set()
    if isinstance(value, dict):
        out: set[str] = set()
        for k, v in value.items():
            out |= find_tokens(k) | find_tokens(v)
        return out
    return set()


def render(value: Any, variables: dict[str, Any]) -> Any:
    """Isi {{var}}. String yang hanya berisi satu token mempertahankan tipe aslinya."""
    if isinstance(value, str):
        m = _TOKEN.fullmatch(value)
        if m:
            return _resolve(m.group(1), variables)
        return _TOKEN.sub(lambda mm: str(_resolve(mm.group(1), variables)), value)
    if isinstance(value, list):
        return [render(v, variables) for v in value]
    if isinstance(value, dict):
        return {render(k, variables): render(v, variables) for k, v in value.items()}
    return value


def get_path(obj: Any, path: str) -> Any:
    """Ambil nilai dengan path bertitik, mis. data.items.0.id. Mengembalikan MISSING jika tidak ada."""
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return MISSING
    return cur


class PayloadSource:
    """Memberi set variabel berikutnya untuk satu endpoint (dibagi semua user)."""

    def __init__(self, cfg: Any):
        self.mode = cfg.mode
        self.random = cfg.order == "random"
        self._rows: list[dict[str, Any]] | None = []
        self._variables: dict[str, list[Any]] = {}
        self._counter = itertools.count()
        if cfg.mode == "items":
            self._rows = list(cfg.items)
        elif cfg.mode == "combine":
            self._variables = cfg.variables
            total = math.prod(len(v) for v in cfg.variables.values())
            if total <= cfg.max_combinations:
                keys = list(cfg.variables)
                self._rows = [dict(zip(keys, c)) for c in itertools.product(*cfg.variables.values())]
            else:
                self._rows = None  # terlalu besar: sampel acak per variabel
            self.total = total

    @property
    def size(self) -> int:
        if self.mode == "none":
            return 1
        if self.mode == "combine":
            return self.total
        return len(self._rows or [])

    def next(self) -> dict[str, Any]:
        if self.mode == "none":
            return {}
        if self._rows is None:
            return {k: random.choice(v) for k, v in self._variables.items()}
        if self.random:
            return random.choice(self._rows)
        return self._rows[next(self._counter) % len(self._rows)]

    def shard(self, index: int, total: int) -> None:
        """Mode multi-proses: proses ke-index mengambil baris index, index+total, ... agar tidak dobel antar proses."""
        self._counter = itertools.count(index, total)


def shard_seq(index: int, total: int) -> None:
    """{{seq}} unik antar proses: proses ke-index memberi 1+index, 1+index+total, ..."""
    global _seq
    _seq = itertools.count(1 + index, total)
