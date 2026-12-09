"""Analisis hasil per tahap beban dan deteksi titik patah."""
from __future__ import annotations

from statistics import mean


def stage_report(stages, series: list[dict], th) -> dict:
    """Rata-rata RPS/p95/gagal% per tahap dari deret waktu, plus tahap pertama yang melanggar batas.

    Titik patah = tahap pertama dengan: gagal% > th.max_fail_pct (default 1%), atau p95 > th.max_p95_ms,
    atau p95 > 3x p95 tahap pertama yang punya data. Beberapa detik awal tiap tahap dilewati
    karena user masih naik/turun.
    """
    rows, start = [], 0.0
    for i, st in enumerate(stages):
        end = start + st.duration
        skip = min(5.0, st.duration * 0.4)
        pts = [p for p in series if start + skip <= p["t"] < end]
        row = {"stage": i + 1, "users": st.users, "from_s": round(start, 1), "to_s": round(end, 1),
               "rps": None, "p95": None, "fail_pct": None, "points": len(pts), "breaking": False}
        if pts:
            rps = sum(p["rps"] for p in pts)
            row["rps"] = round(mean(p["rps"] for p in pts), 2)
            row["p95"] = round(mean(p["p95"] for p in pts), 1)
            row["fail_pct"] = round(sum(p["fail"] for p in pts) / rps * 100, 2) if rps > 0 else 0.0
        rows.append(row)
        start = end

    limit_fail = th.max_fail_pct if th.max_fail_pct is not None else 1.0
    baseline = next((r["p95"] for r in rows if r["p95"]), None)
    breakpoint_ = None
    for r in rows:
        if r["rps"] is None:
            continue
        reasons = []
        if r["fail_pct"] > limit_fail:
            reasons.append(f"gagal {r['fail_pct']}% > {limit_fail}%")
        if th.max_p95_ms is not None:  # batas eksplisit menggantikan aturan 3x baseline
            if r["p95"] > th.max_p95_ms:
                reasons.append(f"p95 {r['p95']} ms > {th.max_p95_ms} ms")
        elif baseline and r["p95"] > 3 * baseline:
            reasons.append(f"p95 {r['p95']} ms > 3x baseline {baseline} ms")
        r["breaking"] = bool(reasons)
        if reasons and breakpoint_ is None:
            breakpoint_ = {"stage": r["stage"], "users": r["users"], "reasons": reasons}
    return {"stages": rows, "breakpoint": breakpoint_}
