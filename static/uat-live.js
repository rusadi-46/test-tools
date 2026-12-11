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

/* ---------- lightbox gambar: popup di halaman, layar penuh, atau tab baru ---------- */
const lb = { el: null, url: null, opener: null, live: false, pl: null };
const lvFrameCache = new Map();  // "execId/path" -> Promise<objectURL>; dilepas saat pindah execution
function lvFrameUrl(path) {
  const key = `${lv.ex.id}/${path}`;
  if (!lvFrameCache.has(key)) lvFrameCache.set(key, uatBlob(`/executions/${lv.ex.id}/files/${path}`));
  return lvFrameCache.get(key);
}
/* Sumber pemutar: Live memakai state execution berjalan; Riwayat memberi sumber sendiri (uatPlayFrames). */
const lvSrc = { list: () => lvFrames(), url: (path) => lvFrameUrl(path), select: (c, s) => lvSelect(c.id, s.id), title: () => `Alur: ${lv.ex.suite}`, live: () => !LV_TERMINAL.includes(lv.ex?.status) };
function lvFramesReset() { lvFrameCache.forEach((p) => p.then((u) => URL.revokeObjectURL(u)).catch(() => {})); lvFrameCache.clear(); }
const lvFrames = () => { const out = []; lv.ex?.cases.forEach((c) => c.steps.forEach((s) => { if (s.frame) out.push({ c, s }); })); return out; };
function lbClose() {
  if (!lb.el) return;
  if (document.fullscreenElement === lb.el) document.exitFullscreen().catch(() => {});
  if (lb.pl) { clearTimeout(lb.pl.timer); lb.pl.src.dispose?.(); lb.pl = null; }
  lb.el.remove(); if (lb.url) URL.revokeObjectURL(lb.url); document.removeEventListener("keydown", lbKey, true);
  document.body.classList.remove("lb-open");
  Object.assign(lb, { el: null, url: null, live: false }); lb.opener?.focus?.();
}
function lbKey(ev) {
  if (lb.pl && !ev.target.closest?.("select,input[type=range]")) {
    const k = { ArrowLeft: () => lbStep(-1), ArrowRight: () => lbStep(1), " ": () => lbToggle() }[ev.key];
    if (k) { ev.preventDefault(); ev.stopPropagation(); k(); return; }
  }
  if (ev.key !== "Escape") return;
  ev.stopPropagation();
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});  // Esc pertama keluar dari layar penuh, berikutnya menutup
  else lbClose();
}
/* Salinan blob dibuat sendiri agar tidak ikut dicabut saat preview/halaman asal memperbarui gambarnya. */
async function uatOpenImage(src, title, { live = false } = {}) {
  const blob = await (await fetch(src)).blob();
  if (lb.el) lbSet(blob); else lbOpen(blob, title, live);
}
function lbSet(blob) { if (lb.pl) return; URL.revokeObjectURL(lb.url); lb.url = URL.createObjectURL(blob); lb.el.querySelector("img").src = lb.url; lb.el.querySelector("[data-lb-tab]").href = lb.url; }
/* Video webm hasil rekaman case: pemutar bawaan browser di lightbox. */
async function uatOpenVideo(src, title) {
  const blob = await (await fetch(src)).blob();
  lbOpen(blob, title, false, false, true);
}
function lbOpen(blob, title, live, player = false, video = false) {
  lb.opener = document.activeElement; lb.url = blob ? URL.createObjectURL(blob) : null; lb.live = live;
  const el = lb.el = document.createElement("div");
  el.className = "uat-lightbox"; el.setAttribute("role", "dialog"); el.setAttribute("aria-modal", "true"); el.setAttribute("aria-label", title || "Gambar");
  el.innerHTML = `<div class="lb-bar"><span class="lb-title text-truncate">${esc(title || "Gambar")}${live ? ' <span class="badge bg-danger ms-1">live</span>' : ""}</span>
    ${player ? "" : `<a class="btn btn-sm btn-dark" data-lb-tab href="${lb.url}" target="_blank" rel="noopener"><i class="ti ti-external-link me-1" aria-hidden="true"></i><span class="d-none d-sm-inline">Tab baru</span></a>`}
    <button class="btn btn-sm btn-dark" type="button" data-lb-full aria-label="Layar penuh"><i class="ti ti-maximize" aria-hidden="true"></i></button>
    <button class="btn btn-sm btn-dark" type="button" data-lb-close aria-label="Tutup"><i class="ti ti-x" aria-hidden="true"></i></button></div>
    <div class="lb-stage">${video ? `<video class="lb-video" src="${lb.url}" controls autoplay playsinline aria-label="${esc(title || "Video")}"></video>`
      : `<img alt="${esc(title || "Gambar")}" ${lb.url ? `src="${lb.url}"` : ""} tabindex="0">`}</div>
    ${player ? `<div class="lb-player"><div class="lb-cap" aria-live="polite"></div><div class="lb-ctl">
      <button class="btn btn-sm btn-dark" type="button" data-lb-prev aria-label="Step sebelumnya"><i class="ti ti-player-skip-back" aria-hidden="true"></i></button>
      <button class="btn btn-sm btn-dark" type="button" data-lb-play aria-label="Putar"><i class="ti ti-player-play" aria-hidden="true"></i></button>
      <button class="btn btn-sm btn-dark" type="button" data-lb-next aria-label="Step berikutnya"><i class="ti ti-player-skip-forward" aria-hidden="true"></i></button>
      <input type="range" class="form-range lb-seek" data-lb-seek min="0" max="0" value="0" aria-label="Posisi frame"><span class="lb-count" data-lb-count>0/0</span>
      <select class="form-select form-select-sm lb-speed" data-lb-speed aria-label="Kecepatan"><option value="0.5">0,5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="4">4×</option></select></div></div>` : ""}`;
  el.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-lb-close]") || ev.target.classList.contains("lb-stage")) lbClose();
    else if (ev.target.closest("[data-lb-full]")) (document.fullscreenElement ? document.exitFullscreen() : el.requestFullscreen()).catch(() => toast("Browser menolak layar penuh", "warning"));
    else if (ev.target.closest("[data-lb-play]")) lbToggle();
    else if (ev.target.closest("[data-lb-prev]")) lbStep(-1);
    else if (ev.target.closest("[data-lb-next]")) lbStep(1);
    else if (ev.target.tagName === "IMG") ev.target.classList.toggle("is-actual");  // klik gambar: pas layar <-> ukuran asli
  });
  el.addEventListener("input", (ev) => { if (ev.target.matches("[data-lb-seek]")) { lbToggle(false); lbShow(+ev.target.value); } });
  el.addEventListener("change", (ev) => { if (ev.target.matches("[data-lb-speed]") && lb.pl) lb.pl.speed = +ev.target.value; });
  document.body.append(el); document.body.classList.add("lb-open"); document.addEventListener("keydown", lbKey, true);
  el.querySelector("[data-lb-close]").focus();
}
/* ---------- pemutar frame: rangkaian frame tiap step diputar seperti video, sinkron dengan daftar step ---------- */
function lbToggle(on) {
  const pl = lb.pl; if (!pl) return;
  pl.playing = on ?? !pl.playing; clearTimeout(pl.timer);
  lb.el.querySelector("[data-lb-play]").innerHTML = `<i class="ti ti-player-${pl.playing ? "pause" : "play"}" aria-hidden="true"></i>`;
  lb.el.querySelector("[data-lb-play]").setAttribute("aria-label", pl.playing ? "Jeda" : "Putar");
  if (pl.playing) lbTick();
}
function lbTick() {
  const pl = lb.pl; if (!pl?.playing) return;
  const f = pl.src.list(), cur = f[pl.i];
  const wait = Math.min(2500, Math.max(600, cur?.s.durMs || 800)) / pl.speed;  // jeda mengikuti durasi step sungguhan
  pl.timer = setTimeout(() => {
    if (!lb.pl) return;
    if (pl.i < pl.src.list().length - 1) { lbShow(pl.i + 1); lbTick(); }
    else if (!lb.live) lbToggle(false);  // run selesai: berhenti di frame akhir; saat live tunggu frame baru
    else lbTick();
  }, wait);
}
function lbStep(d) { const n = lb.pl.src.list().length; if (n) { lbToggle(false); lbShow(Math.min(n - 1, Math.max(0, lb.pl.i + d))); } }
async function lbShow(i) {
  const pl = lb.pl, f = pl?.src.list(); if (!pl || !f[i]) return;
  pl.i = i; const { c, s } = f[i], tok = ++pl.tok;
  const img = lb.el.querySelector(".lb-stage img");
  lb.el.querySelector("[data-lb-seek]").max = f.length - 1; lb.el.querySelector("[data-lb-seek]").value = i;
  lb.el.querySelector("[data-lb-count]").textContent = `${i + 1}/${f.length}`;
  lb.el.querySelector(".lb-cap").innerHTML = `<b>${esc(c.code)}</b> · ${s.order}. ${esc(s.action)}${s.target ? ` <span class="mono">${esc(s.target)}</span>` : ""}${s.value ? ` = ${esc(s.value)}` : ""} <span class="badge bg-${LV_STATUS[s.status][0]}">${s.status}</span>${s.pageUrl ? `<div class="lb-url mono">${esc(s.pageUrl)}${s.title ? " · " + esc(s.title) : ""}</div>` : ""}${s.error ? `<div class="text-danger">${esc(s.error)}</div>` : ""}`;
  try {
    const url = await pl.src.url(s.frame);
    if (tok === pl.tok && lb.pl) img.src = url;  // abaikan jawaban lambat dari frame yang sudah dilewati
    const nxt = f[i + 1]; if (nxt) pl.src.url(nxt.s.frame).catch(() => {});  // muat frame berikutnya lebih dulu agar mulus
  } catch { /* frame hilang: biarkan frame sebelumnya */ }
  pl.src.select?.(c, s);
}
function lvSelect(caseId, stepId) {  // daftar case/step ikut ke frame yang diputar
  if (lv.sel !== caseId) { lv.sel = caseId; lv.follow = false; lvRender(); }
  $("lvSteps").querySelectorAll(".lv-step.is-frame").forEach((e) => e.classList.remove("is-frame"));
  const el = $("lvSteps").querySelector(`[data-lv-step="${stepId}"]`); el?.classList.add("is-frame"); lvScrollInside($("lvSteps"), el);
}
function lbSync() {  // dipanggil tiap render: frame baru saat live
  if (!lb.pl) return;
  if (lb.pl.src !== lvSrc) return;
  const n = lvFrames().length, atEnd = lb.pl.i >= lb.pl.n - 1; lb.pl.n = n;
  if (n && atEnd && lb.pl.n > 0) lbShow(n - 1);
  else lb.el.querySelector("[data-lb-seek]").max = Math.max(0, n - 1);
  lb.live = !LV_TERMINAL.includes(lv.ex?.status);
}
function lbPlay(startIdx, { play = true, src = lvSrc } = {}) {
  const f = src.list(); if (!f.length) return false;
  lbOpen(null, src.title(), src.live(), true);
  lb.pl = { i: 0, n: f.length, playing: false, speed: 1, timer: null, tok: 0, src };
  lbShow(Math.min(startIdx, f.length - 1)); lbToggle(play);
  return true;
}

