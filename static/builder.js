/* Form Pengaturan: mengedit scenario lewat form, sinkron dua arah dengan editor YAML (lihat app.js). */
let M = null; // model UI
const B = $("builder");
const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"];
const OPS = ["==", "!=", ">", ">=", "<", "<=", "contains"];
const BUILTIN_VARS = ["uuid", "email", "seq", "now", "now_ms", "rand_int:1:100", "rand_str:12"];

/* ---------- konversi scenario <-> model UI ---------- */
const toPairs = (o) => Object.entries(o || {}).map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)]);
const fromPairs = (a) => Object.fromEntries((a || []).filter(([k]) => k.trim()).map(([k, v]) => [k.trim(), v]));
const empty = (v) => v === undefined || v === null || (Array.isArray(v) && !v.length) || (typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length);
const jt = (v) => (empty(v) ? "" : typeof v === "string" ? v : JSON.stringify(v, null, 2));
const numOrU = (s) => (s === "" || s === null || s === undefined ? undefined : Number(s));
const csvInts = (s) => String(s).split(/[,\s]+/).filter(Boolean).map(Number);

function toUI(sc) {
  const p = sc.proxy || {}, th = sc.thresholds || {};
  return {
    name: sc.name || "scenario", host: sc.host || "http://", verify_tls: sc.verify_tls !== false, http_client: sc.http_client || "fast",
    wait_min: sc.wait_min ?? "", wait_max: sc.wait_max ?? "", headers: toPairs(sc.headers), cookies: toPairs(sc.cookies), flow: sc.flow || "random",
    proxy: { mode: p.mode || "none", ratio: Math.round((p.ratio ?? 0.5) * 100), urls: [...(p.urls || [])] },
    thresholds: { max_fail_pct: th.max_fail_pct ?? "", max_p95_ms: th.max_p95_ms ?? "", max_avg_ms: th.max_avg_ms ?? "" },
    shape: (() => {
      const s = sc.shape || {};
      return { type: s.type || "constant", spawn_rate: s.spawn_rate ?? "", step_users: s.step_users ?? "", step_seconds: s.step_seconds ?? "", steps: s.steps ?? "",
        from_users: s.from_users ?? "", to_users: s.to_users ?? "", seconds: s.seconds ?? "", base_users: s.base_users ?? "", spike_users: s.spike_users ?? "",
        base_seconds: s.base_seconds ?? "", spike_seconds: s.spike_seconds ?? "", recover_seconds: s.recover_seconds ?? "", stages: jt(s.stages) };
    })(),
    auth: (() => {
      const a = sc.auth || {}, l = a.login || {};
      return { type: a.type || "none", method: l.method || "POST", path: l.path || "/login", headers: toPairs(l.headers), body: jt(l.body), body_type: l.body_type || "json",
        token_path: l.token_path || "", expect_cookie: (l.expect_cookie || []).join(", "), expect_status: (l.expect_status || []).join(", "), credentials: jt(l.credentials), timeout: l.timeout ?? "",
        header: a.header || "Authorization", prefix: a.prefix ?? "Bearer ", refresh_on_status: (a.refresh_on_status || [401]).join(", "), refresh_every_seconds: a.refresh_every_seconds ?? "" };
    })(),
    endpoints: (sc.endpoints || []).map((e) => {
      const pl = e.payload || {};
      return {
        name: e.name || "", method: e.method || "GET", path: e.path || "/", weight: e.weight ?? 1, enabled: e.enabled !== false, use_auth: e.auth !== false,
        timeout: e.timeout ?? "", headers: toPairs(e.headers), cookies: toPairs(e.cookies), query: toPairs(e.query), _open: false,
        payload: { mode: pl.mode || "none", order: pl.order || "sequential", body_type: pl.body_type || "json", body: jt(pl.body),
          items: jt(pl.items), variables: jt(pl.variables), max_combinations: pl.max_combinations ?? "" },
        expect_status: (e.expect_status || []).join(", "), throttle_status: (e.throttle_status || []).join(", "),
        expect_json: jt(e.expect_json), throttle_json: jt(e.throttle_json), expect_text: e.expect_text || "",
        extract: toPairs(e.extract),
        slo: { max_fail_pct: e.slo?.max_fail_pct ?? "", max_p95_ms: e.slo?.max_p95_ms ?? "", max_avg_ms: e.slo?.max_avg_ms ?? "" },
      };
    }),
    checks: (sc.checks || []).map((c) => ({
      type: c.type || "db", name: c.name || "", url: c.url || "", connection: c.connection || "", query: c.query || "", params: jt(c.params), command: c.command || "", field: c.field || "",
      hasExpect: !!c.expect, ex: { mode: c.expect?.mode || "delta", op: c.expect?.op || "==", value: c.expect ? String(c.expect.value) : "" },
    })),
    watch: window.watchFromConfig(sc.watch),
    watch_db: window.dbWatchFromConfig(sc.watch_db),
    _testTarget: "",
  };
}

