/* Riwayat execution, detail + laporan, dan perbandingan. */
const uh = { list: [], picked: [], detail: null };
const UH_BADGE = { PASSED: "success", FAILED: "danger", SKIPPED: "warning", CANCELLED: "secondary", PENDING: "secondary",
  finished: "success", stopped: "warning", failed: "danger", running: "primary" };
const uhBadge = (s) => `<span class="badge bg-label-${UH_BADGE[s] || "secondary"}">${esc(s)}</span>`;
const uhShow = (view) => { for (const v of ["uhList", "uhDetail", "uhCompare"]) $(v).hidden = v !== view; };

async function uhDownload(path, filename) {
  const url = await uatBlob(path);
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
}

const uhLoadList = guard(async () => {
  uh.list = await uatFetch("/executions?limit=50"); uh.picked = [];
  $("uhRows").innerHTML = uh.list.map((e) => {
    const c = e.counts, ran = (c.PASSED || 0) + (c.FAILED || 0);
    return `<tr><td class="hist-check"><input type="checkbox" class="form-check-input" data-uh-pick="${esc(e.id)}" aria-label="Pilih untuk dibandingkan"></td>
      <td><div class="fw-medium">${esc(e.suite)}</div><div class="small text-muted">${esc(e.project)}</div></td><td>${uhBadge(e.status)}</td>
      <td><span class="badge bg-label-success">${c.PASSED || 0}</span> <span class="badge bg-label-danger">${c.FAILED || 0}</span> <span class="badge bg-label-warning">${c.SKIPPED || 0}</span>
        ${ran ? `<span class="small text-muted ms-1">${Math.round((c.PASSED || 0) / ran * 100)}%</span>` : ""}</td>
      <td class="d-none d-md-table-cell small">${esc(new Date(e.started_at).toLocaleString("id-ID"))}</td>
      <td><button class="btn btn-label-primary btn-sm" data-uh-open="${esc(e.id)}" type="button">Detail</button></td></tr>`;
  }).join("") || '<tr><td colspan="6" class="text-muted">Belum ada execution.</td></tr>';
  uhPickUpdate();
});
function uhPickUpdate() {
  $("uhCompareN").textContent = `(${uh.picked.length}/2)`; $("uhCompareBtn").disabled = uh.picked.length !== 2;
}

