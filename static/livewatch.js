/* Halaman Watch Redis mandiri: pantau key tanpa uji beban. */
(function () {
  const KEY = "liveWatch";
  let state = null, timer = null, last = null;

  const loadState = () => {
    try { return { ...watchFromConfig(null), ...JSON.parse(localStorage.getItem(KEY) || "{}"), enabled: true }; }
    catch { return { ...watchFromConfig(null), enabled: true }; }
  };
  const save = () => localStorage.setItem(KEY, JSON.stringify(state));
  const mount = () => mountWatchEditor($("lwEditor"), state, save, { standalone: true, narrow: true });
  const clock = (ts) => new Date(ts * 1000).toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });

  function render(st) {
    last = st;
    $("lwDot").hidden = !st.active;
    $("lwStart").innerHTML = `<i class="ti ti-${st.active ? "refresh" : "eye"} me-1" aria-hidden="true"></i>${st.active ? "Mulai ulang" : "Mulai pantau"}`;
    $("lwStop").disabled = !st.active;
    const b = $("lwStatus");
    b.className = `badge bg-label-${st.active ? "success" : "secondary"}`;
    b.textContent = st.active ? "memantau" : st.watch ? "berhenti" : "belum mulai";
    $("lwTime").textContent = !st.started ? "" : st.active ? `mulai ${clock(st.started)} · berhenti otomatis ${clock(st.until)}`
      : `${clock(st.started)} – ${clock(st.stopped_at)}`;
    if (st.watch) renderWatch({ id: "live-" + st.started, watch: st.watch }, "lw");
    else { $("lwWrap").hidden = true; $("lwEmpty").hidden = false; }
  }

  async function refresh() {
    try { render(await api("/watch/live")); } catch (e) { $("lwStatus").textContent = "error"; $("lwTime").textContent = e.message; }
  }
  const poll = () => { clearInterval(timer); timer = setInterval(() => { if (!document.hidden) refresh(); }, 2000); };

  window.liveWatchShow = async function (on) {
    clearInterval(timer);
    if (!on) return;
    if (!state) {
      if (window.loadConns && !(window.CONNS || []).length) await window.loadConns();
      state = loadState(); mount();
    }
    await refresh(); poll();
  };

  $("lwStart").addEventListener("click", async () => {
    const cfg = watchToConfig(state);
    $("lwStart").disabled = true;
    try {
      render(await api("/watch/live/start", { method: "POST", body: { watch: cfg, minutes: Number($("lwMinutes").value) } }));
      toast("Pemantauan dimulai", "success"); poll();
    } catch (e) { toast(e.message, "danger"); } finally { $("lwStart").disabled = false; }
  });
  $("lwStop").addEventListener("click", async () => {
    try { render(await api("/watch/live/stop", { method: "POST" })); toast("Pemantauan dihentikan", "secondary"); }
    catch (e) { toast(e.message, "danger"); }
  });
  $("lwFromScn").addEventListener("click", async () => {
    try {
      const s = await api("/scenario/validate", { method: "POST", body: { scenario: $("editor").value } });
      if (!s.watch) { toast(`Scenario "${s.name}" belum punya bagian watch.`, "warning"); return; }
      state = { ...watchFromConfig(s.watch), enabled: true }; save(); mount();
      toast(`Konfigurasi watch dari scenario "${s.name}" dimuat.`, "success");
    } catch (e) { toast("Scenario belum valid: " + e.message, "danger"); }
  });

  // status awal untuk titik hijau di menu, tanpa polling di halaman lain
  document.addEventListener("DOMContentLoaded", () => api("/watch/live").then((st) => { $("lwDot").hidden = !st.active; }).catch(() => {}));
})();
