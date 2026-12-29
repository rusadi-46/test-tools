import argparse
import sys
import time
from pathlib import Path


def _update_locustfiles(name: str | None) -> int:
    from . import locustfile_sync as sync

    failed = False
    try:
        names = [name] if name else list(sync.sources())
    except sync.CustomError as exc:
        print(exc, file=sys.stderr)
        return 1
    if not names:
        print("belum ada sumber di locustfiles/sources.json", file=sys.stderr)
        return 1
    for n in names:
        try:
            r = sync.update(n)
        except sync.CustomError as exc:
            print(f"{n}: GAGAL, {exc}", file=sys.stderr)
            failed = True
            continue
        if not r["changed"]:
            print(f"{n}: sudah versi terbaru")
            continue
        print(f"{n}: diperbarui" + (f", versi lama di {r['backup']}" if r["backup"] else ""))
        for label, key in (("tag baru", "tags_added"), ("tag hilang", "tags_removed")):
            if r[key]:
                print(f"  {label}: {', '.join(r[key])}")
    return 1 if failed else 0


def main() -> int:
    p = argparse.ArgumentParser(prog="stresstest", description="TestForge: uji beban dan verifikasi DB/Redis (CLI)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="jalankan UI web")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)

    r = sub.add_parser("run", help="jalankan scenario tanpa UI")
    r.add_argument("scenario")
    r.add_argument("-u", "--users", type=int, default=10)
    r.add_argument("-r", "--spawn-rate", type=float, default=2)
    r.add_argument("-t", "--duration", default="30s")
    r.add_argument("--proxy-mode", choices=["none", "proxy", "mixed"])
    r.add_argument("--report", help="simpan laporan ke file (.html atau .md)")
    r.add_argument("--no-checks", action="store_true")
    r.add_argument("-p", "--processes", type=int, help="jumlah proses Locust (default otomatis: 1 per 100 user, maks jumlah core)")

    u = sub.add_parser("update-locustfile", help="timpa locustfile dengan versi terbaru dari sumbernya (locustfiles/sources.json)")
    u.add_argument("name", nargs="?", help="nama file; kosong = semua yang punya sumber")

    args = p.parse_args()
    if args.cmd == "update-locustfile":
        return _update_locustfiles(args.name)
    if args.cmd == "serve":
        try:
            import uvicorn
        except ModuleNotFoundError:
            print("uvicorn tidak ditemukan di interpreter ini (" + sys.executable + ").\n"
                  "Aktifkan venv project dulu:  source env/bin/activate\n"
                  "atau jalankan langsung:      env/bin/python -m stresstest serve\n"
                  "atau pasang dependency:      pip install -r requirements.txt", file=sys.stderr)
            return 1

        uvicorn.run("stresstest.app:app", host=args.host, port=args.port)
        return 0

    from .app import _apply_overrides, manager, parse_scenario

    scenario = _apply_overrides(parse_scenario(Path(args.scenario).read_text(encoding="utf-8")), args.proxy_mode, None)
    run_id = manager.start(scenario, users=args.users, spawn_rate=args.spawn_rate, duration=args.duration,
                           run_checks_enabled=not args.no_checks, processes=args.processes)
    print(f"run {run_id} dimulai ...")
    meta = manager.wait(run_id)
    total = (meta.get("summary") or {}).get("total") or {}
    print(f"status={meta['status']} requests={total.get('requests')} failures={total.get('failures')} "
          f"rps_rata2={total.get('rps_avg')} p90={total.get('p90')}ms p95={total.get('p95')}ms p99={total.get('p99')}ms p99.9={total.get('p999')}ms")
    results = meta["checks"]["evaluation"] + meta.get("slo", [])
    for ev in results:
        mark = {True: "PASS", False: "FAIL", None: "-"}[ev["passed"]]
        print(f"  [{mark}] {ev['name']}: {ev['detail']}")
    rep = meta.get("stage_report")
    if rep:
        for s in rep["stages"]:
            flag = "  <-- patah" if s["breaking"] else ""
            print(f"  tahap {s['stage']}: {s['users']} user  rps={s['rps']} p95={s['p95']}ms gagal={s['fail_pct']}%{flag}")
        bp = rep["breakpoint"]
        print(f"  titik patah: tahap {bp['stage']} ({bp['users']} user): {'; '.join(bp['reasons'])}" if bp else "  titik patah: tidak terdeteksi")
    auth = (meta.get("summary") or {}).get("auth")
    if auth:
        print(f"  auth: {auth['logins']} login, {auth['login_failures']} gagal, {auth['refreshes']} refresh token")
    res = meta.get("resources") or {}
    rs = res.get("summary")
    if rs:
        print(f"  resource penguji: CPU host avg {rs['cpu']['avg']}% maks {rs['cpu']['max']}% · Locust {rs['proc_cpu']['max']}% · "
              f"RAM host maks {rs['mem']['max']}% · RAM Locust maks {rs['proc_mem_mb']['max']} MB · disk {rs['disk']['max']}%")
        for w in res.get("warnings", []):
            print(f"  [PERINGATAN] {w}")
    w = meta.get("watch") or {}
    for k in w.get("keys", []):
        flag = "  <-- DI BAWAH BATAS" if k["alert"] else ""
        print(f"  watch {k['key']}: awal {k['first']} akhir {k['last']} min {k['min']}{flag}")
    if w.get("error"):
        print(f"  [WATCH] {w['error']}")
    wd = meta.get("watch_db") or {}
    for q in wd.get("queries", []):
        b, a = q["before"] or {}, q["after"] or {}
        flag = "  <-- DI BAWAH BATAS" if q["alert"] else (f"  [ERROR] {q['error']}" if q.get("error") else "")
        print(f"  query DB {q['name']}: awal {b.get('value')} akhir {a.get('value')} selisih {q['delta']}{flag}")
    if wd.get("error"):
        print(f"  [QUERY DB] {wd['error']}")
    if args.report:
        from .report import build_html, build_markdown
        out = Path(args.report)
        out.write_text((build_markdown if out.suffix == ".md" else build_html)(meta), encoding="utf-8")
        print(f"  laporan: {out}")
    for e in (meta.get("summary") or {}).get("entries", []):
        if e.get("throttled"):
            print(f"  [429] {e['name']}: {e['throttled']} throttled, pertama setelah ~{e['first_throttle_after']} sukses, Retry-After={e['retry_after']}")
    if meta.get("error"):
        print(meta["error"], file=sys.stderr)
    failed = meta["status"] == "failed" or any(ev["passed"] is False for ev in results) or bool(w.get("alerts"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
