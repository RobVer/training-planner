// Live Garmin controls for the local planner app. Loaded before the calendar view; the view calls init().
// UI: a status pill next to the page tools, a "More" menu, and dialogs that list exactly what changes.
(function () {
  if (!window.GP_LIVE) return;
  const cfg = window.GP_LIVE;
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

  async function api(path, body) {
    const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const res = await fetch(path, opts);
    const data = await res.json().catch(() => ({ error: `The planner app did not answer (HTTP ${res.status}).` }));
    if (!res.ok) { const e = new Error(data.error || `HTTP ${res.status}`); e.auth = !!data.auth; throw e; }
    return data;
  }

  cfg.init = function (view) {
    const $ = (id) => document.getElementById(id);
    const LOC = navigator.language || "en";
    const day = (iso) => { const [y, m, d] = iso.split("-").map(Number);
      return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(LOC, { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" }); };
    const sportName = (k) => ((view.PLAN && view.PLAN.sports) || {})[k]?.label || k;
    const stripTag = (name) => name.replace(/^\[plan:[^\]]+\]\s*/, "");
    // Where each threshold is changed in Garmin Connect. Garmin has no documented deep links into
    // its settings, so all of them open the settings page for now.
    const GARMIN_SETTINGS = "https://connect.garmin.com/app/settings";
    const GARMIN_EDIT = { "FTP": GARMIN_SETTINGS, "lactate threshold": GARMIN_SETTINGS, "heart rate": GARMIN_SETTINGS };
    const PENCIL_ICON = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z"/><path d="M13.5 6.5l4 4"/></svg>`;

/*@include live/elements.js*/
/*@include live/pill-dialogs.js*/
/*@include live/activities.js*/
/*@include live/today.js*/
/*@include live/today-actions.js*/
/*@include live/trend.js*/
/*@include live/progress.js*/
/*@include live/plan-actions.js*/
/*@include live/thresholds.js*/
/*@include live/editor-values.js*/
/*@include live/editor-fields.js*/
/*@include live/editor-draw.js*/
/*@include live/editor-drag.js*/
/*@include live/editor.js*/
/*@include live/reps.js*/
/*@include live/poll.js*/
  };
})();