function fromUI() {
  const errors = [];
  const parse = (txt, label, kind) => {
    if (!txt.trim()) return undefined;
    try { return JSON.parse(txt); } catch { errors.push(`${label}: JSON tidak valid`); return undefined; }
  };
  const sc = { name: M.name, host: M.host };
  if (!M.verify_tls) sc.verify_tls = false;
  if (M.http_client !== "fast") sc.http_client = M.http_client;
  if (numOrU(M.wait_min) !== undefined) sc.wait_min = numOrU(M.wait_min);
  if (numOrU(M.wait_max) !== undefined) sc.wait_max = numOrU(M.wait_max);
  const gh = fromPairs(M.headers); if (Object.keys(gh).length) sc.headers = gh;
  const gc = fromPairs(M.cookies); if (Object.keys(gc).length) sc.cookies = gc;
  if (M.flow !== "random") sc.flow = M.flow;
  const px = { mode: M.proxy.mode };
  if (M.proxy.mode === "mixed") px.ratio = M.proxy.ratio / 100;
  const urls = M.proxy.urls.map((u) => u.trim()).filter(Boolean);
  if (urls.length) px.urls = urls;
  if (px.mode !== "none" || urls.length) sc.proxy = px;
  const th = {};
  for (const k of ["max_fail_pct", "max_p95_ms", "max_avg_ms"]) if (numOrU(M.thresholds[k]) !== undefined) th[k] = numOrU(M.thresholds[k]);
  if (Object.keys(th).length) sc.thresholds = th;

  const S = M.shape;
  if (S.type !== "constant") {
    const o = { type: S.type };
    const put = (k) => { if (numOrU(S[k]) !== undefined) o[k] = numOrU(S[k]); };
    put("spawn_rate");
    ({ step: ["step_users", "step_seconds", "steps"], ramp: ["from_users", "to_users", "seconds"],
      spike: ["base_users", "spike_users", "base_seconds", "spike_seconds", "recover_seconds"], custom: [] })[S.type].forEach(put);
    if (S.type === "custom") { const v = parse(S.stages, "shape stages"); if (v !== undefined) o.stages = v; }
    sc.shape = o;
  }
  const A = M.auth;
  if (A.type === "login") {
    const lg = { method: A.method, path: A.path };
    const lh = fromPairs(A.headers); if (Object.keys(lh).length) lg.headers = lh;
    if (A.body.trim()) {
      if (A.body_type !== "json") lg.body_type = A.body_type;
      if (A.body_type === "raw") lg.body = A.body; else { const v = parse(A.body, "auth body"); if (v !== undefined) lg.body = v; }
    }
    const cr = parse(A.credentials, "auth credentials"); if (cr !== undefined) lg.credentials = cr;
    if (A.token_path.trim()) lg.token_path = A.token_path.trim();
    if (A.expect_cookie.trim()) lg.expect_cookie = A.expect_cookie.split(",").map((x) => x.trim()).filter(Boolean);
    if (A.expect_status.trim()) lg.expect_status = csvInts(A.expect_status);
    if (numOrU(A.timeout) !== undefined) lg.timeout = numOrU(A.timeout);
    sc.auth = { type: "login", login: lg, header: A.header, prefix: A.prefix, refresh_on_status: csvInts(A.refresh_on_status) };
    if (numOrU(A.refresh_every_seconds)) sc.auth.refresh_every_seconds = numOrU(A.refresh_every_seconds);
  }

  sc.endpoints = M.endpoints.map((e, i) => {
    const L = `endpoint ${e.name || i + 1}`, o = { name: e.name, method: e.method, path: e.path };
    if (+e.weight !== 1) o.weight = +e.weight;
    if (!e.enabled) o.enabled = false;
    if (!e.use_auth) o.auth = false;
    const h = fromPairs(e.headers); if (Object.keys(h).length) o.headers = h;
    const ck = fromPairs(e.cookies); if (Object.keys(ck).length) o.cookies = ck;
    const q = fromPairs(e.query); if (Object.keys(q).length) o.query = q;
    const pl = e.payload, p = {};
    if (pl.mode !== "none") p.mode = pl.mode;
    if (pl.mode !== "none" && pl.order !== "sequential") p.order = pl.order;
    if (pl.mode === "items") { const v = parse(pl.items, `${L} items`); if (v !== undefined) p.items = v; }
    if (pl.mode === "combine") {
      const v = parse(pl.variables, `${L} variables`); if (v !== undefined) p.variables = v;
      if (numOrU(pl.max_combinations) !== undefined) p.max_combinations = numOrU(pl.max_combinations);
    }
    if (pl.body.trim()) {
      if (pl.body_type !== "json") p.body_type = pl.body_type;
      if (pl.body_type === "raw") p.body = pl.body; else { const v = parse(pl.body, `${L} body`); if (v !== undefined) p.body = v; }
    }
    if (Object.keys(p).length) o.payload = p;
    if (numOrU(e.timeout) !== undefined) o.timeout = numOrU(e.timeout);
    if (e.expect_status.trim()) o.expect_status = csvInts(e.expect_status);
    if (e.throttle_status.trim()) o.throttle_status = csvInts(e.throttle_status);
    const ej = parse(e.expect_json, `${L} expect_json`); if (ej !== undefined) o.expect_json = ej;
    const tj = parse(e.throttle_json, `${L} throttle_json`); if (tj !== undefined) o.throttle_json = tj;
    if (e.expect_text.trim()) o.expect_text = e.expect_text;
    const ex = fromPairs(e.extract); if (Object.keys(ex).length) o.extract = ex;
    const slo = {};
    for (const k of ["max_fail_pct", "max_p95_ms", "max_avg_ms"]) if (numOrU(e.slo[k]) !== undefined) slo[k] = numOrU(e.slo[k]);
    if (Object.keys(slo).length) o.slo = slo;
    return o;
  });

  const coerce = (s) => (/^-?\d+(\.\d+)?$/.test(s.trim()) ? Number(s) : s);
  const checks = M.checks.map((c) => {
    const o = { type: c.type, name: c.name };
    if (c.connection) o.connection = c.connection; else o.url = c.url;
    if (c.type === "db") { o.query = c.query; const pr = parse(c.params, `cek ${c.name || "db"} params`); if (pr !== undefined) o.params = pr; } else { o.command = c.command; if (c.field.trim()) o.field = c.field.trim(); }
    if (c.hasExpect) o.expect = { mode: c.ex.mode, op: c.ex.op, value: coerce(c.ex.value) };
    return o;
  });
  if (checks.length) sc.checks = checks;
  const w = window.watchToConfig(M.watch); if (w) sc.watch = w;
  const wd = window.dbWatchToConfig(M.watch_db); if (wd) sc.watch_db = wd;
  return { sc, errors };
}

/* ---------- sinkron ke editor ---------- */
let timer = null;
function scheduleSync() { clearTimeout(timer); timer = setTimeout(sync, 350); }
/* nomor urut sync: respons dari sync lama (mis. sebelum koneksi dipilih) bisa tiba belakangan
   dan tidak boleh menimpa YAML/status hasil perubahan yang lebih baru */