const uhOpen = guard(async (id) => {
  const d = uh.detail = await uatFetch(`/executions/${id}/detail`);
  const s = d.summary, cell = (l, v, cls = "") => `<div class="lv-c ${cls}"><span>${l}</span><b>${v}</b></div>`;
  $("uhSummary").innerHTML = `<div class="mb-2"><h5 class="mb-1">${esc(d.suite)} ${uhBadge(d.status)}</h5>
    <div class="small text-muted" style="overflow-wrap:anywhere">${esc(d.project)} · ${esc(d.base_url || "(tanpa URL dasar)")} · ID <span class="mono">${esc(d.id)}</span><br>
    Mulai ${esc(new Date(d.started_at).toLocaleString("id-ID"))} · Durasi ${esc(s.duration_label)} · ${d.headed ? "headed" : "headless"}</div></div>
    <div class="uh-sum">${cell("Total", s.total)}${cell("Passed", s.passed, "is-pass")}${cell("Failed", s.failed, "is-fail")}${cell("Skipped", s.skipped)}${cell("Cancelled", s.cancelled)}${cell("Pass rate", s.pass_rate_label)}</div>
    <div class="form-text">Pass rate = Passed ÷ (Passed + Failed); Skipped dan Cancelled tidak dihitung.</div>
    ${uhHasFrames(d) ? `<button type="button" class="btn btn-label-primary btn-sm mt-2" data-uh-play=""><i class="ti ti-player-play me-1" aria-hidden="true"></i>Putar alur execution</button>` : ""}`;
  $("uhFilter").value = ""; uhRenderCases(); uhShow("uhDetail");
});
function uhRenderCases() {
  const f = $("uhFilter").value, d = uh.detail;
  $("uhCases").innerHTML = d.cases.filter((c) => !f || c.status === f).map((c) => `<details class="uh-case"${c.status === "FAILED" ? " open" : ""}>
    <summary>${uhBadge(c.status)}<span class="mono">${esc(c.code)}</span><span class="uh-name">${esc(c.name)}</span><span class="small text-muted">${esc(c.duration_label)}</span></summary>
    <div class="uh-body">${c.video ? `<button type="button" class="btn btn-label-primary btn-sm mb-2 me-1" data-uh-video="${esc(c.video)}"><i class="ti ti-video me-1" aria-hidden="true"></i>Video case ini</button>` : ""}${c.steps.some((s) => s.frame) ? `<button type="button" class="btn btn-label-primary btn-sm mb-2" data-uh-play="${esc(c.case_id)}"><i class="ti ti-player-play me-1" aria-hidden="true"></i>Putar alur case ini</button>` : ""}${c.expected ? `<div><b>Diharapkan:</b> ${esc(c.expected)}</div>` : ""}<div class="${c.status === "FAILED" ? "text-danger" : ""}"><b>Aktual:</b> ${esc(c.actual)}</div>
      <div class="table-responsive mt-2"><table class="table table-sm mb-0"><thead><tr><th>#</th><th>Aksi</th><th>Status</th><th>Durasi</th><th>Pesan</th></tr></thead><tbody>
      ${c.steps.map((s) => `<tr><td>${s.position}</td><td>${esc(s.action || s.description || "(belum ada aksi)")}${s.target ? ` <span class="mono">${esc(s.target)}</span>` : ""}${s.value ? ` = ${esc(s.value)}` : ""}</td>
        <td>${uhBadge(s.status)}</td><td>${s.duration_ms} ms</td><td><span class="text-danger">${esc(s.error)}</span>${s.note ? `<span class="text-muted small">${esc(s.note)}</span>` : ""}
          ${s.images.filter((i) => i.kind === "screenshot").map((i) => ` <button type="button" class="btn btn-link btn-sm p-0" data-uh-shot="${esc(i.path)}">screenshot</button>`).join("")}
          ${s.images.some((i) => i.kind === "visual_actual") ? ` <button type="button" class="btn btn-label-warning btn-sm py-0" data-uh-vis="${esc(s.step_id)}"><i class="ti ti-photo-compare me-1" aria-hidden="true"></i>Bandingkan visual</button>` : ""}</td></tr>
        <tr class="uh-vis-row" data-vis-for="${esc(s.step_id)}" hidden><td colspan="5"></td></tr>`).join("")}
      </tbody></table></div>
      ${c.console ? `<div class="small text-muted mt-2">Error console</div><pre class="result">${esc(c.console)}</pre>` : ""}${c.network ? `<div class="small text-muted mt-2">Jaringan / HTTP</div><pre class="result">${esc(c.network)}</pre>` : ""}
    </div></details>`).join("") || '<span class="text-muted small">Tidak ada test case untuk filter ini.</span>';
}

