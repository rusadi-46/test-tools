/* Halaman Ringkasan UAT: alur kerja, statistik, dan saran langkah berikutnya. */
"use strict";
window.uatHomeLoad = guard(async () => {
  const o = await uatFetch("/overview");
  const steps = [
    { icon: "ti-file-spreadsheet", t: "1. Impor script", d: "Unggah Excel UAT atau rekam lewat Recorder.", href: "#uat", done: o.cases > 0 },
    { icon: "ti-list-check", t: "2. Lengkapi step", d: o.cases ? `${o.todo} dari ${o.cases} case belum siap (step kosong / belum ada aksi).` : "Atur aksi, target, dan nilai tiap step.", href: "#uat-suites", done: o.cases > 0 && o.todo === 0 },
    { icon: "ti-player-play", t: "3. Jalankan", d: o.active_execution ? "Sedang berjalan — buka Live Execution." : "Pilih case atau suite lalu jalankan di Chrome.", href: o.active_execution ? "#uat-live" : "#uat-suites", done: o.executions > 0 },
    { icon: "ti-report", t: "4. Lihat laporan", d: "Bukti screenshot, ekspor PDF/Excel, bandingkan eksekusi.", href: "#uat-history", done: false },
  ];
  const next = steps.findIndex((s) => !s.done);
  $("uhFlow").innerHTML = steps.map((s, i) => `<li class="uat-flow-item${i === next ? " is-next" : ""}${s.done ? " is-done" : ""}">
    <a href="${s.href}"><i class="ti ${s.done ? "ti-circle-check" : s.icon}" aria-hidden="true"></i><strong>${s.t}</strong><span class="small text-muted">${esc(s.d)}</span></a></li>`).join("");
  const stat = (n, l) => `<div class="col-6 col-lg-3"><div class="card"><div class="card-body py-3"><div class="fs-3 fw-semibold">${n}</div><div class="small text-muted">${l}</div></div></div></div>`;
  $("uhStats").innerHTML = stat(o.projects, "Project") + stat(o.suites, "Test suite") + stat(`${o.ready}<span class="fs-6 text-muted"> / ${o.cases}</span>`, "Case siap dijalankan") + stat(o.baselines, "Baseline visual");
  const l = o.last, box = $("uhLast");
  box.hidden = !l;
  if (l) box.firstElementChild.innerHTML = `<h6 class="mb-2">Eksekusi terakhir · ${esc(l.suite)}</h6>
    <div class="d-flex flex-wrap gap-2 align-items-center">${Object.entries(l.counts).map(([k, v]) => `<span class="badge bg-label-secondary">${esc(k)} ${v}</span>`).join("")}
    <span class="small text-muted">Pass rate ${l.pass_rate ?? "–"}${l.pass_rate == null ? "" : "%"}</span>
    <a class="btn btn-sm btn-label-primary ms-auto" href="#uat-history" onclick="localStorage.setItem('uatOpenExec','${esc(l.id)}')">Buka laporan</a></div>`;
});
