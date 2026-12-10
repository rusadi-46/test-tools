/* Halaman Impor UAT: unggah Excel, pratinjau per sheet, mapping kolom, simpan ke database. */
const uat = { id: null, name: "", sheets: [], dirty: {} };
const UAT_FIELDS = { id: "ID", name: "Nama", expected: "Hasil diharapkan", action: "Aksi", target: "Target", value: "Nilai",
  description: "Deskripsi / langkah", section: "Halaman", feature: "Fitur", type: "Tipe", no: "No" };
const KIND = { structured: ["success", "terstruktur"], manual: ["info", "manual"], unrecognized: ["secondary", "tidak dikenali"] };

async function uatFetch(path, opts = {}) {
  const headers = { "X-API-Token": $("token").value || localStorage.getItem("token") || "" };
  if (opts.json) { headers["Content-Type"] = "application/json"; opts = { ...opts, body: JSON.stringify(opts.json) }; }
  const res = await fetch("/api/uat" + path, { method: opts.method, headers, body: opts.body });
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : await res.text();
  if (!res.ok) {
    const d = data?.detail;
    const msg = typeof d === "object" && d ? `${d.message}: ${(d.errors || []).slice(0, 5).map((e) => typeof e === "string" ? e : `${e.sheet} baris ${e.row}: ${e.message}`).join("; ")}` : d || data || res.statusText;
    throw new Error(msg);
  }
  return data;
}

function uatMapping() {
  const m = {};
  for (const name of Object.keys(uat.dirty)) {
    const box = document.querySelector(`[data-uat-sheet="${CSS.escape(name)}"]`); if (!box) continue;
    const columns = {};
    box.querySelectorAll("select[data-field]").forEach((sel) => { columns[sel.dataset.field] = sel.value ? Number(sel.value) : null; });
    m[name] = { header_row: Number(box.querySelector("[data-hdr]").value) || null, columns };
  }
  return m;
}
const uatChecked = () => [...document.querySelectorAll("#uatSheets .uat-pick:checked")].map((c) => c.dataset.name);

function uatSampleTable(sh) {
  if (!sh.sample_cases.length) return "";
  const rows = sh.sample_cases.map((c) => {
    const st = c.steps.map((s) => s.action ? `${s.action}${s.target ? " [" + s.target + "]" : ""}${s.value ? " = " + s.value : ""}` : s.description).join(" → ");
    return `<tr><td class="mono">${esc(c.code)}</td><td><div class="uat-cell">${esc(c.name)}</div></td><td><div class="uat-cell">${esc(st)}</div></td><td><div class="uat-cell">${esc(c.expected)}</div></td></tr>`;
  }).join("");
  return `<div class="table-responsive mt-2"><table class="table table-sm mb-0"><thead><tr><th>Kode</th><th>Nama</th><th>Langkah</th><th>Expected</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="text-muted small mt-1">Menampilkan ${sh.sample_cases.length} dari ${sh.case_count} test case.</div>`;
}

function uatSheetCard(sh) {
  const [color, label] = KIND[sh.kind];
  const opts = (cur) => '<option value="">(tidak dipakai)</option>' + sh.available_columns.map((c) => `<option value="${c.index}"${c.index === cur ? " selected" : ""}>${c.index}. ${esc(c.header.slice(0, 40))}</option>`).join("");
  const map = Object.entries(UAT_FIELDS).map(([f, t]) => `<div><label class="form-label mb-1">${t}</label><select class="form-select form-select-sm" data-field="${f}">${opts(sh.columns[f]?.index)}</select></div>`).join("");
  const issues = sh.issues.map((i) => `<li class="text-${i.level === "error" ? "danger" : i.level === "warning" ? "warning" : "muted"}"><i class="ti ti-${i.level === "info" ? "info-circle" : "alert-triangle"} me-1" aria-hidden="true"></i>${i.row ? `Baris ${i.row}: ` : ""}${esc(i.message)}</li>`).join("");
  const stats = sh.case_count ? `<span class="badge bg-label-primary">${sh.case_count} case</span><span class="badge bg-label-primary">${sh.step_count} step</span>` + (sh.unimplemented_steps ? `<span class="badge bg-label-warning" title="Belum punya aksi yang bisa dieksekusi">${sh.unimplemented_steps} belum diimplementasi</span>` : "") : "";
  return `<div class="uat-sheet${sh.selected ? "" : " is-off"}" data-uat-sheet="${esc(sh.name)}">
    <div class="uat-sheet-head">
      <input type="checkbox" class="form-check-input uat-pick m-0" data-name="${esc(sh.name)}" aria-label="Impor sheet ${esc(sh.name)}"${sh.selected ? " checked" : ""}${sh.case_count ? "" : " disabled"}>
      <span class="uat-name">${esc(sh.name)}</span><span class="badge bg-label-${color}">${label}</span>${stats}
    </div>
    <div class="uat-sheet-body">
      <details><summary class="small text-muted" style="cursor:pointer">Mapping kolom${sh.header_row ? ` (header baris ${sh.header_row})` : ""}</summary>
        <div class="mt-2"><label class="form-label mb-1">Baris header</label><input type="number" min="1" class="form-control form-control-sm mb-2" style="max-width:8rem" data-hdr value="${sh.header_row || ""}"></div>
        <div class="uat-map">${map}</div></details>
      ${issues ? `<ul class="uat-issues">${issues}</ul>` : ""}${uatSampleTable(sh)}
    </div></div>`;
}