/* Panel visual regression: baseline | actual | diff, dengan tombol menyetujui actual sebagai baseline baru. */
const uhVisual = guard(async (stepId) => {
  const row = document.querySelector(`[data-vis-for="${CSS.escape(stepId)}"]`), cell = row.firstElementChild;
  if (!row.hidden) { row.hidden = true; return; }
  const step = uh.detail.cases.flatMap((c) => c.steps).find((x) => x.step_id === stepId);
  const actual = step.images.find((i) => i.kind === "visual_actual"), diff = step.images.find((i) => i.kind === "visual_diff"), name = actual.note;
  row.hidden = false; cell.innerHTML = '<span class="text-muted small">Memuat gambar…</span>';
  const load = async (path) => { try { return await uatBlob(path); } catch { return null; } };
  const [base, act, dif] = await Promise.all([load(`/baselines/${uh.detail.project_id}/${encodeURIComponent(name)}/image`),
    load(`/executions/${uh.detail.id}/files/${actual.path}`), diff ? load(`/executions/${uh.detail.id}/files/${diff.path}`) : null]);
  const fig = (label, url, empty) => `<figure class="uh-fig"><figcaption>${label}</figcaption>${url ? `<a class="uat-zoom" href="${url}" data-title="${label}: ${esc(name)}" target="_blank" rel="noopener"><img alt="${label}: ${esc(name)}" src="${url}"></a>` : `<div class="uh-fig-empty">${empty}</div>`}</figure>`;
  cell.innerHTML = `<div class="d-flex flex-wrap align-items-center gap-2 mb-2"><b>Baseline “${esc(name)}”</b>
      <button type="button" class="btn btn-primary btn-sm ms-auto" data-uh-approve="${esc(stepId)}"><i class="ti ti-check me-1" aria-hidden="true"></i>Jadikan baseline baru</button></div>
    <div class="uh-figs">${fig("Baseline", base, "Baseline tidak ada")}${fig("Actual", act, "Gambar tidak ditemukan")}${fig("Selisih", dif, "Tidak ada diff (ukuran berbeda)")}</div>
    <div class="form-text">Setujui hanya jika perubahan tampilan memang disengaja. Run berikutnya akan dibandingkan dengan gambar “Actual”.</div>`;
});
const uhApprove = guard(async (stepId, btn) => {
  const step = uh.detail.cases.flatMap((c) => c.steps).find((x) => x.step_id === stepId), name = step.images.find((i) => i.kind === "visual_actual").note;
  if (!confirm(`Ganti baseline “${name}” dengan gambar Actual dari execution ini? Baseline lama tidak bisa dikembalikan.`)) return;
  btn.disabled = true;
  try {
    await uatFetch(`/executions/${uh.detail.id}/steps/${stepId}/approve-baseline`, { method: "POST" });
    toast(`Baseline “${name}” diperbarui`, "success");
    btn.innerHTML = '<i class="ti ti-circle-check me-1" aria-hidden="true"></i>Disetujui';
  } catch (e) { btn.disabled = false; throw e; }
});

const uhCompare = guard(async () => {
  const [a, b] = uh.picked.map((id) => uh.list.find((e) => e.id === id)).sort((x, y) => x.started_at.localeCompare(y.started_at));
  const d = await uatFetch(`/compare?a=${a.id}&b=${b.id}`);
  const LBL = { regression: ["danger", "regresi"], fixed: ["success", "membaik"], changed: ["warning", "berubah"], same: ["secondary", "sama"], only_a: ["secondary", "hanya di lama"], only_b: ["secondary", "hanya di baru"] };
  $("uhCmpHead").textContent = `Lama: ${new Date(a.started_at).toLocaleString("id-ID")} → Baru: ${new Date(b.started_at).toLocaleString("id-ID")}`;
  $("uhCmpSum").innerHTML = Object.entries(d.summary).filter(([, n]) => n).map(([k, n]) => `<span class="badge bg-label-${LBL[k][0]}">${LBL[k][1]}: ${n}</span>`).join("");
  const order = { regression: 0, fixed: 1, changed: 2, only_a: 3, only_b: 3, same: 4 };
  $("uhCmpRows").innerHTML = d.rows.sort((x, y) => order[x.change] - order[y.change]).map((r) => `<tr><td class="mono">${esc(r.code)}</td><td>${esc(r.name)}</td>
    <td>${r.a ? uhBadge(r.a) : "-"}</td><td>${r.b ? uhBadge(r.b) : "-"}</td><td><span class="badge bg-label-${LBL[r.change][0]}">${LBL[r.change][1]}</span></td></tr>`).join("");
  uhShow("uhCompare");
});

