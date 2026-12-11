"""Pemantau sumber daya mesin penghasil beban (load generator) selama run.

Penting untuk validitas hasil: bila CPU generator hampir penuh, angka latensi mencerminkan
generator yang kewalahan, bukan website yang diuji. Yang diukur di sini adalah mesin tempat
aplikasi ini berjalan, bukan server target.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import psutil

CPU_WARN = 85.0   # % CPU host: di atas ini hasil patut diragukan
MEM_WARN = 90.0   # % memori host
DISK_WARN = 90.0  # % disk terpakai
WRITE_EVERY = 5.0  # detik antar penulisan resources.json; snapshot penuh ditulis ulang, jadi jangan terlalu sering


def host_info(path: Path) -> dict:
    vm = psutil.virtual_memory()
    du = psutil.disk_usage(str(path))
    return {"cpu_count": psutil.cpu_count(logical=True), "mem_total_mb": round(vm.total / 1048576),
            "disk_total_gb": round(du.total / 1073741824, 1), "disk_path": str(path),
            "load_avg": [round(x, 2) for x in os.getloadavg()] if hasattr(os, "getloadavg") else None}


def _tree(pid: int | None) -> list[psutil.Process]:
    if not pid:
        return []
    try:
        p = psutil.Process(pid)
        return [p, *p.children(recursive=True)]
    except psutil.Error:
        return []


class ResourceMonitor:
    """Sampling tiap `interval` detik di thread latar. Hasil ditulis ke `out` secara berkala."""

    def __init__(self, out: Path, disk_path: Path, interval: float = 1.0):
        self.out, self.disk_path, self.interval = out, disk_path, interval
        self.series: list[dict] = []
        self.pid: int | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._procs: dict[int, psutil.Process] = {}
        self.t0 = time.time()

    def start(self) -> "ResourceMonitor":
        psutil.cpu_percent(None)  # sampel pertama dibuang
        self.t0 = time.time()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> dict:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        data = self.snapshot()
        self._write(data)
        return data

    def _proc_sample(self) -> tuple[float, float]:
        cpu = rss = 0.0
        alive = {}
        for p in _tree(self.pid):
            pr = self._procs.get(p.pid) or p
            alive[p.pid] = pr
            try:
                cpu += pr.cpu_percent(None)  # panggilan pertama 0, wajar
                rss += pr.memory_info().rss
            except psutil.Error:
                pass
        self._procs = alive
        return cpu, rss / 1048576

    def _loop(self) -> None:
        io0, net0, t_prev = psutil.disk_io_counters(), psutil.net_io_counters(), time.time()
        last_write = 0.0
        while not self._stop.wait(self.interval):
            now = time.time()
            dt = max(now - t_prev, 1e-6)
            io, net = psutil.disk_io_counters(), psutil.net_io_counters()
            vm, du = psutil.virtual_memory(), psutil.disk_usage(str(self.disk_path))
            pcpu, prss = self._proc_sample()
            self.series.append({
                "t": round(now - self.t0, 1),
                "cpu": psutil.cpu_percent(None),
                "mem": vm.percent, "mem_used_mb": round((vm.total - vm.available) / 1048576),
                "disk": du.percent,
                "disk_read_mbs": round((io.read_bytes - io0.read_bytes) / dt / 1048576, 2) if io and io0 else 0,
                "disk_write_mbs": round((io.write_bytes - io0.write_bytes) / dt / 1048576, 2) if io and io0 else 0,
                "net_tx_kbs": round((net.bytes_sent - net0.bytes_sent) / dt / 1024, 1),
                "net_rx_kbs": round((net.bytes_recv - net0.bytes_recv) / dt / 1024, 1),
                "proc_cpu": round(pcpu, 1), "proc_mem_mb": round(prss, 1),
            })
            io0, net0, t_prev = io, net, now
            if now - last_write >= WRITE_EVERY:
                self._write(self.snapshot())
                last_write = now

    def snapshot(self) -> dict:
        return {"info": host_info(self.disk_path), "series": list(self.series), **summarize(self.series)}

    def _write(self, data: dict) -> None:
        tmp = self.out.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self.out)


def summarize(series: list[dict]) -> dict:
    """Ringkasan avg/max per metrik dan peringatan validitas."""
    if not series:
        return {"summary": {}, "warnings": []}

    def agg(k):
        v = [s[k] for s in series]
        return {"avg": round(sum(v) / len(v), 1), "max": round(max(v), 1)}

    keys = ["cpu", "mem", "mem_used_mb", "disk", "disk_read_mbs", "disk_write_mbs", "net_tx_kbs", "net_rx_kbs", "proc_cpu", "proc_mem_mb"]
    s = {k: agg(k) for k in keys}
    s["samples"] = len(series)
    w = []
    if s["cpu"]["max"] >= CPU_WARN:
        n = sum(1 for x in series if x["cpu"] >= CPU_WARN)
        w.append(f"CPU mesin penguji mencapai {s['cpu']['max']}% ({n} dtk di atas {CPU_WARN:.0f}%). "
                 "Latensi bisa mencerminkan generator yang kewalahan; kurangi user atau jalankan Locust terdistribusi.")
    if s["mem"]["max"] >= MEM_WARN:
        w.append(f"Memori mesin penguji mencapai {s['mem']['max']}% (batas aman {MEM_WARN:.0f}%).")
    if s["disk"]["max"] >= DISK_WARN:
        w.append(f"Disk mesin penguji terpakai {s['disk']['max']}% (batas aman {DISK_WARN:.0f}%).")
    return {"summary": s, "warnings": w}
