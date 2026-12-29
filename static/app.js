const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => (n === null || n === undefined ? "-" : Number(n).toLocaleString("id-ID", { maximumFractionDigits: 1 }));
const STATUS = {
  queued: ["secondary", "antre"], checking_before: ["info", "cek sebelum"], running: ["primary", "berjalan"],
  checking_after: ["info", "cek sesudah"], finished: ["success", "selesai"], stopped: ["warning", "dihentikan"], failed: ["danger", "gagal"],
};

/* ---------- API ---------- */
const FIELD_LABEL = { users: "User", spawn_rate: "Spawn /dtk", duration: "Durasi", processes: "Proses CPU", url: "URL", expect_status: "Status sukses", max_p95_ms: "SLO p95", max_fail_pct: "SLO gagal" };
const apiError = (d) => (Array.isArray(d)
  ? "Isian belum benar. " + d.map((e) => { const f = (e.loc || []).filter((x) => typeof x === "string").pop(); return `${FIELD_LABEL[f] || f}: ${e.msg}`; }).join("; ")
  : d);
async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", "X-API-Token": $("token").value || localStorage.getItem("token") || "" };
  const res = await fetch("/api" + path, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("json") ? await res.json() : await res.text();
  if (res.status === 401) { $("token").classList.remove("d-none"); }
  if (!res.ok) throw new Error(typeof data === "string" ? data : apiError(data.detail) || res.statusText);
  return data;
}
function toast(msg, kind = "primary") {
  const t = $("toast"); t.className = `toast align-items-center border-0 text-bg-${kind}`;
  $("toastBody").textContent = msg; bootstrap.Toast.getOrCreateInstance(t, { delay: 4500 }).show();
}
/* Hasil run di-polling tiap 1,5 dtk: tulis DOM hanya bila isinya berubah, dan pertahankan posisi gulir serta
   <details> yang terbuka, agar pembaca tidak terlempar kembali ke atas. */
function setHtml(el, html) {
  if (el._html === html) return;
  const sel = "details, pre, .dbw-rows, .table-responsive";
  const keep = [...el.querySelectorAll(sel)].map((n) => [n.open, n.scrollTop, n.scrollLeft]);
  el.innerHTML = html; el._html = html;
  el.querySelectorAll(sel).forEach((n, i) => {
    if (!keep[i]) return;
    const [open, top, left] = keep[i];
    if (n.tagName === "DETAILS") n.open = open;
    n.scrollTop = top; n.scrollLeft = left;
  });
}
const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, "danger"); } };