function uatRender(sheets) {
  uat.sheets = sheets;
  const cases = sheets.filter((s) => s.selected).reduce((n, s) => n + s.case_count, 0);
  const errs = sheets.filter((s) => s.selected).reduce((n, s) => n + s.issues.filter((i) => i.level === "error").length, 0);
  $("uatSummary").textContent = `${uat.name} · ${sheets.length} sheet, ${cases} test case terpilih` + (errs ? ` · ${errs} error format` : "");
  $("uatSheets").innerHTML = sheets.map(uatSheetCard).join("");
  $("uatPreview").hidden = false;
}

const uatUpload = guard(async () => {
  const f = $("uatFile").files[0];
  if (!f) throw new Error("pilih file .xlsx dulu");
  if (!/\.xlsx$/i.test(f.name)) throw new Error("hanya file .xlsx");
  const r = await uatFetch(`/imports?filename=${encodeURIComponent(f.name)}`, { method: "POST", body: f });
  uat.id = r.upload_id; uat.name = r.filename; uat.dirty = {};
  $("uatProject").value = $("uatProject").value || f.name.replace(/\.xlsx$/i, "");
  uatRender(r.sheets);
});
const uatRepreview = guard(async () => {
  const r = await uatFetch(`/imports/${uat.id}/preview`, { method: "POST", json: { mapping: uatMapping(), sheets: uatChecked() } });
  uatRender(r.sheets);
});
const uatCommit = guard(async () => {
  const project_name = $("uatProject").value.trim();
  if (!project_name) throw new Error("isi nama project");
  const sheets = uatChecked();
  if (!sheets.length) throw new Error("pilih minimal satu sheet");
  const r = await uatFetch(`/imports/${uat.id}/commit?filename=${encodeURIComponent(uat.name)}`, { method: "POST", json: { project_name, base_url: $("uatBaseUrl").value.trim(), mapping: uatMapping(), sheets } });
  toast(`Tersimpan: ${r.cases} test case, ${r.steps} step`, "success");
  $("uatPreview").hidden = true; uat.id = null;
  await uatProjects();
});
/* Tabel project gaya Vuexy: baris project + child row per suite. Status buka/tutup disimpan di localStorage;
   tanpa catatan, hanya project tunggal yang terbuka. */
