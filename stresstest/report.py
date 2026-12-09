"""Laporan hasil stress test: satu file HTML mandiri (tanpa CDN, grafik SVG inline) atau Markdown."""
from __future__ import annotations

import html
from datetime import datetime, timezone, timedelta

WIB = timezone(timedelta(hours=7))
e = html.escape


def _f(v, d=1):
    if v is None:
        return "-"
    return f"{v:,.{d}f}".rstrip("0").rstrip(".") if isinstance(v, float) else f"{v:,}"


def _ts(t):
    return datetime.fromtimestamp(t, WIB).strftime("%d %b %Y %H:%M:%S WIB") if t else "-"


def _chart(title, series, lines, unit=""):
    """Grafik garis SVG sederhana. lines = [(kunci, label, warna)]."""
    if len(series) < 2:
        return ""
    W, H, L, B = 640, 170, 44, 22
    xs = [p["t"] for p in series]
    x0, x1 = xs[0], xs[-1] or 1
    top = max([p.get(k) or 0 for p in series for k, _, _ in lines] + [1]) * 1.1
    px = lambda t: L + (t - x0) / ((x1 - x0) or 1) * (W - L - 8)
    py = lambda v: H - B - v / top * (H - B - 10)
    g = [f'<line x1="{L}" y1="{py(top * i / 4):.1f}" x2="{W - 8}" y2="{py(top * i / 4):.1f}" stroke="#e6e6ef"/>'
         f'<text x="{L - 4}" y="{py(top * i / 4) + 3:.1f}" font-size="9" text-anchor="end" fill="#888">{top * i / 4:.0f}</text>' for i in range(5)]
    for k, lab, col in lines:
        pts = " ".join(f"{px(p['t']):.1f},{py(p.get(k) or 0):.1f}" for p in series)
        g.append(f'<polyline fill="none" stroke="{col}" stroke-width="1.8" points="{pts}"/>')
    g.append(f'<text x="{W - 8}" y="{H - 6}" font-size="9" text-anchor="end" fill="#888">detik</text>')
    leg = " ".join(f'<span style="color:{c}">&#9632;</span> {e(l)}' for _, l, c in lines)
    return (f'<div class="ch"><div class="ct">{e(title)} <small>{leg}{(" · " + unit) if unit else ""}</small></div>'
           f'<svg viewBox="0 0 {W} {H}" width="100%">{"".join(g)}</svg></div>')


