/* Live Execution: polling GET /executions/{id}/live?since=seq, state disusun dari event (tanpa WebSocket). */
const lv = { id: null, since: 0, ex: null, timer: null, tick: null, sel: null, follow: true, previewUrl: null, previewSeq: 0, active: false };
const LV_STATUS = { PENDING: ["secondary", "circle-dashed"], QUEUED: ["secondary", "clock"], RUNNING: ["primary", "loader-2"], PASSED: ["success", "circle-check"],
  FAILED: ["danger", "circle-x"], SKIPPED: ["warning", "player-skip-forward"], CANCELLED: ["secondary", "ban"] };
const LV_BROWSER = { running: "berjalan", paused: "dijeda", stopping: "menghentikan…", finished: "selesai", stopped: "dihentikan", failed: "gagal", idle: "idle" };
const LV_TERMINAL = ["finished", "stopped", "failed"];

async function uatBlob(path) {
  const res = await fetch("/api/uat" + path, { headers: { "X-API-Token": $("token").value || localStorage.getItem("token") || "" } });
  if (!res.ok) { const e = await res.json().catch(() => ({})); throw new Error(typeof e.detail === "string" ? e.detail : "file tidak bisa dimuat"); }
  return URL.createObjectURL(await res.blob());
}

/* ---------- mulai execution (dari halaman Test Suites) ---------- */
window.uatRun = guard(async (caseIds, suiteId) => {
  const sid = suiteId || us.suite?.id;
  if (!sid) throw new Error("pilih suite dulu");
  if (caseIds && !caseIds.length) throw new Error("tidak ada test case untuk dijalankan");
  if (!caseIds && !confirm(`Jalankan semua ${us.suite.cases.length} test case di browser?`)) return;
  const body = { suite_id: sid, case_ids: caseIds, headed: $("uatHeaded").checked, screenshots: $("uatShotMode").value };
  const r = await uatFetch("/executions", { method: "POST", json: body });
  localStorage.setItem("uatLastExec", r.execution_id);
  location.hash = "#uat-live";
});

/* ---------- reducer event ---------- */
function lvInit(ev) {
  const cases = new Map(ev.cases.map((c) => [c.id, { ...c, status: "QUEUED", startTs: null, durMs: 0,
    steps: c.steps.map((s) => ({ ...s, status: "PENDING", error: "", durMs: 0, shot: null })) }]));
  return { id: ev.execution_id, suiteId: ev.suite_id, suite: ev.suite, baseUrl: ev.base_url, headed: ev.headed, status: "running", startTs: ev.ts, endTs: null,
    cases, url: "", curCase: null, curStep: null, logs: [], con: [], net: [] };
}
function lvApply(ex, ev) {
  const c = ev.case_id && ex.cases.get(ev.case_id), st = c && ev.step_id && c.steps.find((s) => s.id === ev.step_id);
  const hm = new Date(ev.ts * 1000).toLocaleTimeString("id-ID");
  switch (ev.type) {
    case "case_start": c.status = "RUNNING"; c.startTs = ev.ts; ex.curCase = c.id; ex.logs.push(`${hm}  ▶ ${c.code} ${c.name || ""}`); break;
    case "step_start": st.status = "RUNNING"; ex.curStep = st.id; break;
    case "step_end":
      st.status = ev.status; st.error = ev.error; st.durMs = ev.duration_ms; st.shot = ev.shot; if (ev.url) ex.url = ev.url;
      if (ev.preview) lv.previewSeq = ev.seq;
      if (ev.status !== "SKIPPED" && ev.status !== "CANCELLED") ex.logs.push(`${hm}    ${ev.status === "PASSED" ? "✓" : "✗"} ${ev.action} ${ev.duration_ms}ms${ev.error ? " — " + ev.error : ""}`);
      break;
    case "case_end": c.status = ev.status;
      // step yang tidak pernah dijalankan: dilewati (case gagal/skip) atau dibatalkan (stop)
      c.steps.forEach((x) => { if (x.status === "PENDING") x.status = ev.status === "CANCELLED" ? "CANCELLED" : "SKIPPED"; }); c.durMs = c.startTs ? Math.round((ev.ts - c.startTs) * 1000) : 0; if (ex.curCase === c.id) { ex.curStep = null; } break;
    case "log": {
      const line = `${hm}  ${ev.text}`;
      if (ev.kind === "console") ex.con.push(line); else if (ev.kind === "network") ex.net.push(line); else ex.logs.push(`${hm}  ! ${ev.text}`);
      break;
    }
    case "status": ex.status = ev.status; ex.logs.push(`${hm}  — ${LV_BROWSER[ev.status] || ev.status}`); break;
    case "execution_end": ex.status = ev.status; ex.endTs = ev.ts; ex.curCase = ex.curStep = null; ex.logs.push(`${hm}  ■ ${LV_BROWSER[ev.status]}`); break;
  }
}