const uatOpenSet = () => { try { return new Set(JSON.parse(localStorage.getItem("uatProjOpen") || "null") || []); } catch { return new Set(); } };
const uatSaveOpen = () => localStorage.setItem("uatProjOpen", JSON.stringify([...document.querySelectorAll("#uatProjects tr.uat-prow.is-open")].map((r) => r.dataset.id)));
const AV_COLORS = ["primary", "success", "info", "warning"];
const uatInitials = (name) => (name.match(/[A-Za-z0-9]+/g) || ["?"]).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
function uatSetOpen(row, on) {
  row.classList.toggle("is-open", on);
  const tg = row.querySelector("[data-toggle]");
  tg.setAttribute("aria-expanded", on);
  tg.firstElementChild.className = `ti ti-chevron-${on ? "up" : "down"}`;
  document.querySelectorAll(`#uatProjects tr.uat-crow[data-p="${CSS.escape(row.dataset.id)}"]`).forEach((r) => { r.hidden = !on; });
}
const uatProjects = guard(async () => {
  const ps = await uatFetch("/projects");
  $("uatProjCount").textContent = ps.length;
  $("uatProjTools").hidden = ps.length < 2;
  const saved = localStorage.getItem("uatProjOpen") !== null, open = uatOpenSet();
  const netBadges = (n) => (n?.proxy?.server ? '<span class="badge bg-label-info"><i class="ti ti-route me-1" aria-hidden="true"></i>proxy</span>' : "")
    + (n?.cookies?.length ? `<span class="badge bg-label-info"><i class="ti ti-cookie me-1" aria-hidden="true"></i>${n.cookies.length} cookie</span>` : "");
  const del = (attr, id, name, label) => `<button type="button" class="btn btn-sm btn-label-danger" ${attr}="${esc(id)}" data-name="${esc(name)}" aria-label="Hapus ${label} ${esc(name)}" title="Hapus ${label}"><i class="ti ti-trash" aria-hidden="true"></i></button>`;
  const rows = ps.map((p, n) => {
    const isOpen = saved ? open.has(p.id) : ps.length === 1;
    const cases = p.suites.reduce((a, s) => a + s.cases, 0), net = netBadges(p.network);
    const proj = `<tr class="uat-prow${isOpen ? " is-open" : ""}" data-id="${esc(p.id)}">
      <td class="uat-c-tg"><button type="button" class="btn btn-sm btn-label-primary" data-toggle aria-expanded="${isOpen}" aria-label="Tampilkan suite ${esc(p.name)}" title="Tampilkan suite"><i class="ti ti-chevron-${isOpen ? "up" : "down"}" aria-hidden="true"></i></button></td>
      <td><div class="d-flex flex-nowrap align-items-center gap-3"><span class="uat-av bg-label-${AV_COLORS[n % AV_COLORS.length]}" aria-hidden="true">${esc(uatInitials(p.name))}</span>
        <div class="min-w-0"><div class="fw-medium text-heading text-break">${esc(p.name)}</div>
          <div class="small text-muted text-break">${p.base_url ? esc(p.base_url) : "tanpa URL dasar"}</div>
          <div class="d-sm-none small text-muted mt-1">${p.suites.length} suite${net ? ` · ${net}` : ""}</div></div></div></td>
      <td class="text-end d-none d-sm-table-cell"><span class="badge bg-label-secondary">${p.suites.length}</span></td>
      <td class="text-end"><span class="badge bg-label-primary">${cases}</span></td>
      <td class="d-none d-md-table-cell"><div class="d-flex flex-wrap gap-1">${net || '<span class="text-muted">–</span>'}</div></td>
      <td class="text-end">${del("data-del-project", p.id, p.name, "project")}</td></tr>`;
    const kids = p.suites.length ? p.suites.map((s) => `<tr class="uat-crow" data-p="${esc(p.id)}"${isOpen ? "" : " hidden"}>
      <td></td><td><div class="d-flex flex-nowrap align-items-center gap-2 ps-1"><i class="ti ti-corner-down-right text-muted" aria-hidden="true"></i><i class="ti ti-table uat-ico" aria-hidden="true"></i><span class="text-break">${esc(s.name)}</span></div></td>
      <td class="d-none d-sm-table-cell"></td><td class="text-end">${s.cases}</td><td class="d-none d-md-table-cell"></td>
      <td class="text-end">${del("data-del-suite", s.id, s.name, "suite")}</td></tr>`).join("")
      : `<tr class="uat-crow" data-p="${esc(p.id)}"${isOpen ? "" : " hidden"}><td></td><td colspan="5" class="text-muted small">Belum ada suite.</td></tr>`;
    return proj + kids;
  }).join("");
  $("uatProjects").innerHTML = ps.length ? `<div class="table-responsive"><table class="table table-hover uat-ptable mb-0">
    <thead class="table-light"><tr><th class="uat-c-tg"><span class="visually-hidden">Buka</span></th><th>Project</th><th class="text-end d-none d-sm-table-cell">Suite</th><th class="text-end">Case</th><th class="d-none d-md-table-cell">Info</th><th class="text-end">Aksi</th></tr></thead>
    <tbody class="table-border-bottom-0">${rows}</tbody></table></div>`
    : '<div class="empty-state w-100"><i class="ti ti-folder-off d-block fs-1 mb-1" aria-hidden="true"></i>Belum ada project. Impor file Excel di atas.</div>';
});
const uatSetAll = (on) => { document.querySelectorAll("#uatProjects tr.uat-prow").forEach((r) => uatSetOpen(r, on)); uatSaveOpen(); };
$("uatProjOpenAll").addEventListener("click", () => uatSetAll(true));
$("uatProjCloseAll").addEventListener("click", () => uatSetAll(false));
$("uatProjects").addEventListener("click", guard(async (ev) => {
  const bp = ev.target.closest("[data-del-project]"), bs = ev.target.closest("[data-del-suite]");
  if (!bp && !bs) {  // klik pada baris project (selain tombol) membuka/menutup suite-nya
    const row = ev.target.closest("tr.uat-prow");
    if (row) { uatSetOpen(row, !row.classList.contains("is-open")); uatSaveOpen(); }
    return;
  }
  const msg = bp ? `Hapus project "${bp.dataset.name}" beserta semua suite, test case, riwayat run, bukti, dan baseline-nya? Tidak bisa dikembalikan.`
    : `Hapus suite "${bs.dataset.name}" beserta test case, riwayat run, dan buktinya? Tidak bisa dikembalikan.`;
  if (!confirm(msg)) return;
  const r = await uatFetch(bp ? `/projects/${bp.dataset.delProject}` : `/suites/${bs.dataset.delSuite}`, { method: "DELETE" });
  toast(`Terhapus${r.executions ? ` (termasuk ${r.executions} riwayat run)` : ""}`, "success");
  await uatProjects();
}));

