/* Halaman Koneksi DB & Redis: profil bernama, tes koneksi, dan dropdown pilihan di halaman lain. */
window.CONNS = [];
const blankConn = () => ({ name: "", type: "db", engine: "postgresql", host: "127.0.0.1", port: "", database: "", username: "", password: "", password_env: "", tls: false, _has_password: false, _editing: false });
let CF = blankConn();

window.loadConns = async function () {
  try { window.CONNS = await api("/connections"); } catch (e) { toast(e.message, "danger"); return; }
  renderConnTable(); fillConnSelects();
  const pre = window.PREFILL_CONN;
  if (pre) {  // dari tautan "Buat sekarang" di peringatan profil koneksi
    window.PREFILL_CONN = null;
    CF = { ...blankConn(), name: pre.name, type: pre.type }; renderConnForm();
    $("connForm").querySelector('[data-k="host"]')?.focus();
  }
};

function target(c) {
  if (c.type === "db" && c.engine === "sqlite") return c.database;
  return `${c.host}:${c.port || (c.type === "redis" ? 6379 : c.engine === "mysql" ? 3306 : 5432)}/${c.database || (c.type === "redis" ? 0 : "")}`;
}

/* list kartu (bukan tabel) agar tujuan yang panjang turun baris dan tombol aksi tidak terpotong */
function renderConnTable() {
  $("connRows").innerHTML = CONNS.map((c) => `<article class="conn-item">
    <div class="conn-main"><div class="d-flex align-items-center gap-2"><span class="fw-semibold">${esc(c.name)}</span>
        <span class="badge bg-label-${c.type === "db" ? "primary" : "danger"}">${c.type === "db" ? esc(c.engine) : "redis"}</span>
        ${c.password_env ? `<span class="badge bg-label-info">password dari env ${esc(c.password_env)}</span>` : c.has_password ? '<span class="badge bg-label-success">password tersimpan</span>' : ""}</div>
      <div class="mono small text-muted conn-target">${esc(target(c))}</div></div>
    <div class="conn-act"><button class="btn btn-sm btn-label-primary" data-c="test" data-n="${esc(c.name)}"><i class="ti ti-plug-connected me-1" aria-hidden="true"></i>Tes</button>
      <button class="btn btn-sm btn-label-secondary" data-c="edit" data-n="${esc(c.name)}">Ubah</button>
      <button class="btn btn-sm btn-label-danger" data-c="del" data-n="${esc(c.name)}" aria-label="Hapus koneksi ${esc(c.name)}"><i class="ti ti-trash" aria-hidden="true"></i></button></div>
    <div class="conn-out w-100" data-out="${esc(c.name)}"></div></article>`).join("")
    || '<div class="empty-state">Belum ada koneksi. Buat lewat form di samping; nama dipakai di scenario sebagai <code>connection: nama</code>.</div>';
}

