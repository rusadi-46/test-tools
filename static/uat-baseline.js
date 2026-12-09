/* Daftar baseline visual regression: lihat dan hapus. Baseline dibuat otomatis oleh aksi cek_screenshot. */
"use strict";
const ub = { urls: [] };
const ubSize = (n) => (n < 1024 ? `${n} B` : `${Math.round(n / 1024)} KB`);

window.uatBaselineLoad = guard(async () => {
  ub.urls.forEach((u) => URL.revokeObjectURL(u)); ub.urls = [];
  const list = await uatFetch("/baselines"), box = $("ubGrid");
  $("ubCount").textContent = list.length ? `${list.length} baseline` : "";
  if (!list.length) {
    box.innerHTML = `<div class="text-muted small py-3">Belum ada baseline. Tambahkan step <code>cek_screenshot</code> (nilai: <code>nama</code> atau <code>nama,0.5</code>) di Test Suites lalu jalankan; run pertama membuat baseline-nya.</div>`;
    return;
  }
  box.innerHTML = list.map((b) => `<figure class="ub-card" data-pid="${esc(b.project_id)}" data-name="${esc(b.name)}">
      <div class="ub-thumb"><span class="text-muted small">Memuat…</span></div>
      <figcaption><div class="fw-medium text-break">${esc(b.name)}</div>
        <div class="small text-muted text-break">${esc(b.project)} · ${ubSize(b.size)} · ${esc(new Date(b.updated * 1000).toLocaleString("id-ID"))}</div>
        <button type="button" class="btn btn-label-danger btn-sm mt-2" data-ub-del><i class="ti ti-trash me-1" aria-hidden="true"></i>Hapus</button></figcaption></figure>`).join("");
  for (const card of box.querySelectorAll(".ub-card")) {  // gambar dimuat per kartu; yang gagal tidak menghalangi yang lain
    uatBlob(`/baselines/${card.dataset.pid}/${encodeURIComponent(card.dataset.name)}/image`).then((url) => {
      ub.urls.push(url);
      card.querySelector(".ub-thumb").innerHTML = `<a class="uat-zoom" href="${url}" data-title="Baseline: ${esc(card.dataset.name)}" target="_blank" rel="noopener"><img alt="Baseline ${esc(card.dataset.name)}" src="${url}"></a>`;
    }).catch(() => { card.querySelector(".ub-thumb").innerHTML = '<span class="text-danger small">Gambar tidak bisa dimuat</span>'; });
  }
});

$("ubGrid").addEventListener("click", guard(async (ev) => {
  const b = ev.target.closest("[data-ub-del]"); if (!b) return;
  const card = b.closest(".ub-card");
  if (!confirm(`Hapus baseline “${card.dataset.name}”? Run berikutnya akan membuat baseline baru dari tampilan saat itu.`)) return;
  await uatFetch(`/baselines/${card.dataset.pid}/${encodeURIComponent(card.dataset.name)}`, { method: "DELETE" });
  toast("Baseline dihapus", "success");
  window.uatBaselineLoad();
}));
$("ubRefresh").addEventListener("click", window.uatBaselineLoad);
