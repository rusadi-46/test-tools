"""Action registry UAT di atas Playwright (sync API). Tiap aksi: fn(sess, target, value).

Aksi gagal dengan melempar exception (AssertionError / PlaywrightError / ActionError); runner yang mencatatnya.
Pencarian elemen memakai Locator API + auto-wait; tidak ada sleep tetap kecuali aksi `wait` dengan milidetik eksplisit.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlparse

from playwright.sync_api import Locator, Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from . import visual
from .catalog import ACTIONS

MAX_WAIT_MS = 30_000
DEFAULT_VIEWPORTS = "375x800,768x1024,1366x768"
CLOSE_SELECTORS = (
    '[aria-label="Close"], [aria-label="Tutup"], .btn-close, [data-dismiss="modal"], '
    '[data-bs-dismiss="modal"], [role="dialog"] button:has-text("Tutup"), [role="dialog"] button:has-text("Close")'
)


class ActionError(Exception):
    """Kegagalan yang disengaja (input salah / hasil tidak sesuai) dengan pesan yang bisa dibaca QA."""


@dataclass
class Session:
    page: Page
    base_url: str = ""
    timeout_ms: int = 10_000
    upload_dir: Path | None = None
    evidence_dir: Path | None = None
    baseline_dir: Path | None = None
    tag: str = ""  # unik per step (kode case + nomor), untuk nama file bukti agar tidak bentrok
    extra_evidence: list[dict] = field(default_factory=list)  # bukti tambahan dari aksi: {kind, path, note}
    console_errors: list[str] = field(default_factory=list)
    network_failures: list[str] = field(default_factory=list)
    last_status: int | None = None

    @property
    def context(self):
        return self.page.context


REGISTRY: dict[str, Callable[[Session, str, str], str | None]] = {}


def action(name: str):
    def deco(fn):
        REGISTRY[name] = fn
        return fn
    return deco


# ---------- helper ----------
_LOC = re.compile(r"^(teks|text|role|label|placeholder|testid|alt|css|xpath|id|name|class)\s*=\s*(.*)$", re.S | re.I)
_ROLE_HEAD = re.compile(r"^([\w-]+)((?:[.#][\w-]+)*)(.*)$", re.S)  # peran + .class/#id opsional + [filter]
_ROLE_FLAGS = {"checked", "disabled", "expanded", "pressed", "selected"}  # status aksesibilitas bawaan Playwright
_CSS_ATTR = re.compile(r"^[A-Za-z_][\w:.-]*(?:[~|^$*]?=.+)?$", re.S)


def _bracket_groups(text: str) -> list[str] | None:
    """Pecah '[a][b=[1]]' jadi ['a', 'b=[1]'] dengan menghitung kurung bersarang; None bila tidak seimbang."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == "[":
            if depth == 0:
                start = i + 1
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth < 0:
                return None
            if depth == 0:
                out.append(text[start:i])
        elif depth == 0:
            return None
    return out if depth == 0 else None


def _css_str(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"')


def _unquote(v: str) -> str:
    v = v.strip()
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'" else v


def _role_locator(page: Page, rest: str) -> Locator:
    """role=button[name=Simpan]; juga [name="Simpan"], status ([disabled], [checked], [level=2]), class/id
    (role=button.btn-primary, role=button#kirim, role=button[class=btn-primary]) dan atribut HTML apa pun
    sebagai filter pada elemen yang sama: role=button[data-target], role=button[name=Simpan][type=submit]."""
    head = _ROLE_HEAD.match(rest)
    groups = _bracket_groups(head.group(3)) if head else None
    if groups is None:
        raise ActionError(f"format role tidak valid: '{rest}' (contoh: role=button[name=Simpan])")
    kwargs: dict = {}
    css = head.group(2)  # role=button.btn-primary / role=button#kirim: filter CSS pada elemen yang sama
    for g in groups:
        key, _, val = g.partition("=")
        key = key.strip()
        if key == "name" and _ == "=":
            kwargs["name"] = _unquote(val)
        elif key in _ROLE_FLAGS:
            kwargs[key] = _unquote(val).lower() != "false" if val else True
        elif key == "level" and val.strip().isdigit():
            kwargs["level"] = int(val)
        elif key == "class" and val.strip():
            css += "".join("." + c for c in _unquote(val).split())  # [class=btn btn-primary] = punya kedua class (tidak harus persis)
        elif key == "id" and val.strip():
            css += "#" + _unquote(val)
        elif _CSS_ATTR.match(g.strip()):
            css += f"[{g.strip()}]"
        else:
            raise ActionError(f"format role tidak valid: '[{g}]' (contoh: role=button[name=Simpan] atau role=button[data-target])")
    loc = page.get_by_role(head.group(1), **kwargs)
    return loc.and_(page.locator(css)) if css else loc


_FRAME = re.compile(r"^frame\s*=\s*(.+?)\s*>>\s*(\S.*)$", re.S | re.I)


def locate(page: Page, target: str, first: bool = True) -> Locator:
    """Target Excel -> Locator. Tanpa prefix dianggap CSS. Prefix: teks=, role=button[name=Simpan], label=,
    placeholder=, testid=, alt=, css=, xpath=, id=, name=, class=; awalan frame=<css iframe> >> ... untuk elemen di dalam iframe. Elemen pertama dipakai agar teks yang muncul ganda tidak menggagalkan step."""
    t = target.strip()
    if not t:
        raise ActionError("target kosong")
    fm = _FRAME.match(t)
    if fm:  # frame=iframe#pembayaran >> role=button[name=Bayar]: cari di dalam iframe (bisa bersarang)
        return locate(page.frame_locator(fm.group(1).strip()), fm.group(2), first)
    m = _LOC.match(t)
    if not m:
        # XPath tanpa awalan ("//button", "(//a)[2]") lazim di script Excel; CSS tidak pernah diawali "/" atau "(/"
        loc = page.locator("xpath=" + t) if t.startswith(("//", "(//")) else page.locator(t)
    else:
        kind, rest = m.group(1).lower(), m.group(2).strip()
        if kind in ("teks", "text"):
            loc = page.get_by_text(rest)
        elif kind == "role":
            loc = _role_locator(page, rest)
        elif kind == "label":
            loc = page.get_by_label(rest)
        elif kind == "placeholder":
            loc = page.get_by_placeholder(rest)
        elif kind == "testid":
            loc = page.get_by_test_id(rest)
        elif kind == "alt":
            loc = page.get_by_alt_text(rest)
        elif kind == "xpath":
            loc = page.locator("xpath=" + rest)
        elif kind in ("id", "name"):
            loc = page.locator(f'[{kind}="{_css_str(rest)}"]')
        elif kind == "class":  # class=btn btn-primary: elemen yang punya semua class itu
            loc = page.locator("".join(f'[class~="{_css_str(c)}"]' for c in rest.split()) or "*")
        else:
            loc = page.locator(rest)
    return loc.first if first else loc


_ENV = re.compile(r"\$\{env:([A-Za-z0-9_]+)\}")


def expand_env(value: str) -> str:
    """Ganti ${env:UAT_NAMA} dengan nilai environment saat eksekusi. Hanya variabel berawalan UAT_ yang boleh dibaca,
    agar rahasia lain (token API, kredensial DB) tidak bisa diambil lewat step. Nilai asli tidak pernah disimpan."""
    def sub(m):
        name = m.group(1)
        if not name.startswith("UAT_"):
            raise ActionError(f"variabel environment '{name}' tidak diizinkan (harus berawalan UAT_)")
        if name not in os.environ:
            raise ActionError(f"variabel environment {name} belum di-set")
        return os.environ[name]
    return _ENV.sub(sub, value)


def resolve_url(base: str, value: str) -> str:
    v = value.strip()
    if not v:
        raise ActionError("URL kosong")
    url = urljoin(base.rstrip("/") + "/", v) if base else v
    if urlparse(url).scheme not in ("http", "https"):
        raise ActionError(f"hanya URL http/https yang diizinkan: '{v}'")
    return url


def url_pattern(value: str) -> re.Pattern:
    v = value.strip()
    if v.startswith("/"):  # path: cocokkan path persis (abaikan slash akhir, query, hash)
        return re.compile(r"^https?://[^/]+" + re.escape(v.rstrip("/")) + r"/?(\?.*)?(#.*)?$")
    return re.compile(re.escape(v))


def _need(value: str, what: str) -> str:
    if not value.strip():
        raise ActionError(f"{what} wajib diisi")
    return value


def _nav(sess: Session, resp) -> None:
    sess.last_status = resp.status if resp else None


def _safe_upload(sess: Session, value: str) -> str:
    if sess.upload_dir is None:
        raise ActionError("direktori upload belum dikonfigurasi (UAT_UPLOAD_DIR)")
    root = sess.upload_dir.resolve()
    p = (root / value.strip()).resolve()
    if root != p and root not in p.parents:
        raise ActionError("file upload harus berada di dalam direktori upload")
    if not p.is_file():
        raise ActionError(f"file upload tidak ditemukan: {value}")
    return str(p)


# ---------- navigasi ----------
@action("buka")
def _buka(s, target, value):
    _nav(s, s.page.goto(resolve_url(s.base_url, value), timeout=s.timeout_ms))


@action("navigate")
def _navigate(s, target, value):
    _buka(s, target, value)


@action("reload")
def _reload(s, target, value):
    _nav(s, s.page.reload(timeout=s.timeout_ms))


@action("back")
def _back(s, target, value):
    _nav(s, s.page.go_back(timeout=s.timeout_ms))


@action("forward")
def _forward(s, target, value):
    _nav(s, s.page.go_forward(timeout=s.timeout_ms))


# ---------- interaksi ----------
@action("klik")
def _klik(s, target, value):
    locate(s.page, target).click(timeout=s.timeout_ms)


@action("double_click")
def _dbl(s, target, value):
    locate(s.page, target).dblclick(timeout=s.timeout_ms)


@action("fill")
def _fill(s, target, value):
    locate(s.page, target).fill(expand_env(value), timeout=s.timeout_ms)


@action("type")
def _type(s, target, value):
    locate(s.page, target).press_sequentially(expand_env(value), timeout=s.timeout_ms)


def run_action(sess: Session, name: str, target: str, value: str):
    """Jalankan aksi terdaftar. Field wajib yang kosong (mis. dari Excel yang belum lengkap) ditolak dengan pesan jelas,
    bukan dibiarkan menunggu Timeout."""
    spec = ACTIONS[name]
    if "target" in spec.requires and not target.strip():
        raise ActionError(f"target kosong: aksi '{name}' butuh Target")
    if "value" in spec.requires and not value.strip():
        raise ActionError(f"Nilai wajib diisi untuk aksi '{name}'")
    return REGISTRY[name](sess, target, value)


_SELECT2_JS = "e => e.classList.contains('select2-hidden-accessible')"
_SELECT_JS = """(el, v) => {
  const o = [...el.options].find((x) => x.label === v || x.text.trim() === v || x.value === v);
  if (!o) throw new Error("opsi '" + v + "' tidak ada di dropdown");
  el.value = o.value;
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  const $ = window.jQuery;  // pustaka dropdown (Chosen, bootstrap-select, Select2 3) menyegarkan tampilannya dari event jQuery
  if ($) { $(el).trigger("chosen:updated"); if ($.fn.selectpicker) $(el).selectpicker("refresh"); }
}"""


@action("select")
def _select(s, target, value):
    loc = locate(s.page, target)
    if loc.evaluate(_SELECT2_JS, timeout=s.timeout_ms):  # Select2 4: pilih lewat dropdown-nya seperti pengguna
        _select2(s, loc, value)
    elif loc.is_visible():
        loc.select_option(value, timeout=s.timeout_ms)
    else:  # <select> disembunyikan pustaka dropdown (Chosen, bootstrap-select, Select2 3): set langsung lalu picu event
        loc.evaluate(_SELECT_JS, value, timeout=s.timeout_ms)


def _select2(s, loc, value):
    """Buka dropdown Select2 di sebelah <select>, cari (bila ada kolom cari), lalu klik opsi dengan teks yang sama persis."""
    value = loc.evaluate("(el, v) => { const o = [...el.options].find((x) => x.value === v || x.text.trim() === v); return o ? o.text.trim() : v; }",
                         value, timeout=s.timeout_ms)  # value internal -> teks opsi yang tampil di dropdown
    loc.locator("xpath=following-sibling::*[contains(@class,'select2-container')]").first.locator(
        ".select2-selection").first.click(timeout=s.timeout_ms)
    search = s.page.locator(".select2-container--open .select2-search__field").first
    if search.is_visible():
        search.fill(value)
    opts = s.page.locator(".select2-container--open .select2-results__option[role=option]")
    try:  # hasil AJAX datang belakangan: tunggu opsi persis dulu, baru longgarkan ke "mengandung teks"
        opts.filter(has_text=re.compile(rf"^\s*{re.escape(value)}\s*$")).first.click(timeout=min(s.timeout_ms, 3000))
    except PlaywrightTimeout:
        opts.filter(has_text=value).first.click(timeout=s.timeout_ms)


@action("check")
def _check(s, target, value):
    locate(s.page, target).check(timeout=s.timeout_ms)


@action("uncheck")
def _uncheck(s, target, value):
    locate(s.page, target).uncheck(timeout=s.timeout_ms)


@action("hover")
def _hover(s, target, value):
    locate(s.page, target).hover(timeout=s.timeout_ms)


_KEYS = {k.lower(): k for k in (
    "Enter", "Escape", "Tab", "Backspace", "Delete", "Space", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
    "Home", "End", "PageUp", "PageDown", "Insert", "Control", "Shift", "Alt", "Meta", "ControlOrMeta",
    *[f"F{i}" for i in range(1, 13)])}
_KEYS.update({"esc": "Escape", "return": "Enter", "ctrl": "Control", "cmd": "Meta", "del": "Delete", "spasi": "Space"})


def _key(value: str) -> str:
    """'enter' / 'ENTER' / 'ctrl+a' -> nama tombol Playwright (peka huruf besar/kecil). Huruf tunggal dibiarkan: 'a' beda dengan 'A'."""
    return "+".join(_KEYS.get(p.strip().lower(), p.strip()) for p in value.strip().split("+") if p.strip())


@action("press")
def _press(s, target, value):
    key = _key(_need(value, "Nilai (nama tombol, mis. Enter)"))
    if target.strip():
        locate(s.page, target).press(key, timeout=s.timeout_ms)
    else:
        s.page.keyboard.press(key)


@action("scroll")
def _scroll(s, target, value):
    if target.strip():
        locate(s.page, target).scroll_into_view_if_needed(timeout=s.timeout_ms)
        return
    v = value.strip().lower() or "bottom"
    if v == "bottom":
        s.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    elif v == "top":
        s.page.evaluate("window.scrollTo(0, 0)")
    elif re.fullmatch(r"-?\d+(px)?", v):
        s.page.evaluate("y => window.scrollBy(0, y)", int(v.removesuffix("px")))
    else:
        raise ActionError("Nilai scroll: top, bottom, atau jumlah piksel")


@action("upload_file")
def _upload(s, target, value):
    locate(s.page, target).set_input_files(_safe_upload(s, value), timeout=s.timeout_ms)


@action("drag_drop")
def _drag(s, target, value):
    locate(s.page, target).drag_to(locate(s.page, _need(value, "Nilai (target tujuan)")), timeout=s.timeout_ms)


# ---------- validasi ----------
@action("cek_url")
def _cek_url(s, target, value):
    expect(s.page).to_have_url(url_pattern(_need(value, "Nilai (URL/path)")), timeout=s.timeout_ms)


@action("cek_teks")
def _cek_teks(s, target, value):
    _need(value, "Nilai (teks)")
    if target.strip():
        expect(locate(s.page, target)).to_contain_text(value, timeout=s.timeout_ms)
    else:
        expect(s.page.get_by_text(value).first).to_be_visible(timeout=s.timeout_ms)


@action("cek_element")
def _cek_el(s, target, value):
    if value.strip().isdigit():
        expect(locate(s.page, target, first=False)).to_have_count(int(value), timeout=s.timeout_ms)
    else:
        expect(locate(s.page, target)).to_be_attached(timeout=s.timeout_ms)


@action("cek_visible")
def _cek_vis(s, target, value):
    expect(locate(s.page, target)).to_be_visible(timeout=s.timeout_ms)


@action("cek_hidden")
def _cek_hid(s, target, value):
    expect(locate(s.page, target)).to_be_hidden(timeout=s.timeout_ms)


@action("cek_title")
def _cek_title(s, target, value):
    expect(s.page).to_have_title(re.compile(re.escape(_need(value, "Nilai (judul)").strip()), re.I), timeout=s.timeout_ms)


@action("cek_screenshot")
def _cek_screenshot(s, target, value):
    name, _, tol = _need(value, "Nilai (nama baseline, mis. beranda,0.5)").partition(",")
    name = name.strip()
    if not visual.valid_name(name):
        raise ActionError("nama baseline hanya huruf, angka, _ dan - (maks 80 karakter)")
    try:
        tolerance = float(tol.strip()) if tol.strip() else 0.1
    except ValueError as exc:
        raise ActionError(f"toleransi bukan angka: '{tol.strip()}'") from exc
    if s.baseline_dir is None:
        raise ActionError("folder baseline belum dikonfigurasi")
    opts = {"animations": "disabled", "caret": "hide"}
    png = locate(s.page, target).screenshot(**opts) if target.strip() else s.page.screenshot(full_page=True, **opts)
    path = visual.baseline_path(s.baseline_dir, name)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        return f"baseline '{name}' dibuat (belum ada pembanding)"
    d = visual.compare(path.read_bytes(), png)
    if d.size_mismatch or d.ratio_pct > tolerance:
        if s.evidence_dir is not None:
            rel = f"screenshots/visual-{s.tag}-{name}-actual.png"
            (s.evidence_dir / rel).write_bytes(png)
            s.extra_evidence.append({"kind": "visual_actual", "path": rel, "note": name})
            if d.diff_png:
                rel = f"screenshots/visual-{s.tag}-{name}-diff.png"
                (s.evidence_dir / rel).write_bytes(d.diff_png)
                s.extra_evidence.append({"kind": "visual_diff", "path": rel, "note": name})
        raise ActionError(d.detail or f"tampilan berbeda {d.ratio_pct:.2f}% dari baseline '{name}' (toleransi {tolerance}%)")
    return f"cocok dengan baseline '{name}' ({d.ratio_pct:.3f}% beda)"


@action("cek_attribute")
def _cek_attr(s, target, value):
    name, sep, expected = _need(value, "Nilai (nama=nilai)").partition("=")
    loc = locate(s.page, target)
    expect(loc).to_have_attribute(name.strip(), _unquote(expected) if sep else re.compile(".*"), timeout=s.timeout_ms)


@action("cek_gambar")
def _cek_img(s, target, value):
    s.page.wait_for_load_state("load", timeout=s.timeout_ms)
    imgs = locate(s.page, target, first=False) if target.strip() else s.page.locator("img")
    n = imgs.count()
    if n == 0:
        raise ActionError("tidak ada gambar yang cocok")
    broken = [i for i in range(n) if not imgs.nth(i).evaluate("e => e.complete && e.naturalWidth > 0")]
    if broken:
        raise ActionError(f"{len(broken)} dari {n} gambar gagal dimuat")


@action("cek_status_http")
def _cek_status(s, target, value):
    if s.last_status is None:
        raise ActionError("belum ada navigasi yang mencatat status HTTP")
    m = re.match(r"\s*(\d{3})\b", value)  # "200" atau "200 OK"
    if not m:
        raise ActionError("Nilai cek_status_http harus kode HTTP, mis. 200")
    if s.last_status != int(m.group(1)):
        raise ActionError(f"status HTTP {s.last_status}, diharapkan {m.group(1)}")


@action("cek_console")
def _cek_console(s, target, value):
    errs = [e for e in s.console_errors if not value.strip() or value.strip() in e]
    if errs:
        raise ActionError(f"{len(errs)} error console: {errs[0][:200]}")


def _viewport_shot(s: Session, label: str) -> None:
    """Bukti screenshot per ukuran layar; hanya bila folder evidence tersedia."""
    if s.evidence_dir is None:
        return
    rel = f"screenshots/responsive-{s.tag}-{label}.png"
    s.page.screenshot(path=str(s.evidence_dir / rel))
    s.extra_evidence.append({"kind": "screenshot", "path": rel, "note": f"viewport {label}"})


@action("cek_responsive")
def _cek_resp(s, target, value):
    original = s.page.viewport_size
    bad = []
    try:
        for vp in (value.strip() or DEFAULT_VIEWPORTS).split(","):
            m = re.fullmatch(r"\s*(\d{2,5})[xX](\d{2,5})\s*", vp)
            if not m:
                raise ActionError(f"viewport tidak valid: '{vp}' (contoh 375x800)")
            s.page.set_viewport_size({"width": int(m.group(1)), "height": int(m.group(2))})
            _viewport_shot(s, f"{m.group(1)}x{m.group(2)}")
            if s.page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth + 1"):
                bad.append(vp.strip())
    finally:
        if original:
            s.page.set_viewport_size(original)
    if bad:
        raise ActionError("ada scroll horizontal di viewport: " + ", ".join(bad))


# ---------- form ----------
@action("isi_form")
def _isi_form(s, target, value):
    try:
        data = json.loads(_need(value, 'Nilai (JSON, mis. {"label=Nama": "Budi"})'))
    except json.JSONDecodeError as exc:
        raise ActionError(f"Nilai isi_form bukan JSON valid: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ActionError("Nilai isi_form harus objek JSON {locator: nilai}")
    for key, val in data.items():
        loc = locate(s.page, key)
        info = loc.evaluate("e => [e.tagName, e.type || '']", timeout=s.timeout_ms)
        if info[0] == "SELECT":
            loc.select_option(str(val), timeout=s.timeout_ms)
        elif info[1] in ("checkbox", "radio"):
            loc.set_checked(bool(val), timeout=s.timeout_ms)
        else:
            loc.fill("" if val is None else expand_env(str(val)), timeout=s.timeout_ms)


@action("submit_form")
def _submit(s, target, value):
    form = locate(s.page, target.strip() or "form")
    form.locator('[type=submit], button:not([type=button]):not([type=reset])').first.click(timeout=s.timeout_ms)


@action("validasi_form")
def _validasi(s, target, value):
    form = locate(s.page, target.strip() or "form")
    invalid = form.locator(":invalid").count()
    want = (value.strip().lower() or "invalid")
    if want not in ("valid", "invalid"):
        raise ActionError("Nilai validasi_form: valid atau invalid")
    if want == "valid" and invalid:
        raise ActionError(f"{invalid} field form tidak valid")
    if want == "invalid" and not invalid:
        raise ActionError("diharapkan ada field tidak valid, tetapi semua valid")


# ---------- browser ----------
@action("screenshot")
def _shot(s, target, value):
    """Bukti disimpan oleh runner (selalu untuk aksi ini)."""


@action("wait")
def _wait(s, target, value):
    v = value.strip().lower()
    if target.strip():
        locate(s.page, target).wait_for(state="visible", timeout=s.timeout_ms)
    elif v == "networkidle":
        s.page.wait_for_load_state("networkidle", timeout=s.timeout_ms)
    elif m := re.fullmatch(r"(\d+)\s*(ms|s|detik)?", v):  # 1500, 1500ms, 2s
        ms = int(m.group(1)) * (1000 if m.group(2) in ("s", "detik") else 1)
        s.page.wait_for_timeout(min(ms, MAX_WAIT_MS))
    else:
        raise ActionError("wait butuh Target (tunggu elemen), Nilai networkidle, atau durasi (1500, 1500ms, 2s)")


@action("switch_tab")
def _tab(s, target, value):
    """Nilai angka = nomor tab (1,2,...); selain itu = bagian URL. Menunggu tab muncul (mis. dari klik link target=_blank)."""
    v = _need(value, "Nilai (nomor tab atau bagian URL)").strip()

    def find():
        pages = s.context.pages
        if v.isdigit():
            return pages[int(v) - 1] if 1 <= int(v) <= len(pages) else None
        return next((p for p in pages if v in p.url), None)

    page = find()
    waited = 0
    while page is None and waited < s.timeout_ms:
        s.page.wait_for_timeout(100)
        waited += 100
        page = find()
    if page is None:
        raise ActionError(f"tab '{v}' tidak ditemukan ({len(s.context.pages)} tab terbuka)")
    page.bring_to_front()
    page.set_default_timeout(s.timeout_ms)
    s.page = page


@action("close_modal")
def _close_modal(s, target, value):
    loc = locate(s.page, target) if target.strip() else s.page.locator(CLOSE_SELECTORS).first
    loc.click(timeout=s.timeout_ms)


missing = set(ACTIONS) - set(REGISTRY)
assert not missing, f"aksi di katalog belum punya implementasi: {sorted(missing)}"