function fillConnSelects() {
  const opt = (kind) => '<option value="">(URL manual)</option>' + CONNS.filter((c) => c.type === kind).map((c) => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join("");
  for (const [id, kind] of [["dbConn", "db"], ["rdConn", "redis"]]) {
    const el = $(id), cur = el.value; el.innerHTML = opt(kind);
    el.value = cur || (CONNS.find((c) => c.type === kind) || {}).name || "";
  }
}

const cin = (k, label, o = {}) => `<div class="${o.cls || "col-12"}"><label class="form-label">${label}</label>
  <input class="form-control ${o.mono ? "mono" : ""}" data-k="${k}" type="${o.type || "text"}" value="${esc(CF[k])}" placeholder="${esc(o.ph || "")}" ${o.dis ? "disabled" : ""} autocomplete="off">${o.hint ? `<div class="form-text">${o.hint}</div>` : ""}</div>`;

function renderConnForm() {
  const redisT = CF.type === "redis", sqlite = !redisT && CF.engine === "sqlite";
  $("connFormTitle").textContent = CF._editing ? `Ubah: ${CF.name}` : "Koneksi baru";
  $("connForm").innerHTML = `<div class="row g-3">
    ${cin("name", "Nama koneksi", { ph: "mis. redis_ticket", dis: CF._editing, hint: "Wajib. Huruf, angka, _ dan - saja. Dipakai di scenario: <code>connection: nama</code>" })}
    <div class="col-6"><label class="form-label">Tipe</label><select class="form-select" data-k="type" data-r="1"><option value="db" ${CF.type === "db" ? "selected" : ""}>Database</option><option value="redis" ${redisT ? "selected" : ""}>Redis</option></select></div>
    ${redisT ? "" : `<div class="col-6"><label class="form-label">Engine</label><select class="form-select" data-k="engine" data-r="1">${["postgresql", "mysql", "sqlite"].map((x) => `<option ${CF.engine === x ? "selected" : ""}>${x}</option>`).join("")}</select></div>`}
    ${sqlite ? "" : cin("host", "Host", { cls: "col-8", mono: true }) + cin("port", "Port", { cls: "col-4", type: "number", ph: redisT ? "6379" : CF.engine === "mysql" ? "3306" : "5432" })}
    ${cin("database", redisT ? "Nomor DB" : sqlite ? "Path file SQLite" : "Nama database", { ph: redisT ? "0" : sqlite ? "/path/app.db" : "appdb", mono: true })}
    ${sqlite ? "" : cin("username", "Username", { cls: "col-6", ph: redisT ? "opsional" : "" }) + cin("password", "Password", { cls: "col-6", type: "password", ph: CF._has_password ? "(tersimpan, kosongkan = tetap)" : "" })}
    ${sqlite ? "" : cin("password_env", "Env password (opsional)", { ph: "mis. DB_PASSWORD", mono: true, hint: "Bila diisi, dipakai menggantikan password di atas." })}
    ${sqlite || (!redisT && CF.engine === "mysql") ? "" : `<div class="col-12"><div class="form-check form-switch"><input class="form-check-input" type="checkbox" data-k="tls" ${CF.tls ? "checked" : ""}><label class="form-check-label">Pakai TLS/SSL</label></div></div>`}
  </div>
  <div class="d-flex gap-2 mt-4"><button class="btn btn-primary flex-grow-1" id="connSave"><i class="ti ti-device-floppy me-1"></i>Simpan</button>
    <button class="btn btn-label-primary" id="connTest"><i class="ti ti-plug-connected me-1"></i>Tes koneksi</button></div>
  <div id="connResult" class="mt-3"></div>`;
}

function connPayload() {
  const { name, _has_password, _editing, has_password, ...rest } = CF;
  return { ...rest, port: rest.port === "" ? null : Number(rest.port) };
}
function showResult(r, el = $("connResult")) {
  el.innerHTML = r.ok ? `<div class="alert alert-success py-2 mb-0"><i class="ti ti-check me-1"></i>Terhubung (${r.ms} ms) · ${esc(r.server)}</div>`
    : `<div class="alert alert-danger py-2 mb-0" style="white-space:pre-wrap">${esc(r.error)}</div>`;
}

$("connForm").addEventListener("input", (e) => {
  const k = e.target.dataset.k; if (!k) return;
  CF[k] = e.target.type === "checkbox" ? e.target.checked : e.target.value;
  if (e.target.dataset.r) {
    if (k === "engine" && CF.engine === "sqlite") CF.host = "";
    if (k === "type") CF.engine = CF.type === "redis" ? CF.engine : "postgresql";
    if (!CF.host && CF.engine !== "sqlite") CF.host = "127.0.0.1";
    renderConnForm();
  }
});
$("connForm").addEventListener("click", guard(async (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.id === "connSave") {
    // nama kosong membuat URL jadi /connections/ dan server membalas 405, jadi dicegah di sini
    const name = applyNameSlug(), input = $("connForm").querySelector('[data-k="name"]');
    const bad = !name ? "Nama koneksi wajib diisi." : !/^[A-Za-z0-9_-]{1,64}$/.test(name) ? "Nama koneksi hanya boleh huruf, angka, _ dan - (tanpa spasi/titik), maks 64 karakter." : "";
    input.classList.toggle("is-invalid", !!bad);
    if (bad) { toast(bad, "danger"); input.focus(); return; }
    CF.name = name;
    await api("/connections/" + encodeURIComponent(CF.name.trim()), { method: "PUT", body: connPayload() });
    toast("Koneksi tersimpan: " + CF.name, "success"); CF = blankConn(); renderConnForm(); await loadConns();
  } else if (b.id === "connTest") {
    $("connResult").innerHTML = '<span class="text-muted small">Menguji…</span>';
    showResult(await api("/connections/test", { method: "POST", body: { conn: { ...connPayload(), name: CF.name.trim() || "tes" } } }));
  }
}));
/* Nama dipakai sebagai `connection: nama` di YAML, jadi spasi/karakter khusus diganti otomatis, mis. "DB Bekasi" -> "DB_Bekasi" */
const slugName = (s) => s.trim().replace(/\s+/g, "_").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 64);
function applyNameSlug() {
  const raw = CF.name, s = slugName(raw), input = $("connForm").querySelector('[data-k="name"]');
  if (s !== raw.trim() && s) {
    CF.name = s; if (input) input.value = s;
    toast(`Nama koneksi disesuaikan menjadi "${s}" (spasi dan karakter khusus tidak didukung).`, "info");
  }
  return s;
}
$("connForm").addEventListener("change", (e) => { if (e.target.dataset.k === "name") applyNameSlug(); });
$("connNew").addEventListener("click", () => { CF = blankConn(); renderConnForm(); });
$("connRows").addEventListener("click", guard(async (e) => {
  const b = e.target.closest("[data-c]"); if (!b) return;
  const c = CONNS.find((x) => x.name === b.dataset.n);
  if (b.dataset.c === "edit") {
    CF = { ...blankConn(), ...c, port: c.port ?? "", password: "", _has_password: c.has_password, _editing: true }; renderConnForm();
  } else if (b.dataset.c === "del") {
    if (!confirm(`Hapus koneksi "${c.name}"?`)) return;
    await api("/connections/" + encodeURIComponent(c.name), { method: "DELETE" }); toast("Dihapus", "warning"); await loadConns();
  } else if (b.dataset.c === "test") {
    const { has_password, ...fields } = c;
    b.disabled = true; const r = await api("/connections/test", { method: "POST", body: { conn: { ...fields, password: "" } } }); b.disabled = false;
    // hasil tes tampil di bawah item itu sendiri, bukan hanya toast yang cepat hilang
    const out = $("connRows").querySelector(`[data-out="${CSS.escape(c.name)}"]`);
    out.innerHTML = r.ok ? `<div class="small text-success mt-1"><i class="ti ti-check me-1" aria-hidden="true"></i>Terhubung (${r.ms} ms) · ${esc(r.server)}</div>`
      : `<div class="small text-danger mt-1" style="white-space:pre-wrap">${esc(r.error)}</div>`;
  }
}));

renderConnForm();
loadConns();