/* Zona unggah: nama file tampil, tombol aktif hanya bila ada file, dan bisa drag & drop. */
function uatPicked() {
  const f = $("uatFile").files[0];
  $("uatFileName").textContent = f ? f.name : "Pilih file .xlsx atau seret ke sini";
  $("uatFileHint").textContent = f ? `${(f.size / 1024 / 1024).toFixed(2)} MB · klik untuk mengganti` : "Maksimal 20 MB";
  $("uatDrop").classList.toggle("has-file", !!f); $("uatUpload").disabled = !f;
}
$("uatFile").addEventListener("change", uatPicked);
["dragenter", "dragover"].forEach((t) => $("uatDrop").addEventListener(t, (ev) => { ev.preventDefault(); $("uatDrop").classList.add("is-over"); }));
["dragleave", "drop"].forEach((t) => $("uatDrop").addEventListener(t, (ev) => { ev.preventDefault(); $("uatDrop").classList.remove("is-over"); }));
$("uatDrop").addEventListener("drop", (ev) => { if (ev.dataTransfer.files.length) { $("uatFile").files = ev.dataTransfer.files; uatPicked(); } });
const uatPickAll = (on) => document.querySelectorAll("#uatSheets .uat-pick:not(:disabled)").forEach((c) => { c.checked = on; c.closest(".uat-sheet").classList.toggle("is-off", !on); });
$("uatPickAll").addEventListener("click", () => uatPickAll(true));
$("uatPickNone").addEventListener("click", () => uatPickAll(false));
$("uatUpload").addEventListener("click", uatUpload);
$("uatRepreview").addEventListener("click", uatRepreview);
$("uatCommit").addEventListener("click", uatCommit);
$("uatSheets").addEventListener("change", (ev) => {
  const box = ev.target.closest("[data-uat-sheet]"); if (!box) return;
  if (ev.target.matches("select, [data-hdr]")) uat.dirty[box.dataset.uatSheet] = true;
  if (ev.target.matches(".uat-pick")) box.classList.toggle("is-off", !ev.target.checked);
});
window.uatLoad = () => uatProjects();

/* ---------- Test Suites + editor step ---------- */
const us = { projects: [], actions: [], suite: null, caseId: null, steps: [], shown: [], flows: [], dirty: false };
/* ---------- Flow Builder: flow = urutan step bernama yang disalin ke case ---------- */
const flowBarHtml = (owner) => `<div class="uat-flowbar" data-flowbar="${owner}"><select class="form-select form-select-sm" data-flow-sel aria-label="Flow tersimpan"></select>
  <button class="btn btn-label-secondary btn-sm" data-flow-insert type="button"><i class="ti ti-arrow-bar-to-down me-1" aria-hidden="true"></i>Sisipkan</button>
  <button class="btn btn-label-secondary btn-sm" data-flow-save type="button"><i class="ti ti-bookmark-plus me-1" aria-hidden="true"></i>Simpan sebagai flow</button>
  <button class="btn btn-label-danger btn-sm" data-flow-del type="button" aria-label="Hapus flow terpilih"><i class="ti ti-trash" aria-hidden="true"></i></button></div>`;