$("uhRows").addEventListener("click", (ev) => { const b = ev.target.closest("[data-uh-open]"); if (b) uhOpen(b.dataset.uhOpen); });
$("uhRows").addEventListener("change", (ev) => {
  const c = ev.target.closest("[data-uh-pick]"); if (!c) return;
  const id = c.dataset.uhPick;
  uh.picked = c.checked ? [...uh.picked, id] : uh.picked.filter((x) => x !== id);
  if (uh.picked.length > 2) { const drop = uh.picked.shift(); document.querySelector(`[data-uh-pick="${CSS.escape(drop)}"]`).checked = false; }
  uhPickUpdate();
});
$("uhCompareBtn").addEventListener("click", uhCompare);
$("uhRefresh").addEventListener("click", uhLoadList);
$("uhFilter").addEventListener("change", uhRenderCases);
document.querySelectorAll("[data-uh-back]").forEach((b) => b.addEventListener("click", () => uhShow("uhList")));
$("uhExports").addEventListener("click", guard(async (ev) => {
  const b = ev.target.closest("[data-uh-export]"); if (!b) return;
  b.disabled = true;
  try { await uhDownload(`/executions/${uh.detail.id}/report?format=${b.dataset.uhExport}`, `uat-${uh.detail.id.slice(0, 8)}.${b.dataset.uhExport}`); }
  finally { b.disabled = false; }
}));
$("uhCases").addEventListener("click", (ev) => {
  const v = ev.target.closest("[data-uh-vis]"); if (v) uhVisual(v.dataset.uhVis);
  const a = ev.target.closest("[data-uh-approve]"); if (a) uhApprove(a.dataset.uhApprove, a);
});
$("uhCases").addEventListener("click", guard(async (ev) => {
  const b = ev.target.closest("[data-uh-shot]"); if (!b) return;
  const url = await uatBlob(`/executions/${uh.detail.id}/files/${b.dataset.uhShot}`);
  try { await uatOpenImage(url, `Screenshot · ${uh.detail.suite}`); } finally { URL.revokeObjectURL(url); }
}));
window.uatHistoryLoad = async () => {
  await uhLoadList();
  const open = localStorage.getItem("uatOpenExec");
  if (open) { localStorage.removeItem("uatOpenExec"); uhOpen(open); } else uhShow("uhList");
};

/* ---------- putar ulang alur dari frame yang tersimpan ---------- */
const uhHasFrames = (d) => d.cases.some((c) => c.steps.some((s) => s.frame));
function uhFrameSource(d, caseId) {
  const cache = new Map();
  const list = () => d.cases.filter((c) => !caseId || c.case_id === caseId).flatMap((c) => c.steps.filter((s) => s.frame).map((s) => ({
    c: { id: c.case_id, code: c.code },
    s: { id: s.step_id, order: s.position, action: s.action, target: s.target, value: s.value, status: s.status, error: s.error, durMs: s.duration_ms,
      frame: s.frame.path, pageUrl: s.frame.url, title: s.frame.title } })));
  return { list, title: () => `Alur: ${d.suite}`, live: () => false,
    url: (path) => { if (!cache.has(path)) cache.set(path, uatBlob(`/executions/${d.id}/files/${path}`)); return cache.get(path); },
    dispose: () => { cache.forEach((p) => p.then((u) => URL.revokeObjectURL(u)).catch(() => {})); cache.clear(); } };
}
document.addEventListener("click", guard(async (ev) => {
  const v = ev.target.closest("[data-uh-video]");
  if (v && uh.detail) { const url = await uatBlob(`/executions/${uh.detail.id}/files/${v.dataset.uhVideo}`); try { await uatOpenVideo(url, `Video · ${uh.detail.suite}`); } finally { URL.revokeObjectURL(url); } return; }
  const b = ev.target.closest("[data-uh-play]"); if (!b || !uh.detail) return;
  if (!lbPlay(0, { src: uhFrameSource(uh.detail, b.dataset.uhPlay) })) throw new Error("tidak ada frame tersimpan untuk execution ini");
}));
