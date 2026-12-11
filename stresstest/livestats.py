"""Snapshot statistik live (live.json) untuk UI, dipakai locustfile scenario maupun locustfile kustom."""
from __future__ import annotations

import json
import os
import time

import gevent
import locust.runners
from locust import events
from locust.runners import WorkerRunner

LIVE_FILE = os.environ.get("STRESS_LIVE_FILE")
_NO_THROTTLE = {"throttled": 0, "first_at": None, "retry_after": None}


MAX_SERIES_ENDPOINTS = 10  # batas jumlah endpoint per titik agar live.json tidak membengkak


def _per_endpoint(stats) -> dict[str, list]:
    """Metrik per endpoint untuk satu titik waktu: nama -> [rps, gagal/s, p95 ms]."""
    top = sorted(stats.entries.values(), key=lambda e: e.num_requests, reverse=True)[:MAX_SERIES_ENDPOINTS]
    return {f"{e.method} {e.name}": [round(e.current_rps or 0, 2), round(e.current_fail_per_sec or 0, 2),
                                    e.get_current_response_time_percentile(0.95) or 0]
            for e in top if e.num_requests}


def stats_row(e) -> dict:
    """Satu baris statistik dari StatsEntry Locust."""
    return {
        "name": e.name,
        "method": e.method,
        "requests": e.num_requests,
        "failures": e.num_failures,
        "avg": round(e.avg_response_time or 0, 1),
        "min": round(e.min_response_time or 0, 1),
        "max": round(e.max_response_time or 0, 1),
        # int() sama dengan CSV Locust: percentile bisa dipotong ke max (float) oleh Locust
        "median": int(e.median_response_time or 0),
        "p90": int(e.get_response_time_percentile(0.90) or 0),
        "p95": int(e.get_response_time_percentile(0.95) or 0),
        "p99": int(e.get_response_time_percentile(0.99) or 0),
        "p999": int(e.get_response_time_percentile(0.999) or 0),
        # rps/fail_s = ~10 dtk terakhir (current_*); *_avg = seluruh run, sama dengan "Requests/s" di CSV/ringkasan Locust
        "rps": round(getattr(e, "current_rps", 0) or 0, 2),
        "fail_s": round(getattr(e, "current_fail_per_sec", 0) or 0, 2),
        "rps_avg": round(e.total_rps or 0, 2),
        "fail_s_avg": round(e.total_fail_per_sec or 0, 2),
        "avg_size": round(e.avg_content_length or 0),
    }


def install(throttle: dict[str, dict] | None = None, auth: dict | None = None) -> None:
    """Daftarkan listener Locust yang menulis live.json tiap detik dan saat test berhenti.

    throttle: nama stats -> hitungan throttle (diisi locustfile scenario); auth: hitungan login.
    """
    throttle = throttle if throttle is not None else {}
    # multi-proses: worker melapor ke master tiap 3 dtk secara default, sehingga RPS/grafik live di master
    # tertunda dan patah-patah; 1 dtk menyamakan dengan resolusi deret waktu
    locust.runners.WORKER_REPORT_INTERVAL = 1.0
    # deret waktu per detik untuk grafik dan laporan tahap, disimpan sebagai JSON jadi: tiap titik di-encode sekali
    # saat dibuat, bukan di-encode ulang seluruhnya tiap detik (biaya yang tumbuh seiring durasi run)
    series: list[str] = []
    # multi-proses: hitungan throttle/login ada di memori tiap worker; dikirim ke master lewat laporan stats
    remote: dict[str, dict] = {}

    @events.report_to_master.add_listener
    def _send(client_id, data, **_):
        data["stress_live"] = {"throttle": {k: dict(v) for k, v in throttle.items()}, "auth": dict(auth) if auth else None}

    @events.worker_report.add_listener
    def _recv(client_id, data, **_):
        if "stress_live" in data:
            remote[client_id] = data["stress_live"]

    def merged_throttle() -> dict[str, dict]:
        out = {k: dict(v) for k, v in throttle.items()}
        for part in remote.values():
            for name, t in part["throttle"].items():
                cur = out.setdefault(name, {"throttled": 0, "ok": 0, "first_at": None, "retry_after": None})
                cur["throttled"] += t["throttled"]
                cur["ok"] += t["ok"]
                # perkiraan: jumlah sukses sebelum kuota pertama, dijumlah antar proses
                if t["first_at"] is not None:
                    cur["first_at"] = (cur["first_at"] or 0) + t["first_at"]
                cur["retry_after"] = cur["retry_after"] or t["retry_after"]
        return out

    def merged_auth() -> dict | None:
        if auth is None:
            return None
        out = dict(auth)
        for part in remote.values():
            for k, v in (part["auth"] or {}).items():
                out[k] = out.get(k, 0) + v
        return out

    def row(e, th_all) -> dict:
        if e.name == "Aggregated":
            th = {"throttled": sum(t["throttled"] for t in th_all.values()), "first_at": None, "retry_after": None}
        else:
            th = th_all.get(e.name) or _NO_THROTTLE
        return {"throttled": th["throttled"], "first_throttle_after": th["first_at"], "retry_after": th["retry_after"], **stats_row(e)}

    def write(env, final=False):
        if not LIVE_FILE:
            return
        st = env.stats
        th_all = merged_throttle()
        snap = {
            "ts": time.time(),
            "final": final,
            "users": getattr(env.runner, "user_count", 0),
            "state": getattr(env.runner, "state", ""),
            "total": row(st.total, th_all),
            "entries": [row(e, th_all) for e in sorted(st.entries.values(), key=lambda x: x.name)],
            "errors": [err.to_dict() for err in st.errors.values()][:30],
            "auth": merged_auth(),
            # nodes berupa set, tidak bisa di-JSON-kan
            "exceptions": [{"count": x["count"], "msg": x["msg"], "traceback": x["traceback"]}
                           for x in getattr(env.runner, "exceptions", {}).values()][:30],
        }
        tmp = LIVE_FILE + ".tmp"
        body = json.dumps(snap)
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(body[:-1] + ',"series":[' + ",".join(series) + "]}")
        os.replace(tmp, LIVE_FILE)

    @events.test_start.add_listener
    def _on_start(environment, **_):
        if isinstance(environment.runner, WorkerRunner):
            return  # hanya master/local yang merekam deret waktu dan menulis live.json
        def loop():
            t0 = time.time()
            while True:
                tot = environment.stats.total
                series.append(json.dumps({
                    "t": round(time.time() - t0, 1),
                    "users": getattr(environment.runner, "user_count", 0),
                    "rps": round(tot.current_rps, 2),
                    "fail": round(tot.current_fail_per_sec, 2),
                    "p50": tot.get_current_response_time_percentile(0.5) or 0,
                    "p95": tot.get_current_response_time_percentile(0.95) or 0,
                    "eps": _per_endpoint(environment.stats),
                }))
                del series[:-1500]
                write(environment)
                gevent.sleep(1)

        environment._live_greenlet = gevent.spawn(loop)

    @events.test_stop.add_listener
    def _on_stop(environment, **_):
        if isinstance(environment.runner, WorkerRunner):
            return
        g = getattr(environment, "_live_greenlet", None)
        if g:
            g.kill()
        write(environment, final=True)

    @events.quitting.add_listener
    def _on_quit(environment, **_):
        # multi-proses: laporan terakhir worker bisa tiba setelah test_stop di master, jadi tulis ulang di akhir
        if not isinstance(environment.runner, WorkerRunner):
            write(environment, final=True)
