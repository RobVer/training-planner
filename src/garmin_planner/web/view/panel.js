  function sheetStatus(key) {
    const k = statusOf(key);
    return k && STATUS[k] ? `<span class="sheet-st ${STATUS[k][0]}">${stIcon(k, 16)}${esc(STATUS[k][1])}</span>` : "";
  }
  // What was actually recorded for this workout (local app, once Garmin activities are loaded).
  function resultHtml(s) {
    const p = (state.progress || {})[s.key];
    if (s.completed && (!p || !p.activity)) return `<div class="result done"><p><b>Marked as done.</b> Not recorded on Garmin, so there is nothing to compare.</p></div>`;
    if (!p) return "";
    if (p.status === "missed") return `<div class="result missed"><p>No ${esc(sportLabel(s.sport).toLowerCase())} was recorded on this day or the day before or after.</p></div>`;
    const a = p.activity, rows = [];
    if (a.distance_m) rows.push(["Distance", dist(a.distance_m, a.sport, true)]);
    rows.push(["Time", clock(a.duration_s)]);
    if (a.pace_s_per_km) rows.push(["Pace", prefs.units === "imperial" ? `${clock(a.pace_s_per_km * MILE / 1000)} /mi` : `${clock(a.pace_s_per_km)} /km`]);
    if (a.speed_kmh && a.sport === "cycling") rows.push(["Speed", prefs.units === "imperial" ? `${trim(a.speed_kmh / 1.609344, 1)} mph` : `${a.speed_kmh} km/h`]);
    if (a.avg_power_w != null) rows.push(["Power", `${Math.round(a.avg_power_w)} W`]);
    if (a.avg_hr != null) rows.push(["Heart rate", `${Math.round(a.avg_hr)} bpm`]);
    const pct = p.ratio != null && (SPORTS[s.sport] || {}).volume !== "count" ? ` · ${Math.round(p.ratio * 100)}% of the planned time` : "";
    const when = p.shifted ? ` · recorded on ${esc(longDate(parse(a.date.slice(0, 10))))}` : "";
    return `<div class="result ${p.status}"><p><b>${esc(a.name || "Activity")}</b>${pct}${when}</p>
      <dl>${rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl></div>`;
  }

  function renderPrintAll() {
    $("print-all").innerHTML = `<h2>All workouts</h2>` + PLAN.sessions.map(s => `
      <div class="print-session"><h3>${esc(longDate(parse(s.date)))} · ${sportIcon(s.sport, 13)} ${esc(sportLabel(s.sport))} · ${esc(s.title)} (about ${esc(amount(s))})</h3>
      ${s.notes ? `<p>${esc(s.notes)}</p>` : ""}<ol class="steps">${stepsHtml(s)}</ol></div>`).join("");
  }
  window.addEventListener("beforeprint", renderPrintAll);

  function select(key, fromHash) {
    state.selected = key;
    document.querySelectorAll(".chip, .chip-open").forEach(c => c.setAttribute("aria-pressed", String(c.dataset.key === key)));
    renderSheet();
    const s = PLAN.sessions.find(x => x.key === key);
    if (s) $("announce").textContent = `Showing ${sportLabel(s.sport)}: ${s.title}, ${longDate(parse(s.date))}.`;
    if (!fromHash && location.hash.slice(1) !== key) history.replaceState(null, "", "#" + key);
    if (fromHash) return;
    if (drawerMode()) openDrawer();
    else if (window.matchMedia("(max-width: 820px)").matches) {
      const smooth = window.matchMedia("(prefers-reduced-motion: no-preference)").matches;
      $("sheet").scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" });
    }
  }

  // Mid-size screens show the details as a slide-in panel.
  const drawerMode = () => window.matchMedia("(min-width: 821px) and (max-width: 1399px)").matches;
  let returnFocus = null;
  function openDrawer() {
    returnFocus = document.activeElement;
    $("sheet").classList.add("open");
    $("sheet").focus();
  }
  function closeDrawer() {
    if (!$("sheet").classList.contains("open")) return false;
    $("sheet").classList.remove("open");
    const back = returnFocus && document.contains(returnFocus) ? returnFocus
      : document.querySelector(`.chip[data-key="${CSS.escape(state.selected || "")}"]`);
    if (back) back.focus();
    return true;
  }
  $("sheet").addEventListener("click", (e) => {
    if (e.target.closest("[data-close]")) closeDrawer();
    const act = e.target.closest("[data-act]");
    if (act && $("sheet-more")) $("sheet-more").open = false;
    if (act && window.GP_LIVE && window.GP_LIVE.act) window.GP_LIVE.act(act.dataset.act, state.selected);
  });

  $("cal").addEventListener("click", (e) => {
    const add = e.target.closest(".day-add");
    if (add) { if (window.GP_LIVE && window.GP_LIVE.addWorkout) window.GP_LIVE.addWorkout(add.dataset.addDate); return; }
    const c = e.target.closest(".chip"); if (c) select(c.dataset.key);
  });

  // The side panel sticks just below the (sticky) top bar; keep --nav-h equal to its real height.
  const navBar = document.querySelector("header.nav");
  if (navBar && window.ResizeObserver) new ResizeObserver(() =>
    document.documentElement.style.setProperty("--nav-h", `${Math.ceil(navBar.getBoundingClientRect().bottom)}px`)).observe(navBar);

