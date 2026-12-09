"""Katalog aksi UAT. Importer memakai ini untuk validasi; runner Playwright (Phase 2) mengimplementasikannya."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ActionSpec:
    name: str
    group: str
    requires: tuple[str, ...] = ()  # field yang wajib diisi: "target" dan/atau "value"
    help: str = ""      # penjelasan singkat untuk editor
    example: str = ""   # contoh pengisian Target / Nilai


def _s(group: str, *items: tuple[str, tuple[str, ...]]) -> list[ActionSpec]:
    return [ActionSpec(n, group, r) for n, r in items]


_SPECS = (
    _s("navigation", ("buka", ("value",)), ("navigate", ("value",)), ("reload", ()), ("back", ()), ("forward", ()))
    + _s(
        "interaction",
        ("klik", ("target",)), ("double_click", ("target",)), ("fill", ("target", "value")),
        ("type", ("target", "value")), ("select", ("target", "value")), ("check", ("target",)),
        ("uncheck", ("target",)), ("hover", ("target",)), ("press", ("value",)), ("scroll", ()),
        ("upload_file", ("target", "value")), ("drag_drop", ("target", "value")),
    )
    + _s(
        "validation",
        ("cek_url", ("value",)), ("cek_teks", ("value",)), ("cek_element", ("target",)),
        ("cek_visible", ("target",)), ("cek_hidden", ("target",)), ("cek_title", ("value",)),
        ("cek_attribute", ("target", "value")), ("cek_gambar", ()),
        ("cek_status_http", ("value",)), ("cek_console", ()), ("cek_responsive", ()), ("cek_screenshot", ("value",)),
    )
    + _s("form", ("isi_form", ("value",)), ("submit_form", ()), ("validasi_form", ()))
    + _s("browser", ("screenshot", ()), ("wait", ()), ("switch_tab", ()), ("close_modal", ()))
)
HELP: dict[str, tuple[str, str]] = {
    "buka": ("Buka halaman. Path relatif memakai URL website project.", "Nilai: /produk  atau  https://situs.com"),
    "navigate": ("Sama dengan buka.", "Nilai: /produk"),
    "reload": ("Muat ulang halaman.", ""),
    "back": ("Kembali ke halaman sebelumnya.", ""),
    "forward": ("Maju ke halaman berikutnya.", ""),
    "klik": ("Klik elemen.", "Target: teks=Layanan  atau  role=button[name=Kirim]"),
    "double_click": ("Klik dua kali pada elemen.", "Target: css=.kartu"),
    "fill": ("Isi kolom input (menimpa isi lama). Nilai rahasia: ${env:UAT_PASSWORD}.", "Target: label=Email  Nilai: a@b.com"),
    "type": ("Ketik per karakter (untuk kolom yang bereaksi pada tiap ketukan).", "Target: placeholder=Cari  Nilai: sepatu"),
    "select": ("Pilih opsi dropdown berdasarkan teks atau value. Juga untuk Select2, Chosen, dan bootstrap-select: Target = <select> aslinya, Nilai = teks opsi.", "Target: label=Kota  Nilai: Bandung"),
    "check": ("Centang checkbox / radio.", "Target: label=Setuju"),
    "uncheck": ("Hapus centang checkbox.", "Target: label=Setuju"),
    "hover": ("Arahkan kursor ke elemen (mis. membuka menu).", "Target: teks=Produk"),
    "press": ("Tekan tombol keyboard, pada elemen (Target) atau halaman.", "Nilai: Enter"),
    "scroll": ("Gulir ke elemen (Target), atau Nilai top / bottom / jumlah piksel.", "Nilai: bottom"),
    "upload_file": ("Unggah file dari folder upload server.", "Target: label=Foto  Nilai: ktp.png"),
    "drag_drop": ("Seret elemen (Target) ke elemen tujuan (Nilai).", "Target: css=#a  Nilai: css=#b"),
    "cek_url": ("URL sekarang harus cocok: diawali / = path persis, selain itu = mengandung.", "Nilai: /services"),
    "cek_teks": ("Teks harus tampil (di halaman, atau di elemen Target).", "Nilai: Terima kasih"),
    "cek_element": ("Elemen harus ada. Nilai angka = jumlah elemen persis.", "Target: css=.kartu  Nilai: 3"),
    "cek_visible": ("Elemen harus terlihat.", "Target: role=dialog"),
    "cek_hidden": ("Elemen harus tersembunyi / tidak ada.", "Target: css=#modal"),
    "cek_title": ("Judul tab harus mengandung teks.", "Nilai: Beranda"),
    "cek_attribute": ("Atribut elemen harus sama. Format nama=nilai.", "Target: css=a  Nilai: href=/x"),
    "cek_gambar": ("Semua gambar (atau yang cocok dengan Target) harus berhasil dimuat.", "Target: css=.banner img"),
    "cek_status_http": ("Status HTTP navigasi terakhir harus sama.", "Nilai: 200"),
    "cek_console": ("Tidak boleh ada error console (Nilai = filter teks, opsional).", ""),
    "cek_responsive": ("Tidak boleh ada scroll horizontal di tiap ukuran layar; screenshot tiap ukuran jadi bukti.", "Nilai: 375x800,768x1024,1366x768"),
    "cek_screenshot": ("Bandingkan tampilan dengan baseline. Pertama kali: baseline dibuat. Nilai: nama[,toleransi%].", "Nilai: beranda,0.5"),
    "isi_form": ("Isi banyak kolom sekaligus. Nilai berupa JSON {locator: isi}.", 'Nilai: {"label=Nama": "Budi", "label=Setuju": true}'),
    "submit_form": ("Kirim form (klik tombol submit di dalam form).", "Target (opsional): css=#daftar"),
    "validasi_form": ("Cek validasi bawaan browser: Nilai valid atau invalid.", "Nilai: invalid"),
    "screenshot": ("Simpan screenshot halaman sebagai bukti.", ""),
    "wait": ("Tunggu elemen terlihat (Target), networkidle, atau jeda milidetik.", "Target: teks=Selesai"),
    "switch_tab": ("Pindah tab: nomor tab (1,2,…) atau bagian URL.", "Nilai: 2"),
    "close_modal": ("Tutup modal/dialog (tombol Close/Tutup, atau Target).", ""),
}
ACTIONS: dict[str, ActionSpec] = {s.name: s for s in _SPECS}
for _n, (_h, _e) in HELP.items():
    ACTIONS[_n] = ActionSpec(_n, ACTIONS[_n].group, ACTIONS[_n].requires, _h, _e)
assert set(HELP) == set(ACTIONS), "setiap aksi katalog harus punya teks bantuan"

# Sinonim umum (bahasa Indonesia/Inggris) -> nama kanonik
ALIASES: dict[str, str] = {
    "open": "buka", "goto": "buka", "go_to": "buka", "visit": "buka",
    "click": "klik", "tap": "klik", "dblclick": "double_click",
    "isi": "fill", "input": "fill", "ketik": "type", "pilih": "select",
    "centang": "check", "hapus_centang": "uncheck", "tekan": "press",
    "tunggu": "wait", "upload": "upload_file", "unggah": "upload_file",
    "verify_url": "cek_url", "assert_url": "cek_url", "verify_text": "cek_teks", "assert_text": "cek_teks",
    "cek_text": "cek_teks", "cek_judul": "cek_title", "verify_title": "cek_title",
    "tampil": "cek_visible", "cek_tampil": "cek_visible", "tidak_tampil": "cek_hidden",
    "submit": "submit_form", "tutup_modal": "close_modal", "ganti_tab": "switch_tab",
}


def normalize_action(raw: str) -> str:
    """Ubah teks aksi dari Excel ke nama kanonik; jika tidak dikenal, kembalikan bentuk ter-normalisasi apa adanya."""
    key = re.sub(r"[\s\-]+", "_", raw.strip().lower())
    return ALIASES.get(key, key)


def is_known(action: str) -> bool:
    return action in ACTIONS