function flowFill() {
  const opts = '<option value="">Flow tersimpan…</option>' + us.flows.map((f) => `<option value="${esc(f.id)}">${esc(f.name)} (${f.steps.length})</option>`).join("");
  document.querySelectorAll("[data-flow-sel]").forEach((sel) => { const cur = sel.value; sel.innerHTML = opts; sel.value = cur; });
}
const FLOW_OWNERS = {};  // owner -> {get, set}; diisi halaman yang memakai flow bar
async function flowsLoad() { us.flows = await uatFetch("/flows"); flowFill(); }
document.addEventListener("click", guard(async (ev) => {
  const bar = ev.target.closest("[data-flowbar]"); if (!bar) return;
  const owner = FLOW_OWNERS[bar.dataset.flowbar], sel = bar.querySelector("[data-flow-sel]");
  if (ev.target.closest("[data-flow-insert]")) {
    const f = us.flows.find((x) => x.id === sel.value); if (!f) throw new Error("pilih flow dulu");
    owner.set([...owner.get(), ...f.steps.map((s) => ({ ...s }))]);
  } else if (ev.target.closest("[data-flow-save]")) {
    const steps = owner.get(); if (!steps.length) throw new Error("belum ada step untuk disimpan");
    const name = (prompt("Nama flow (nama yang sama menimpa flow lama):") || "").trim(); if (!name) return;
    await uatFetch("/flows", { method: "POST", json: { name, steps } }); await flowsLoad(); toast("Flow tersimpan", "success");
  } else if (ev.target.closest("[data-flow-del]")) {
    const f = us.flows.find((x) => x.id === sel.value); if (!f) throw new Error("pilih flow dulu");
    if (!confirm(`Hapus flow "${f.name}"? Step yang sudah disisipkan ke case tidak terpengaruh.`)) return;
    await uatFetch(`/flows/${f.id}`, { method: "DELETE" }); await flowsLoad();
  }
}));
const US_LIMIT = 200;
const usReady = (c) => c.steps.length > 0 && c.steps.every((s) => s.implemented);