/* ---------- render ---------- */
const lvBadge = (s) => `<span class="badge bg-label-${LV_STATUS[s][0]}">${s}</span>`;
const lvDur = (ms) => (ms >= 1000 ? (ms / 1000).toFixed(1) + " dtk" : ms + " ms");
function lvCounts(ex) {
  const n = Object.fromEntries(Object.keys(LV_STATUS).map((k) => [k, 0]));
  ex.cases.forEach((c) => { n[c.status]++; });
  return n;
}
function lvRender() {
  const ex = lv.ex;
  const terminal = !ex || LV_TERMINAL.includes(ex.status);
  $("uatDot").hidden = terminal;
  $("lvTitle").textContent = ex ? ex.suite : "Belum ada execution";
  $("lvStatus").textContent = ex ? LV_BROWSER[ex.status] || ex.status : "idle";
  $("lvStatus").className = "badge bg-label-" + (!ex ? "secondary" : ex.status === "failed" ? "danger" : ex.status === "paused" ? "warning" : terminal ? "success" : "primary");
  if (!ex) return;
  $("lvMeta").innerHTML = `ID <span class="mono">${esc(ex.id)}</span> · ${esc(ex.baseUrl || "(tanpa URL dasar)")} · mode ${ex.headed ? "headed" : "headless"} · mulai ${new Date(ex.startTs * 1000).toLocaleTimeString("id-ID")} · <span id="lvElapsed"></span>`;
  lvElapsed();
  const n = lvCounts(ex), total = ex.cases.size;
  const cell = (label, v, cls = "") => `<div class="lv-c ${cls}"><span>${label}</span><b>${v}</b></div>`;
  $("lvCounters").innerHTML = cell("Total UAT", total) + cell("Passed", n.PASSED, "is-pass") + cell("Failed", n.FAILED, "is-fail") + cell("Running", n.RUNNING, "is-run")
    + cell("Pending", n.QUEUED + n.PENDING) + cell("Skipped", n.SKIPPED) + cell("Cancelled", n.CANCELLED);
  const cc = ex.cases.get(ex.curCase), cs = cc?.steps.find((s) => s.id === ex.curStep);
  $("lvNow").textContent = cc ? `Sekarang: ${cc.code}${cs ? " · " + cs.action + (cs.target ? " " + cs.target : "") + (cs.value ? " = " + cs.value : "") : ""}` : terminal ? "Selesai." : "";
  $("lvPause").disabled = ex.status !== "running"; $("lvPause").hidden = ex.status === "paused";
  $("lvResume").hidden = ex.status !== "paused"; $("lvResume").disabled = ex.status !== "paused";
  $("lvStop").disabled = !["running", "paused"].includes(ex.status);
  $("lvRetry").disabled = !(terminal && n.FAILED > 0);
  $("lvReport").disabled = !terminal;
  $("lvUrl") && ($("lvUrl").textContent = ex.url || "-");
  if (lv.follow && ex.curCase) lv.sel = ex.curCase;
  if (!lv.sel || !ex.cases.has(lv.sel)) lv.sel = ex.cases.keys().next().value;
  $("lvCases").innerHTML = [...ex.cases.values()].map((c) => {
    const done = c.steps.filter((s) => !["PENDING", "RUNNING"].includes(s.status)).length, pct = c.steps.length ? Math.round(done / c.steps.length * 100) : 0;
    return `<button type="button" class="uat-case${c.id === lv.sel ? " active" : ""}" role="option" aria-selected="${c.id === lv.sel}" data-lv-case="${esc(c.id)}">
      <div class="lv-case-top"><span class="uat-code">${esc(c.code)}</span>${lvBadge(c.status)}<span class="small text-muted ms-auto">${done}/${c.steps.length}</span></div>
      <div class="uat-title">${esc(c.name || "(tanpa nama)")}</div><div class="lv-bar"><i style="width:${pct}%"></i></div></button>`;
  }).join("");
  lvRenderSteps();
  const join = (a) => a.slice(-300).join("\n");
  const stick = (el, text) => { const atEnd = el.scrollTop + el.clientHeight >= el.scrollHeight - 8; el.textContent = text; if (atEnd) el.scrollTop = el.scrollHeight; };
  stick($("lvLog"), join(ex.logs)); stick($("lvCon"), join(ex.con) || "Tidak ada error console."); stick($("lvNet"), join(ex.net) || "Tidak ada kegagalan jaringan.");
  $("lvCntCon").textContent = ex.con.length; $("lvCntNet").textContent = ex.net.length;
  $("lvTime").innerHTML = [...ex.cases.values()].filter((c) => c.durMs).map((c) => `<tr><td>${esc(c.code)} ${lvBadge(c.status)}</td><td class="text-end">${c.steps.length}</td><td class="text-end">${lvDur(c.durMs)}</td></tr>`).join("") || '<tr><td colspan="3" class="text-muted">Belum ada case yang selesai.</td></tr>';
}
function lvRenderSteps() {
  const c = lv.ex?.cases.get(lv.sel);
  if (!c) return;
  $("lvStepHead").textContent = `${c.code} ${c.name || ""}`.trim();
  $("lvSteps").innerHTML = (c.expected ? `<div class="uat-expected mb-2"><b>Diharapkan:</b> ${esc(c.expected)}</div>` : "") + c.steps.map((s) => {
    const [color, icon] = LV_STATUS[s.status];
    const label = s.action ? `${esc(s.action)}${s.target ? ` <span class="mono">${esc(s.target)}</span>` : ""}${s.value ? ` = ${esc(s.value)}` : ""}` : esc(s.description || "(belum ada aksi)");
    return `<div class="lv-step${s.status === "RUNNING" ? " lv-running" : ""}"><i class="ti ti-${icon} text-${color} ${s.status === "RUNNING" ? "spin" : ""}" aria-hidden="true"></i>
      <div class="lv-body"><div>${s.order}. ${label} ${lvBadge(s.status)} ${s.durMs ? `<span class="small text-muted">${lvDur(s.durMs)}</span>` : ""}</div>
      ${s.error ? `<div class="lv-err">${esc(s.error)}</div>` : ""}${s.shot ? `<button type="button" class="btn btn-link btn-sm p-0" data-lv-shot="${esc(s.shot)}">Lihat screenshot</button>` : ""}</div></div>`;
  }).join("");
}
function lvElapsed() {
  const el = $("lvElapsed"), ex = lv.ex; if (!el || !ex) return;
  const s = Math.max(0, Math.round(((ex.endTs || Date.now() / 1000) - ex.startTs)));
  el.textContent = `berjalan ${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}
async function lvPreview() {
  if (!lv.ex || !lv.previewSeq) return;
  const seq = lv.previewSeq; lv.previewSeq = 0;
  try {
    const url = await uatBlob(`/executions/${lv.ex.id}/files/live.jpg?v=${seq}`);
    if (lv.previewUrl) URL.revokeObjectURL(lv.previewUrl);
    lv.previewUrl = url; $("lvPreview").innerHTML = `<img alt="Screenshot browser terakhir" src="${url}">`;
  } catch { /* preview opsional; step berikutnya mencoba lagi */ }
}

/* ---------- polling ---------- */
async function lvPoll() {
  if (!lv.active) return;
  let delay = 1000;
  try {
    if (!lv.id) {
      const a = await uatFetch("/executions/active");
      lv.id = a.execution_id || localStorage.getItem("uatLastExec");
      if (!lv.id) { lvRender(); delay = 3000; }
    }
    if (lv.id) {
      const d = await uatFetch(`/executions/${lv.id}/live?since=${lv.since}`);
      for (const ev of d.events) { if (ev.type === "execution_start") { lv.ex = lvInit(ev); lv.follow = true; } else if (lv.ex) lvApply(lv.ex, ev); }
      if (d.events.length) { lv.since = d.last_seq; lvRender(); lvPreview(); }
      if (LV_TERMINAL.includes(d.status)) delay = 5000; // selesai: cukup cek sesekali, mis. execution baru
    }
  } catch (e) {
    if (/memori/.test(e.message)) { lv.id = null; lv.since = 0; lv.ex = null; localStorage.removeItem("uatLastExec"); lvRender(); delay = 3000; }
    else delay = 3000;
  }
  lv.timer = setTimeout(lvPoll, delay);
}
window.uatLiveShow = (on) => {
  lv.active = on; clearTimeout(lv.timer); clearInterval(lv.tick);
  if (!on) return;
  lvRender(); lvPoll();
  lv.tick = setInterval(() => { if (lv.ex && !LV_TERMINAL.includes(lv.ex.status)) lvElapsed(); }, 1000);
};
function lvSwitchTo(id) { lv.id = id; lv.since = 0; lv.ex = null; lv.previewSeq = 0; localStorage.setItem("uatLastExec", id); clearTimeout(lv.timer); lvPoll(); }

/* ---------- kontrol ---------- */
const lvOp = (op) => guard(async () => { await uatFetch(`/executions/${lv.ex.id}/${op}`, { method: "POST" }); clearTimeout(lv.timer); lvPoll(); });
$("lvReport").addEventListener("click", () => { localStorage.setItem("uatOpenExec", lv.ex.id); location.hash = "#uat-history"; });
$("lvPause").addEventListener("click", lvOp("pause"));
$("lvResume").addEventListener("click", lvOp("resume"));
$("lvStop").addEventListener("click", () => { if (confirm("Hentikan execution? Step yang sedang berjalan diselesaikan dulu, sisanya dibatalkan.")) lvOp("stop")(); });
$("lvRetry").addEventListener("click", guard(async () => {
  const r = await uatFetch("/executions", { method: "POST", json: { suite_id: lv.ex.suiteId, retry_of: lv.ex.id, headed: lv.ex.headed } });
  lvSwitchTo(r.execution_id);
}));
$("lvCases").addEventListener("click", (ev) => { const b = ev.target.closest("[data-lv-case]"); if (b) { lv.sel = b.dataset.lvCase; lv.follow = false; lvRender(); } });
$("lvSteps").addEventListener("click", guard(async (ev) => {
  const b = ev.target.closest("[data-lv-shot]"); if (!b) return;
  window.open(await uatBlob(`/executions/${lv.ex.id}/files/${b.dataset.lvShot}`), "_blank", "noopener");
}));