let syncSeq = 0;
async function sync() {
  const seq = ++syncSeq;
  const { sc, errors } = fromUI();
  const st = $("bStatus");
  if (errors.length) { st.innerHTML = `<div class="alert alert-warning py-2 mb-3">${errors.map(esc).join("<br>")}</div>`; return; }
  try {
    const dumped = await api("/scenario/dump", { method: "POST", body: { data: sc } });
    if (seq !== syncSeq) return;
    ed.value = dumped;
    localStorage.setItem("scenario", ed.value);
    const v = await api("/scenario/validate", { method: "POST", body: { scenario: ed.value } });
    if (seq !== syncSeq) return;
    const sh = v.shape.type === "constant" ? "" : ` Pola ${v.shape.type}: ${v.shape.stages} tahap, maks ${v.shape.max_users} user, total ${fmtDur(v.shape.total_seconds)}.`;
    st.innerHTML = `<div class="alert alert-success py-2 mb-3"><i class="ti ti-check me-1"></i>Scenario valid dan sudah disinkronkan ke editor YAML.${esc(sh)}</div>`
      + window.connProblemsAlert(v.connection_problems);
  } catch (e) {
    if (seq !== syncSeq) return;
    st.innerHTML = `<div class="alert alert-danger py-2 mb-3" style="white-space:pre-wrap">${esc(e.message)}</div>`;
  }
}

/* ---------- render ---------- */
const attr = (s) => esc(s);
const inp = (p, v, o = {}) => `<input class="form-control ${o.cls || ""}" data-p="${p}" data-t="${o.t || "str"}" type="${o.type || "text"}" value="${attr(v)}" placeholder="${attr(o.ph || "")}" ${o.step ? `step="${o.step}"` : ""}>`;
const sel = (p, v, opts) => `<select class="form-select" data-p="${p}" data-t="str">${opts.map((x) => `<option ${x === v ? "selected" : ""}>${x}</option>`).join("")}</select>`;
const sw = (p, v, label) => `<div class="form-check form-switch"><input class="form-check-input" type="checkbox" data-p="${p}" data-t="bool" ${v ? "checked" : ""}><label class="form-check-label">${label}</label></div>`;
const area = (p, v, rows, ph, t = "str") => `<textarea class="form-control code-editor" rows="${rows}" spellcheck="false" data-p="${p}" data-t="${t}" placeholder="${attr(ph)}">${esc(v)}</textarea>`;
const field = (label, html, cls = "col-md-6", hint = "") => `<div class="${cls}"><label class="form-label">${label}</label>${html}${hint ? `<div class="form-text">${hint}</div>` : ""}</div>`;

function kv(p, pairs, kph, vph) {
  const rows = pairs.map((pair, i) => `<div class="input-group input-group-sm mb-1 flex-nowrap kv-row">
      <input class="form-control" data-p="${p}.${i}.0" data-t="str" value="${attr(pair[0])}" placeholder="${kph}">
      <input class="form-control" data-p="${p}.${i}.1" data-t="str" value="${attr(pair[1])}" placeholder="${vph}">
      <button class="btn btn-label-danger" data-act="del-kv" data-p="${p}" data-i="${i}" title="Hapus"><i class="ti ti-x"></i></button></div>`).join("");
  return `<div class="kv-list">${rows || '<div class="kv-empty">Belum ada.</div>'}</div>
    <button class="btn btn-sm btn-label-primary mt-2" data-act="add-kv" data-p="${p}"><i class="ti ti-plus me-1" aria-hidden="true"></i>Tambah</button>`;
}

function varChips(e) {
  const pl = e.payload; let names = [];
  try {
    if (pl.mode === "items" && pl.items.trim()) names = Object.keys(JSON.parse(pl.items)[0] || {});
    if (pl.mode === "combine" && pl.variables.trim()) names = Object.keys(JSON.parse(pl.variables));
  } catch { /* JSON belum valid */ }
  const chip = (n) => `<code class="me-1">{{${esc(n)}}}</code>`;
  const fromOthers = M.endpoints.filter((x) => x !== e).flatMap((x) => x.extract.map(([k]) => k.trim()).filter(Boolean));
  return `<div class="form-text">Variabel dari data: ${names.map(chip).join("") || "-"}${fromOthers.length ? `<br>Dari respons endpoint lain (extract): ${fromOthers.map(chip).join("")}` : ""}<br>Bawaan: ${BUILTIN_VARS.map(chip).join("")}</div>`;
}