/* ---------- navigasi ---------- */
const TITLES = { run: "Uji Beban", builder: "Scenario · Form", scenario: "Scenario · YAML", conns: "Koneksi DB & Redis", checks: "Cek & Query DB/Redis", history: "Riwayat", watch: "Watch Redis", guide: "Panduan", uathome: "UAT · Ringkasan", uat: "UAT · Impor Script", uatsuites: "UAT · Test Suites", uatlive: "UAT · Live Execution", uathistory: "UAT · Execution & Laporan", uatbase: "UAT · Baseline Visual", uatrec: "UAT · Recorder" };
// URL per halaman agar back/refresh tetap di halaman yang sama
const ROUTES = { run: "run", "scenario-form": "builder", "scenario-yaml": "scenario", history: "history", connections: "conns", checks: "checks", watch: "watch", guide: "guide", "uat-home": "uathome", uat: "uat", "uat-suites": "uatsuites", "uat-live": "uatlive", "uat-history": "uathistory", "uat-baseline": "uatbase", "uat-recorder": "uatrec" };
const HASH_OF = Object.fromEntries(Object.entries(ROUTES).map(([h, p]) => [p, h]));
const go = (page) => { location.hash = "#" + HASH_OF[page]; };
function show(page) {
  for (const p of Object.keys(TITLES)) $("page-" + p).hidden = p !== page;
  const scn = page === "builder" || page === "scenario";
  document.querySelectorAll(".menu-link").forEach((a) => {
    const on = a.dataset.page === page || (scn && a.dataset.group === "scenario");
    a.classList.toggle("active", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  $("scnSwitch").hidden = !scn; $("jumpBar").hidden = page !== "builder";
  $("scnSwitch").querySelectorAll("[data-page]").forEach((a) => a.classList.toggle("active", a.dataset.page === page));
  $("pageTitle").textContent = TITLES[page]; toggleMenu(false);
  document.title = TITLES[page] + " · TestForge";
  window.liveWatchShow(page === "watch");
  if (page === "history") loadHistory();
  if (page === "uathome") window.uatHomeLoad();
  if (page === "uat") window.uatLoad();
  if (page === "uatsuites") window.uatSuitesLoad();
  window.uatLiveShow(page === "uatlive");
  if (page === "uathistory") window.uatHistoryLoad();
  if (page === "uatbase") window.uatBaselineLoad();
  window.uatRecShow(page === "uatrec");
  if (page === "run") refreshRunInfo();
  if (page === "builder") window.builderLoad();
  if (page === "conns" || page === "checks") window.loadConns();
  if (page === "checks") showCheckScenario();
}
const route = () => show(ROUTES[location.hash.slice(1)] || "run");
/* lompat ke bagian Form Scenario: dibangun ulang tiap form dirender */
function buildJump() {
  const heads = [...document.querySelectorAll("#builder .card-title, #builder > .row > .col-12 > .d-flex > h5")];
  $("jumpBar").innerHTML = heads.map((h, i) => { h.id = h.id || `bsec-${i}`; return `<a href="#${HASH_OF.builder}" data-jump="${h.id}">${esc(h.textContent.replace(/\s*\(.*$/, ""))}</a>`; }).join("");
}
// daftar isi panduan: gulir tanpa mengubah hash
document.querySelector("#page-guide").addEventListener("click", (ev) => {
  const a = ev.target.closest("[data-g]"); if (!a) return;
  ev.preventDefault();
  scrollTo({ top: $(a.dataset.g).getBoundingClientRect().top + scrollY - (a.closest("#page-guide") ? 150 : 90), behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
});
new MutationObserver(buildJump).observe($("builder"), { childList: true });
$("jumpBar").addEventListener("click", (ev) => {
  const a = ev.target.closest("[data-jump]"); if (!a) return;
  ev.preventDefault();  // jangan ubah hash; cukup gulir
  const el = $(a.dataset.jump), top = el.getBoundingClientRect().top + scrollY - $("scnSwitch").offsetHeight - 90;
  scrollTo({ top, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
});
window.addEventListener("hashchange", route);
const drawerMq = matchMedia("(max-width: 991.98px)");
function toggleMenu(on) {
  const was = $("menu").classList.contains("show");
  $("menu").classList.toggle("show", on); $("menuBackdrop").classList.toggle("show", on);
  $("menuToggle").setAttribute("aria-expanded", String(on));
  document.body.classList.toggle("menu-open", on);  // kunci gulir latar saat drawer terbuka
  if (on && !was) $("menu").querySelector(".menu-link").focus();
  if (!on && was && drawerMq.matches) $("menuToggle").focus();
}
$("menuToggle").addEventListener("click", () => toggleMenu(!$("menu").classList.contains("show")));
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("menu").classList.contains("show")) toggleMenu(false); });
drawerMq.addEventListener("change", () => toggleMenu(false));
$("menuBackdrop").addEventListener("click", () => toggleMenu(false));
/* desktop: menu bisa diciutkan jadi ikon saja agar area hasil lebih lebar; pilihan diingat */
function setCollapsed(on, animate = false) {
  // animasi hanya saat diklik, bukan saat halaman dimuat
  document.body.classList.toggle("menu-anim", animate);
  document.body.classList.toggle("menu-collapsed", on);
  const b = $("menuCollapse"), label = on ? "Lebarkan menu navigasi" : "Ciutkan menu navigasi";
  b.setAttribute("aria-pressed", String(on)); b.setAttribute("aria-label", label); b.title = on ? "Lebarkan menu" : "Ciutkan menu";
  b.firstElementChild.className = `ti ti-layout-sidebar-left-${on ? "expand" : "collapse"} fs-4`;
  localStorage.setItem("menuCollapsed", on ? "1" : "");
}
// nama menu sebagai tooltip, terlihat saat menu hanya menampilkan ikon
document.querySelectorAll(".menu-link").forEach((a) => { a.title = a.querySelector("span").textContent; });
$("menuCollapse").addEventListener("click", () => setCollapsed(!document.body.classList.contains("menu-collapsed"), true));
setCollapsed(!!localStorage.getItem("menuCollapsed"));
$("token").addEventListener("change", () => localStorage.setItem("token", $("token").value));

/* ---------- scenario ---------- */
const ed = $("editor");
ed.addEventListener("input", () => localStorage.setItem("scenario", ed.value));
ed.addEventListener("keydown", (e) => {
  if (e.key === "Tab") { e.preventDefault(); const s = ed.selectionStart; ed.setRangeText("  ", s, ed.selectionEnd, "end"); }
});
const loadExample = guard(async () => { ed.value = await api("/example"); localStorage.setItem("scenario", ed.value); });
$("exampleBtn").addEventListener("click", loadExample);

const refreshSaved = guard(async () => {
  const names = await api("/scenarios");
  $("savedList").innerHTML = '<option value="">Scenario tersimpan…</option>' + names.map((n) => `<option>${esc(n)}</option>`).join("");
});
$("savedList").addEventListener("change", guard(async (e) => {
  if (!e.target.value) return;
  ed.value = await api("/scenarios/" + e.target.value); $("saveName").value = e.target.value; localStorage.setItem("scenario", ed.value);
}));
$("saveBtn").addEventListener("click", guard(async () => {
  const name = $("saveName").value.trim();
  await api("/scenarios/" + encodeURIComponent(name), { method: "PUT", body: { scenario: ed.value } });
  toast("Tersimpan: " + name, "success"); refreshSaved();
}));
$("validateBtn").addEventListener("click", async () => {
  try {
    const s = await api("/scenario/validate", { method: "POST", body: { scenario: ed.value } });
    const p = s.proxy;
    const eps = s.endpoints.map((e) => `<div class="sum-row"><span><span class="badge bg-label-primary me-1">${esc(e.method)}</span><span class="mono">${esc(e.path)}</span>${e.enabled ? "" : ' <span class="badge bg-label-secondary">off</span>'}</span>
      <span class="text-muted">w${e.weight} · ${e.payload_mode === "none" ? "tanpa payload" : fmt(e.payload_size) + " payload"}</span></div>`).join("");
    const chk = s.checks.map((c) => `<span class="badge bg-label-${c.type === "db" ? "primary" : "danger"} me-1">${esc(c.type)}:${esc(c.name)}</span>`).join("") || '<span class="text-muted">tidak ada</span>';
    $("summary").innerHTML = `<div class="alert alert-success py-2">Scenario valid</div>
      <div class="sum-row"><span>Host</span><b class="mono">${esc(s.host)}</b></div>
      <div class="sum-row"><span>Proxy</span><b>${esc(p.mode)}${p.mode === "mixed" ? " (" + Math.round(p.ratio * 100) + "%)" : ""}</b></div>
      <h6 class="mt-3">Endpoint (${s.endpoints.length})</h6>${eps}<h6 class="mt-3">Cek</h6>${chk}`;
    $("runInfo").textContent = `Scenario "${s.name}" → ${s.host}`;
  } catch (e) {
    $("summary").innerHTML = `<div class="alert alert-danger" style="white-space:pre-wrap">${esc(e.message)}</div>`;
  }
});

/* ---------- run ---------- */
let viewing = null, scenarioInfo;  // undefined = belum divalidasi, null = tidak valid
const toasted = new Set();
const ACTIVE = ["queued", "checking_before", "running", "checking_after"];
$("proxyMode").addEventListener("change", () => { $("ratioWrap").hidden = $("proxyMode").value !== "mixed"; });
$("ratio").addEventListener("input", () => { $("ratioVal").textContent = $("ratio").value + "%"; });

/* preset jenis uji: hanya mengisi form, tetap bisa diubah manual */
const PRESETS = {
  smoke: { users: 5, rate: 1, duration: "1m", hint: "Smoke: beban minimal untuk memastikan endpoint hidup dan scenario benar." },
  load: { users: 50, rate: 5, duration: "5m", hint: "Load: beban normal yang diperkirakan; lihat apakah SLO terpenuhi." },
  stress: { users: 200, rate: 20, duration: "10m", hint: "Stress: di atas beban normal untuk mencari batas. Untuk titik patah per tahap, pakai pola beban step di Form Pengaturan." },
  soak: { users: 50, rate: 5, duration: "1h", hint: "Soak: beban sedang dalam waktu lama untuk menemukan kebocoran memori/koneksi." },
};
const updateRamp = () => { $("rampEst").textContent = Math.ceil((+$("users").value || 0) / (+$("rate").value || 1)); updateProcs(); updatePlan(); };

/* ---------- jumlah proses Locust ---------- */
let SYS = { cpu_count: 1, processes_supported: false, users_per_process: 100 };
const procKey = () => "procs:" + (isCustom() ? "custom" : "scn");
function fillProcs() {
  const custom = isCustom(), el = $("procs");
  const opts = Array.from({ length: SYS.cpu_count }, (_, i) => i + 1);
  // locustfile kustom: default 1 proses dan tanpa "Otomatis", karena hitungan di variabel modul tidak terbagi antar proses
  el.innerHTML = (custom ? "" : '<option value="">Otomatis</option>') + opts.map((n) => `<option value="${n}">${n} proses</option>`).join("");
  const saved = localStorage.getItem(procKey());
  el.value = saved !== null && [...el.options].some((o) => o.value === saved) ? saved : custom ? "1" : "";
  el.disabled = !SYS.processes_supported;
  updateProcs();
}
function updateProcs() {
  const el = $("procs"), help = $("procsHelp");
  if (!el || !help) return;
  if (!SYS.processes_supported) {
    help.textContent = SYS.unknown ? "Info mesin tidak tersedia (restart server console); run memakai 1 proses." : "Multi-proses tidak didukung di sistem ini (Windows); run memakai 1 proses.";
    return;
  }
  const users = +$("users").value || 1, auto = Math.max(1, Math.min(SYS.cpu_count, Math.ceil(users / SYS.users_per_process)));
  if (isCustom()) {
    help.textContent = +el.value > 1
      ? "Perhatian: hitungan yang disimpan di variabel modul locustfile (mis. ringkasan akhir) hanya mencakup satu proses. Statistik request tetap digabung."
      : "1 proses disarankan untuk locustfile kustom. Naikkan bila CPU penguji penuh (lihat tab Mesin Penguji).";
  } else {
    help.textContent = el.value === ""
      ? `Otomatis: ${auto} proses untuk ${users} user (1 per ${SYS.users_per_process} user, maks ${SYS.cpu_count} core).`
      : `Mesin ini punya ${SYS.cpu_count} core. Lebih banyak proses = beban lebih besar dari satu mesin.`;
  }
}
const procsValue = () => ($("procs").value === "" ? null : +$("procs").value);
$("procs").addEventListener("change", () => { localStorage.setItem(procKey(), $("procs").value); updateProcs(); });
document.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
  const p = PRESETS[b.dataset.preset];
  $("users").value = p.users; $("rate").value = p.rate; $("duration").value = p.duration; $("presetHint").textContent = p.hint;
  document.querySelectorAll("[data-preset]").forEach((x) => x.classList.toggle("active", x === b)); updateRamp();
}));
for (const id of ["users", "rate", "duration"]) $(id).addEventListener("input", () => {
  document.querySelectorAll("[data-preset]").forEach((x) => x.classList.remove("active")); updateRamp();
});

/* ---------- sumber uji: scenario YAML atau locustfile kustom ---------- */
let LF = [], customWatchState = null, customDbWatchState = null;
const isCustom = () => $("srcCustom").checked;
const envKey = (f) => "lfenv:" + f;
const isQuick = () => $("srcQuick").checked;
function applySource() {
  const custom = isCustom(), quick = isQuick();
  localStorage.setItem("src", custom ? "custom" : quick ? "quick" : "scenario");
  $("customWrap").hidden = !custom;
  document.querySelectorAll(".custom-only").forEach((el) => { el.hidden = !custom; });
  document.querySelectorAll(".quick-only").forEach((el) => { el.hidden = !quick; });
  document.querySelectorAll(".scn-only").forEach((el) => { el.hidden = custom || quick; });
  $("ratioWrap").hidden = custom || quick || $("proxyMode").value !== "mixed";
  fillProcs();
  refreshRunInfo();
}
for (const id of ["srcScenario", "srcCustom", "srcQuick"]) $(id).addEventListener("change", applySource);

/* ---------- uji cepat 1 endpoint ---------- */
const Q_FIELDS = { method: "qMethod", url: "qUrl", expect: "qExpect", headers: "qHeaders", body: "qBody", body_type: "qBodyType", proxy: "qProxy", p95: "qP95", fail: "qFail" };
function quickSave() {
  const o = Object.fromEntries(Object.entries(Q_FIELDS).map(([k, id]) => [k, $(id).value]));
  o.tls = $("qTls").checked;
  localStorage.setItem("quick", JSON.stringify(o));
}
function quickLoad() {
  let o = {};
  try { o = JSON.parse(localStorage.getItem("quick") || "{}"); } catch { /* isi rusak: mulai dari form kosong */ }
  for (const [k, id] of Object.entries(Q_FIELDS)) if (o[k] !== undefined) $(id).value = o[k];
  if (o.tls !== undefined) $("qTls").checked = o.tls;
}
function quickSpec() {
  const headers = {}, cookies = {};
  for (const line of $("qHeaders").value.split("\n")) {
    const i = line.indexOf(":"); if (i < 1) continue;
    const k = line.slice(0, i).trim(), v = line.slice(i + 1).trim();
    if (k.toLowerCase() === "cookie") v.split(";").forEach((p) => { const j = p.indexOf("="); if (j > 0) cookies[p.slice(0, j).trim()] = p.slice(j + 1).trim(); });
    else headers[k] = v;
  }
  const num = (id) => ($(id).value === "" ? null : Number($(id).value));
  const url = $("qUrl").value.trim();
  if (!url) throw new Error("Isi URL lengkap endpoint yang diuji, atau tempel perintah cURL.");
  return { method: $("qMethod").value, url, headers, cookies, body: $("qBody").value || null, body_type: $("qBodyType").value,
    expect_status: $("qExpect").value.split(/[,\s]+/).filter(Boolean).map(Number), proxy: $("qProxy").value.trim() || null,
    verify_tls: $("qTls").checked, max_p95_ms: num("qP95"), max_fail_pct: num("qFail") };
}
document.querySelectorAll("[data-q]").forEach((el) => el.addEventListener("input", () => { quickSave(); if (isQuick()) refreshRunInfo(); }));
$("qCurlBtn").addEventListener("click", guard(async () => {
  const c = await api("/quick/curl", { method: "POST", body: { curl: $("qCurl").value } });
  $("qMethod").value = c.method; $("qUrl").value = c.url; $("qBodyType").value = c.body_type; $("qBody").value = c.body || "";
  const ck = Object.entries(c.cookies).map(([k, v]) => `${k}=${v}`).join("; ");
  $("qHeaders").value = Object.entries(c.headers).map(([k, v]) => `${k}: ${v}`).concat(ck ? [`Cookie: ${ck}`] : []).join("\n");
  $("qTls").checked = c.verify_tls; $("qCurlBox").open = false;
  quickSave(); refreshRunInfo();
  const secret = Object.keys(c.headers).some((k) => /authorization|token|api-key/i.test(k)) || ck;
  toast(secret ? "Form terisi. Header token/cookie ikut tersalin; ganti dengan ${ENV} bila tidak ingin tersimpan di folder run." : "Form terisi dari cURL.", secret ? "warning" : "success");
}));
$("qToScn").addEventListener("click", guard(async () => {
  const yaml = await api("/quick/yaml", { method: "POST", body: quickSpec() });
  if (!confirm("Ganti isi editor scenario dengan endpoint ini? Scenario yang belum disimpan akan tertimpa.")) return;
  ed.value = yaml; localStorage.setItem("scenario", yaml);
  $("srcScenario").checked = true; applySource();
  toast("Scenario dibuat. Tambah endpoint lain di halaman Scenario.", "success"); go("builder");
}));

const envHint = (e) => (e.computed ? "(dihitung di file)" : e.default === null ? "(tanpa default)" : e.default === "" ? '"" (kosong)' : e.default);
function renderCustomForm() {
  const f = LF.find((x) => x.name === $("cFile").value);
  $("cUpdateBtn").hidden = !f?.updatable;
  if (!f) {
    $("cTags").innerHTML = '<span class="text-muted small">-</span>'; $("cEnv").innerHTML = ""; $("cEnvN").textContent = 0; $("cDocBox").hidden = true;
    return;
  }
  if (f.error) $("cDocLine").innerHTML = `<span class="text-danger">File tidak bisa dibaca: ${esc(f.error)}</span>`;
  else $("cDocLine").textContent = f.doc.split("\n")[0] || "Tanpa docstring.";
  $("cDocBox").hidden = !f.doc; $("cDoc").textContent = f.doc;
  $("cTags").innerHTML = f.tags.map((t) => `<label><input type="checkbox" value="${esc(t)}" data-ctag>${esc(t)}</label>`).join("")
    || '<span class="text-muted small">File tidak memakai @tag; semua task akan berjalan.</span>';
  const ws = JSON.parse(localStorage.getItem("lfwatch:" + f.name) || "null");
  customWatchState = window.watchFromConfig(ws);
  const syncWatch = () => {
    $("cWatchState").textContent = customWatchState.enabled ? "aktif" : "mati";
    $("cWatchState").className = `badge ms-1 bg-label-${customWatchState.enabled ? "primary" : "secondary"}`;
    localStorage.setItem("lfwatch:" + f.name, JSON.stringify(window.watchToConfig(customWatchState)));
  };
  window.mountWatchEditor($("cWatch"), customWatchState, syncWatch, { narrow: true }); syncWatch();
  // query DB awal & akhir run, disimpan per file seperti Watch Redis
  customDbWatchState = window.dbWatchFromConfig(JSON.parse(localStorage.getItem("lfdbwatch:" + f.name) || "null"));
  const syncDbWatch = () => {
    const on = customDbWatchState.enabled;
    $("cDbWatchState").textContent = on ? "aktif" : "mati";
    $("cDbWatchState").className = `badge ms-1 bg-label-${on ? "primary" : "secondary"}`;
    localStorage.setItem("lfdbwatch:" + f.name, JSON.stringify(window.dbWatchToConfig(customDbWatchState)));
  };
  window.mountDbWatchEditor($("cDbWatch"), customDbWatchState, syncDbWatch, { narrow: true }); syncDbWatch();
  const saved = JSON.parse(localStorage.getItem(envKey(f.name)) || "{}");
  $("cEnvN").textContent = f.env.length;
  $("cEnv").innerHTML = f.env.map((e, i) => `<div class="col-sm-6"><label class="form-label small mb-0" for="cenv${i}">${esc(e.name)}</label>
    <input id="cenv${i}" class="form-control form-control-sm mono" data-cenv="${esc(e.name)}" ${e.secret ? 'type="password" autocomplete="off" data-secret="1"' : ""}
      placeholder="${esc(envHint(e))}" title="default: ${esc(envHint(e))}" value="${e.secret ? "" : esc(saved[e.name] ?? "")}"></div>`).join("");
}
$("cFile").addEventListener("change", () => { localStorage.setItem("lffile", $("cFile").value); renderCustomForm(); refreshRunInfo(); });
$("cTags").addEventListener("change", refreshRunInfo);
$("cEnv").addEventListener("input", (ev) => {
  const el = ev.target; if (!el.dataset.cenv || el.dataset.secret) return;
  const k = envKey($("cFile").value), saved = JSON.parse(localStorage.getItem(k) || "{}");
  if (el.value) saved[el.dataset.cenv] = el.value; else delete saved[el.dataset.cenv];
  localStorage.setItem(k, JSON.stringify(saved));
});
const loadLocustfiles = guard(async () => {
  if (window.loadConns && !(window.CONNS || []).length) await window.loadConns();
  LF = await api("/locustfiles");
  const keep = localStorage.getItem("lffile");
  $("cFile").innerHTML = LF.length ? LF.map((f) => `<option ${f.name === keep ? "selected" : ""}>${esc(f.name)}</option>`).join("") : '<option value="">(folder locustfiles/ kosong)</option>';
  renderCustomForm();
});
$("cUpdateBtn").addEventListener("click", guard(async () => {
  const btn = $("cUpdateBtn"), name = $("cFile").value;
  btn.disabled = true;
  try {
    const r = await api(`/locustfiles/${encodeURIComponent(name)}/update`, { method: "POST" });
    if (!r.changed) { toast(`${name} sudah versi terbaru`); return; }
    localStorage.setItem("lffile", name);
    await loadLocustfiles(); refreshRunInfo();
    const info = [r.tags_added.length && `tag baru: ${r.tags_added.join(", ")}`, r.tags_removed.length && `tag hilang: ${r.tags_removed.join(", ")}`].filter(Boolean);
    toast([`${name} diperbarui. Pilih ulang tag dan isi lagi env rahasia`, ...info].join(". "), r.tags_removed.length ? "warning" : "success");
  } finally { btn.disabled = false; }
}));
const customTags = () => [...document.querySelectorAll("[data-ctag]:checked")].map((x) => x.value);
// "" = kirim string kosong (mis. PROXY_URL="" untuk mematikan proxy); field kosong = pakai default file
const customEnv = () => Object.fromEntries([...document.querySelectorAll("[data-cenv]")].filter((x) => x.value.trim())
  .map((x) => [x.dataset.cenv, x.value.trim() === '""' ? "" : x.value.trim()]));

/* Salah target dengan beban besar bisa menjatuhkan server produksi: minta konfirmasi dulu. */
const BIG_LOAD_USERS = 200;
const isLocalTarget = (url) => {
  try { return /^(localhost|127(\.\d+){3}|0\.0\.0\.0|\[::1\])$/.test(new URL(url).hostname); }
  catch { return false; }  // alamat tidak diketahui: anggap bukan lokal
};
function confirmBigLoad(target, users, duration) {
  if (users < BIG_LOAD_USERS || isLocalTarget(target)) return true;
  return confirm(`Beban besar akan dikirim.\n\nTarget: ${target || "alamat diatur di dalam locustfile"}\nUser: ${users}\nDurasi: ${duration}\n\n`
    + "Pastikan ini bukan server produksi, atau Anda sudah punya izin pemiliknya.\n\nLanjutkan?");
}
let starting = false;
async function runStarted(id) {
  viewing = id; toast("Run dimulai", "success");
  await polling; await poll();  // poll lama (bila ada) dibuang hasilnya karena viewing sudah berganti
  revealResults();
}
const startRun = guard(async () => {
  const users = +$("users").value, duration = $("duration").value.trim();
  if (isQuick()) {
    if (!confirmBigLoad($("qUrl").value.trim(), users, duration)) return;
    const r = await api("/runs/quick", { method: "POST", body: {
      spec: quickSpec(), users: +$("users").value, spawn_rate: +$("rate").value, duration: $("duration").value.trim(), processes: procsValue() } });
    await runStarted(r.id); return;
  }
  if (isCustom()) {
    if (!$("cFile").value) throw new Error("Belum ada locustfile. Salin file .py ke folder locustfiles/ dulu.");
    if (!confirmBigLoad(customEnv().LOCUST_HOST, users, duration)) return;
    const r = await api("/runs/custom", { method: "POST", body: {
      file: $("cFile").value, tags: customTags(), env: customEnv(), users: +$("users").value, spawn_rate: +$("rate").value, duration: $("duration").value.trim(),
      watch: window.watchToConfig(customWatchState), watch_db: window.dbWatchToConfig(customDbWatchState), processes: procsValue() || 1 } });
    await runStarted(r.id); return;
  }
  const mode = $("proxyMode").value || null;
  // divalidasi ulang agar konfirmasi memakai target dan pola beban dari isi editor saat ini
  const s = await api("/scenario/validate", { method: "POST", body: { scenario: ed.value } });
  const shaped = s.shape.type !== "constant";
  if (!confirmBigLoad(s.host, shaped ? s.shape.max_users : users, shaped ? fmtDur(s.shape.total_seconds) : duration)) return;
  const r = await api("/runs", { method: "POST", body: {
    scenario: ed.value, users: +$("users").value, spawn_rate: +$("rate").value, duration: $("duration").value.trim(),
    proxy_mode: mode, proxy_ratio: mode === "mixed" ? $("ratio").value / 100 : null, run_checks: $("runChecks").checked,
    processes: procsValue() } });
  await runStarted(r.id);
});
$("startBtn").addEventListener("click", async () => {
  if (starting) return;
  starting = true; $("startBtn").disabled = true;
  try { await startRun(); } finally { starting = false; $("startBtn").disabled = !$("liveDot").hidden; }
});
// panel atur dan hasil bertumpuk di bawah 1200px: gulir ke hasil agar progres langsung terlihat
const revealResults = () => {
  if (innerWidth < 1200) $("runResults").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
};
$("stopBtn").addEventListener("click", guard(async () => { await api("/runs/stop", { method: "POST" }); toast("Menghentikan…", "warning"); }));

function valueCell(r) {
  if (!r) return '<span class="text-muted">-</span>';
  return r.error ? `<span class="text-danger small">${esc(r.error)}</span>` : `<span class="mono">${esc(JSON.stringify(r.value))}</span>`;
}
const failPct = (t) => (t && t.requests ? (t.failures / t.requests) * 100 : 0);
const fmtSize = (b) => (b >= 1048576 ? fmt(b / 1048576) + " MB" : b >= 1024 ? fmt(b / 1024) + " KB" : fmt(b) + " B");
const parseDur = (d) => {
  if (/^\d+$/.test(String(d))) return +d;
  let s = 0; for (const [, n, u] of String(d).matchAll(/(\d+)([hms])/g)) s += +n * { h: 3600, m: 60, s: 1 }[u];
  return s;
};
const pass = (v) => (v === true ? '<span class="badge bg-label-success">LOLOS</span>' : v === false ? '<span class="badge bg-label-danger">GAGAL</span>' : '<span class="badge bg-label-secondary">info</span>');

/* satu kartu per endpoint (list): metrik dalam grid yang membungkus sendiri, jadi tidak perlu geser ke samping */
function statCard(e, total) {
  const m = (label, val, cls = "") => `<div class="ep-m"><span title="${label}">${label}</span><b class="${cls}">${val}</b></div>`;
  const fp = failPct(e);
  const head = total
    ? '<span class="ep-title">Total semua endpoint</span>'
    : `<span class="badge bg-label-primary">${esc(e.method || "-")}</span><span class="ep-title">${esc(e.name)}</span>`;
  return `<article class="ep-card${total ? " ep-total" : ""}">
    <header class="ep-head">${head}<span class="ms-auto badge bg-label-${e.failures ? "danger" : "success"}">gagal ${fp.toFixed(fp && fp < 0.1 ? 2 : 1)}%</span></header>
    <div class="ep-ms">${m("Request", fmt(e.requests))}${m("Gagal", fmt(e.failures), e.failures ? "text-danger" : "")}
      ${m("Throttle", e.throttled ? fmt(e.throttled) : "-", e.throttled ? "text-warning" : "")}${m("RPS rata-rata", e.rps_avg === undefined ? "-" : fmt(e.rps_avg))}${m("RPS akhir", fmt(e.rps))}
      ${m("Gagal/s rata-rata", e.fail_s_avg === undefined ? "-" : fmt(e.fail_s_avg), e.fail_s_avg ? "text-danger" : "")}
      ${m("Median ms", fmt(e.median), "ep-lat")}${m("p90 ms", e.p90 === undefined ? "-" : fmt(e.p90), "ep-lat")}${m("p95 ms", fmt(e.p95), "ep-lat")}
      ${m("p99 ms", fmt(e.p99), "ep-lat")}${m("p99.9 ms", e.p999 === undefined ? "-" : fmt(e.p999), "ep-lat")}
      ${m("Avg ms", fmt(e.avg))}${m("Min ms", fmt(e.min))}${m("Max ms", fmt(e.max))}${m("Ukuran", e.avg_size === undefined ? "-" : fmtSize(e.avg_size))}</div>
  </article>`;
}

function renderProgress(run, active) {
  const total = parseDur(run.params.duration);
  const elapsed = Math.max(0, ((run.finished_at || Date.now() / 1000) - run.started_at));
  const pct = active ? Math.min(100, total ? (elapsed / total) * 100 : 0) : 100;
  const bar = $("progBar");
  bar.classList.toggle("done", !active && run.status !== "failed");
  bar.firstElementChild.style.width = pct.toFixed(1) + "%"; bar.setAttribute("aria-valuenow", Math.round(pct));
  $("progLabel").textContent = active ? (run.status === "running" ? "Waktu berjalan" : STATUS[run.status][1] + "…") : "Durasi run";
  $("progText").textContent = `${fmtDur(elapsed)} / ${fmtDur(total)}`;
}

/* kesimpulan otomatis setelah run selesai, supaya tidak perlu membaca semua tabel */
function renderVerdict(run, sum) {
  if (ACTIVE.includes(run.status)) { setHtml($("verdict"), ""); return; }
  const t = sum && sum.total, bad = [], warn = [];
  if (run.status === "failed") bad.push("Run gagal dijalankan: " + (run.error || "lihat tab Log"));
  if (run.mode === "locustfile" && run.exit_code) bad.push(`Skrip melaporkan pelanggaran (exit code ${run.exit_code}).`);
  for (const s of run.slo || []) if (s.passed === false) bad.push(`${s.name}: ${s.detail}`);
  for (const e of (run.checks || {}).evaluation || []) if (e.passed === false) bad.push(`Cek ${e.name}: ${e.detail}`);
  const fp = failPct(t);
  if (fp > 0) (fp > 1 ? bad : warn).push(`${fp.toFixed(2)}% request gagal (lihat tab Kegagalan)`);
  const bp = run.stage_report && run.stage_report.breakpoint;
  if (bp) warn.push(`Titik patah di tahap ${bp.stage} (${bp.users} user): ${bp.reasons.join("; ")}`);
  const thr = ((sum && sum.entries) || []).filter((e) => e.throttled).length;
  if (thr) warn.push(`${thr} endpoint kena kuota/rate limit (lihat tab Tahap & Kuota)`);
  for (const w of (run.resources || {}).warnings || []) warn.push("Mesin penguji: " + w);
  const wa = (run.watch || {}).alerts || [];
  if (wa.length) bad.push(`Watch Redis: ${wa.length} key sempat di bawah ${run.watch.config.alert_below} (kemungkinan oversell), mis. ${wa[0]}`);
  if ((run.watch || {}).error && !(run.watch.samples)) warn.push("Watch Redis tidak berjalan: " + run.watch.error);
  const wd = run.watch_db || {};
  if ((wd.alerts || []).length) bad.push(`Query DB: ${wd.alerts.join(", ")} di bawah ${wd.config.alert_below}`);
  const wdErr = (wd.queries || []).filter((q) => q.error);
  if (wd.error) warn.push("Query DB tidak berjalan: " + wd.error);
  else if (wdErr.length) warn.push(`Query DB: ${wdErr.length} query error (lihat tab Query DB)`);
  if (run.status === "stopped") warn.push("Run dihentikan manual sebelum durasi selesai.");
  const [cls, icon, title] = bad.length ? ["danger", "ti-circle-x", "Tidak lolos"] : warn.length ? ["warning", "ti-alert-circle", "Perlu ditinjau"] : ["success", "ti-circle-check", "Lolos"];
  const line = t ? `${fmt(t.requests)} request · gagal ${fp.toFixed(2)}% · median ${fmt(t.median)} ms · p95 ${fmt(t.p95)} ms` : "Tidak ada data request.";
  setHtml($("verdict"), `<div class="verdict bg-label-${cls}"><i class="ti ${icon}" aria-hidden="true"></i><div><b>${title}.</b> <span>${line}</span>
    ${bad.concat(warn).length ? `<ul>${bad.concat(warn).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${run.script_summary ? `<details class="script-box"><summary>Lihat ringkasan dari skrip</summary><pre class="script-summary">${esc(run.script_summary)}</pre></details>` : ""}</div></div>`);
}

function renderRatio(entries, total, run) {
  const otherScn = run && run.mode !== "locustfile" && (!scenarioInfo || run.name !== scenarioInfo.name);
  if (run && (run.mode === "locustfile" || otherScn)) {
    setHtml($("ratioBody"), `<p class="small text-muted mb-2">${run.mode === "locustfile" ? "Locustfile kustom: bobot task tidak dibaca" : "Run ini bukan dari scenario yang sedang dibuka"}, jadi yang ditampilkan porsi request yang benar-benar terkirim.</p>`
      + (entries.map((e) => { const pct = total ? (e.requests / total) * 100 : 0;
        return `<div class="ratio-row"><span class="text-truncate" title="${esc(e.name)}"><span class="badge bg-label-primary me-1">${esc(e.method)}</span>${esc(e.name)}</span>
          <div class="ratio-bar"><div style="width:${pct.toFixed(1)}%"></div></div><span class="text-end mono">${pct.toFixed(1)}%</span></div>`; }).join("")
      || '<div class="empty-state">Belum ada request.</div>'));
    return;
  }
  const s = scenarioInfo;
  if (!s) return;
  const eps = s.endpoints.filter((e) => e.enabled);
  const wsum = eps.reduce((a, e) => a + e.weight, 0) || 1;
  const actual = (name) => entries.filter((x) => x.name === name || x.name.startsWith(name + " [")).reduce((a, x) => a + x.requests, 0);
  const seq = s.flow === "sequence";
  setHtml($("ratioBody"), `<p class="small text-muted mb-2">${seq ? "Flow <b>sequence</b>: tiap user menjalankan semua endpoint berurutan, jadi bobot tidak dipakai." : "Porsi request per endpoint menurut bobot (<code>weight</code>) scenario, dibandingkan dengan yang benar-benar terkirim."}</p>
    <div class="ratio-row small text-muted"><span>Endpoint</span><span>Target</span><span class="text-end">Aktual</span></div>`
    + eps.map((e) => {
      const target = seq ? 100 / eps.length : (e.weight / wsum) * 100;
      const act = total ? (actual(e.name) / total) * 100 : null;
      return `<div class="ratio-row"><span class="text-truncate" title="${esc(e.name)}"><span class="badge bg-label-primary me-1">${esc(e.method)}</span>${esc(e.name)}</span>
        <div class="d-flex align-items-center gap-2"><div class="ratio-bar flex-grow-1"><div style="width:${target.toFixed(1)}%"></div></div><span class="mono small">${target.toFixed(1)}%</span></div>
        <span class="text-end mono">${act === null ? "-" : act.toFixed(1) + "%"}</span></div>`;
    }).join("") + (s.auth.type === "login" ? '<p class="small text-muted mt-2 mb-0">Request login (<code>auth_login</code>) ikut dihitung di total, jadi porsi aktual endpoint lain sedikit lebih kecil.</p>' : ""));
}

function render(run) {
  const [color, label] = STATUS[run.status] || ["secondary", run.status];
  for (const id of ["statusBadge", "runStatus"]) { $(id).className = `badge bg-label-${color}${id === "statusBadge" ? " status-link" : ""}`; $(id).textContent = label; }
  const active = ACTIVE.includes(run.status);
  $("liveDot").hidden = !active;
  $("runClose").hidden = active;
  $("startBtn").disabled = active || starting; $("stopBtn").disabled = !active;
  const live = run.live, sum = active ? (live || run.summary) : (run.summary || live);
  const t = sum && sum.total, p = run.params, au = sum && sum.auth;
  $("runHost").textContent = p.host || "";
  const shapeTxt = p.shape && p.shape.type !== "constant" ? `pola ${p.shape.type}, maks ${p.shape.max_users} user` : `${p.users} user · spawn ${p.spawn_rate}/dtk`;
  const procTxt = (p.processes || 1) > 1 ? ` · ${p.processes} proses` : "";
  $("runMeta").textContent = run.mode === "locustfile"
    ? `${run.id} · ${p.file}${p.tags && p.tags.length ? " · tag " + p.tags.join(", ") : ""} · ${shapeTxt}${procTxt}`
    : `${run.id} · ${shapeTxt}${procTxt} · proxy ${p.proxy_mode}` + (au ? ` · login ${au.logins} (gagal ${au.login_failures}), refresh ${au.refreshes}` : "");
  renderProgress(run, active);

  $("sUsers").textContent = fmt(live && active ? live.users : 0);
  if (t) {
    $("sReq").textContent = fmt(t.requests); $("sRps").textContent = fmt(active ? t.rps : 0);
    $("sFail").textContent = failPct(t).toFixed(1) + "%"; $("sFailN").textContent = fmt(t.failures);
    $("sMed").textContent = fmt(t.median); $("sP95").textContent = fmt(t.p95);
    setHtml($("statRows"), sum.entries.map((e) => statCard(e)).join("") || '<div class="empty-state">Belum ada request.</div>');
    // total hanya berguna sebagai pembanding bila endpoint lebih dari satu
    setHtml($("statTotal"), sum.entries.length > 1 ? statCard(t, true) : "");
  } else {
    for (const id of ["sReq", "sRps", "sFailN", "sMed", "sP95"]) $(id).textContent = "0";
    $("sFail").textContent = "0%";
    setHtml($("statRows"), '<div class="empty-state">Belum ada data. Angka muncul beberapa detik setelah run berjalan.</div>');
    setHtml($("statTotal"), "");
  }
  renderRatio((sum && sum.entries) || [], t && t.requests, run);

  const errs = (sum && sum.errors) || [];
  $("cntFail").textContent = errs.reduce((a, e) => a + e.occurrences, 0);
  $("cntFail").className = `badge rounded-pill ms-1 bg-label-${errs.length ? "danger" : "secondary"}`;
  setHtml($("errRows"), errs.map((e) => `<tr><td><span class="badge bg-label-primary">${esc(e.method)}</span></td><td class="fw-medium">${esc(e.name)}</td><td class="mono small">${esc(e.error)}</td><td class="text-end">${fmt(e.occurrences)}</td></tr>`).join("")
    || '<tr><td colspan="4" class="text-center text-muted py-4">Tidak ada kegagalan.</td></tr>');

  const exc = (sum && sum.exceptions) || [];
  $("cntExc").textContent = exc.length;
  $("cntExc").className = `badge rounded-pill ms-1 bg-label-${exc.length ? "danger" : "secondary"}`;
  setHtml($("excList"), exc.map((x) => `<details class="exc mb-2"><summary><span class="badge bg-label-danger me-2">${fmt(x.count)}×</span>${esc(x.msg)}</summary><pre class="result mt-2">${esc(x.traceback)}</pre></details>`).join("")
    || '<div class="empty-state">Tidak ada exception dari kode user Locust.</div>');

  const thr = ((sum && sum.entries) || []).filter((e) => e.throttled);
  $("quotaWrap").hidden = !thr.length; $("quotaEmpty").hidden = !!thr.length;
  setHtml($("quotaRows"), thr.map((e) => `<tr><td class="fw-medium">${esc(e.name)}</td><td class="text-end">${fmt(e.throttled)}</td>
    <td class="text-end">${e.first_throttle_after ?? "-"}</td><td>${esc(e.retry_after ?? "-")}</td></tr>`).join(""));
  const rep = run.stage_report;
  $("stageWrap").hidden = !rep; $("stageEmpty").hidden = !!rep;
  if (rep) {
    const bp = rep.breakpoint;
    setHtml($("breakAlert"), bp
      ? `<div class="alert alert-danger py-2"><b>Titik patah: tahap ${bp.stage} (${bp.users} user).</b> ${esc(bp.reasons.join("; "))}.</div>`
      : '<div class="alert alert-success py-2">Titik patah tidak terdeteksi: semua tahap dalam batas.</div>');
    setHtml($("stageRows"), rep.stages.map((s) => {
      const first = bp && s.stage === bp.stage;
      const badge = s.rps === null ? '<span class="badge bg-label-secondary">tanpa data</span>' : first ? '<span class="badge bg-label-danger">titik patah</span>'
        : s.breaking ? '<span class="badge bg-label-danger">melewati batas</span>' : '<span class="badge bg-label-success">aman</span>';
      return `<tr class="${first ? "table-danger" : ""}"><td class="fw-medium">${s.stage}</td><td class="text-end">${fmt(s.users)}</td><td>${s.from_s}–${s.to_s} dtk</td>
        <td class="text-end">${fmt(s.rps)}</td><td class="text-end">${fmt(s.p95)}</td><td class="text-end ${s.breaking ? "text-danger" : ""}">${s.fail_pct === null ? "-" : s.fail_pct + "%"}</td><td>${badge}</td></tr>`;
    }).join(""));
  }
  $("cntAna").hidden = !(thr.length || (rep && rep.breakpoint));

  const c = run.checks || {}, ev = c.evaluation || [], slo = run.slo || [];
  const verRows = Object.keys(c.after || c.before || {}).map((n) => {
    const e = ev.find((x) => x.name === n);
    return `<tr><td class="fw-medium">${esc(n)}</td><td>${valueCell((c.before || {})[n])}</td><td>${valueCell((c.after || {})[n])}</td><td>${e ? pass(e.passed) : ""} <span class="text-muted small">${esc(e ? e.detail : "")}</span></td></tr>`;
  }).join("") + slo.map((s) => `<tr><td class="fw-medium">${esc(s.name)}</td><td></td><td></td><td>${pass(s.passed)} <span class="text-muted small">${esc(s.detail)}</span></td></tr>`).join("");
  setHtml($("evalRows"), verRows || `<tr><td colspan="4" class="text-center text-muted py-4">${active ? "SLO dan cek DB/Redis dievaluasi setelah run selesai." : "Scenario ini tidak punya SLO atau cek DB/Redis."}</td></tr>`);
  const nFail = slo.concat(ev).filter((x) => x.passed === false).length, nAll = slo.length + ev.length;
  $("cntVer").hidden = !nAll; $("cntVer").textContent = nFail ? `${nFail} gagal` : `${nAll} lolos`;
  $("cntVer").className = `badge rounded-pill ms-1 bg-label-${nFail ? "danger" : "success"}`;

  renderCharts(run.id, (sum && sum.series) || []);
  renderResources(run);
  window.renderWatch(run);
  window.renderDbWatch(run);
  renderVerdict(run, sum);
  $("dlInfo").textContent = `Unduhan untuk run ${run.id} (${new Date(run.started_at * 1000).toLocaleString("id-ID")}).`;
  if (logTabOpen()) loadLog();
  if (run.error && !toasted.has(run.id)) { toasted.add(run.id); toast(run.error, "danger"); }
}

/* ---------- grafik live (mengikuti tab Charts di UI Locust) ---------- */
let charts = null, chartRun = null;
function mkChart(id, sets) {
  const right = sets.find((s) => s.y === "y1");
  const scales = { x: { ticks: { maxTicksLimit: 10 }, title: { display: true, text: "detik" } },
    y: { position: "left", beginAtZero: true, title: { display: true, text: sets[0].axis || sets[0].label } } };
  if (right) scales.y1 = { position: "right", beginAtZero: true, grid: { drawOnChartArea: false }, title: { display: true, text: right.label } };
  return new Chart($(id), {
    type: "line",
    data: { labels: [], datasets: sets.map((s) => ({ label: s.label, data: [], borderColor: s.c, backgroundColor: s.c, borderWidth: 2, pointRadius: 0, tension: 0.25, stepped: !!s.step, yAxisID: s.y })) },
    options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } }, scales },
  });
}
function renderCharts(id, series) {
  $("chartWrap").hidden = !series.length; $("chartEmpty").hidden = !!series.length;
  if (!window.Chart || !series.length) return;
  if (!charts || chartRun !== id) {
    if (charts) Object.values(charts).forEach((c) => c.destroy());
    charts = { rps: mkChart("chartRps", [{ label: "Req/s", c: "#00bad1", y: "y" }, { label: "Gagal/s", c: "#ea5455", y: "y1" }]),
      lat: mkChart("chartLat", [{ label: "Median", c: "#28c76f", y: "y", axis: "ms" }, { label: "p95", c: "#ff9f43", y: "y", axis: "ms" }]),
      users: mkChart("chartUsers", [{ label: "User", c: "#7367f0", y: "y", step: true }]) };
    chartRun = id;
  }
  const labels = series.map((p) => p.t);
  const set = (ch, ...arrs) => { ch.data.labels = labels; arrs.forEach((a, i) => { ch.data.datasets[i].data = a; }); ch.update("none"); };
  set(charts.rps, series.map((p) => p.rps), series.map((p) => p.fail));
  set(charts.lat, series.map((p) => p.p50 ?? null), series.map((p) => p.p95));
  set(charts.users, series.map((p) => p.users));
  renderEpChart(id, series);
}

/* grafik per endpoint: series[i].eps = {"GET nama": [rps, gagal/s, p95]} */
const EP_COLORS = ["#7367f0", "#00bad1", "#ff9f43", "#28c76f", "#ea5455", "#8e44ad", "#2c7be5", "#b8860b", "#e83e8c", "#4b4b4b"];
let epChart = null, epChartRun = null, epSeries = [];
function renderEpChart(id, series) {
  epSeries = series;
  const names = [...new Set(series.flatMap((p) => Object.keys(p.eps || {})))];
  $("epChartWrap").hidden = !names.length;
  if (!names.length) return;
  const pick = $("epPick"), cur = pick.value;
  if (pick.options.length - 1 !== names.length || epChartRun !== id) {
    pick.innerHTML = '<option value="">Semua (gabung)</option>' + names.map((n) => `<option>${esc(n)}</option>`).join("");
    pick.value = names.includes(cur) ? cur : "";
  }
  if (!epChart || epChartRun !== id) {
    if (epChart) epChart.destroy();
    epChart = mkChart("chartEp", [{ label: "-", c: EP_COLORS[0], y: "y" }]);
    epChartRun = id;
  }
  const k = +$("epMetric").value, shown = pick.value ? [pick.value] : names;
  epChart.data.labels = series.map((p) => p.t);
  epChart.data.datasets = shown.map((n) => {
    const c = EP_COLORS[names.indexOf(n) % EP_COLORS.length];
    return { label: n, data: series.map((p) => (p.eps && p.eps[n] ? p.eps[n][k] : null)), borderColor: c, backgroundColor: c,
      borderWidth: 2, pointRadius: 0, tension: 0.25, spanGaps: true, yAxisID: "y" };
  });
  epChart.options.scales.y.title.text = $("epMetric").selectedOptions[0].text;
  epChart.update("none");
}
for (const id of ["epMetric", "epPick"]) $(id).addEventListener("change", () => { if (epChartRun) renderEpChart(epChartRun, epSeries); });

/* ---------- sumber daya mesin penguji ---------- */
let resCharts = null, resRun = null;
function renderResources(run) {
  const r = run.resources, ok = r && r.summary && r.summary.samples;
  $("resCard").hidden = !ok; $("resEmpty").hidden = !!ok;
  if (!ok) return;
  const s = r.summary, i = r.info || {};
  const tile = (label, v, unit, bad) => `<div class="col-6 col-md-3"><div class="p-2 rounded ${bad ? "bg-label-danger" : "bg-label-secondary"}"><div class="small">${label}</div><div class="fw-semibold">${fmt(v.max)}${unit}</div><div class="small opacity-75">rata-rata ${fmt(v.avg)}${unit}</div></div></div>`;
  setHtml($("resTiles"), tile("CPU host (puncak)", s.cpu, "%", s.cpu.max >= 85) + tile("CPU Locust", s.proc_cpu, "%", false) + tile("RAM host", s.mem, "%", s.mem.max >= 90)
    + tile("RAM Locust", s.proc_mem_mb, " MB", false) + tile("Disk terpakai", s.disk, "%", s.disk.max >= 90) + tile("Disk tulis", s.disk_write_mbs, " MB/s", false)
    + tile("Net kirim", s.net_tx_kbs, " KB/s", false) + tile("Net terima", s.net_rx_kbs, " KB/s", false));
  setHtml($("resWarn"), (r.warnings || []).map((w) => `<div class="alert alert-warning py-2">${esc(w)}</div>`).join(""));
  $("resInfo").textContent = `Mesin penguji: ${i.cpu_count} CPU, RAM ${fmt(i.mem_total_mb)} MB, disk ${i.disk_total_gb} GB. Bukan metrik server target.`;
  if (!window.Chart) return;
  const ser = r.series || [], labels = ser.map((p) => p.t);
  if (!resCharts || resRun !== run.id) {
    if (resCharts) { resCharts.a.destroy(); resCharts.b.destroy(); }
    resCharts = { a: mkChart("chartCpu", [{ label: "CPU host %", c: "#7367f0", y: "y" }, { label: "CPU Locust %", c: "#ff9f43", y: "y1" }]),
      b: mkChart("chartMem", [{ label: "RAM host %", c: "#00bad1", y: "y" }, { label: "RAM Locust MB", c: "#28c76f", y: "y1" }]) };
    resRun = run.id;
  }
  const put = (ch, a, b) => { ch.data.labels = labels; ch.data.datasets[0].data = a; ch.data.datasets[1].data = b; ch.update("none"); };
  put(resCharts.a, ser.map((p) => p.cpu), ser.map((p) => p.proc_cpu));
  put(resCharts.b, ser.map((p) => p.mem), ser.map((p) => p.proc_mem_mb));
}

/* ---------- log & unduhan ---------- */
const logTabOpen = () => $("logTabBtn").classList.contains("active") && !$("page-run").hidden;
const loadLog = guard(async () => {
  if (!viewing) return;
  const el = $("logOut"), atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 8;
  el.textContent = (await api(`/runs/${viewing}/log`)) || "(log kosong)";
  if (atBottom) el.scrollTop = el.scrollHeight;
});
$("logTabBtn").addEventListener("shown.bs.tab", loadLog);
$("logRefresh").addEventListener("click", loadLog);

/* unduh lewat fetch agar header token ikut terkirim */
async function download(path, filename) {
  const r = await fetch("/api" + path, { headers: { "X-API-Token": $("token").value || localStorage.getItem("token") || "" } });
  if (!r.ok) throw new Error(r.status === 404 ? "File belum tersedia untuk run ini." : "Gagal mengunduh: " + r.status);
  const url = URL.createObjectURL(await r.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 5000);
}
document.querySelectorAll("[data-report]").forEach((b) => b.addEventListener("click", guard(async () => {
  if (!viewing) throw new Error("Belum ada run yang ditampilkan.");
  await download(`/runs/${viewing}/report?format=${b.dataset.report}`, `${viewing}_report.${b.dataset.report}`);
})));
document.querySelectorAll("[data-csv]").forEach((b) => b.addEventListener("click", guard(async () => {
  if (!viewing) throw new Error("Belum ada run yang ditampilkan.");
  await download(`/runs/${viewing}/csv/${b.dataset.csv}`, `${viewing}_${b.dataset.csv}.csv`);
})));

/* pola beban mengambil alih users/spawn rate/durasi */
const fmtDur = (s) => (s >= 3600 ? `${Math.floor(s / 3600)}j${Math.floor((s % 3600) / 60)}m` : s >= 60 ? `${Math.floor(s / 60)}m${Math.round(s % 60) ? Math.round(s % 60) + "s" : ""}` : `${Math.round(s)}s`);
function updatePlan() {
  const target = isQuick() ? $("qUrl").value.trim() : isCustom() ? $("cFile").value : scenarioInfo?.host;
  const shaped = !isQuick() && !isCustom() && scenarioInfo && scenarioInfo.shape.type !== "constant";
  const load = shaped ? `pola beban <b>${esc(scenarioInfo.shape.type)}</b> (maks ${scenarioInfo.shape.max_users} user)`
    : `<b>${esc($("users").value || "0")} user</b> selama <b>${esc($("duration").value || "-")}</b>`;
  setHtml($("runPlan"), target ? `Siap dijalankan: ${load} ke <span class="mono">${esc(target)}</span>`
    : isQuick() ? "Isi URL di langkah 1 untuk mulai." : isCustom() ? "Pilih file locustfile di langkah 1." : scenarioInfo === undefined ? "Memeriksa scenario…" : "Scenario belum valid, perbaiki dulu.");
}
async function refreshRunInfo() {
  await applyRunInfo();
  updatePlan();
}
async function applyRunInfo() {
  if (isQuick()) {
    for (const id of ["users", "rate", "duration"]) $(id).disabled = false;
    document.querySelectorAll("[data-preset]").forEach((b) => { b.disabled = false; });
    $("shapeNote").hidden = true;
    const url = $("qUrl").value.trim();
    $("runInfo").textContent = url ? `Uji cepat: ${$("qMethod").value} ${url}` : "Uji cepat 1 endpoint: isi URL atau tempel cURL.";
    return;
  }
  if (isCustom()) {
    for (const id of ["users", "rate", "duration"]) $(id).disabled = false;
    document.querySelectorAll("[data-preset]").forEach((b) => { b.disabled = false; });
    $("shapeNote").hidden = true;
    const tags = customTags();
    $("runInfo").textContent = $("cFile").value ? `Locustfile ${$("cFile").value}${tags.length ? " · tag " + tags.join(", ") : " · semua task"}` : "Belum ada locustfile.";
    return;
  }
  try {
    const s = await api("/scenario/validate", { method: "POST", body: { scenario: ed.value } });
    scenarioInfo = s;
    const on = s.shape.type !== "constant";
    for (const id of ["users", "rate", "duration"]) $(id).disabled = on;
    document.querySelectorAll("[data-preset]").forEach((b) => { b.disabled = on; });
    $("shapeNote").hidden = !on;
    if (on) $("shapeNote").innerHTML = `<b>Pola beban: ${esc(s.shape.type)}</b> · ${s.shape.stages} tahap, maks ${s.shape.max_users} user, total ${fmtDur(s.shape.total_seconds)}. Users, preset, dan durasi diatur oleh pola.`;
    const n = s.endpoints.filter((e) => e.enabled).length;
    $("runInfo").textContent = `Scenario "${s.name}" siap dijalankan.`;
    const row = (k, v) => `<div class="sum-row"><span>${k}</span><b class="text-end">${v}</b></div>`;
    $("scnSummary").innerHTML = row("Nama", esc(s.name)) + row("Target", `<span class="mono">${esc(s.host)}</span>`)
      + row("Endpoint aktif", `${n} dari ${s.endpoints.length}`)
      + row("Proxy", esc(s.proxy.mode) + (s.proxy.mode === "mixed" ? ` (${Math.round(s.proxy.ratio * 100)}%)` : ""))
      + (s.auth.type === "login" ? row("Login", `${s.auth.accounts} akun`) : "")
      + row("Cek DB/Redis", s.checks.length ? `${s.checks.length} cek` : '<span class="text-muted">tidak ada</span>')
      + row("Query DB", s.watch_db ? `<span class="text-primary">aktif</span> · ${s.watch_db.queries.length} query, awal &amp; akhir` : '<span class="text-muted">mati</span>')
      + row("Watch Redis", s.watch ? `<span class="text-primary">aktif</span> · <span class="sum-trunc mono small" title="${esc(s.watch.pattern || s.watch.keys.join(", "))}">${esc(s.watch.pattern || s.watch.keys.length + " key")}</span>` : '<span class="text-muted">mati</span>');
    $("scnSummary").insertAdjacentHTML("beforeend", window.connProblemsAlert(s.connection_problems));
    renderRatio([], 0);
  } catch (e) {
    scenarioInfo = null; $("shapeNote").hidden = true;
    $("runInfo").textContent = "Scenario belum valid.";
    $("scnSummary").innerHTML = `<div class="alert alert-danger py-2 mb-0 small" style="white-space:pre-wrap">${esc(e.message)}</div>`;
    setHtml($("ratioBody"), '<div class="empty-state">Scenario belum valid, rasio tidak bisa dihitung.</div>');
  }
}

/* profil koneksi yang dirujuk scenario tetapi belum ada: diperingatkan sebelum run, bukan baru ketahuan di hasil cek */
window.connProblemsAlert = (probs) => (probs && probs.length ? `<div class="alert alert-warning py-2 small mt-2 mb-0">
  <b>Profil koneksi belum siap.</b> Cek/Watch yang memakainya akan error:
  <ul class="mb-1 ps-3">${probs.map((p) => `<li><code>${esc(p.name)}</code> (${p.type === "db" ? "DB" : "Redis"}) ${esc(p.problem)} · dipakai di ${esc(p.used_in.join(", "))}
    ${p.problem === "belum dibuat" ? ` · <a href="#connections" data-newconn="${esc(p.name)}" data-type="${esc(p.type)}">Buat sekarang</a>` : ""}</li>`).join("")}</ul>
  Buat di <a href="#connections">Koneksi DB &amp; Redis</a> dengan nama persis sama, atau ganti nama koneksi di scenario.</div>` : "");

// "Buat sekarang": buka form koneksi dengan nama & tipe yang dirujuk scenario sudah terisi
document.addEventListener("click", (ev) => {
  const a = ev.target.closest("[data-newconn]"); if (!a) return;
  window.PREFILL_CONN = { name: a.dataset.newconn, type: a.dataset.type };
});

/* Tanpa run aktif atau run yang dipilih dari Riwayat, area hasil dikosongkan (tidak otomatis menampilkan run terakhir). */
function setConfigOpen(open) {
  $("runConfig").classList.toggle("collapsed", !open);
  $("cfgToggle").setAttribute("aria-expanded", String(open));
  $("cfgToggle").innerHTML = `<i class="ti ti-chevron-${open ? "up" : "down"} me-1" aria-hidden="true"></i>${open ? "Sembunyikan" : "Ubah pengaturan"}`;
  $("cfgToggle").hidden = open && $("runResults").hidden;  // tanpa hasil, form selalu terbuka
}
$("cfgToggle").addEventListener("click", () => setConfigOpen($("runConfig").classList.contains("collapsed")));
function setIdle(on) {
  const changed = $("runResults").hidden !== on;
  $("runIdle").hidden = !on; $("runResults").hidden = on; $("runTabs").hidden = on;
  if (changed) setConfigOpen(on);
  if (on) {
    for (const id of ["statusBadge"]) { $(id).className = "badge bg-label-secondary status-link"; $(id).textContent = "idle"; }
    $("liveDot").hidden = true; $("startBtn").disabled = false; $("stopBtn").disabled = true;
  }
}
/* Deret waktu live disimpan di klien; server hanya mengirim titik baru (?series_since=) agar payload tidak tumbuh seiring durasi run. */
const liveSeries = { id: null, pts: [] };
let polling = null, offline = false;
const poll = () => polling || (polling = pollOnce()
  .then(() => { if (offline) toast("Server console tersambung lagi", "success"); offline = false; })
  .catch((e) => {
    const down = e instanceof TypeError;  // fetch gagal: server mati atau jaringan putus
    if (!down) toast(e.message, "danger");
    else if (!offline) toast("Server console tidak bisa dihubungi. Pastikan `python -m stresstest serve` masih berjalan.", "danger");
    offline = offline || down;
  })
  .finally(() => { polling = null; }));
async function pollOnce() {
  if (document.hidden) return;  // tab tersembunyi: tidak perlu polling
  const before = viewing;
  const { current } = await api("/runs");
  if (viewing !== before) return;  // pengguna menutup/mengganti hasil selagi menunggu
  const id = current || viewing;
  if (!id) { setIdle(true); return; }
  if (liveSeries.id !== id) { liveSeries.id = id; liveSeries.pts = []; }
  const since = liveSeries.pts.length ? liveSeries.pts[liveSeries.pts.length - 1].t : 0;
  let run;
  try { run = await api(`/runs/${id}?series_since=${since}`); }
  catch (e) { if (/tidak ditemukan/.test(e.message)) { viewing = null; setIdle(true); return; } throw e; }
  if (viewing !== before) return;
  if (run.live) {
    liveSeries.pts = liveSeries.pts.concat(run.live.series || []).slice(-1500);  // batas sama dengan server
    run.live.series = liveSeries.pts;
  }
  viewing = id; setIdle(false); render(run);
}
$("runClose").addEventListener("click", () => { viewing = null; setIdle(true); });
setInterval(poll, 1500);
document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
updateRamp();

/* ---------- cek DB & Redis ---------- */
/* halaman Cek & Query: sebutkan scenario yang dipakai tombol "Jalankan sekarang" dan profil yang belum ada */
const showCheckScenario = guard(async () => {
  try {
    const v = await api("/scenario/validate", { method: "POST", body: { scenario: ed.value } });
    $("checkScn").textContent = `Scenario "${v.name}" (yang terbuka di halaman Scenario) · ${v.checks.length} cek`;
    $("checkConnWarn").innerHTML = window.connProblemsAlert(v.connection_problems);
  } catch { $("checkScn").textContent = "Scenario di halaman Scenario belum valid."; $("checkConnWarn").innerHTML = ""; }
});
$("runChecksBtn").addEventListener("click", guard(async () => {
  const res = await api("/checks/run", { method: "POST", body: { scenario: ed.value } });
  const rows = Object.values(res);
  $("checkRows").innerHTML = rows.length ? rows.map((r) => `<tr><td class="fw-medium">${esc(r.name)}</td><td><span class="badge bg-label-${r.type === "db" ? "primary" : "danger"}">${esc(r.type)}</span></td>
    <td>${valueCell(r)}</td><td>${r.ms} ms</td><td>${r.error ? '<span class="badge bg-label-danger">error</span>' : '<span class="badge bg-label-success">ok</span>'}</td></tr>`).join("")
    : '<tr><td colspan="5" class="text-center text-muted py-4">Scenario tidak punya checks.</td></tr>';
}));
function adhoc(btn, out, path, body) {
  $(btn).addEventListener("click", async () => {
    $(out).hidden = false; $(out).textContent = "…";
    try { $(out).textContent = JSON.stringify(await api(path, { method: "POST", body: body() }), null, 2); }
    catch (e) { $(out).textContent = "Error: " + e.message; }
  });
}
adhoc("dbBtn", "dbOut", "/checks/db", () => ({ connection: $("dbConn").value || null, url: $("dbConn").value ? null : $("dbUrl").value || null, query: $("dbQuery").value }));
adhoc("rdBtn", "rdOut", "/checks/redis", () => ({ connection: $("rdConn").value || null, url: $("rdConn").value ? null : $("rdUrl").value || null, command: $("rdCmd").value }));

/* ---------- riwayat ---------- */
let histLimit = 30;
const loadHistory = guard(async () => {
  const { history, total } = await api(`/runs?limit=${histLimit}`);
  const more = (total || 0) > history.length;
  $("histMore").hidden = !more || histLimit >= 1000;
  $("histRows").innerHTML = history.map((h) => {
    const [color, label] = STATUS[h.status] || ["secondary", h.status];
    const busy = ACTIVE.includes(h.status);
    return `<tr><td class="hist-check"><input class="form-check-input" type="checkbox" data-sel="${h.id}" ${busy ? "disabled" : ""} aria-label="Pilih run ${esc(h.name)}"></td>
      <td class="text-nowrap">${new Date(h.started_at * 1000).toLocaleString("id-ID")}</td><td>${esc(h.name)}</td><td><span class="badge bg-label-${color}">${label}</span></td>
      <td>${h.params.users}</td><td>${esc(h.params.proxy_mode)}</td><td class="text-end">${fmt(h.requests)}</td><td class="text-end">${fmt(h.failures)}</td><td class="text-end">${fmt(h.p95)}</td>
      <td class="text-end"><button class="btn btn-sm btn-label-primary" data-view="${h.id}">Lihat</button>
      <button class="btn btn-sm btn-label-secondary" data-dl="${h.id}">CSV</button>
      <button class="btn btn-sm btn-label-danger" data-del="${h.id}" ${busy ? "disabled title=\"Run masih berjalan\"" : "title=\"Hapus run\""} aria-label="Hapus run ${esc(h.name)}"><i class="ti ti-trash" aria-hidden="true"></i></button></td></tr>`;
  }).join("") || '<tr><td colspan="10" class="text-center text-muted py-4">Belum ada run.</td></tr>';
  $("histCount").textContent = !history.length ? "" : more ? `${history.length} dari ${total} run` : `${history.length} run`;
  $("histAll").checked = false; syncHistSel();
  document.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => {
    if (!$("liveDot").hidden && b.dataset.view !== viewing) toast("Ada run yang sedang berjalan, jadi itu yang ditampilkan. Hasil lama bisa dibuka setelah run selesai atau dihentikan.", "warning");
    viewing = b.dataset.view; if (location.hash === "#run") route(); else go("run"); poll(); }));
  document.querySelectorAll("[data-dl]").forEach((b) => b.addEventListener("click", guard(() => download(`/runs/${b.dataset.dl}/csv/stats`, `${b.dataset.dl}_stats.csv`))));
  document.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => deleteRuns([b.dataset.del])));
});

const selectedRuns = () => [...document.querySelectorAll("[data-sel]:checked")].map((c) => c.dataset.sel);
function syncHistSel() {
  const n = selectedRuns().length;
  $("histDelSel").disabled = !n;
  $("histDelSel").innerHTML = `<i class="ti ti-trash me-1" aria-hidden="true"></i>Hapus terpilih${n ? ` (${n})` : ""}`;
}
$("histRows").addEventListener("change", (e) => { if (e.target.dataset.sel) syncHistSel(); });
$("histAll").addEventListener("change", (e) => {
  document.querySelectorAll("[data-sel]:not(:disabled)").forEach((c) => { c.checked = e.target.checked; });
  syncHistSel();
});
$("histDelSel").addEventListener("click", () => deleteRuns(selectedRuns()));
$("histMore").addEventListener("click", () => { histLimit = Math.min(1000, histLimit + 30); loadHistory(); });

async function deleteRuns(ids) {
  if (!ids.length || !confirm(ids.length === 1 ? "Hapus run ini beserta CSV, log, dan laporannya?" : `Hapus ${ids.length} run beserta CSV, log, dan laporannya?`)) return;
  const failed = [];
  for (const id of ids) {
    try { await api("/runs/" + id, { method: "DELETE" }); if (viewing === id) viewing = null; }
    catch (e) { failed.push(e.message); }
  }
  if (failed.length) toast(`${failed.length} run gagal dihapus: ${failed[0]}`, "danger");
  else toast(ids.length === 1 ? "Run dihapus" : `${ids.length} run dihapus`, "success");
  loadHistory();
}

/* ---------- init ---------- */
(async () => {
  // tunggu connections.js / watch.js / builder.js selesai dimuat (dipakai saat init)
  if (document.readyState === "loading") await new Promise((r) => document.addEventListener("DOMContentLoaded", r, { once: true }));
  $("token").value = localStorage.getItem("token") || "";
  if (localStorage.getItem("scenario")) ed.value = localStorage.getItem("scenario"); else await loadExample();
  if (localStorage.getItem("src") === "custom") $("srcCustom").checked = true;
  if (localStorage.getItem("src") === "quick") $("srcQuick").checked = true;
  quickLoad();
  try { SYS = await api("/system"); } catch { SYS.unknown = true; } // server belum di-restart: endpoint /system belum ada
  fillProcs();
  await loadLocustfiles();
  refreshSaved(); poll(); applySource(); route();
})();
