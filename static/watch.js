/* Editor konfigurasi Watch Redis (dipakai Form Pengaturan dan form Locustfile kustom) + tampilan hasil di tab Watch Redis. */
(function () {
  /* opsi <select> koneksi. Profil yang dirujuk tetapi belum dibuat tetap ditampilkan (bertanda),
     bukan diam-diam terlihat seperti "(URL manual)" */
  window.connOptions = (type, current) => {
    const conns = (window.CONNS || []).filter((c) => c.type === type);
    const missing = current && !conns.some((c) => c.name === current);
    return `<option value="">(URL manual)</option>${conns.map((c) => `<option value="${esc(c.name)}" ${c.name === current ? "selected" : ""}>${esc(c.name)}</option>`).join("")}`
      + (missing ? `<option value="${esc(current)}" selected>${esc(current)} (belum dibuat)</option>` : "");
  };
  window.connMissingNote = (type, current) => (current && !(window.CONNS || []).some((c) => c.type === type && c.name === current)
    ? `<div class="form-text text-danger">Profil <b>${esc(current)}</b> (${type === "db" ? "DB" : "Redis"}) belum ada. Buat di <a href="#connections">Koneksi DB &amp; Redis</a> dengan nama persis ini, atau pilih profil lain.</div>` : "");
  const num = (v) => (v === "" || v === null || v === undefined ? undefined : Number(v));

  window.watchFromConfig = (w) => ({
    enabled: !!w, connection: w?.connection || "", url: w?.url || "", keys: (w?.keys || []).join("\n"), pattern: w?.pattern || "",
    interval: w?.interval ?? "", max_keys: w?.max_keys ?? "", rescan_seconds: w?.rescan_seconds ?? "",
    alert_below: w && "alert_below" in w ? (w.alert_below ?? "") : "0",
  });

  window.watchToConfig = (s) => {
    if (!s || !s.enabled) return null;
    const o = {};
    if (s.connection) o.connection = s.connection; else o.url = s.url.trim();
    const keys = s.keys.split("\n").map((k) => k.trim()).filter(Boolean);
    if (keys.length) o.keys = keys;
    if (s.pattern.trim()) o.pattern = s.pattern.trim();
    for (const k of ["interval", "max_keys", "rescan_seconds"]) if (num(s[k]) !== undefined) o[k] = num(s[k]);
    // alert_below kosong = peringatan dimatikan (null)
    o.alert_below = num(s.alert_below) === undefined ? null : num(s.alert_below);
    return o;
  };

  /* state diubah langsung; onChange dipanggil tiap ada perubahan */
  /* opts.standalone: halaman Watch mandiri, tanpa sakelar "selama run".
     opts.narrow: dipasang di panel kiri yang sempit, field ditumpuk satu kolom */
  window.mountWatchEditor = function (el, state, onChange, opts = {}) {
    if (opts.standalone) state.enabled = true;
    const conns = (window.CONNS || []).filter((c) => c.type === "redis");
    const half = opts.narrow ? "col-12" : "col-md-6";
    const f = (k, label, ph, hint, type = "number") => `<div class="${opts.narrow ? "col-6" : "col-6 col-md-3"}"><label class="form-label small mb-0">${label}</label>
      <input class="form-control form-control-sm" data-w="${k}" type="${type}" value="${esc(state[k])}" placeholder="${esc(ph)}">${hint ? `<div class="form-text">${hint}</div>` : ""}</div>`;
    el.innerHTML = `${opts.standalone ? "" : `<div class="form-check form-switch mb-2"><input class="form-check-input" type="checkbox" data-w="enabled" id="${el.id}En" ${state.enabled ? "checked" : ""}>
        <label class="form-check-label" for="${el.id}En">Pantau key Redis selama run</label></div>`}
      ${!state.enabled ? '<div class="form-text">Contoh: sisa quota per tiket. Nilai direkam tiap detik, minus ditandai sebagai oversell.</div>' : `
      <div class="row g-2">
        <div class="${half}"><label class="form-label small mb-0">Koneksi Redis</label>
          <select class="form-select form-select-sm" data-w="connection">${window.connOptions("redis", state.connection)}</select>${window.connMissingNote("redis", state.connection)}
          ${state.connection ? "" : `<input class="form-control form-control-sm mono mt-1" data-w="url" value="${esc(state.url)}" placeholder="redis://\${REDIS_HOST}:6379/0">`}
          <div class="form-text">${conns.length ? "Profil dari menu Koneksi DB &amp; Redis." : "Belum ada profil Redis; buat di menu Koneksi DB &amp; Redis."}</div></div>
        <div class="${half}"><label class="form-label small mb-0">Pola key (SCAN, opsional)</label>
          <input class="form-control form-control-sm mono" data-w="pattern" value="${esc(state.pattern)}" placeholder="*_product_quota_{{today_compact}}_*">
          <div class="form-text">Di-scan berbatas di awal lalu tiap interval scan ulang. Lebih ringan: tulis key persis.</div></div>
        <div class="col-12"><label class="form-label small mb-0">Key persis (satu per baris)</label>
          <textarea class="form-control form-control-sm mono" rows="3" data-w="keys" spellcheck="false" placeholder="prefix_product_quota_{{today_compact}}_1001_pwa&#10;\${QUOTA_KEY}">${esc(state.keys)}</textarea>
          <div class="form-text">Boleh <code>{{today}}</code>, <code>{{today_compact}}</code> (YYYYMMDD), dan <code>\${ENV}</code>.</div></div>
        ${f("interval", "Interval (dtk)", "1", "Min 1")}${f("max_keys", "Maks key", "50", "Maks 200")}
        ${f("rescan_seconds", "Scan ulang (dtk)", "60", "0 = sekali")}${f("alert_below", "Tandai jika &lt;", "0", "Kosong = mati")}
        <div class="col-12 d-flex align-items-center gap-2"><button type="button" class="btn btn-sm btn-label-primary" data-wact="preview"><i class="ti ti-eye-check me-1" aria-hidden="true"></i>Tes key</button>
          <span class="form-text m-0">Membaca nilai sekali (MGET), tidak mengubah data.</span></div>
        <div class="col-12" data-wout></div>
      </div>`}`;
    el.oninput = el.onchange = (ev) => {
      const k = ev.target.dataset.w; if (!k) return;
      state[k] = ev.target.type === "checkbox" ? ev.target.checked : ev.target.value;
      onChange();
      if (ev.type === "change" && (k === "enabled" || k === "connection")) window.mountWatchEditor(el, state, onChange, opts);
    };
    el.onclick = async (ev) => {
      if (!ev.target.closest("[data-wact=preview]")) return;
      const out = el.querySelector("[data-wout]"); out.innerHTML = '<span class="small text-muted">Membaca…</span>';
      try {
        const r = await api("/watch/preview", { method: "POST", body: { watch: window.watchToConfig(state) } });
        out.innerHTML = r.keys.length ? `<div class="watch-preview"><table class="table table-sm mb-0"><tbody>${r.keys.map((k) => `<tr><td class="mono watch-key">${esc(k.key)}</td>
          <td class="text-end mono">${k.value === null ? '<span class="text-muted">tidak ada</span>' : esc(k.value)}</td></tr>`).join("")}</tbody></table></div>
          ${r.truncated ? '<div class="form-text text-warning">Daftar terpotong: naikkan Maks key atau persempit pola.</div>' : ""}`
          : '<div class="small text-warning">Tidak ada key yang cocok.</div>';
      } catch (e) { out.innerHTML = `<div class="small text-danger">${esc(e.message)}</div>`; }
    };
  };

  /* ---------- editor watch_db (query DB selama run) di Form Scenario ---------- */
  window.dbWatchFromConfig = (w) => ({
    enabled: !!w, connection: w?.connection || "", url: w?.url || "", max_rows: w?.max_rows ?? "",
    alert_below: w?.alert_below ?? "", queries: (w?.queries || []).map((q) => ({ name: q.name, query: q.query, params: q.params })),
  });
  window.dbWatchToConfig = (s) => {
    if (!s || !s.enabled) return null;
    const o = {};
    if (s.connection) o.connection = s.connection; else o.url = s.url.trim();
    o.queries = s.queries.filter((q) => q.name.trim() || q.query.trim())
      .map((q) => ({ name: q.name.trim(), query: q.query, ...(q.params && Object.keys(q.params).length ? { params: q.params } : {}) }));
    for (const k of ["max_rows", "alert_below"]) if (num(s[k]) !== undefined) o[k] = num(s[k]);
    return o;
  };
  window.mountDbWatchEditor = function (el, state, onChange, opts = {}) {
    const conns = (window.CONNS || []).filter((c) => c.type === "db");
    if (state.enabled && !state.queries.length) state.queries.push({ name: "order_sukses", query: "" });
    const half = opts.narrow ? "col-12" : "col-md-6";
    const n = (k, label, ph, hint) => `<div class="${opts.narrow ? "col-6" : "col-6 col-md-3"}"><label class="form-label small mb-0">${label}</label>
      <input class="form-control form-control-sm" type="number" data-d="${k}" value="${esc(state[k])}" placeholder="${esc(ph)}"><div class="form-text">${hint}</div></div>`;
    el.innerHTML = `<div class="form-check form-switch mb-2"><input class="form-check-input" type="checkbox" data-d="enabled" id="${el.id}En" ${state.enabled ? "checked" : ""}>
        <label class="form-check-label" for="${el.id}En">Jalankan query DB di awal dan di akhir run</label></div>
      ${!state.enabled ? '<div class="form-text">Untuk uji overquota: jumlah order / qty tercatat di DB sebelum dan sesudah run, untuk dibandingkan dengan order sukses dan sisa quota di Watch Redis. Hanya SELECT di transaksi read-only, dua kali per query.</div>' : `
      <div class="row g-2">
        <div class="${half}"><label class="form-label small mb-0">Koneksi DB</label>
          <select class="form-select form-select-sm" data-d="connection">${window.connOptions("db", state.connection)}</select>${window.connMissingNote("db", state.connection)}
          ${state.connection ? "" : `<input class="form-control form-control-sm mono mt-1" data-d="url" value="${esc(state.url)}" placeholder="mysql+pymysql://user:\${DB_PASS}@host/db">`}
          <div class="form-text">${conns.length ? "Profil dari menu Koneksi DB &amp; Redis (password tidak ikut tersimpan di scenario)." : "Belum ada profil DB; buat di menu Koneksi DB &amp; Redis."}</div></div>
        ${n("max_rows", "Baris disimpan", "10", "Maks 50")}
        ${state.queries.map((q, i) => `<div class="col-12 dbw-q"><div class="d-flex gap-2 align-items-end mb-1">
            <div class="flex-grow-1"><label class="form-label small mb-0">Nama query ${i + 1}</label>
              <input class="form-control form-control-sm" data-dq="name" data-i="${i}" value="${esc(q.name)}" placeholder="order_sukses"></div>
            <button type="button" class="btn btn-sm btn-label-danger" data-dact="del" data-i="${i}" aria-label="Hapus query ${i + 1}"><i class="ti ti-trash" aria-hidden="true"></i></button></div>
          <textarea class="form-control form-control-sm mono" rows="3" data-dq="query" data-i="${i}" spellcheck="false" placeholder="SELECT COUNT(*) FROM ... WHERE ticket_id = 1001 AND created_at >= CURDATE()">${esc(q.query)}</textarea>
          ${q.params && Object.keys(q.params).length ? `<div class="form-text">Parameter: <code>${esc(JSON.stringify(q.params))}</code> (ubah lewat YAML)</div>` : ""}
          <div class="d-flex align-items-center gap-2 mt-1"><button type="button" class="btn btn-sm btn-label-primary" data-dact="test" data-i="${i}"><i class="ti ti-player-play me-1" aria-hidden="true"></i>Tes query</button>
            <span class="form-text m-0">Menjalankan sekali (read-only), tidak mengubah data.</span></div>
          <div data-dout="${i}" aria-live="polite"></div></div>`).join("")}
        <div class="col-12 d-flex flex-wrap align-items-center gap-2">
          <button type="button" class="btn btn-sm btn-label-primary" data-dact="add" ${state.queries.length >= 10 ? "disabled" : ""}><i class="ti ti-plus me-1" aria-hidden="true"></i>Query</button>
          <span class="form-text m-0">Angka di kolom pertama baris pertama dipakai untuk selisih awal → akhir; baris hasil awal dan akhir ikut ditampilkan. Maks 10 query.</span></div>
      </div>`}`;
    el.oninput = el.onchange = (ev) => {
      const t = ev.target;
      if (t.dataset.dq) { state.queries[+t.dataset.i][t.dataset.dq] = t.value; onChange(); return; }
      const k = t.dataset.d; if (!k) return;
      state[k] = t.type === "checkbox" ? t.checked : t.value;
      onChange();
      if (ev.type === "change" && (k === "enabled" || k === "connection")) window.mountDbWatchEditor(el, state, onChange, opts);
    };
    el.onclick = async (ev) => {
      const b = ev.target.closest("[data-dact]"); if (!b) return;
      if (b.dataset.dact === "test") {
        const q = state.queries[+b.dataset.i], out = el.querySelector(`[data-dout="${b.dataset.i}"]`);
        out.innerHTML = '<span class="small text-muted">Menjalankan…</span>'; b.disabled = true;
        try {
          const r = await api("/checks/db", { method: "POST", body: { connection: state.connection || null, url: state.connection ? null : state.url.trim() || null, query: q.query, params: q.params || {} } });
          out.innerHTML = `<div class="small text-success mt-1">Berhasil · nilai: <b class="mono">${cellVal(r.value)}</b> · ${r.rows.length} baris</div>${resultRows(r)}`;
        } catch (e) { out.innerHTML = `<div class="small text-danger mt-1">${esc(e.message)}</div>`; }
        b.disabled = false; return;
      }
      if (b.dataset.dact === "add") state.queries.push({ name: "", query: "" }); else state.queries.splice(+b.dataset.i, 1);
      if (!state.queries.length) state.enabled = false;
      onChange(); window.mountDbWatchEditor(el, state, onChange, opts);
    };
  };

  /* ---------- tab hasil ---------- */
  const spark = (vals, alertBelow) => {
    const xs = vals.map((v, i) => [i, v]).filter(([, v]) => v !== null);
    if (xs.length < 2) return "";
    const ys = xs.map(([, v]) => v), lo = Math.min(...ys, alertBelow ?? Infinity), hi = Math.max(...ys), span = hi - lo || 1, n = vals.length - 1 || 1;
    const pts = xs.map(([i, v]) => `${((i / n) * 118 + 1).toFixed(1)},${(26 - ((v - lo) / span) * 24).toFixed(1)}`).join(" ");
    const zero = alertBelow !== null && alertBelow !== undefined && alertBelow >= lo && alertBelow <= hi
      ? `<line x1="0" x2="120" y1="${(26 - ((alertBelow - lo) / span) * 24).toFixed(1)}" y2="${(26 - ((alertBelow - lo) / span) * 24).toFixed(1)}" stroke="#ea5455" stroke-dasharray="2 2" stroke-width="1"/>` : "";
    return `<svg class="spark" viewBox="0 0 120 28" aria-hidden="true">${zero}<polyline fill="none" stroke="#7367f0" stroke-width="1.5" points="${pts}"/></svg>`;
  };
  const f = (v) => (v === null || v === undefined ? "-" : Number(v).toLocaleString("id-ID", { maximumFractionDigits: 2 }));
  const charts = {};  // per prefix: {chart, id}
  const COLORS = ["#7367f0", "#ea5455", "#00bad1", "#ff9f43", "#28c76f", "#82868b"];

  /* p = prefix id elemen: "watch" untuk tab hasil run, "lw" untuk halaman Watch mandiri */
  window.renderWatch = function (run, p = "watch") {
    const w = run.watch;
    const on = !!(w && (w.keys.length || w.error || w.samples));
    $(p + "Wrap").hidden = !on; $(p + "Empty").hidden = on;
    const badge = p === "watch" ? $("cntWatch") : null;
    if (badge) badge.hidden = !on;
    if (!on) return;
    if (badge) {
      badge.textContent = w.alerts.length ? "minus!" : w.keys.length;
      badge.className = `badge rounded-pill ms-1 bg-label-${w.alerts.length ? "danger" : w.error ? "warning" : "secondary"}`;
    }
    const c = w.config;
    $(p + "Info").textContent = `${w.samples} sampel tiap ${c.interval} dtk · ${w.keys.length} key${c.connection ? " · koneksi " + c.connection : ""}`
      + (c.pattern_resolved ? ` · pola ${c.pattern_resolved}` : "");
    $(p + "Alert").innerHTML = (w.alerts.length ? `<div class="alert alert-danger py-2"><b>Kemungkinan oversell:</b> ${w.alerts.length} key sempat di bawah ${esc(c.alert_below)}.</div>` : "")
      + (w.error ? `<div class="alert alert-warning py-2">Error terakhir dari Redis (${w.errors}x, sampling diperlambat): ${esc(w.error)}</div>` : "")
      + (w.truncated ? '<div class="alert alert-warning py-2">Daftar key dari pola terpotong (batas Maks key atau batas scan). Persempit pola agar semua key terpantau.</div>' : "");
    $(p + "Rows").innerHTML = w.keys.map((k) => `<tr class="${k.alert ? "table-danger" : ""}"><td class="mono small watch-key">${esc(k.key)}</td>
      <td class="text-end mono">${f(k.first)}</td><td class="text-end mono fw-semibold">${k.last === null ? esc(k.raw ?? "-") : f(k.last)}</td>
      <td class="text-end mono ${k.delta < 0 ? "text-danger" : k.delta > 0 ? "text-success" : ""}">${k.delta > 0 ? "+" : ""}${f(k.delta)}</td>
      <td class="text-end mono">${f(k.min)}</td><td>${spark(k.series, c.alert_below)}</td>
      <td>${k.alert ? '<span class="badge bg-label-danger">di bawah batas</span>' : k.last === null && k.raw === null ? '<span class="badge bg-label-secondary">tidak ada</span>' : '<span class="badge bg-label-success">ok</span>'}</td></tr>`).join("")
      || '<tr><td colspan="7" class="text-center text-muted py-3">Belum ada key terbaca.</td></tr>';
    $(p + "Foot").textContent = "Diurutkan: key bermasalah dulu, lalu perubahan terbesar. Grafik menampilkan maks 6 key teratas.";
    const top = w.keys.filter((k) => k.series.some((v) => v !== null)).slice(0, 6);
    $(p + "ChartBox").hidden = !top.length || w.times.length < 2;
    if (!window.Chart || $(p + "ChartBox").hidden) return;
    let c0 = charts[p];
    if (!c0 || c0.id !== run.id) {
      if (c0) c0.chart.destroy();
      const chart = new Chart($(p === "watch" ? "chartWatch" : p + "Canvas"), { type: "line", data: { labels: [], datasets: [] },
        options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false }, spanGaps: true,
          plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } }, scales: { x: { ticks: { maxTicksLimit: 10 }, title: { display: true, text: "detik" } } } } });
      c0 = charts[p] = { chart, id: run.id };
    }
    const chart = c0.chart;
    chart.data.labels = w.times;
    chart.data.datasets = top.map((k, i) => ({ label: k.key.length > 48 ? "…" + k.key.slice(-47) : k.key, data: k.series, borderColor: COLORS[i], backgroundColor: COLORS[i], borderWidth: 2, pointRadius: 0, stepped: true }));
    chart.update("none");
  };

  /* ---------- tab hasil: query DB di awal & akhir run (watch_db) ---------- */
  const cellVal = (v) => (v === null ? '<span class="text-muted">null</span>' : esc(typeof v === "object" ? JSON.stringify(v) : v));
  const resultRows = (x) => (x && x.columns.length
    ? `<div class="table-responsive dbw-rows"><table class="table table-sm mb-0"><thead><tr>${x.columns.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
        <tbody>${x.rows.map((r) => `<tr>${r.map((v) => `<td class="mono">${cellVal(v)}</td>`).join("")}</tr>`).join("")
          || `<tr><td colspan="${x.columns.length}" class="text-muted">0 baris</td></tr>`}</tbody></table></div>`
    : `<div class="small text-muted">${x ? "" : "Belum diambil."}</div>`);
  window.renderDbWatch = function (run) {
    const w = run.watch_db;
    const on = !!(w && (w.queries.length || w.error));
    $("dbwWrap").hidden = !on; $("dbwEmpty").hidden = on; $("cntDbw").hidden = !on;
    if (!on) return;
    const bad = w.queries.filter((q) => q.error).length;
    $("cntDbw").textContent = w.alerts.length ? "!" : w.queries.length;
    $("cntDbw").className = `badge rounded-pill ms-1 bg-label-${w.alerts.length ? "danger" : bad || w.error ? "warning" : "secondary"}`;
    const c = w.config, done = w.queries.some((q) => q.after);
    $("dbwInfo").textContent = `${w.queries.length} query · dijalankan di awal dan di akhir run (read-only)${c.connection ? " · koneksi " + c.connection : ""}`
      + (done ? "" : " · hasil akhir diambil setelah run selesai");
    $("dbwAlert").innerHTML = (w.alerts.length ? `<div class="alert alert-danger py-2"><b>Di bawah batas ${esc(c.alert_below)}:</b> ${w.alerts.map(esc).join(", ")}.</div>` : "")
      + (w.error ? `<div class="alert alert-warning py-2">Query DB tidak berjalan: ${esc(w.error)}</div>` : "");
    const m = (label, val, cls = "") => `<div class="ep-m"><span>${label}</span><b class="${cls}">${val}</b></div>`;
    const v = (x) => (!x ? "-" : x.error ? "error" : typeof x.value === "number" ? f(x.value) : cellVal(x.value));
    $("dbwRows").innerHTML = w.queries.map((q) => {
      const status = q.alert ? '<span class="badge bg-label-danger">di bawah batas</span>' : q.error ? '<span class="badge bg-label-warning">error</span>'
        : q.after ? '<span class="badge bg-label-success">ok</span>' : '<span class="badge bg-label-secondary">menunggu akhir run</span>';
      const ms = [q.before, q.after].filter(Boolean).map((x) => f(x.ms)).join(" / ");
      return `<article class="ep-card${q.alert ? " dbw-alert" : ""}">
        <header class="ep-head"><span class="ep-title">${esc(q.name)}</span>${status}</header>
        <div class="ep-ms mb-2">${m("Awal", v(q.before))}${m("Akhir", v(q.after))}
          ${m("Selisih", q.delta === null ? "-" : (q.delta > 0 ? "+" : "") + f(q.delta), q.delta < 0 ? "text-danger" : q.delta > 0 ? "ep-lat" : "")}${m("Waktu query", ms ? ms + " ms" : "-")}</div>
        ${q.error ? `<div class="small text-danger mb-2">${esc(q.error)}</div>` : ""}
        <details class="small mb-2"><summary class="text-muted">SQL</summary><pre class="result mt-1">${esc(q.query)}</pre></details>
        <div class="dbw-phases"><div><div class="small text-muted mb-1">Hasil awal</div>${resultRows(q.before)}</div>
          <div><div class="small text-muted mb-1">Hasil akhir</div>${resultRows(q.after)}</div></div>
      </article>`;
    }).join("") || '<div class="empty-state">Belum ada hasil query.</div>';
  };
})();