function endpointCard(e, i) {
  const P = `endpoints.${i}`, pl = e.payload;
  const detail = `<div class="card-body border-top pt-3"><div class="row g-3">
      ${field("Timeout (detik)", inp(`${P}.timeout`, e.timeout, { type: "number", ph: "30", t: "str" }), "col-md-3")}
      ${field("Status sukses", inp(`${P}.expect_status`, e.expect_status, { ph: "200, 201" }), "col-md-3", "Kosong = semua &lt; 400")}
      ${field("Status kuota / throttle", inp(`${P}.throttle_status`, e.throttle_status, { ph: "429" }), "col-md-3", "Dicatat terpisah, bukan error")}
      ${field("Teks harus ada", inp(`${P}.expect_text`, e.expect_text, { ph: "opsional" }), "col-md-3")}
      ${M.auth.type === "login" ? field("Autentikasi", sw(`${P}.use_auth`, e.use_auth, "Kirim token login"), "col-md-3", "Matikan untuk endpoint publik") : ""}
      ${field("Header endpoint", kv(`${P}.headers`, e.headers, "Header", "Nilai"), "col-md-6")}
      ${field("Cookie endpoint", kv(`${P}.cookies`, e.cookies, "Nama cookie", "Nilai"), "col-md-6", "Endpoint yang butuh cookie tertentu; menimpa cookie global")}
      ${field("Query string", kv(`${P}.query`, e.query, "Param", "Nilai atau {{var}}"), "col-md-6")}
      <div class="col-12"><hr class="my-1"><h6 class="mb-0">Payload</h6></div>
      ${field("Sumber data", sel(`${P}.payload.mode`, pl.mode, ["none", "items", "combine"]), "col-md-3", "none = body tetap · items = daftar data · combine = semua kombinasi")}
      ${pl.mode !== "none" ? field("Urutan", sel(`${P}.payload.order`, pl.order, ["sequential", "random"]), "col-md-3") : ""}
      ${field("Tipe body", sel(`${P}.payload.body_type`, pl.body_type, ["json", "form", "raw"]), "col-md-3")}
      ${pl.mode === "combine" ? field("Maks kombinasi", inp(`${P}.payload.max_combinations`, pl.max_combinations, { type: "number", ph: "10000" }), "col-md-3", "Lebih dari ini = dipilih acak") : ""}
      ${pl.mode === "items" ? field("Items (JSON array)", area(`${P}.payload.items`, pl.items, 5, '[{"user":"a","pass":"x"},{"user":"b","pass":"y"}]', "json"), "col-md-6") : ""}
      ${pl.mode === "combine" ? field("Variabel (JSON, tiap nilai array)", area(`${P}.payload.variables`, pl.variables, 5, '{"sku":["A","B"],"qty":[1,2,5]}', "json"), "col-md-6") : ""}
      ${field("Body", area(`${P}.payload.body`, pl.body, 5, '{"sku":"{{sku}}","qty":"{{qty}}"}', pl.body_type === "raw" ? "str" : "json") + varChips(e), pl.mode === "none" ? "col-md-12" : "col-md-6")}
      ${field("Validasi respons JSON (path bertitik → nilai)", area(`${P}.expect_json`, e.expect_json, 3, '{"data.items.0.id": 0}', "json"), "col-md-6")}
      ${field("Kuota dari body JSON (path → daftar nilai)", area(`${P}.throttle_json`, e.throttle_json, 3, '{"status":[401],"message_key":["error_limit_quota"]}', "json"), "col-md-6", "Untuk API yang selalu HTTP 200: cocok = dicatat sebagai kena kuota, bukan error")}
      <div class="col-12"><hr class="my-1"><h6 class="mb-0">Rantai data &amp; SLO endpoint</h6></div>
      ${field("Ambil dari respons (extract)", kv(`${P}.extract`, e.extract, "nama_variabel", "data.id · header:X-Id · cookie:sid"), "col-lg-6",
        "Nilai dari respons sukses disimpan per user lalu dipakai endpoint lain sebagai <code>{{nama_variabel}}</code>, mis. <code>order_id</code> ← <code>data.order_id</code>. Gagal diambil = request dihitung gagal.")}
      <div class="col-lg-6"><label class="form-label">SLO khusus endpoint ini</label><div class="row g-2">
        ${field("Maks gagal (%)", inp(`${P}.slo.max_fail_pct`, e.slo.max_fail_pct, { type: "number", step: "0.1", ph: "mis. 1" }), "col-4")}
        ${field("Maks p95 (ms)", inp(`${P}.slo.max_p95_ms`, e.slo.max_p95_ms, { type: "number", ph: "mis. 500" }), "col-4")}
        ${field("Maks rata-rata (ms)", inp(`${P}.slo.max_avg_ms`, e.slo.max_avg_ms, { type: "number", ph: "mis. 300" }), "col-4")}
      </div><div class="form-text">Kosong = hanya ikut SLO global. Berguna agar endpoint lambat tidak tertutup endpoint cepat.</div></div>
    </div></div>`;
  return `<div class="card mb-3 ${e.enabled ? "" : "opacity-75"}"><div class="card-body py-3"><div class="row g-2 align-items-end">
      ${field("Nama", inp(`${P}.name`, e.name, { ph: "login" }), "col-7 col-md-4 col-lg-2")}
      ${field("Method", sel(`${P}.method`, e.method, METHODS), "col-5 col-md-3 col-lg-2")}
      ${field("Path", inp(`${P}.path`, e.path, { ph: "/api/v1/..." , cls: "mono" }), "col-12 col-md-5 col-lg-3")}
      ${field("Bobot", inp(`${P}.weight`, e.weight, { type: "number" }), "col-4 col-md-3 col-lg-1")}
      <div class="col-4 col-md-4 col-lg-2 pb-2">${sw(`${P}.enabled`, e.enabled, "Aktif")}</div>
      <div class="col-4 col-md-5 col-lg-2 text-end"><div class="btn-group btn-group-sm ep-actions">
        <button class="btn btn-label-primary" data-act="toggle-ep" data-i="${i}" title="${e._open ? "Tutup" : "Buka"} detail" aria-label="${e._open ? "Tutup" : "Buka"} detail ${attr(e.name)}" aria-expanded="${!!e._open}"><i class="ti ti-chevron-${e._open ? "up" : "down"}" aria-hidden="true"></i></button>
        <button class="btn btn-label-secondary" data-act="dup-ep" data-i="${i}" title="Duplikat" aria-label="Duplikat ${attr(e.name)}"><i class="ti ti-copy" aria-hidden="true"></i></button>
        <button class="btn btn-label-danger" data-act="del-ep" data-i="${i}" title="Hapus" aria-label="Hapus ${attr(e.name)}"><i class="ti ti-trash" aria-hidden="true"></i></button></div></div>
    </div>${epChips(e)}</div>${e._open ? detail : ""}</div>`;
}

/* ringkasan rantai & SLO di kartu yang tertutup */
function epChips(e) {
  const out = e.extract.map(([k]) => k.trim()).filter(Boolean).map((k) => `<span class="badge bg-label-info">menghasilkan {{${esc(k)}}}</span>`);
  const used = [...new Set([e.path, ...e.query.map((q) => q[1]), e.payload.body].join(" ").match(/\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}/g) || [])]
    .map((t) => t.replace(/[{}\s]/g, "")).filter((v) => M.endpoints.some((x) => x !== e && x.extract.some(([k]) => k.trim() === v)));
  used.forEach((v) => out.push(`<span class="badge bg-label-primary">memakai {{${esc(v)}}}</span>`));
  if (["max_fail_pct", "max_p95_ms", "max_avg_ms"].some((k) => e.slo[k] !== "")) out.push('<span class="badge bg-label-warning">SLO endpoint</span>');
  return out.length ? `<div class="ep-chips">${out.join("")}</div>` : "";
}

