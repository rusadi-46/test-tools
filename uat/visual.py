"""Perbandingan gambar untuk cek_screenshot (Pillow). Baseline disimpan per project di storage/baselines/<project_id>/<nama>.png."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
PIXEL_THRESHOLD = 16  # selisih kanal (0-255) di bawah ini dianggap noise anti-aliasing


@dataclass
class Diff:
    size_mismatch: bool
    ratio_pct: float          # persen piksel yang berbeda
    diff_png: bytes | None    # gambar sorotan merah pada area berbeda
    detail: str = ""


def valid_name(name: str) -> bool:
    return bool(NAME_RE.match(name))


def baseline_path(base: Path, name: str) -> Path:
    if not valid_name(name):
        raise ValueError("nama baseline hanya huruf, angka, _ dan - (maks 80 karakter)")
    return base / f"{name}.png"


def _open(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")


def compare(baseline: bytes, current: bytes) -> Diff:
    a, b = _open(baseline), _open(current)
    if a.size != b.size:
        return Diff(True, 100.0, None, f"ukuran berbeda: baseline {a.size[0]}x{a.size[1]}, sekarang {b.size[0]}x{b.size[1]}")
    diff = ImageChops.difference(a, b)
    # selisih terbesar di antara kanal R/G/B per piksel
    r, g, bl = diff.split()
    peak = ImageChops.lighter(ImageChops.lighter(r, g), bl)
    mask = peak.point(lambda v: 255 if v > PIXEL_THRESHOLD else 0)
    changed = mask.histogram()[255]
    ratio = changed / (a.size[0] * a.size[1]) * 100
    out = None
    if changed:
        dim = Image.blend(b, Image.new("RGB", b.size, "white"), 0.6)
        marked = Image.composite(Image.new("RGB", b.size, (234, 84, 85)), dim, mask)
        buf = io.BytesIO()
        marked.save(buf, "PNG")
        out = buf.getvalue()
    return Diff(False, ratio, out)
