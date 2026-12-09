"""Panduan di aplikasi harus sejalan dengan kode: setiap aksi katalog terdokumentasi, dan contoh Excel benar-benar terimpor."""
import re
from pathlib import Path

from openpyxl import Workbook

from uat import importer
from uat.catalog import ACTIONS

GUIDE = (Path(__file__).resolve().parent.parent / "static" / "index.html").read_text(encoding="utf-8")


def _section(card_id: str) -> str:
    start = GUIDE.index(f'id="{card_id}"')
    return GUIDE[start:GUIDE.index('<div class="card" id=', start + 10)]


def test_every_action_is_documented_in_action_reference():
    ref = _section("g-uat-actions")
    missing = [a for a in ACTIONS if f"<code>{a}</code>" not in ref]
    assert not missing, f"aksi belum ada di panduan: {missing}"


def test_guide_modules_and_toc_point_to_existing_sections():
    for target in re.findall(r'data-g="([\w-]+)"', GUIDE):
        assert f'id="{target}"' in GUIDE, f"daftar isi menunjuk id yang tidak ada: {target}"


def test_excel_layout_shown_in_guide_imports_as_structured(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Contoh"
    ws.append(["ID", "Nama", "Hasil diharapkan", "Aksi", "Target", "Nilai"])
    ws.append(["TC-02", "Menu Promo", "Halaman Promo & Event terbuka", "buka", "", "/"])
    ws.append(["TC-02", "", "", "klik", 'css=a[href$="/promo-event"]', ""])
    ws.append(["TC-02", "", "", "cek_url", "", "/promo-event"])
    f = tmp_path / "contoh.xlsx"
    wb.save(f)
    (sheet,) = importer.parse_workbook(f)
    assert sheet.kind == "structured" and len(sheet.cases) == 1
    steps = sheet.cases[0].steps
    assert [s.action for s in steps] == ["buka", "klik", "cek_url"] and all(s.implemented for s in steps)
    assert steps[1].target == 'css=a[href$="/promo-event"]' and steps[2].value == "/promo-event"
