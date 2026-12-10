/* Disuntikkan ke setiap halaman dan iframe-nya. Mengirim event interaksi + kandidat locator ke Python.
   Urutan kandidat: testid > role+name > label > placeholder > teks > css > xpath. `u` = unik di halaman (perkiraan). */
(() => {
  if (window.__uatRecInstalled) return;  // berjalan di semua frame; Python menambahkan awalan frame= untuk iframe
  window.__uatRecInstalled = true;
  const send = (p) => { try { window.__uatRec(p); } catch (e) { /* binding belum siap */ } };
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const low = (s) => norm(s).toLowerCase();
  const INPUT_ROLE = { button: "button", submit: "button", reset: "button", image: "button", checkbox: "checkbox", radio: "radio",
    range: "slider", search: "searchbox", email: "textbox", tel: "textbox", url: "textbox", text: "textbox", number: "spinbutton", password: null };
  const TAG_ROLE = { button: "button", select: "combobox", textarea: "textbox", summary: "button", h1: "heading", h2: "heading", h3: "heading",
    h4: "heading", h5: "heading", h6: "heading", nav: "navigation", img: "img" };
  const role = (el) => {
    const r = el.getAttribute("role"); if (r) return r.split(" ")[0];
    const t = el.tagName.toLowerCase();
    if (t === "a") return el.hasAttribute("href") ? "link" : null;
    if (t === "input") return INPUT_ROLE[(el.type || "text").toLowerCase()] ?? null;
    return TAG_ROLE[t] || null;
  };
  // teks label tanpa isi kontrol yang dibungkusnya (mis. opsi <select>), supaya nama tidak tercemar
  const labelText = (l) => { const c = l.cloneNode(true); c.querySelectorAll("select,input,textarea,option").forEach((n) => n.remove()); return norm(c.textContent); };
  const labelOf = (el) => {
    if (el.labels && el.labels.length) return labelText(el.labels[0]);
    const by = el.getAttribute("aria-labelledby");
    return by ? norm(by.split(" ").map((i) => document.getElementById(i)?.innerText || "").join(" ")) : "";
  };
  const NAME_FROM_TEXT = new Set(["button", "link", "heading", "tab", "menuitem", "option", "checkbox", "radio", "switch"]);
  const nameOf = (el, r) => {
    const aria = el.getAttribute("aria-label"); if (aria) return norm(aria);
    const lab = labelOf(el); if (lab) return lab;
    if (el.tagName === "INPUT" && ["button", "submit", "reset"].includes(el.type)) return norm(el.value);
    if (el.tagName === "IMG") return norm(el.alt);
    if (NAME_FROM_TEXT.has(r)) { const t = norm(el.innerText || el.textContent); if (t) return t; }
    return norm(el.getAttribute("placeholder") || el.title);
  };
  const ROLE_SEL = "a[href],button,input,select,textarea,summary,h1,h2,h3,h4,h5,h6,img,[role]";
  const countRole = (r, name) => [...document.querySelectorAll(ROLE_SEL)].filter((e) => role(e) === r && low(nameOf(e, r)).includes(name.toLowerCase())).length;
  const countLabel = (t) => [...document.querySelectorAll("input,select,textarea")].filter((e) => low(labelOf(e)).includes(t.toLowerCase())).length;
  const countPh = (t) => [...document.querySelectorAll("[placeholder]")].filter((e) => low(e.getAttribute("placeholder")).includes(t.toLowerCase())).length;
  const countText = (t) => {
    const k = t.toLowerCase(), has = (e) => low(e.innerText).includes(k);
    return [...document.body.querySelectorAll("*")].filter((e) => has(e) && ![...e.children].some(has)).length;
  };
  const cssPath = (el) => {
    if (el.id && document.querySelectorAll("#" + CSS.escape(el.id)).length === 1) return "#" + CSS.escape(el.id);
    const parts = [];
    for (let e = el; e && e.nodeType === 1 && e !== document.documentElement; e = e.parentElement) {
      let p = e.tagName.toLowerCase();
      const cls = [...e.classList].filter((c) => /^[A-Za-z][\w-]{1,30}$/.test(c)).slice(0, 2);
      if (cls.length) p += "." + cls.map((c) => CSS.escape(c)).join(".");
      const sib = e.parentElement ? [...e.parentElement.children].filter((x) => x.tagName === e.tagName) : [];
      if (sib.length > 1) p += `:nth-of-type(${sib.indexOf(e) + 1})`;
      parts.unshift(p);
      const sel = parts.join(" > ");
      try { if (document.querySelectorAll(sel).length === 1) return sel; } catch (err) { /* selector tidak valid, lanjut */ }
    }
    return parts.join(" > ");
  };
  const xpath = (el) => {
    const parts = [];
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const sib = e.parentElement ? [...e.parentElement.children].filter((x) => x.tagName === e.tagName) : [];
      parts.unshift(e.tagName.toLowerCase() + (sib.length > 1 ? `[${sib.indexOf(e) + 1}]` : ""));
    }
    return "//" + parts.join("/");
  };
  const candidates = (el) => {
    const out = [], ok = (s) => s && s.length <= 80 && !/[\n\r]/.test(s);
    const tid = el.getAttribute("data-testid"); if (tid) out.push({ t: `testid=${tid}`, u: document.querySelectorAll(`[data-testid="${CSS.escape(tid)}"]`).length === 1 });
    const r = role(el), name = r ? nameOf(el, r) : "";
    if (r && ok(name)) out.push({ t: `role=${r}[name=${name}]`, u: countRole(r, name) === 1 });
    const lab = labelOf(el); if (ok(lab)) out.push({ t: `label=${lab}`, u: countLabel(lab) === 1 });
    const ph = el.getAttribute("placeholder"); if (ok(norm(ph))) out.push({ t: `placeholder=${norm(ph)}`, u: countPh(norm(ph)) === 1 });
    const own = norm(el.innerText); if (ok(own) && own.length >= 2 && !["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName)) out.push({ t: `teks=${own}`, u: countText(own) === 1 });
    out.push({ t: `css=${cssPath(el)}`, u: true }, { t: `xpath=${xpath(el)}`, u: true });
    return out;
  };
  const SENSITIVE = /pass|pwd|secret|token|otp|\bpin\b/i;
  const isSensitive = (el) => el.type === "password" || /password/i.test(el.getAttribute("autocomplete") || "") || SENSITIVE.test(`${el.name} ${el.id}`);
  const CLICKABLE = "a,button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=option],[role=switch],[onclick],h1,h2,h3,h4,h5,h6,li,img";
  const pick = (t) => (t instanceof Element ? t.closest(CLICKABLE) || t : null);

  // Dropdown "pemanis" <select> (Select2, Chosen, bootstrap-select): <select> aslinya disembunyikan dan diubah lewat event jQuery
  // yang tidak trusted, jadi pilihan pengguna ditangkap dari klik pada opsi di dropdown lalu dicatat sebagai step select
  // pada <select> aslinya dengan teks opsi sebagai value.
  const WIDGET = ".select2-container, .select2-drop, .select2-dropdown, .chosen-container, .bootstrap-select";
  const IN_SELECT2 = WIDGET + ", .select2-results";
  const OPTION = ".select2-results__option, .select2-result-label, .chosen-results li, .bootstrap-select .dropdown-menu li a, .bootstrap-select [role=option]";
  const selectOf = (w) => {
    if (!w) return null;
    if (w.id && w.id.endsWith("_chosen")) return document.getElementById(w.id.slice(0, -7));  // Chosen: #<id select>_chosen
    for (const n of [w.previousElementSibling, w.nextElementSibling]) if (n && n.tagName === "SELECT") return n;
    return w.querySelector("select");  // bootstrap-select membungkus <select> di dalam wadahnya
  };
  const select2Source = () => {  // Select2 4: dropdown dipasang di <body>; wadah utama yang terbuka bersaudara dengan <select>
    for (const c of document.querySelectorAll(".select2-container--open, .select2-dropdown-open")) { const sel = selectOf(c); if (sel) return sel; }
    const ul = document.querySelector(".select2-results__options[id^='select2-']");
    const m = ul && /^select2-(.+)-results$/.exec(ul.id); return m ? document.getElementById(m[1]) : null;
  };
  let lastPick = "";
  const onWidgetPick = (ev) => {
    if (!ev.isTrusted || ev.button !== 0 || !(ev.target instanceof Element)) return;
    const opt = ev.target.closest(OPTION); if (!opt) return;
    if (opt.closest(".select2-results__option--disabled, .select2-disabled, .select2-results__option--group, .disabled, .group-result, .no-results")
        || opt.getAttribute("aria-disabled") === "true") return;
    const sel = select2Source() || selectOf(opt.closest(".chosen-container, .bootstrap-select")); if (!sel) return;
    const text = norm(opt.innerText || opt.textContent); if (!text) return;
    const key = (sel.id || sel.name) + "|" + text, now = Date.now();
    if (key === lastPick && now - lastPick_t < 500) return;  // mouseup + click untuk satu pilihan
    lastPick = key; lastPick_t = now;
    // role=combobox tidak dipakai: namanya mengikuti pilihan saat ini, dan Select2 memberi aria-hidden pada <select>
    const cands = candidates(sel).filter((c) => !c.t.startsWith("role="));
    const o = [...sel.options].find((x) => norm(x.text) === text);
    send({ type: "select", value: text, optValue: o ? o.value : "", widget: true, cands, label: (labelOf(sel) || sel.name || sel.id || "").slice(0, 60) });
  };
  let lastPick_t = 0;
  document.addEventListener("mouseup", onWidgetPick, true);  // Select2 dan Chosen memilih saat mouseup
  document.addEventListener("click", onWidgetPick, true);    // bootstrap-select memilih saat click

  document.addEventListener("click", (ev) => {
    if (!ev.isTrusted) return;
    if (ev.target instanceof Element && ev.target.closest(IN_SELECT2)) return;  // membuka/menutup dropdown Select2 bukan step sendiri
    const el = pick(ev.target); if (!el) return;
    const t = el.tagName;
    // field isian dan label dicatat lewat event change; di sini hanya elemen yang diklik "murni"
    if (t === "SELECT" || t === "TEXTAREA" || t === "LABEL" || t === "OPTION") return;
    if (t === "INPUT" && !["button", "submit", "reset", "image"].includes(el.type)) return;
    send({ type: "click", cands: candidates(el), label: norm(el.innerText || el.value || el.getAttribute("aria-label")).slice(0, 60) });
  }, true);
  document.addEventListener("change", (ev) => {
    if (!ev.isTrusted) return;
    const el = ev.target; if (!(el instanceof Element)) return;
    const base = { cands: candidates(el), label: (labelOf(el) || el.getAttribute("placeholder") || el.name || "").slice(0, 60) };
    if (el.tagName === "SELECT") send({ type: "select", value: el.selectedOptions[0] ? norm(el.selectedOptions[0].label) : el.value, optValue: el.value, ...base });
    else if (el.type === "checkbox" || el.type === "radio") send({ type: el.checked ? "check" : "uncheck", ...base });
    else if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") send({ type: "fill", value: isSensitive(el) ? "" : el.value, sensitive: isSensitive(el), password: el.type === "password", ...base });
  }, true);
  // Isian dicatat saat diketik (ditunda 400 ms), bukan hanya saat field kehilangan fokus: nilai terakhir tidak hilang bila perekaman dihentikan
  let typing = null;
  document.addEventListener("input", (ev) => {
    if (!ev.isTrusted) return;
    const el = ev.target;
    if (!(el instanceof Element) || el.closest(IN_SELECT2) || !["INPUT", "TEXTAREA"].includes(el.tagName) || ["checkbox", "radio", "button", "submit", "reset", "file"].includes(el.type)) return;
    clearTimeout(typing);
    typing = setTimeout(() => send({ type: "fill", value: isSensitive(el) ? "" : el.value, sensitive: isSensitive(el), password: el.type === "password",
      cands: candidates(el), label: (labelOf(el) || el.getAttribute("placeholder") || el.name || "").slice(0, 60) }), 400);
  }, true);
  document.addEventListener("keydown", (ev) => {
    if (!ev.isTrusted || ev.key !== "Enter") return;
    const el = ev.target; if (!(el instanceof Element) || el.tagName !== "INPUT") return;
    // nilai terakhir field harus tercatat dulu (change belum tentu terkirim sebelum Enter)
    if (!["checkbox", "radio", "button", "submit"].includes(el.type)) send({ type: "fill", value: isSensitive(el) ? "" : el.value, sensitive: isSensitive(el), password: el.type === "password", cands: candidates(el), label: (labelOf(el) || el.name || "").slice(0, 60) });
    send({ type: "press", value: "Enter", cands: candidates(el), label: "Enter" });
  }, true);
})();