function checkCard(c, i) {
  const P = `checks.${i}`;
  const ex = c.hasExpect ? `<div class="col-12"><div class="row g-2">
      ${field("Bandingkan", sel(`${P}.ex.mode`, c.ex.mode, ["delta", "value"]), "col-md-2", "delta = sesudah − sebelum")}
      ${field("Operator", sel(`${P}.ex.op`, c.ex.op, OPS), "col-md-2")}
      ${field("Nilai", inp(`${P}.ex.value`, c.ex.value, { ph: "10 atau @success:nama_endpoint" }), "col-md-5", "@success / @requests / @failures / @throttled : endpoint")}</div></div>` : "";
  return `<div class="card mb-3"><div class="card-body"><div class="row g-3">
      ${field("Tipe", sel(`${P}.type`, c.type, ["db", "redis"]), "col-md-2")}
      ${field("Nama", inp(`${P}.name`, c.name, { ph: "orders_db" }), "col-md-3")}
      ${field("Koneksi", `<select class="form-select" data-p="${P}.connection" data-t="str">${window.connOptions(c.type, c.connection)}</select>${window.connMissingNote(c.type, c.connection)}`
        + (c.connection ? "" : `<input class="form-control mono mt-1" data-p="${P}.url" data-t="str" value="${attr(c.url)}" placeholder="${c.type === "db" ? "postgresql+psycopg2://user:${DB_PASS}@host/db" : "redis://${REDIS_HOST}:6379/0"}">`), "col-md-6", "Atur profil di menu Koneksi DB &amp; Redis")}
      <div class="col-md-1 text-end pt-4"><button class="btn btn-label-danger btn-sm" data-act="del-check" data-i="${i}"><i class="ti ti-trash"></i></button></div>
      ${c.type === "db" ? field("Query (SELECT saja)", area(`${P}.query`, c.query, 2, "SELECT COUNT(*) FROM orders WHERE ticket_id = :ticket_id", "str"), "col-md-8")
        + field("Parameter (JSON)", area(`${P}.params`, c.params, 2, '{"ticket_id": 1001}', "json"), "col-md-4", "Isi untuk <code>:nama</code> di query")
        : field("Perintah Redis (baca saja)", inp(`${P}.command`, c.command, { ph: "GET orders:count", cls: "mono" }), "col-md-8") + field("Ambil field", inp(`${P}.field`, c.field, { ph: "opsional, mis. used_memory" }), "col-md-4", "Untuk hasil dict seperti INFO")}
      <div class="col-12">${sw(`${P}.hasExpect`, c.hasExpect, "Evaluasi otomatis (expect)")}</div>${ex}
    </div></div></div>`;
}

function shapeCard() {
  const S = M.shape, t = S.type;
  const f = (k, label, ph) => field(label, inp(`shape.${k}`, S[k], { type: "number", ph }), "col-md-3");
  const extra = {
    step: f("step_users", "User per tahap", "10") + f("step_seconds", "Detik per tahap", "30") + f("steps", "Jumlah tahap", "5"),
    ramp: f("from_users", "Dari user", "5") + f("to_users", "Ke user", "100") + f("seconds", "Durasi (detik)", "120"),
    spike: f("base_users", "User dasar", "10") + f("spike_users", "User lonjakan", "200") + f("base_seconds", "Detik dasar", "30")
      + f("spike_seconds", "Detik lonjakan", "10") + f("recover_seconds", "Detik pemulihan", "30"),
    custom: field("Tahap (JSON array)", area("shape.stages", S.stages, 5, '[{"duration":30,"users":10},{"duration":30,"users":40}]', "json"), "col-12"),
    constant: "",
  }[t];
  return `<div class="col-12"><div class="card"><div class="card-header"><h5 class="card-title mb-0"><i class="ti ti-stairs-up me-2 text-primary"></i>Pola Beban</h5></div>
    <div class="card-body pt-2"><div class="row g-3">
      ${field("Tipe", sel("shape.type", t, ["constant", "step", "ramp", "spike", "custom"]), "col-md-3", "constant = pakai users/durasi di halaman Uji Beban")}
      ${t !== "constant" ? f("spawn_rate", "Spawn rate /s", "10") : ""}${extra}
    </div></div></div></div>`;
}

function authCard() {
  const A = M.auth, on = A.type === "login";
  const t = (k, label, ph, cls = "col-md-3") => field(label, inp(`auth.${k}`, A[k], { ph }), cls);
  const login = on ? `
      ${field("Method", sel("auth.method", A.method, ["POST", "PUT", "GET"]), "col-md-2")}
      ${t("path", "Path login", "/login", "col-md-4")}${t("token_path", "Path token di respons", "data.token", "col-md-3")}
      ${field("Tipe body", sel("auth.body_type", A.body_type, ["json", "form", "raw"]), "col-md-3")}
      ${t("header", "Header token", "Authorization")}${t("prefix", "Prefix", "Bearer ")}
      ${t("refresh_on_status", "Login ulang bila status", "401")}${t("refresh_every_seconds", "Refresh tiap (detik)", "0 = mati")}
      ${t("expect_status", "Status sukses login", "200")}${t("expect_cookie", "Cookie wajib setelah login", "sid, session")}${t("timeout", "Timeout login (dtk)", "30")}
      ${field("Body login", area("auth.body", A.body, 5, '{"username":"{{username}}","password":"{{password}}"}', "json"), "col-md-6")}
      ${field("Akun (bergiliran per user)", area("auth.credentials", A.credentials, 5, '[{"username":"alice","password":"${PW_ALICE}"}]', "json"), "col-md-6", "Nilai boleh memakai ${ENV_VAR}")}
      ${field("Header login", kv("auth.headers", A.headers, "Header", "Nilai"), "col-md-6")}` : "";
  return `<div class="col-12"><div class="card"><div class="card-header"><h5 class="card-title mb-0"><i class="ti ti-key me-2 text-primary"></i>Autentikasi (login sekali per user)</h5></div>
    <div class="card-body pt-2"><div class="row g-3">
      ${field("Tipe", sel("auth.type", A.type, ["none", "login"]), "col-md-2", on ? "" : "none = tanpa login")}${login}
    </div></div></div></div>`;
}

function renderForm() {
  if (!M) return;
  const px = M.proxy;
  B.innerHTML = `
  <div class="row g-4">
    <div class="col-xl-6"><div class="card h-100"><div class="card-header"><h5 class="card-title mb-0"><i class="ti ti-world me-2 text-primary"></i>Target &amp; Global</h5></div>
      <div class="card-body"><div class="row g-3">
        ${field("Nama scenario", inp("name", M.name), "col-md-5")}
        ${field("Host target", inp("host", M.host, { ph: "https://situs-anda.com", cls: "mono" }), "col-md-7")}
        ${field("Jeda min (dtk)", inp("wait_min", M.wait_min, { type: "number", step: "0.1", ph: "0" }), "col-6 col-md-4")}
        ${field("Jeda maks (dtk)", inp("wait_max", M.wait_max, { type: "number", step: "0.1", ph: "0" }), "col-6 col-md-4")}
        <div class="col-12 col-md-4 d-flex align-items-end pb-md-2">${sw("verify_tls", M.verify_tls, "Verifikasi TLS")}</div>
        ${field("Header global", kv("headers", M.headers, "Header", "Nilai"), "col-12")}
        ${field("Cookie global", kv("cookies", M.cookies, "Nama cookie", "Nilai (boleh ${ENV})"), "col-12", "Cookie dari server (Set-Cookie, mis. saat login) disimpan otomatis per user")}
        ${field("Urutan endpoint", sel("flow", M.flow, ["random", "sequence"]), "col-md-6", "random = acak sesuai bobot · sequence = tiap user menjalankan endpoint berurutan sesuai daftar (alur)")}
        ${field("HTTP client", sel("http_client", M.http_client, ["fast", "standard"]), "col-md-6", "fast = FastHttpUser, jauh lebih hemat CPU (disarankan) · standard = HttpUser/requests, bila target bermasalah dengan client fast")}
      </div></div></div></div>
    <div class="col-xl-6"><div class="card h-100"><div class="card-header"><h5 class="card-title mb-0"><i class="ti ti-route me-2 text-primary"></i>Proxy</h5></div>
      <div class="card-body"><div class="row g-3">
        ${field("Mode", sel("proxy.mode", px.mode, ["none", "proxy", "mixed"]), "col-md-5", "none = direct · proxy = semua lewat proxy · mixed = campuran")}
        ${px.mode === "mixed" ? field(`Porsi user lewat proxy: <b id="bRatioVal">${px.ratio}%</b>`, `<input type="range" class="form-range" min="0" max="100" data-p="proxy.ratio" data-t="num" value="${px.ratio}">`, "col-md-7") : ""}
        <div class="col-12"><label class="form-label">Daftar proxy (diputar bergiliran)</label>
          ${px.urls.map((u, i) => `<div class="input-group input-group-sm mb-1 flex-nowrap kv-row"><input class="form-control mono" data-p="proxy.urls.${i}" data-t="str" value="${attr(u)}" placeholder="http://user:\${PROXY_PASS}@host:8080">
            <button class="btn btn-label-danger" data-act="del-url" data-i="${i}"><i class="ti ti-x"></i></button></div>`).join("")}
          <button class="btn btn-sm btn-label-primary mt-1" data-act="add-url"><i class="ti ti-plus me-1"></i>Tambah proxy</button>
          <div class="form-text">Gunakan <code>\${NAMA_ENV}</code> untuk kredensial agar tidak tersimpan di file.</div></div>
        <div class="col-12"><label class="form-label">Tes proxy (direct + tiap proxy)</label>
          <div class="input-group input-group-sm"><input class="form-control mono" data-p="_testTarget" data-t="str" value="${attr(M._testTarget)}" placeholder="${attr(defaultTarget())}">
            <button class="btn btn-primary" data-act="test-proxy"><i class="ti ti-plug-connected me-1"></i>Tes</button></div>
          <div id="bProxyOut" class="mt-2"></div></div>
      </div></div></div></div>

    <div class="col-12"><div class="card"><div class="card-header"><h5 class="card-title mb-0"><i class="ti ti-target me-2 text-primary"></i>Batas SLO (dievaluasi di akhir run)</h5></div>
      <div class="card-body"><div class="row g-3">
        ${field("Maks gagal (%)", inp("thresholds.max_fail_pct", M.thresholds.max_fail_pct, { type: "number", step: "0.1", ph: "mis. 1" }), "col-md-4", "429 yang diset sebagai throttle tidak dihitung gagal")}
        ${field("Maks p95 (ms)", inp("thresholds.max_p95_ms", M.thresholds.max_p95_ms, { type: "number", ph: "mis. 800" }), "col-md-4")}
        ${field("Maks rata-rata (ms)", inp("thresholds.max_avg_ms", M.thresholds.max_avg_ms, { type: "number", ph: "mis. 400" }), "col-md-4")}
      </div></div></div></div>

    ${shapeCard()}${authCard()}

    <div class="col-12"><div class="d-flex justify-content-between align-items-center mb-3"><h5 class="mb-0">Endpoint (${M.endpoints.length})</h5>
      <button class="btn btn-primary btn-sm" data-act="add-ep"><i class="ti ti-plus me-1"></i>Tambah endpoint</button></div>
      ${M.flow === "random" && M.endpoints.some((e) => e.extract.some(([k]) => k.trim()))
        ? '<div class="alert alert-warning py-2 small">Ada endpoint yang memakai <b>extract</b>, tetapi Urutan endpoint masih <b>random</b>. Endpoint pemakai variabel bisa terpilih sebelum variabelnya ada (dihitung gagal). Untuk alur seperti create → detail → bayar, ubah Urutan endpoint ke <b>sequence</b>.</div>' : ""}
      ${M.endpoints.map(endpointCard).join("") || '<div class="text-muted">Belum ada endpoint.</div>'}</div>

    <div class="col-12"><div class="d-flex justify-content-between align-items-center mb-3"><h5 class="mb-0">Cek DB &amp; Redis (${M.checks.length})</h5>
      <div class="btn-group btn-group-sm"><button class="btn btn-label-primary" data-act="add-check" data-k="db"><i class="ti ti-database me-1"></i>DB</button>
        <button class="btn btn-label-primary" data-act="add-check" data-k="redis"><i class="ti ti-server-2 me-1"></i>Redis</button></div></div>
      ${M.checks.map(checkCard).join("") || '<div class="text-muted">Opsional. Tambahkan untuk memverifikasi data setelah test.</div>'}</div>

    <div class="col-12"><div class="card"><div class="card-header"><h5 class="card-title mb-0"><i class="ti ti-eye me-2 text-primary"></i>Watch Redis (dipantau selama run)</h5></div>
      <div class="card-body pt-2" id="bWatch"></div></div></div>

    <div class="col-12"><div class="card"><div class="card-header"><h5 class="card-title mb-0"><i class="ti ti-database-search me-2 text-primary"></i>Query DB awal &amp; akhir run</h5></div>
      <div class="card-body pt-2" id="bDbWatch"></div></div></div>
  </div>`;
  window.mountWatchEditor($("bWatch"), M.watch, scheduleSync);
  window.mountDbWatchEditor($("bDbWatch"), M.watch_db, scheduleSync);
}

function defaultTarget() {
  const e = M.endpoints.find((x) => x.enabled && x.method === "GET") || M.endpoints[0];
  return (M.host || "").replace(/\/$/, "") + (e ? e.path.replace(/\{\{.*?\}\}/g, "1") : "/");
}

/* ---------- event ---------- */
function setPath(obj, path, val) {
  const parts = path.split("."); let cur = obj;
  for (let i = 0; i < parts.length - 1; i++) cur = cur[parts[i]];
  cur[parts[parts.length - 1]] = val;
}
const getPath = (obj, path) => path.split(".").reduce((c, k) => c[k], obj);

B.addEventListener("input", (ev) => {
  const el = ev.target.closest("[data-p]"); if (!el) return;
  const t = el.dataset.t;
  let v = t === "bool" ? el.checked : t === "num" ? Number(el.value) : el.value;
  if (t === "json") {
    try { if (el.value.trim()) JSON.parse(el.value); el.classList.remove("is-invalid"); } catch { el.classList.add("is-invalid"); }
  }
  setPath(M, el.dataset.p, v);
  const rv = $("bRatioVal"); if (rv && el.dataset.p === "proxy.ratio") rv.textContent = v + "%";
  // perubahan yang mengubah bentuk form (mode, tipe, expect) perlu render ulang
  if (/\.(mode|type|hasExpect|connection)$/.test(el.dataset.p) || el.dataset.p === "proxy.mode" || el.dataset.p === "flow" || /payload\.body_type$/.test(el.dataset.p)) renderForm();
  scheduleSync();
});

B.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-act]"); if (!b) return;
  const act = b.dataset.act, i = +b.dataset.i;
  if (act === "add-ep") {
    const n = M.endpoints.length + 1;
    M.endpoints.push({ name: `endpoint_${n}`, method: "GET", path: "/", weight: 1, enabled: true, use_auth: true, timeout: "", headers: [], cookies: [], query: [], _open: true,
      payload: { mode: "none", order: "sequential", body_type: "json", body: "", items: "", variables: "", max_combinations: "" },
      expect_status: "", throttle_status: "", expect_json: "", throttle_json: "", expect_text: "",
      extract: [], slo: { max_fail_pct: "", max_p95_ms: "", max_avg_ms: "" } });
  } else if (act === "del-ep") { M.endpoints.splice(i, 1); }
  else if (act === "dup-ep") { const c = JSON.parse(JSON.stringify(M.endpoints[i])); c.name += "_copy"; c._open = true; M.endpoints.splice(i + 1, 0, c); }
  else if (act === "toggle-ep") { M.endpoints[i]._open = !M.endpoints[i]._open; renderForm(); return; }
  else if (act === "add-kv") { getPath(M, b.dataset.p).push(["", ""]); }
  else if (act === "del-kv") { getPath(M, b.dataset.p).splice(i, 1); }
  else if (act === "add-url") { M.proxy.urls.push(""); }
  else if (act === "del-url") { M.proxy.urls.splice(i, 1); }
  else if (act === "add-check") { M.checks.push({ type: b.dataset.k, name: "", url: "", query: "", params: "", command: "", field: "", hasExpect: false, ex: { mode: "delta", op: "==", value: "" } }); }
  else if (act === "del-check") { M.checks.splice(i, 1); }
  else if (act === "test-proxy") { return testProxy(); }
  renderForm(); scheduleSync();
});

/* pesan requests/urllib3 sangat panjang; ambil inti penyebabnya untuk ditampilkan */
function shortError(msg) {
  const errno = msg.match(/\[Errno -?\d+\] ([^'")\]]+)/);
  const name = (msg.match(/^(\w+)/) || [])[1] || "Error";
  if (errno) return `${name}: ${errno[1].trim()}`;
  if (/Failed to establish a new connection|Connection refused/i.test(msg)) return `${name}: koneksi ditolak (server/port tidak aktif)`;
  if (/Unable to connect to proxy/i.test(msg)) return `${name}: tidak bisa terhubung ke proxy`;
  if (/NameResolution|Name or service not known|getaddrinfo/i.test(msg)) return `${name}: nama host tidak ditemukan (DNS)`;
  if (/timed out|Timeout/i.test(msg)) return `${name}: waktu habis (timeout)`;
  return msg.length > 140 ? msg.slice(0, 140) + "…" : msg;
}

/* kesimpulan hasil tes: apa artinya dan apa yang perlu dilakukan */
function proxyVerdict(res) {
  const direct = res.find((r) => r.route === "direct"), viaProxy = res.filter((r) => r.route !== "direct");
  const okProxy = viaProxy.filter((r) => r.ok), dns = direct && !direct.ok && /NameResolution|Name or service not known|getaddrinfo/i.test(direct.error || "");
  const box = (kind, html) => `<div class="alert alert-${kind} py-2 mt-2 mb-0 small">${html}</div>`;
  const mode = M.proxy.mode;
  if (!viaProxy.length) {
    return direct.ok ? box("success", "Target bisa dijangkau langsung.")
      : box("danger", dns ? "Nama host tidak dikenal DNS dari komputer ini. Tambahkan proxy di atas, sambungkan VPN, atau periksa nama host." : "Target tidak bisa dijangkau langsung. Periksa host, port, dan jaringan.");
  }
  if (okProxy.length === viaProxy.length && direct && !direct.ok) {
    return box(mode === "proxy" ? "success" : "warning", (dns ? "Host tidak bisa dijangkau langsung (DNS), tetapi <b>bisa lewat proxy</b>. Ini normal untuk host internal/staging. "
      : "Target hanya bisa dijangkau lewat proxy. ") + (mode === "proxy" ? "Mode scenario sudah <b>proxy</b>, siap dijalankan." : `Ubah Mode ke <b>proxy</b> (sekarang <b>${esc(mode)}</b>); dengan mode ini user yang lewat direct akan gagal.`));
  }
  if (okProxy.length === viaProxy.length) return box("success", "Semua rute bisa menjangkau target.");
  if (!okProxy.length) {
    return box("danger", "Semua proxy gagal. Periksa alamat/port proxy, apakah IP komputer ini sudah di-whitelist di proxy, dan koneksi VPN."
      + (direct && direct.ok ? " Rute direct berhasil, jadi mode <b>none</b> bisa dipakai sementara." : ""));
  }
  return box("warning", `${viaProxy.length - okProxy.length} dari ${viaProxy.length} proxy gagal. User yang mendapat proxy itu akan gagal; hapus proxy yang mati sebelum run.`);
}

async function testProxy() {
  const out = $("bProxyOut"); out.innerHTML = '<span class="text-muted small">Menguji…</span>';
  try {
    const res = await api("/proxy/test", { method: "POST", body: { urls: M.proxy.urls.filter((u) => u.trim()), target: M._testTarget.trim() || defaultTarget() } });
    // mode proxy tidak memakai rute direct, jadi kegagalannya hanya informasi
    const unused = (r) => r.route === "direct" && M.proxy.mode === "proxy";
    out.innerHTML = `<div class="proxy-result">${res.map((r) => `<div class="proxy-row${unused(r) && !r.ok ? " proxy-unused" : ""}">
      <div class="proxy-head">${r.ok ? '<span class="badge bg-label-success">ok</span>' : unused(r) ? '<span class="badge bg-label-secondary">gagal · tidak dipakai</span>' : '<span class="badge bg-label-danger">gagal</span>'}
        <span class="mono proxy-route">${esc(r.route)}</span>
        <span class="small text-muted ms-auto text-nowrap">${r.status ? "HTTP " + r.status + " · " : ""}${r.ms} ms</span></div>
      ${r.error ? `<div class="proxy-err">${esc(shortError(r.error))}</div>
        <details class="proxy-detail"><summary>Detail error</summary><pre>${esc(r.error)}</pre></details>` : ""}</div>`).join("")}</div>
      ${proxyVerdict(res)}`;
  } catch (e) { out.innerHTML = `<div class="text-danger small">${esc(e.message)}</div>`; }
}

/* Bagian yang tipenya salah (mis. headers berupa teks) tidak bisa dipetakan ke form; bila dipaksa,
   form menulis data sampah ke YAML. Daftar ini ikut skema di stresstest/config.py. */
const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
function shapeProblems(sc) {
  const out = [];
  const want = (v, kind, path) => {
    if (v === undefined || v === null) return;
    if (kind === "obj" ? !isObj(v) : !Array.isArray(v)) out.push(`${path} (harus ${kind === "obj" ? "mapping" : "list"})`);
  };
  const list = (v) => (Array.isArray(v) ? v : []);
  [["headers", "obj"], ["cookies", "obj"], ["proxy", "obj"], ["thresholds", "obj"], ["shape", "obj"], ["auth", "obj"],
    ["watch", "obj"], ["watch_db", "obj"], ["endpoints", "arr"], ["checks", "arr"]].forEach(([k, t]) => want(sc[k], t, k));
  if (isObj(sc.proxy)) want(sc.proxy.urls, "arr", "proxy.urls");
  if (isObj(sc.shape)) want(sc.shape.stages, "arr", "shape.stages");
  if (isObj(sc.auth)) {
    want(sc.auth.login, "obj", "auth.login"); want(sc.auth.refresh_on_status, "arr", "auth.refresh_on_status");
    const l = sc.auth.login;
    if (isObj(l)) [["headers", "obj"], ["credentials", "arr"], ["expect_status", "arr"], ["expect_cookie", "arr"]].forEach(([k, t]) => want(l[k], t, `auth.login.${k}`));
  }
  list(sc.endpoints).forEach((e, i) => {
    const p = `endpoints.${i}`;
    if (!isObj(e)) { out.push(`${p} (harus mapping)`); return; }
    ["headers", "cookies", "query", "extract", "payload", "slo", "expect_json", "throttle_json"].forEach((k) => want(e[k], "obj", `${p}.${k}`));
    ["expect_status", "throttle_status"].forEach((k) => want(e[k], "arr", `${p}.${k}`));
    if (isObj(e.payload)) { want(e.payload.items, "arr", `${p}.payload.items`); want(e.payload.variables, "obj", `${p}.payload.variables`); }
  });
  list(sc.checks).forEach((c, i) => {
    if (!isObj(c)) { out.push(`checks.${i} (harus mapping)`); return; }
    want(c.params, "obj", `checks.${i}.params`); want(c.expect, "obj", `checks.${i}.expect`);
  });
  if (isObj(sc.watch)) want(sc.watch.keys, "arr", "watch.keys");
  if (isObj(sc.watch_db)) {
    want(sc.watch_db.queries, "arr", "watch_db.queries");
    list(sc.watch_db.queries).forEach((q, i) => (isObj(q) ? want(q.params, "obj", `watch_db.queries.${i}.params`) : out.push(`watch_db.queries.${i} (harus mapping)`)));
  }
  return out;
}

/* dipanggil app.js saat halaman dibuka */
window.builderLoad = async function () {
  const st = $("bStatus");
  clearTimeout(timer);
  try {
    await window.loadConns();
    if (!ed.value.trim()) { M = toUI({}); st.innerHTML = ""; renderForm(); return; }
    const data = await api("/scenario/parse", { method: "POST", body: { scenario: ed.value } });
    const bad = shapeProblems(data);
    if (bad.length) throw new Error(`tipe isian tidak sesuai: ${bad.join(", ")}`);
    M = toUI(data);
  } catch (e) {
    // jangan tampilkan form lama: begitu diubah, isinya menimpa YAML yang sedang diperbaiki
    M = null; B.innerHTML = "";
    st.innerHTML = `<div class="alert alert-danger py-2 mb-3" style="white-space:pre-wrap">Form tidak dibuka karena YAML belum bisa dibaca: ${esc(e.message)}
Perbaiki di <a href="#scenario-yaml">tab YAML</a>, lalu buka Form lagi.</div>`;
    return;
  }
  st.innerHTML = "";
  renderForm();
  // draft yang belum valid tetap boleh diedit di form, tetapi beri tahu lebih awal
  const seq = syncSeq;
  try { await api("/scenario/validate", { method: "POST", body: { scenario: ed.value } }); } catch (e) {
    if (seq !== syncSeq) return;
    st.innerHTML = `<div class="alert alert-warning py-2 mb-3" style="white-space:pre-wrap">YAML belum valid:\n${esc(e.message)}\nField yang tidak dikenal form (mis. salah ketik nama field) akan hilang begitu isian form diubah.</div>`;
  }
};
