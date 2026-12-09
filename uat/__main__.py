"""CLI: python -m uat import FILE.xlsx [--commit --project NAMA]"""
import argparse
import json
import sys

from . import store
from .importer import ImportError_, parse_workbook


def main() -> int:
    p = argparse.ArgumentParser(prog="uat")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("import", help="pratinjau/impor UAT Script Excel")
    i.add_argument("file")
    i.add_argument("--mapping", help="file JSON override mapping per sheet")
    i.add_argument("--commit", action="store_true", help="simpan ke database")
    i.add_argument("--project", help="nama project (wajib dengan --commit)")
    i.add_argument("--sheet", action="append", help="batasi ke sheet ini (boleh berulang)")
    r = sub.add_parser("run", help="jalankan suite di browser")
    r.add_argument("suite_id")
    r.add_argument("--headed", action="store_true", help="tampilkan jendela Chrome")
    r.add_argument("--case", action="append", help="ID test case (UUID) tertentu")
    r.add_argument("--screenshots", choices=["failure", "every_step", "none"], default="failure")
    r.add_argument("--timeout", type=int, default=10_000, help="timeout per step (ms)")
    a = p.parse_args()
    if a.cmd == "run":
        from .runner import RunConfig, run_suite
        exec_id = run_suite(a.suite_id, RunConfig(headed=a.headed, screenshots=a.screenshots, step_timeout_ms=a.timeout), a.case,
                            on_event=lambda e: print(f"  {e['type']}: {e.get('code') or e.get('action') or ''} {e.get('status', '')} {e.get('error', '')}".rstrip()))
        res = store.get_execution(exec_id)
        from collections import Counter
        print(f"execution {exec_id}: {dict(Counter(x['status'] for x in res['results']))}")
        return 0
    mapping = json.load(open(a.mapping)) if a.mapping else None
    try:
        sheets = parse_workbook(a.file, mapping)
    except ImportError_ as exc:
        print(f"gagal: {exc}", file=sys.stderr)
        return 1
    if a.sheet:
        for s in sheets:
            s.selected = s.name in a.sheet
    for s in sheets:
        steps = sum(len(c.steps) for c in s.cases)
        mark = "*" if s.selected else " "
        print(f"{mark} {s.name[:40]:40} {s.kind:13} header={s.header_row} cases={len(s.cases)} steps={steps}")
        for iss in s.issues:
            if iss.level == "error":
                print(f"    ERROR baris {iss.row}: {iss.message}")
    if a.commit:
        if not a.project:
            print("--project wajib dengan --commit", file=sys.stderr)
            return 2
        chosen = [s for s in sheets if s.selected and s.cases]
        if any(i.level == "error" for s in chosen for i in s.issues):
            print("ada error format; commit dibatalkan", file=sys.stderr)
            return 1
        print(store.save_import(a.project, "", a.file.rsplit("/", 1)[-1], chosen))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