/* tautan gambar mana pun bertanda a.uat-zoom dibuka di lightbox (Ctrl/Cmd+klik tetap membuka tab baru) */
document.addEventListener("click", guard(async (ev) => {
  const a = ev.target.closest("a.uat-zoom"); if (!a || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
  ev.preventDefault(); await uatOpenImage(a.href, a.dataset.title || a.querySelector("img")?.alt);
}));

/* ---------- mulai execution (dari halaman Test Suites) ---------- */
window.uatRun = guard(async (caseIds, suiteId) => {
  const sid = suiteId || us.suite?.id;
  if (!sid) throw new Error("pilih suite dulu");
  if (caseIds && !caseIds.length) throw new Error("tidak ada test case untuk dijalankan");
  const url = us.projects.find((p) => p.id === us.suite?.project_id)?.base_url || "(tanpa URL dasar)";
  if (!caseIds && !confirm(`Jalankan semua ${us.suite.cases.length} test case di browser?\n\nProject: ${us.suite.project}\nURL diuji: ${url}`)) return;
  const body = { suite_id: sid, case_ids: caseIds, headed: $("uatHeaded").checked, screenshots: $("uatShotMode").value, step_frames: $("uatFrames").checked, video: $("uatVideo").checked };
  const r = await uatFetch("/executions", { method: "POST", json: body });
  lvAttach(r.execution_id);  // halaman Live langsung memantau run baru, bukan execution lama yang masih terpasang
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
      st.status = ev.status; st.error = ev.error; st.durMs = ev.duration_ms; st.shot = ev.shot; st.frame = ev.frame; st.title = ev.title; st.pageUrl = ev.url; if (ev.url) ex.url = ev.url;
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
  if (lv.follow) {  // daftar case dan step ikut menggulir ke yang sedang berjalan
    lvScrollInside($("lvCases"), $("lvCases").querySelector(".active"));
    lvScrollInside($("lvSteps"), $("lvSteps").querySelector(".lv-running"));
  }
  const join = (a) => a.slice(-300).join("\n");
  const stick = (el, text) => { const atEnd = el.scrollTop + el.clientHeight >= el.scrollHeight - 8; el.textContent = text; if (atEnd) el.scrollTop = el.scrollHeight; };
  stick($("lvLog"), join(ex.logs)); stick($("lvCon"), join(ex.con) || "Tidak ada error console."); stick($("lvNet"), join(ex.net) || "Tidak ada kegagalan jaringan.");
  $("lvCntCon").textContent = ex.con.length; $("lvCntNet").textContent = ex.net.length;
  $("lvTime").innerHTML = [...ex.cases.values()].filter((c) => c.durMs).map((c) => `<tr><td>${esc(c.code)} ${lvBadge(c.status)}</td><td class="text-end">${c.steps.length}</td><td class="text-end">${lvDur(c.durMs)}</td></tr>`).join("") || '<tr><td colspan="3" class="text-muted">Belum ada case yang selesai.</td></tr>';
}
/* Gulir hanya di dalam kontainer (bukan seluruh halaman) agar tidak mengganggu pengguna yang sedang membaca bagian lain. */
function lvScrollInside(box, el) {
  if (!box || !el || box.scrollHeight <= box.clientHeight) return;
  const b = box.getBoundingClientRect(), r = el.getBoundingClientRect();
  if (r.top < b.top) box.scrollTop -= b.top - r.top + 8;
  else if (r.bottom > b.bottom) box.scrollTop += r.bottom - b.bottom + 8;
}
function lvRenderSteps() {
  const c = lv.ex?.cases.get(lv.sel);
  if (!c) return;
  $("lvStepHead").textContent = `${c.code} ${c.name || ""}`.trim();
  $("lvSteps").innerHTML = (c.expected ? `<div class="uat-expected mb-2"><b>Diharapkan:</b> ${esc(c.expected)}</div>` : "") + c.steps.map((s) => {
    const [color, icon] = LV_STATUS[s.status];
    const label = s.action ? `${esc(s.action)}${s.target ? ` <span class="mono">${esc(s.target)}</span>` : ""}${s.value ? ` = ${esc(s.value)}` : ""}` : esc(s.description || "(belum ada aksi)");
    return `<div class="lv-step${s.status === "RUNNING" ? " lv-running" : ""}" data-lv-step="${esc(s.id)}"><i class="ti ti-${icon} text-${color} ${s.status === "RUNNING" ? "spin" : ""}" aria-hidden="true"></i>
      <div class="lv-body"><div>${s.order}. ${label} ${lvBadge(s.status)} ${s.durMs ? `<span class="small text-muted">${lvDur(s.durMs)}</span>` : ""}</div>
      ${s.error ? `<div class="lv-err">${esc(s.error)}</div>` : ""}${s.pageUrl && s.frame ? `<div class="small text-muted lv-page">${esc(s.pageUrl)}${s.title ? " · " + esc(s.title) : ""}</div>` : ""}
      ${s.frame ? `<button type="button" class="btn btn-link btn-sm p-0 me-2" data-lv-frame="${esc(s.frame)}"><i class="ti ti-player-play me-1" aria-hidden="true"></i>Putar dari sini</button>` : ""}${s.shot ? `<button type="button" class="btn btn-link btn-sm p-0" data-lv-shot="${esc(s.shot)}">Lihat screenshot</button>` : ""}</div></div>`;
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
    lv.previewUrl = url; $("lvPreview").innerHTML = `<a class="uat-zoom" href="${url}" data-title="Browser: ${esc(lv.ex.suite)}" aria-label="Perbesar screenshot browser" title="Klik untuk memperbesar"><img alt="Screenshot browser terakhir" src="${url}"><span class="lv-zoom-hint"><i class="ti ti-arrows-maximize" aria-hidden="true"></i> Perbesar</span></a>`;
    if (lb.live && lb.el) lbSet(await (await fetch(url)).blob());  // lightbox yang terbuka ikut menampilkan frame terbaru
  } catch { /* preview opsional; step berikutnya mencoba lagi */ }
}

/* ---------- polling ---------- */
/* Pantau execution `id` dari awal: buang state execution sebelumnya. */
function lvAttach(id) {
  lbClose(); lvFramesReset();
  Object.assign(lv, { id, since: 0, ex: null, previewSeq: 0, follow: true, sel: null });
  localStorage.setItem("uatLastExec", id);
}
async function lvPoll() {
  if (!lv.active) return;
  if (document.hidden) { lv.timer = setTimeout(lvPoll, 3000); return; }  // tab tersembunyi: jangan membebani server; lv.since menjaga tidak ada event hilang
  let delay = 1000;
  try {
    // Belum ada yang dipantau, atau yang dipantau sudah selesai: cek apakah ada execution aktif lain (mis. baru dijalankan).
    if (!lv.id || (lv.ex && LV_TERMINAL.includes(lv.ex.status))) {
      const a = await uatFetch("/executions/active");
      if (a.execution_id && a.execution_id !== lv.id) { lvAttach(a.execution_id); lvRender(); }
      else if (!lv.id) {
        lv.id = localStorage.getItem("uatLastExec");
        if (!lv.id) { lvRender(); delay = 3000; }
      }
    }
    if (lv.id) {
      const d = await uatFetch(`/executions/${lv.id}/live?since=${lv.since}`);
      for (const ev of d.events) { if (ev.type === "execution_start") { lv.ex = lvInit(ev); lv.follow = true; } else if (lv.ex) lvApply(lv.ex, ev); }
      if (d.events.length) { lv.since = d.last_seq; lvRender(); lvPreview(); lbSync(); }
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
function lvSwitchTo(id) { lvAttach(id); clearTimeout(lv.timer); lvPoll(); }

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
$("lvPreview").addEventListener("click", guard(async (ev) => {  // preview browser: lightbox yang mengikuti frame terbaru
  const a = ev.target.closest("a.uat-zoom"); if (!a || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
  ev.preventDefault(); ev.stopPropagation();
  const live = !LV_TERMINAL.includes(lv.ex?.status), n = lvFrames().length;
  // ada frame per step: buka pemutar (live: mulai dari frame terbaru, selesai: putar dari awal); jika tidak, gambar tunggal
  if (n && lbPlay(live ? n - 1 : 0, { play: !live })) return;
  await uatOpenImage(a.href, a.dataset.title, { live });
}));
$("lvSteps").addEventListener("click", guard(async (ev) => {
  const fr = ev.target.closest("[data-lv-frame]");
  if (fr) { const i = lvFrames().findIndex((x) => x.s.frame === fr.dataset.lvFrame); if (i >= 0) lbPlay(i); return; }
  const b = ev.target.closest("[data-lv-shot]"); if (!b) return;
  const url = await uatBlob(`/executions/${lv.ex.id}/files/${b.dataset.lvShot}`);
  try { await uatOpenImage(url, `Screenshot · ${lv.ex.suite}`); } finally { URL.revokeObjectURL(url); }
}));