const usProject = () => us.projects.find((p) => p.id === $("uatProjectSel").value);
function usFillSuites(keepId) {
  const p = usProject(), sel = $("uatSuiteSel");
  sel.innerHTML = p?.suites.map((s) => `<option value="${esc(s.id)}">${esc(s.name)} (${s.cases})</option>`).join("") || '<option value="">Belum ada suite — impor Excel dulu</option>';
  if (keepId && [...sel.options].some((o) => o.value === keepId)) sel.value = keepId;
}
/* URL yang dipakai runner = URL dasar project. Ditampilkan mencolok; localhost diberi peringatan karena sering salah project. */
function usShowUrl() {
  const url = usProject()?.base_url || "", box = $("uatUrl");
  const local = /^https?:\/\/(localhost|127\.0\.0\.1)/i.test(url);
  box.className = "uat-url" + (!url ? " is-empty" : local ? " is-local" : "");
  box.innerHTML = url ? `<i class="ti ${local ? "ti-alert-triangle" : "ti-world"}" aria-hidden="true"></i><span class="text-break">${esc(url)}</span>${local ? '<span class="small ms-2">alamat lokal: pastikan memang ini yang diuji</span>' : ""}`
    : '<i class="ti ti-alert-circle" aria-hidden="true"></i><span>Project belum punya URL dasar; step dengan path relatif akan gagal.</span>';
}
/* Proxy & cookies per project. Cookie ditulis "nama=nilai" per baris; nilai boleh mengandung "=" (hanya "=" pertama yang memisah). */
function usShowNet() {
  const n = usProject()?.network || {}, px = n.proxy || {};
  $("netProxy").value = px.server || ""; $("netProxyUser").value = px.username || ""; $("netProxyPass").value = px.password || "";
  $("netCookies").value = (n.cookies || []).map((c) => `${c.name}=${c.value}`).join("\n");
}
$("netSave").addEventListener("click", guard(async () => {
  const p = usProject(); if (!p) throw new Error("pilih project dulu");
  const cookies = $("netCookies").value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
    const i = l.indexOf("="); if (i < 1) throw new Error(`baris cookie harus nama=nilai: "${l.slice(0, 40)}"`);
    return { name: l.slice(0, i).trim(), value: l.slice(i + 1).trim() };
  });
  const proxy = { server: $("netProxy").value.trim(), username: $("netProxyUser").value.trim(), password: $("netProxyPass").value.trim() };
  p.network = await uatFetch(`/projects/${p.id}/network`, { method: "PUT", json: { proxy, cookies } });
  toast("Proxy & cookies tersimpan", "success");
}));
async function usEnsure() {
  if (!us.actions.length) us.actions = await uatFetch("/actions");
  await flowsLoad();
  us.projects = (await uatFetch("/projects")).filter((p) => p.suites.length);
  const psel = $("uatProjectSel"), curP = psel.value || localStorage.getItem("uatProject");
  psel.innerHTML = us.projects.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} (${p.suites.length} suite)</option>`).join("");
  if (curP && [...psel.options].some((o) => o.value === curP)) psel.value = curP;
  $("uatProjectCol").hidden = us.projects.length < 2;  // satu project: tidak perlu dipilih
  usFillSuites($("uatSuiteSel").value || localStorage.getItem("uatSuite")); usShowUrl(); usShowNet();
}
const usLoadSuite = guard(async () => {
  const id = $("uatSuiteSel").value;
  localStorage.setItem("uatProject", $("uatProjectSel").value); localStorage.setItem("uatSuite", id);
  us.suite = id ? await uatFetch(`/suites/${id}`) : null; us.caseId = null; us.steps = []; us.dirty = false;
  usShowUrl(); usRenderList(); usRenderEditor();
});
function usRenderList() {
  const q = $("uatSearch").value.trim().toLowerCase(), f = $("uatFilter").value;
  const all = us.suite?.cases || [];
  const hit = all.filter((c) => (!f || (f === "ready") === usReady(c))
    && (!q || `${c.code} ${c.name} ${c.steps.map((s) => s.description + s.action).join(" ")}`.toLowerCase().includes(q)));
  us.shown = hit; $("uatCaseCount").textContent = hit.length; $("uatRunShownN").textContent = hit.length;
  $("uatCases").innerHTML = hit.slice(0, US_LIMIT).map((c) => `<button type="button" class="uat-case${c.id === us.caseId ? " active" : ""}" role="option" aria-selected="${c.id === us.caseId}" data-case="${esc(c.id)}">
    <div class="uat-code">${esc(c.code)} ${usReady(c) ? '<span class="badge bg-label-success ms-1">siap</span>' : '<span class="badge bg-label-warning ms-1">belum</span>'}</div>
    <div class="uat-title">${esc(c.name || c.steps[0]?.description || "(tanpa nama)")}</div></button>`).join("")
    + (hit.length > US_LIMIT ? `<div class="p-3 small text-muted">Menampilkan ${US_LIMIT} dari ${hit.length}; persempit dengan pencarian.</div>` : "")
    || '<div class="p-3 small text-muted">Tidak ada test case.</div>';
}
function usStepRow(st, i, n) {
  const opts = '<option value="">(belum ada aksi)</option>' + Object.entries(Object.groupBy(us.actions, (a) => a.group))
    .map(([g, list]) => `<optgroup label="${esc(g)}">${list.map((a) => `<option value="${a.name}"${a.name === st.action ? " selected" : ""}>${a.name}</option>`).join("")}</optgroup>`).join("");
  const act = us.actions.find((a) => a.name === st.action), need = act?.requires || [];
  return `<div class="uat-step" data-i="${i}">
    <div class="uat-no">${i + 1}</div>
    <select class="form-select form-select-sm" data-f="action" aria-label="Aksi step ${i + 1}">${opts}</select>
    <input class="form-control form-control-sm mono" data-f="target" ${st.alternatives?.length ? `list="alt-${i}"` : ""} value="${esc(st.target)}" placeholder="Target${need.includes("target") ? " *" : ""}  (teks=…, role=button[name=…], css=…)" aria-label="Target step ${i + 1}">
    <input class="form-control form-control-sm" data-f="value" value="${esc(st.value)}" placeholder="Nilai${need.includes("value") ? " *" : ""}" aria-label="Nilai step ${i + 1}">
    <div class="uat-acts">
      <button type="button" class="btn btn-sm btn-label-secondary" data-mv="-1" ${i === 0 ? "disabled" : ""} aria-label="Naikkan step ${i + 1}"><i class="ti ti-arrow-up" aria-hidden="true"></i></button>
      <button type="button" class="btn btn-sm btn-label-secondary" data-mv="1" ${i === n - 1 ? "disabled" : ""} aria-label="Turunkan step ${i + 1}"><i class="ti ti-arrow-down" aria-hidden="true"></i></button>
      <button type="button" class="btn btn-sm btn-label-secondary" data-dup title="Duplikat step" aria-label="Duplikat step ${i + 1}"><i class="ti ti-copy" aria-hidden="true"></i></button>
      <button type="button" class="btn btn-sm btn-label-danger" data-del aria-label="Hapus step ${i + 1}"><i class="ti ti-trash" aria-hidden="true"></i></button></div>
    ${act?.help ? `<div class="uat-help small text-muted"><i class="ti ti-info-circle me-1" aria-hidden="true"></i>${esc(act.help)}${act.example ? ` <span class="mono">Contoh: ${esc(act.example)}</span>` : ""}</div>` : ""}
    ${st.alternatives?.length ? `<datalist id="alt-${i}">${st.alternatives.map((a) => `<option value="${esc(a)}">`).join("")}</datalist>` : ""}
    ${st.ambiguous ? '<div class="uat-amb"><i class="ti ti-alert-triangle me-1" aria-hidden="true"></i>Locator tidak unik; elemen pertama yang cocok dipakai. Pilih alternatif di kolom Target.</div>' : ""}
    <input class="form-control form-control-sm uat-desc" data-f="description" value="${esc(st.description)}" placeholder="Deskripsi step (catatan)" aria-label="Deskripsi step ${i + 1}">
  </div>`;
}
function usRenderEditor() {
  const c = us.suite?.cases.find((x) => x.id === us.caseId);
  if (!c) { $("uatEditor").innerHTML = '<span class="text-muted small">Pilih test case di daftar.</span>'; return; }
  $("uatEditor").innerHTML = `<div class="d-flex flex-wrap align-items-start gap-2 mb-2"><div class="min-w-0 flex-fill"><div class="mono text-muted">${esc(c.code)}</div><h5 class="mb-0">${esc(c.name || "(tanpa nama)")}</h5></div>
      <div class="d-flex gap-2"><button class="btn btn-label-primary btn-sm" id="usRun" type="button" title="Jalankan test case ini di browser"><i class="ti ti-player-play me-1" aria-hidden="true"></i>Jalankan</button>
      <button class="btn btn-label-secondary btn-sm" id="usAdd" type="button"><i class="ti ti-plus me-1" aria-hidden="true"></i>Step</button>
      <button class="btn btn-primary btn-sm" id="usSave" type="button" title="Ctrl+S"><i class="ti ti-device-floppy me-1" aria-hidden="true"></i>Simpan<span id="usDirty" class="ms-1" ${us.dirty ? "" : "hidden"} title="Ada perubahan yang belum disimpan">●</span></button></div></div>
    ${c.expected ? `<div class="form-label mb-1">Hasil diharapkan</div><div class="uat-expected mb-3">${esc(c.expected)}</div>` : ""}
    <div id="usSteps">${us.steps.map((s, i) => usStepRow(s, i, us.steps.length)).join("") || '<div class="small text-muted py-2">Belum ada step.</div>'}</div>
    <div data-steps-owner="suites">${flowBarHtml("suites")}</div><div id="usHist" class="small text-muted mt-3"></div>`;
  flowFill();
}
function usSelect(id) {
  const c = us.suite.cases.find((x) => x.id === id); if (!c) return;
  if (us.dirty && id !== us.caseId && !confirm("Ada perubahan step yang belum disimpan. Buang perubahan dan pindah case?")) return;
  us.dirty = false; us.caseId = id; us.steps = c.steps.map((s) => ({ action: s.action || "", target: s.target, value: s.value, description: s.description, row: s.row }));
  usRenderList(); usRenderEditor(); usHistory(id);
  if (matchMedia("(max-width: 991.98px)").matches) $("uatEditorCol").scrollIntoView({ behavior: "smooth", block: "start" });
}
const usHistory = guard(async (id) => {
  const h = await uatFetch(`/cases/${id}/results`);
  if (us.caseId !== id || !$("usHist")) return;  // pengguna sudah pindah case
  $("usHist").innerHTML = h.length ? "Riwayat hasil: " + h.map((r) => `<button type="button" class="btn btn-link btn-sm p-0 me-2 text-decoration-none" data-hist-exec="${esc(r.execution_id)}"><span class="badge bg-label-${{ PASSED: "success", FAILED: "danger", SKIPPED: "warning" }[r.status] || "secondary"}">${esc(r.status)}</span> ${esc(new Date(r.started_at).toLocaleDateString("id-ID"))}</button>`).join("") : "Belum pernah dijalankan.";
});
function usValidate() {
  const rows = [...document.querySelectorAll("#usSteps .uat-step")];
  rows.forEach((r) => r.classList.remove("is-invalid-step"));
  for (const [i, st] of us.steps.entries()) {
    const need = us.actions.find((a) => a.name === st.action)?.requires || [];
    const miss = need.filter((f) => !String(st[f] || "").trim());
    if (st.action && !miss.length) continue;
    if (!st.action && !st.target && !st.value) continue;  // baris kosong boleh: step manual
    rows[i]?.classList.add("is-invalid-step"); rows[i]?.scrollIntoView({ block: "center", behavior: "smooth" });
    toast(`Step ${i + 1}: ${st.action ? "isi " + miss.join(" dan ") : "pilih aksi"} dulu`, "warning");
    return false;
  }
  return true;
}
const usSave = guard(async () => {
  if (!usValidate()) return;
  await uatFetch(`/cases/${us.caseId}/steps`, { method: "PUT", json: { steps: us.steps } });
  us.dirty = false; toast("Step tersimpan", "success");
  const keep = us.caseId; await usLoadSuite(); usSelect(keep);
});
const usSync = (el) => {
  const row = el.closest(".uat-step"); if (!row) return null;
  const st = us.steps[Number(row.dataset.i)];
  if (el.dataset.f) { st[el.dataset.f] = el.value; us.dirty = true; $("usDirty")?.removeAttribute("hidden"); }
  return st;
};
/* pindah project/suite saat step belum disimpan: minta konfirmasi, kembalikan pilihan bila dibatalkan */
const usGuardSwitch = (fn) => () => {
  if (us.dirty && !confirm("Ada perubahan step yang belum disimpan. Buang perubahan dan pindah?")) {
    if (us.suite) { $("uatProjectSel").value = us.suite.project_id; usFillSuites(us.suite.id); usShowUrl(); }
    return;
  }
  fn();
};
$("uatProjectSel").addEventListener("change", usGuardSwitch(() => { usFillSuites(); usShowNet(); usLoadSuite(); }));
$("uatSuiteSel").addEventListener("change", usGuardSwitch(usLoadSuite));
$("uatCopyCmd").addEventListener("click", guard(async () => {
  if (!us.suite) throw new Error("pilih suite dulu");
  await navigator.clipboard.writeText(`python -m uat run ${us.suite.id}`); toast("Perintah CLI disalin", "success");
}));
$("uatRunAll").addEventListener("click", () => uatRun(null));
$("uatRunShown").addEventListener("click", () => uatRun(us.shown.map((c) => c.id)));
$("uatSearch").addEventListener("input", usRenderList);
$("uatFilter").addEventListener("change", usRenderList);
$("uatCases").addEventListener("click", (ev) => { const b = ev.target.closest("[data-case]"); if (b) usSelect(b.dataset.case); });
$("uatEditor").addEventListener("input", (ev) => usSync(ev.target));
$("uatEditor").addEventListener("change", (ev) => { if (usSync(ev.target) && ev.target.dataset.f === "action") usRenderEditor(); });
$("uatEditor").addEventListener("click", (ev) => {
  const h = ev.target.closest("[data-hist-exec]");
  if (h) { localStorage.setItem("uatOpenExec", h.dataset.histExec); location.hash = "#uat-history"; return; }
  if (ev.target.closest("#usAdd")) { us.steps.push({ action: "", target: "", value: "", description: "" }); us.dirty = true; usRenderEditor(); return; }
  if (ev.target.closest("#usSave")) { usSave(); return; }
  if (ev.target.closest("#usRun")) { uatRun([us.caseId]); return; }
  const row = ev.target.closest(".uat-step"); if (!row) return;
  const i = Number(row.dataset.i);
  us.dirty = true;
  if (ev.target.closest("[data-dup]")) us.steps.splice(i + 1, 0, { ...us.steps[i], alternatives: undefined, ambiguous: false });
  else if (ev.target.closest("[data-del]")) us.steps.splice(i, 1);
  else if (ev.target.closest("[data-mv]")) { const j = i + Number(ev.target.closest("[data-mv]").dataset.mv); [us.steps[i], us.steps[j]] = [us.steps[j], us.steps[i]]; }
  else return;
  usRenderEditor();
});
document.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "s" && $("usSave") && !$("page-uatsuites").hidden) { ev.preventDefault(); usSave(); }
});
window.addEventListener("beforeunload", (ev) => { if (us.dirty) ev.preventDefault(); });
window.uatSuitesLoad = guard(async () => { await usEnsure(); await usLoadSuite(); });

FLOW_OWNERS.suites = { get: () => us.steps, set: (a) => { us.steps = a; usRenderEditor(); } };