def _table(head, rows, right=()):
    th = "".join(f'<th{" class=r" if i in right else ""}>{e(h)}</th>' for i, h in enumerate(head))
    tr = "".join("<tr>" + "".join(f'<td{" class=r" if i in right else ""}>{c}</td>' for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f'<div class="tw"><table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>'


def _badge(ok):
    return '<b class="ok">PASS</b>' if ok else '<b class="bad">FAIL</b>'


def build_html(run: dict) -> str:
    p = run.get("params", {})
    sm = run.get("summary") or run.get("live") or {}
    tot = sm.get("total") or {}
    ent = sm.get("entries") or []
    series = sm.get("series") or []
    res = run.get("resources") or {}
    rs = res.get("summary") or {}
    slo = run.get("slo") or []
    fail_pct = (tot.get("failures", 0) / tot["requests"] * 100) if tot.get("requests") else 0
    dur = (run.get("finished_at") or 0) - (run.get("started_at") or 0)
    verdict_bad = [s for s in slo if not s["passed"]] or [x for x in (run.get("checks") or {}).get("evaluation", []) if x.get("passed") is False]
    out = [f"""<!doctype html><html lang="id"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Laporan stress test {e(run.get('id', ''))} · TestForge</title><style>
body{{font:14px/1.5 system-ui,sans-serif;color:#4b4b66;background:#f8f7fa;margin:0}}main{{max-width:980px;margin:0 auto;padding:20px 14px}}
h1{{font-size:22px;margin:.2em 0}}h2{{font-size:16px;margin:26px 0 8px;color:#5e50ee}}small{{color:#888;font-weight:400}}
.k{{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px}}.k div{{background:#fff;border-radius:8px;padding:10px 12px;box-shadow:0 1px 4px #0001}}
.k b{{display:block;font-size:20px;color:#333}}.tw{{overflow-x:auto;background:#fff;border-radius:8px;box-shadow:0 1px 4px #0001}}
table{{border-collapse:collapse;width:100%;min-width:520px}}th,td{{padding:7px 10px;border-bottom:1px solid #eee;text-align:left;white-space:nowrap}}th{{font-size:12px;color:#888}}
.r{{text-align:right}}.ok{{color:#28c76f}}.bad{{color:#ea5455}}.warn{{background:#fff4e5;border-left:4px solid #ff9f43;padding:8px 12px;margin:8px 0;border-radius:4px}}
.ch{{background:#fff;border-radius:8px;padding:8px 10px;margin:8px 0;box-shadow:0 1px 4px #0001}}.ct{{font-weight:600}}.ct small{{margin-left:8px}}
.bp{{background:#fdeaea;border-left:4px solid #ea5455;padding:8px 12px;border-radius:4px}}code{{background:#eee;padding:1px 4px;border-radius:3px}}
@media print{{body{{background:#fff}}}}</style><main>
<h1>Laporan Stress Test</h1><small>Run <code>{e(run.get('id', ''))}</code> · scenario {e(str(run.get('name', '')))} · {e(_ts(run.get('started_at')))} · status {e(run.get('status', ''))}</small>"""]

    shape = p.get("shape") or {}
    beban = (f"pola {e(shape['type'])}, maks {shape.get('max_users')} user, {shape.get('stages')} tahap" if shape.get("type", "constant") != "constant"
             else f"{p.get('users')} user, spawn {p.get('spawn_rate')}/dtk, durasi {e(str(p.get('duration')))}")
    out.append(f"<h2>Ringkasan</h2><p>Target <code>{e(str(p.get('host', '-')))}</code> · {beban} · proxy <b>{e(str(p.get('proxy_mode')))}</b> · "
               f"lama {_f(dur, 0)} dtk. " + ("<b class='bad'>Ada batas/pemeriksaan yang gagal.</b>" if verdict_bad else "<b class='ok'>Semua batas yang diset terpenuhi.</b>") + "</p>")
    out.append('<div class="k">' + "".join(f"<div>{l}<b>{v}</b></div>" for l, v in [
        ("Total request", _f(tot.get("requests", 0))), ("Req/s (rata-rata)", _f(tot.get("rps_avg"))), ("Req/s (akhir)", _f(tot.get("rps"))), ("Gagal", f"{_f(tot.get('failures', 0))} ({fail_pct:.2f}%)"),
        ("Avg (ms)", _f(tot.get("avg"))), ("Median (ms)", _f(tot.get("median"))), ("p90 (ms)", _f(tot.get("p90"))), ("p95 (ms)", _f(tot.get("p95"))), ("p99 (ms)", _f(tot.get("p99"))), ("p99.9 (ms)", _f(tot.get("p999"))), ("Maks (ms)", _f(tot.get("max"))),
        ("Throttle (429)", _f(tot.get("throttled", 0)))]) + "</div>")

    if series:
        out.append("<h2>Grafik beban dan latensi</h2>")
        out.append(_chart("User aktif dan req/s", series, [("users", "user", "#7367f0"), ("rps", "req/s", "#00bad1")]))
        out.append(_chart("Latensi p95 dan kegagalan", series, [("p95", "p95 ms", "#ff9f43"), ("fail", "gagal/dtk", "#ea5455")]))

    if run.get("stage_report"):
        rep = run["stage_report"]
        bp = rep.get("breakpoint")
        out.append("<h2>Laporan per tahap</h2>" + (f'<div class="bp"><b>Titik patah: tahap {bp["stage"]} ({bp["users"]} user).</b> {e("; ".join(bp["reasons"]))}</div>'
                   if bp else '<p class="ok">Titik patah tidak terdeteksi: semua tahap dalam batas.</p>'))
        out.append(_table(["Tahap", "User", "Waktu (dtk)", "Req/s", "p95 (ms)", "Gagal %", "Status"], [
            [s["stage"], s["users"], f'{s["from_s"]}–{s["to_s"]}', _f(s["rps"]), _f(s["p95"]), "-" if s["fail_pct"] is None else s["fail_pct"],
             "tanpa data" if s["rps"] is None else ("<b class=bad>melewati batas</b>" if s["breaking"] else "<b class=ok>aman</b>")] for s in rep["stages"]], right=(1, 3, 4, 5)))

    out.append("<h2>Statistik per endpoint</h2>" + _table(
        ["Endpoint", "Request", "Gagal", "Avg", "Median", "p90", "p95", "p99", "p99.9", "Maks", "429", "Req/s rata-rata"],
        [[e(x["name"]), _f(x["requests"]), _f(x["failures"]), _f(x["avg"]), _f(x["median"]), _f(x.get("p90")), _f(x["p95"]), _f(x["p99"]),
          _f(x.get("p999")), _f(x["max"]), _f(x.get("throttled", 0)), _f(x.get("rps_avg"))] for x in ent], right=range(1, 12)))

    thr = [x for x in ent if x.get("throttled")]
    if thr:
        out.append("<h2>Overquota / rate limit</h2>" + _table(["Endpoint", "Kena 429", "Sukses sebelum 429 pertama", "Retry-After"],
                   [[e(x["name"]), _f(x["throttled"]), _f(x.get("first_throttle_after")), e(str(x.get("retry_after") or "-"))] for x in thr], right=(1, 2)))

    if slo:
        out.append("<h2>Batas SLO</h2>" + _table(["Batas", "Hasil", "Detail"], [[e(s["name"]), _badge(s["passed"]), e(s["detail"])] for s in slo]))

    if sm.get("auth"):
        a = sm["auth"]
        out.append(f"<h2>Autentikasi</h2><p>Login {a['logins']}x, gagal {a['login_failures']}x, refresh token {a['refreshes']}x.</p>")

    if rs:
        i = res.get("info") or {}
        out.append(f"<h2>Sumber daya mesin penguji</h2><p><small>{i.get('cpu_count')} CPU · RAM {i.get('mem_total_mb')} MB · disk {i.get('disk_total_gb')} GB. "
                   "Ini mesin yang menjalankan Locust, bukan server target.</small></p>")
        for w in res.get("warnings", []):
            out.append(f'<div class="warn">{e(w)}</div>')
        out.append(_table(["Metrik", "Rata-rata", "Puncak"], [
            ["CPU host (%)", rs["cpu"]["avg"], rs["cpu"]["max"]], ["CPU proses Locust (%, 100 = 1 core)", rs["proc_cpu"]["avg"], rs["proc_cpu"]["max"]],
            ["Memori host (%)", rs["mem"]["avg"], rs["mem"]["max"]], ["Memori terpakai host (MB)", rs["mem_used_mb"]["avg"], rs["mem_used_mb"]["max"]],
            ["Memori proses Locust (MB)", rs["proc_mem_mb"]["avg"], rs["proc_mem_mb"]["max"]], ["Disk terpakai (%)", rs["disk"]["avg"], rs["disk"]["max"]],
            ["Disk baca (MB/s)", rs["disk_read_mbs"]["avg"], rs["disk_read_mbs"]["max"]], ["Disk tulis (MB/s)", rs["disk_write_mbs"]["avg"], rs["disk_write_mbs"]["max"]],
            ["Jaringan kirim (KB/s)", rs["net_tx_kbs"]["avg"], rs["net_tx_kbs"]["max"]], ["Jaringan terima (KB/s)", rs["net_rx_kbs"]["avg"], rs["net_rx_kbs"]["max"]]], right=(1, 2)))
        ser = res.get("series") or []
        out.append(_chart("CPU", ser, [("cpu", "host %", "#7367f0"), ("proc_cpu", "Locust %", "#ff9f43")]))
        out.append(_chart("Memori", ser, [("mem", "host %", "#00bad1"), ("proc_mem_mb", "Locust MB", "#28c76f")]))
        out.append(_chart("Disk I/O", ser, [("disk_read_mbs", "baca MB/s", "#7367f0"), ("disk_write_mbs", "tulis MB/s", "#ea5455")]))
        out.append(_chart("Jaringan", ser, [("net_tx_kbs", "kirim KB/s", "#ff9f43"), ("net_rx_kbs", "terima KB/s", "#00bad1")]))

    w = run.get("watch") or {}
    if w.get("keys") or w.get("error"):
        cfg = w.get("config") or {}
        out.append(f"<h2>Watch Redis</h2><p><small>{w.get('samples', 0)} sampel tiap {cfg.get('interval')} dtk"
                   f"{' · pola <code>' + e(str(cfg.get('pattern_resolved'))) + '</code>' if cfg.get('pattern_resolved') else ''}"
                   f"{' · daftar key terpotong (maks ' + str(cfg.get('max_keys')) + ')' if w.get('truncated') else ''}.</small></p>")
        if w.get("error"):
            out.append(f'<div class="warn">Error terakhir: {e(str(w["error"]))}</div>')
        for k in w.get("alerts") or []:
            out.append(f'<div class="warn">Key <code>{e(k)}</code> sempat di bawah {e(str(cfg.get("alert_below")))} (kemungkinan oversell).</div>')
        out.append(_table(["Key", "Awal", "Akhir", "Δ", "Min", "Maks", "Status"], [
            [f"<code>{e(k['key'])}</code>", _f(k["first"]), _f(k["last"]) if k["last"] is not None else e(str(k.get("raw") or "-")),
             _f(k["delta"]), _f(k["min"]), _f(k["max"]), '<b class="bad">di bawah batas</b>' if k["alert"] else "ok"]
            for k in w["keys"]], right=(1, 2, 3, 4, 5)))
        times = w.get("times") or []
        top = [k for k in w["keys"] if any(v is not None for v in k["series"])][:4]
        if top:
            colors = ["#7367f0", "#ea5455", "#00bad1", "#ff9f43"]
            pts = [{"t": t, **{f"k{i}": k["series"][j] for i, k in enumerate(top)}} for j, t in enumerate(times)]
            out.append(_chart("Nilai key", pts, [(f"k{i}", k["key"][-40:], colors[i]) for i, k in enumerate(top)]))

    wd = run.get("watch_db") or {}
    if wd.get("queries") or wd.get("error"):
        out.append("<h2>Query DB awal &amp; akhir run</h2>")
        if wd.get("error"):
            out.append(f'<div class="warn">{e(str(wd["error"]))}</div>')
        val = lambda x: "-" if not x else (e(x["error"]) if x.get("error") else _f(x["value"]) if isinstance(x["value"], (int, float)) else e(str(x["value"])))
        out.append(_table(["Query", "Awal", "Akhir", "Δ", "Status"], [
            [e(q["name"]), val(q["before"]), val(q["after"]), _f(q["delta"]),
             '<b class="bad">di bawah batas</b>' if q["alert"] else ('<b class="bad">error</b>' if q.get("error") else "ok")]
            for q in wd.get("queries") or []], right=(1, 2, 3)))
        for q in wd.get("queries") or []:
            for label, x in (("awal", q["before"]), ("akhir", q["after"])):
                if x and x.get("columns") and x.get("rows"):
                    out.append(f"<p><small>Hasil {label} <b>{e(q['name'])}</b></small></p>"
                               + _table([str(c) for c in x["columns"]], [[e(str(v)) for v in r] for r in x["rows"]]))

    ck = run.get("checks") or {}
    if ck.get("evaluation"):
        out.append("<h2>Verifikasi DB / Redis</h2>" + _table(["Cek", "Sebelum", "Sesudah", "Hasil"], [
            [e(x["name"]), e(str((ck.get("before") or {}).get(x["name"], {}).get("value", "-"))), e(str((ck.get("after") or {}).get(x["name"], {}).get("value", "-"))),
             (_badge(x["passed"]) if x.get("passed") is not None else "info") + " " + e(x.get("detail", ""))] for x in ck["evaluation"]]))

    if sm.get("errors"):
        out.append("<h2>Error</h2>" + _table(["Request", "Pesan", "Jumlah"], [[e(f"{x['method']} {x['name']}"), e(str(x["error"])[:200]), x["occurrences"]] for x in sm["errors"]], right=(2,)))

    out.append("<p><small>Dibuat oleh TestForge.</small></p></main></html>")
    return "".join(out)


def build_markdown(run: dict) -> str:
    sm = run.get("summary") or run.get("live") or {}
    t = sm.get("total") or {}
    rs = (run.get("resources") or {}).get("summary") or {}
    L = [f"# Laporan Stress Test `{run.get('id')}`", "", f"Status: {run.get('status')} · mulai {_ts(run.get('started_at'))}", "",
         f"- Request: {_f(t.get('requests', 0))}, gagal {_f(t.get('failures', 0))}, throttle {_f(t.get('throttled', 0))}",
         f"- Req/s: rata-rata {_f(t.get('rps_avg'))} (sama dengan Requests/s Locust), akhir {_f(t.get('rps'))}; gagal/s rata-rata {_f(t.get('fail_s_avg'))}",
         f"- Latensi ms: avg {_f(t.get('avg'))}, median {_f(t.get('median'))}, p90 {_f(t.get('p90'))}, p95 {_f(t.get('p95'))}, "
         f"p99 {_f(t.get('p99'))}, p99.9 {_f(t.get('p999'))}, maks {_f(t.get('max'))}", ""]
    L += ["## Endpoint", "", "| Endpoint | Req | Gagal | Avg | p90 | p95 | p99 | p99.9 | 429 | Req/s rata-rata |",
          "|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|"]
    L += [f"| {x['name']} | {x['requests']} | {x['failures']} | {x['avg']} | {_f(x.get('p90'))} | {x['p95']} | {x['p99']} | {_f(x.get('p999'))} | "
          f"{x.get('throttled', 0)} | {_f(x.get('rps_avg'))} |" for x in sm.get("entries", [])]
    bp = (run.get("stage_report") or {}).get("breakpoint")
    if run.get("stage_report"):
        L += ["", "## Titik patah", "", f"Tahap {bp['stage']} ({bp['users']} user): {'; '.join(bp['reasons'])}" if bp else "Tidak terdeteksi."]
    if rs:
        L += ["", "## Sumber daya mesin penguji", "", "| Metrik | Rata-rata | Puncak |", "|---|--:|--:|"]
        for k, n in [("cpu", "CPU host %"), ("proc_cpu", "CPU Locust %"), ("mem", "Memori host %"), ("proc_mem_mb", "Memori Locust MB"), ("disk", "Disk %"),
                     ("disk_write_mbs", "Disk tulis MB/s"), ("net_tx_kbs", "Net kirim KB/s"), ("net_rx_kbs", "Net terima KB/s")]:
            L.append(f"| {n} | {rs[k]['avg']} | {rs[k]['max']} |")
        L += [f"\n> {w}" for w in (run.get("resources") or {}).get("warnings", [])]
    w = run.get("watch") or {}
    if w.get("keys"):
        L += ["", "## Watch Redis", "", "| Key | Awal | Akhir | Δ | Min | Status |", "|---|--:|--:|--:|--:|---|"]
        L += [f"| `{k['key']}` | {_f(k['first'])} | {_f(k['last'])} | {_f(k['delta'])} | {_f(k['min'])} | {'DI BAWAH BATAS' if k['alert'] else 'ok'} |"
              for k in w["keys"]]
    wd = run.get("watch_db") or {}
    if wd.get("queries"):
        v = lambda x: "-" if not x else ("error" if x.get("error") else x["value"])
        L += ["", "## Query DB awal & akhir run", "", "| Query | Awal | Akhir | Δ | Status |", "|---|--:|--:|--:|---|"]
        L += [f"| {q['name']} | {v(q['before'])} | {v(q['after'])} | {_f(q['delta'])} | "
              f"{'DI BAWAH BATAS' if q['alert'] else ('error' if q.get('error') else 'ok')} |" for q in wd["queries"]]
    for s in run.get("slo") or []:
        L.append(f"- SLO {s['name']}: {'PASS' if s['passed'] else 'FAIL'} ({s['detail']})")
    return "\n".join(L) + "\n"
