/* Patient Health & Disease Status — page controller.
   Controls call Flask JSON routes; each response carries a Bokeh json_item that is
   embedded with BokehJS (Bokeh.embed.embed_item). */
(function () {
  "use strict";

  const CFG = window.DASH_CONFIG || { measures: {}, factors: [] };
  const FACTOR_TYPE = Object.fromEntries(CFG.factors.map(f => [f.value, f.type]));
  const FACTOR_LABEL = Object.fromEntries(CFG.factors.map(f => [f.value, f.label]));
  const KIND_RULES = {
    categorical: { heatmap: true, scatter: false, regression: false },
    numeric: { heatmap: true, scatter: true, regression: true },
  };

  const $ = (id) => document.getElementById(id);
  const els = {
    factor: $("factor"), measure: $("measure"),
    mainTitle: $("main-title"), mainEyebrow: $("main-eyebrow"), insight: $("insight"),
    kpiLabel: $("kpi-factor-label"), kpiValue: $("kpi-factor-value"), kpiCaption: $("kpi-factor-caption"),
    kpiUsed: $("kpi-used"), kpiUsedCaption: $("kpi-used-caption"),
    relToggle: $("rel-toggle"), relPanel: $("rel-panel"), relFactor: $("rel-factor-name"),
    relNote: $("rel-note"), relSummary: $("rel-summary"), toast: $("toast"),
  };
  if (!els.factor) return; // error page

  const state = {
    factor: "Smoker",
    measure: null,
    kind: "heatmap",
    relOpen: false,
    theme: document.documentElement.getAttribute("data-theme") || "light",
    compact: window.innerWidth < 640,
  };
  const C = () => (state.compact ? "1" : "0");

  // restore lightweight preferences from the URL hash (e.g. #factor=BMI&measure=box)
  try {
    const h = new URLSearchParams(location.hash.slice(1));
    if (FACTOR_TYPE[h.get("factor")]) state.factor = h.get("factor");
    if (h.get("measure")) state.measure = h.get("measure");
    if (["heatmap", "scatter", "regression"].includes(h.get("kind"))) state.kind = h.get("kind");
  } catch (e) { /* ignore */ }

  // ------------------------------------------------------------ helpers
  const controllers = {};
  async function getJSON(key, url) {
    if (controllers[key]) controllers[key].abort();
    const ctl = new AbortController();
    controllers[key] = ctl;
    const res = await fetch(url, { signal: ctl.signal, headers: { Accept: "application/json" } });
    let body = null;
    try { body = await res.json(); } catch (e) { /* non-JSON */ }
    if (!res.ok) throw new Error((body && body.error) || `Request failed (${res.status}).`);
    return body;
  }

  function message(host, text) {
    host.innerHTML = "";
    const div = document.createElement("div");
    div.className = "chart-message";
    div.textContent = text;
    host.appendChild(div);
    host.setAttribute("aria-busy", "false");
  }

  async function embed(hostId, item, emptyText) {
    const host = $(hostId);
    if (!item) { message(host, emptyText || "No data available for this selection."); return; }
    if (!window.Bokeh || !Bokeh.embed) { message(host, "Charts could not load (BokehJS missing). Restart the server and reload."); return; }
    host.innerHTML = "";
    try {
      await Bokeh.embed.embed_item(item, hostId);
    } catch (err) {
      console.error(err);
      message(host, "This chart could not be drawn. Please try another selection or reload the page.");
    }
    host.setAttribute("aria-busy", "false");
  }

  function qs(obj) { return new URLSearchParams(obj).toString(); }

  function syncHash() {
    try {
      const p = { factor: state.factor, measure: state.measure };
      if (state.relOpen) p.kind = state.kind;
      history.replaceState(null, "", "#" + qs(p));
    } catch (e) { /* ignore */ }
  }

  let toastTimer;
  function toast(text) {
    els.toast.textContent = text;
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { els.toast.hidden = true; }, 3500);
  }

  // ------------------------------------------------------------ measures
  function populateMeasures() {
    const type = FACTOR_TYPE[state.factor];
    const opts = CFG.measures[type] || [];
    if (!opts.some(o => o.value === state.measure)) state.measure = opts.length ? opts[0].value : null;
    els.measure.innerHTML = "";
    for (const o of opts) {
      const opt = document.createElement("option");
      opt.value = o.value;
      opt.textContent = o.label;
      els.measure.appendChild(opt);
    }
    els.measure.value = state.measure;
  }

  // ------------------------------------------------------------ main view
  async function loadView() {
    const host = $("main-chart");
    host.setAttribute("aria-busy", "true");
    els.mainTitle.textContent = `${FACTOR_LABEL[state.factor]} and disease status`;
    try {
      const d = await getJSON("view", "/api/view?" + qs({ factor: state.factor, measure: state.measure, theme: state.theme, compact: C() }));
      state.measure = d.measure;
      els.measure.value = d.measure;
      const mLabel = els.measure.options[els.measure.selectedIndex]?.textContent || "";
      els.mainEyebrow.textContent = `Main chart · ${mLabel}`;
      els.mainTitle.textContent = `${d.factor_label} and disease status`;
      els.kpiLabel.textContent = d.factor_label.toLowerCase();
      els.kpiValue.textContent = d.metrics.factor_value;
      els.kpiCaption.textContent = d.metrics.factor_caption;
      els.kpiUsed.textContent = d.metrics.used;
      els.kpiUsedCaption.textContent = d.metrics.used_caption;
      const ring = document.getElementById("kpi-used-ring");
      const usedLabel = document.getElementById("kpi-used-label");
      if (usedLabel) usedLabel.textContent = d.metrics.used_label;
      if (ring) {
        ring.hidden = d.metrics.used_pct == null;
        ring.style.setProperty("--p", d.metrics.used_pct || 0);
      }
      els.insight.innerHTML = d.insight_html; // server-rendered, auto-escaped template
      await embed("main-chart", d.chart, "No records are available for this factor and measure.");
    } catch (err) {
      if (err.name === "AbortError") return;
      message(host, err.message);
      els.insight.innerHTML = "";
    }
  }

  // ------------------------------------------------------------ relationship plots
  function updateKindButtons() {
    const type = FACTOR_TYPE[state.factor];
    const rules = KIND_RULES[type];
    let note = "";
    if (!rules[state.kind]) {
      note = `${state.kind === "scatter" ? "Scatter" : "Trend"} plots work only for number readings, so the heatmap is shown for ${FACTOR_LABEL[state.factor].toLowerCase()}.`;
      state.kind = "heatmap";
    }
    document.querySelectorAll(".seg-btn").forEach(btn => {
      const k = btn.dataset.kind;
      const enabled = rules[k];
      btn.setAttribute("aria-disabled", String(!enabled));
      btn.setAttribute("aria-checked", String(k === state.kind));
      btn.tabIndex = k === state.kind ? 0 : -1;
      btn.title = enabled ? "" : "Only for number readings (BMI, age, blood pressure, heart rate)";
    });
    els.relNote.textContent = note;
  }

  async function loadRelationship() {
    if (!state.relOpen) return;
    updateKindButtons();
    const host = $("rel-chart");
    host.setAttribute("aria-busy", "true");
    try {
      const d = await getJSON("rel", "/api/relationship?" + qs({ factor: state.factor, kind: state.kind, theme: state.theme, compact: C() }));
      if (d.unavailable) { message(host, d.message); els.relSummary.innerHTML = ""; return; }
      els.relSummary.innerHTML = d.summary_html;
      await embed("rel-chart", d.chart, "No readings are available for this plot.");
    } catch (err) {
      if (err.name === "AbortError") return;
      message(host, err.message);
    }
  }

  function setRelOpen(open) {
    state.relOpen = open;
    els.relPanel.hidden = !open;
    els.relToggle.setAttribute("aria-expanded", String(open));
    els.relToggle.querySelector("span").textContent = open ? "Hide more charts" : "Show more charts";
    syncHash();
    if (open) loadRelationship();
  }

  function selectKind(kind) {
    const rules = KIND_RULES[FACTOR_TYPE[state.factor]];
    if (!rules[kind]) {
      toast(`${kind === "scatter" ? "Scatter" : "Trend"} plots work only for number readings (BMI, age, blood pressure, heart rate).`);
      return;
    }
    state.kind = kind;
    syncHash();
    loadRelationship();
  }

  // ------------------------------------------------------------ overview
  async function loadOverview() {
    const host = $("ov-chart");
    try {
      const d = await getJSON("ov", "/api/overview?" + qs({ theme: state.theme, compact: C() }));
      await embed("ov-chart", d.chart);
    } catch (err) {
      if (err.name === "AbortError") return;
      message(host, err.message);
    }
  }

  // ------------------------------------------------------------ theme
  function applyTheme(theme, rerender) {
    state.theme = theme;
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("phd-theme", theme); } catch (e) { /* ignore */ }
    document.querySelectorAll(".theme-btn").forEach(b =>
      b.setAttribute("aria-pressed", String(b.dataset.themeChoice === theme)));
    if (rerender) { loadView(); loadOverview(); loadRelationship(); }
  }

  // ------------------------------------------------------------ events
  els.factor.addEventListener("change", () => {
    state.factor = els.factor.value;
    populateMeasures();
    els.relFactor.textContent = FACTOR_LABEL[state.factor];
    syncHash();
    loadView();
    loadRelationship();
  });
  els.measure.addEventListener("change", () => {
    state.measure = els.measure.value;
    syncHash();
    loadView();
  });
  els.relToggle.addEventListener("click", () => setRelOpen(!state.relOpen));
  document.querySelectorAll(".theme-btn").forEach(b =>
    b.addEventListener("click", () => { if (b.dataset.themeChoice !== state.theme) applyTheme(b.dataset.themeChoice, true); }));

  const segs = Array.from(document.querySelectorAll(".seg-btn"));
  segs.forEach(btn => {
    btn.addEventListener("click", () => selectKind(btn.dataset.kind));
    btn.addEventListener("keydown", (e) => {
      if (!["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(e.key)) return;
      e.preventDefault();
      const enabled = segs.filter(s => s.getAttribute("aria-disabled") !== "true");
      const i = enabled.indexOf(btn);
      const next = enabled[(i + (e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1) + enabled.length) % enabled.length];
      next.focus();
      selectKind(next.dataset.kind);
    });
  });

  // re-draw charts in compact form when the viewport crosses the phone breakpoint
  let resizeTimer;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const c = window.innerWidth < 640;
      if (c !== state.compact) { state.compact = c; loadView(); loadOverview(); loadRelationship(); }
    }, 250);
  });

  // ------------------------------------------------------------ init
  els.factor.value = state.factor;
  els.relFactor.textContent = FACTOR_LABEL[state.factor];
  populateMeasures();
  applyTheme(state.theme, false);
  updateKindButtons();
  loadView();
  loadOverview();
  if (new URLSearchParams(location.hash.slice(1)).get("kind")) setRelOpen(true);
})();
