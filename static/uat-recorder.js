/* Recorder: mulai/berhenti rekam, polling step, edit, simpan sebagai test case atau flow, replay. */
const rec = { id: null, status: "idle", steps: [], timer: null, active: false, editable: false };

const recRender = () => {
  const n = rec.steps.length;
  $("recCount").textContent = n;
  $("recSteps").innerHTML = n ? rec.steps.map((s, i) => (rec.editable ? usStepRow(s, i, n) : recReadRow(s, i))).join("") : '<span class="text-muted small">Belum ada rekaman.</span>';
  const live = ["starting", "recording"].includes(rec.status);
  $("recStart").disabled = live; $("recStop").disabled = !live; $("recAdd").disabled = !rec.editable;
  $("recSave").disabled = $("recReplay").disabled = !(rec.editable && n);
  $("recDot").hidden = !live;
  $("recStatus").textContent = { idle: "idle", starting: "membuka Chrome…", recording: "merekam", stopped: "selesai", failed: "gagal" }[rec.status];
  $("recStatus").className = "badge bg-label-" + ({ recording: "danger", starting: "warning", stopped: "success", failed: "danger" }[rec.status] || "secondary");
};
const recReadRow = (s, i) => `<div class="uat-step"><div class="uat-no">${i + 1}</div><div class="fw-medium">${esc(s.action)}</div><div class="mono" style="overflow-wrap:anywhere">${esc(s.target)}</div><div style="overflow-wrap:anywhere">${esc(s.value)}</div><div></div></div>`;

async function recPoll() {
  if (!rec.active || !rec.id) return;
  if (document.hidden) { rec.timer = setTimeout(recPoll, 3000); return; }  // tab tersembunyi: tunda polling
  let delay = 1000;
  try {
    const d = await uatFetch(`/recordings/${rec.id}`);
    rec.status = d.status;
    $("recError").textContent = d.error || "";
    if (!rec.editable) rec.steps = d.steps.map((s) => ({ ...s }));
    if (["stopped", "failed"].includes(d.status)) { rec.editable = d.steps.length > 0; rec.steps = d.steps.map((s) => ({ ...s })); recRender(); return; }
    recRender();
  } catch (e) { delay = 3000; }
  rec.timer = setTimeout(recPoll, delay);
}
window.uatRecShow = async (on) => {
  rec.active = on; clearTimeout(rec.timer);
  if (!on) return;
  try {
    if (!us.actions.length) us.actions = await uatFetch("/actions");
    await flowsLoad();
    us.projects = await uatFetch("/projects");
    const sel = $("recSuite"), cur = sel.value;
    sel.innerHTML = '<option value="">(suite baru)</option>' + us.projects.flatMap((p) => p.suites.map((s) => `<option value="${esc(s.id)}">${esc(p.name)} · ${esc(s.name)}</option>`)).join("");
    sel.value = cur; recDest();
  } catch (e) { toast(e.message, "danger"); }
  recRender();
  if (rec.id && !rec.editable) recPoll();
};
const recDest = () => document.querySelectorAll(".rec-newsuite").forEach((el) => { el.hidden = !!$("recSuite").value; });

$("recStart").addEventListener("click", guard(async () => {
  const url = $("recUrl").value.trim();
  if (!url) throw new Error("isi URL awal");
  const r = await uatFetch("/recordings", { method: "POST", json: { start_url: url, auto_assert: $("recAssert").checked, select_by_value: $("recSelVal").checked,
    project_id: us.projects.find((p) => p.suites.some((x) => x.id === $("recSuite").value))?.id || null } });
  Object.assign(rec, { id: r.recording_id, status: "starting", steps: [], editable: false });
  recRender(); clearTimeout(rec.timer); recPoll();
}));
$("recManual").addEventListener("click", () => {
  if (["starting", "recording"].includes(rec.status)) { toast("Hentikan rekaman dulu", "warning"); return; }
  if (rec.steps.length && !confirm("Step yang ada akan diganti dengan daftar kosong. Lanjutkan?")) return;
  clearTimeout(rec.timer);
  Object.assign(rec, { id: null, status: "idle", editable: true, steps: [{ action: "buka", target: "", value: "/", description: "" }] });
  $("recError").textContent = ""; recRender();
});
$("recStop").addEventListener("click", guard(async () => { await uatFetch(`/recordings/${rec.id}/stop`, { method: "POST" }); }));
$("recSuite").addEventListener("change", recDest);
$("recAdd").addEventListener("click", () => { rec.steps.push({ action: "", target: "", value: "", description: "" }); recRender(); });

/* edit step (setelah rekaman berhenti): memakai markup yang sama dengan editor Test Suites */
const recSync = (el) => { const row = el.closest(".uat-step"); if (!row || !rec.editable) return null; const st = rec.steps[Number(row.dataset.i)]; if (el.dataset.f) st[el.dataset.f] = el.value; return st; };
$("recSteps").addEventListener("input", (ev) => recSync(ev.target));
$("recSteps").addEventListener("change", (ev) => { if (recSync(ev.target) && ev.target.dataset.f === "action") recRender(); });
$("recSteps").addEventListener("click", (ev) => {
  const row = ev.target.closest(".uat-step"); if (!row || !rec.editable) return;
  const i = Number(row.dataset.i);
  if (ev.target.closest("[data-del]")) rec.steps.splice(i, 1);
  else if (ev.target.closest("[data-mv]")) { const j = i + Number(ev.target.closest("[data-mv]").dataset.mv); [rec.steps[i], rec.steps[j]] = [rec.steps[j], rec.steps[i]]; }
  else return;
  recRender();
});
FLOW_OWNERS.rec = { get: () => rec.steps, set: (a) => { if (rec.editable) { rec.steps = a; recRender(); } else toast("Hentikan rekaman dulu", "warning"); } };

const recSave = async (thenRun) => {
  const code = $("recCode").value.trim();
  if (!code) throw new Error("isi kode case");
  const suiteId = $("recSuite").value;
  const body = { code, name: $("recName").value.trim(), steps: rec.steps.map(({ action, target, value, description }) => ({ action, target, value, description })) };
  if (suiteId) body.suite_id = suiteId;
  else {
    body.project_name = $("recProject").value.trim(); body.suite_name = $("recSuiteName").value.trim();
    let origin;
    try { origin = new URL($("recUrl").value.trim()).origin; } catch { throw new Error("isi URL awal (dipakai sebagai URL dasar suite baru), mis. https://www.transentertainment.com"); }
    body.base_url = origin;  // URL dasar = origin halaman awal, agar step memakai path relatif
  }
  const r = await uatFetch("/cases", { method: "POST", json: body });
  toast("Test case tersimpan", "success");
  if (thenRun) await uatRun([r.case_id], r.suite_id);
  else { $("recCode").value = ""; await window.uatRecShow(true); }
};
$("recSave").addEventListener("click", guard(() => recSave(false)));
$("recReplay").addEventListener("click", guard(() => recSave(true)));
