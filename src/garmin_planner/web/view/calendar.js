  // ---------------------------------------------------------------- views (top bar tabs)
  const VIEWS = ["plan", "activities", "progress", "about", "settings"];
  let currentView = "plan";
  // The goal day (plan.goal): a small finish flag with the goal's name on its calendar day.
  const GOAL_FLAG = `<svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true" focusable="false"><path d="M5 21V4M5 4h13l-2.5 4L18 12H5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  // Week warnings: open one (from its button above the week, or from the Weekly load list), close it.
  function openWeekWarn(w, i, focus = true) {
    state.warnOpen = state.warnOpen && state.warnOpen.w === w && state.warnOpen.i === i ? null : { w, i };
    render();
    const head = document.getElementById(`week-${w}`);
    if (head && state.warnOpen) head.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: no-preference)").matches ? "smooth" : "auto", block: "start" });
    if (focus) document.querySelector(`.wkwarn[data-wk="${w}"][data-wi="${i}"]`)?.focus({ preventScroll: true });
  }
  $("cal").addEventListener("click", (e) => {
    const b = e.target.closest(".wkwarn");
    if (b) { openWeekWarn(Number(b.dataset.wk), Number(b.dataset.wi)); return; }
    const o = e.target.closest(".wkx-open");
    if (o) { select(o.dataset.key); return; }
    if (e.target.closest("[data-wkx-close]")) { const { w, i } = state.warnOpen; openWeekWarn(w, i); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.warnOpen && document.activeElement && document.activeElement.closest(".wkx, .wkwarns")) {
      const { w, i } = state.warnOpen; openWeekWarn(w, i);
    }
  });
  function showView(name, focus) {
    if (!document.querySelector(`[data-view-panel="${name}"]`) || ((name === "activities" || name === "progress" || name === "edit") && !LIVE)) name = "plan";
    currentView = name;
    document.querySelectorAll("[data-view-panel]").forEach(el => el.hidden = el.dataset.viewPanel !== name);
    document.querySelectorAll("#tabs a, #nav-quiet a").forEach(a => a.dataset.view === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
    if (name !== "plan") closeDrawer();
    document.title = name === "plan" ? PLAN.name : name === "edit" ? `Edit workout · ${PLAN.name}` : `${name[0].toUpperCase()}${name.slice(1)} · ${PLAN.name}`;
    window.scrollTo(0, 0);
    if (focus) $("content").focus({ preventScroll: true });
    window.dispatchEvent(new CustomEvent("gp:view", { detail: name }));
  }
  // "#edit/<key>" opens the full-page workout editor (local app only).
  function editKey() {
    const h = location.hash.slice(1);
    if (!h.startsWith("edit/")) return null;
    try { return decodeURIComponent(h.slice(5)); } catch { return null; }
  }
  function route(focus) {
    const h = location.hash.slice(1);
    if (VIEWS.includes(h)) return showView(h, focus);
    const ek = editKey();
    if (ek && LIVE && PLAN && PLAN.sessions.some(s => s.key === ek)) { state.selected = ek; return showView("edit", focus); }
    showView("plan", focus && h === "plan");
    if (PLAN && PLAN.sessions.some(s => s.key === h)) select(h, true);
  }

  // ---------------------------------------------------------------- calendar
  function render() {
    if (!PLAN) { $("title").textContent = "No plan loaded"; return; }
    document.body.classList.toggle("large", prefs.text === "large");
    $("title").textContent = PLAN.name;
    const start = parse(PLAN.start), end = parse(PLAN.end);
    $("sub").textContent = `${fmtDate(start, { day: "numeric", month: "long", year: "numeric" })} to ${fmtDate(end, { day: "numeric", month: "long", year: "numeric" })}` + (PLAN.notes ? `. ${PLAN.notes}` : "");

    const S = PLAN.sessions.filter(s => !s.skipped), keys = Object.keys(SPORTS);  // skipped: shown, not counted
    const hours = (x) => trim(x / 3600, 1);
    const total = (list, k) => {
      const of = list.filter(s => s.sport === k);
      if ((SPORTS[k] || {}).volume === "count") return { big: `${of.length}`, small: `${of.length}×`, words: `${of.length} sessions` };
      const sec = of.reduce((a, s) => a + s.est, 0), m = of.reduce((a, s) => a + (s.distance_m || 0), 0);
      return m ? { big: dist(m, k, true), small: dist(m, k, true), words: dist(m, k, true) } : { big: `${hours(sec)} h`, small: dur(sec), words: dur(sec) };
    };
    const prog = state.progress || {}, today0 = todayIn(PLAN.timezone);
    const due = S.filter(s => s.date < today0 || ["done", "partial"].includes((prog[s.key] || {}).status));
    const doneN = due.filter(s => ["done", "partial"].includes((prog[s.key] || {}).status)).length;
    const doneStat = state.progress && due.length ? [[`${doneN}/${due.length}`, "done so far", ""]] : [];
    $("stats").innerHTML = [[`${S.length}`, SKIPPED.size ? `workouts (${SKIPPED.size} skipped)` : "workouts", ""], ...doneStat, ...keys.map(k => [total(S, k).big, sportLabel(k), k])]
      .map(([v, l, k]) => `<div class="stat"><dt>${k ? `<span style="color:${sportColor(k)}">${sportIcon(k, 13)}</span>` : ""}${esc(l)}</dt><dd class="mono">${esc(v)}</dd></div>`).join("");

    const today = todayIn(PLAN.timezone), winEnd = iso(addDays(parse(today), HORIZON - 1));
    renderNext(today);
    const byDate = {};
    for (const s of PLAN.sessions) (byDate[s.date] ||= []).push(s);
    const ws = Number(prefs.week);  // 1 = Monday, 0 = Sunday
    const col = (dt) => (dt.getUTCDay() - ws + 7) % 7;
    const first = addDays(start, -col(start)), last = addDays(end, 6 - col(end));
    const headers = [...Array(7)].map((_, i) => addDays(first, i));
    let html = headers.map(d => `<div class="dow" aria-hidden="true">${esc(shortDay(d))}</div>`).join("");
    const weeks = [];
    for (let wkStart = first, w = 1; wkStart <= last; wkStart = addDays(wkStart, 7), w++) {
      const days = [...Array(7)].map((_, i) => addDays(wkStart, i));
      weeks.push({ w, days, list: days.flatMap(d => byDate[iso(d)] || []) });  // includes skipped (filtered where counted)
    }
    const loads = weekLoads(weeks, today);
    renderLoad(loads);
    // the workouts of the open week warning, outlined in the calendar
    const openWk = state.warnOpen && loads.find(l => l.w === state.warnOpen.w);
    const flagged = new Set(openWk && openWk.warn[state.warnOpen.i] ? openWk.warn[state.warnOpen.i].keys || [] : []);
    if (openWk && !openWk.warn[state.warnOpen.i]) state.warnOpen = null;  // gone after an edit
    for (const { w, days, list: allInWeek, warn } of loads) {
      const inWeek = allInWeek.filter(s => !s.skipped);
      const label = (PLAN.week_labels || {})[String(w)] || "";
      const tots = keys.filter(k => inWeek.some(s => s.sport === k))
        .map(k => `<span class="t1" title="${esc(sportLabel(k))}"><span aria-hidden="true"><span class="t1-ico" style="color:${sportColor(k)}">${sportIcon(k, 15)}</span>${esc(total(inWeek, k).small)}</span><span class="sr-only">${esc(sportLabel(k))}: ${esc(total(inWeek, k).words)}</span></span>`);
      let wkDone = "";
      const weekDue = inWeek.filter(s => s.date < today || ["done", "partial"].includes((prog[s.key] || {}).status));
      if (state.progress && weekDue.length) {
        const n = weekDue.filter(s => ["done", "partial"].includes((prog[s.key] || {}).status)).length;
        const dots = inWeek.map(s => `<i class="${(prog[s.key] || {}).status || ""}"></i>`).join("");
        const left = inWeek.length - weekDue.length;
        wkDone = `<p class="wkdone"><span class="wkdots" aria-hidden="true">${dots}</span>${n} of ${weekDue.length} done${left ? `, ${left} to go` : ""}</p>`;
      }
      // Each warning is a button: it opens a bar under the week that says what and why, outlines the workouts involved
      // in the calendar, and has a button to open each of them.
      const open = state.warnOpen && state.warnOpen.w === w ? state.warnOpen.i : -1;
      const wkWarn = warn.length ? `<div class="wkwarns">${warn.map((x, i) => `<button type="button" class="wkwarn" data-wk="${w}" data-wi="${i}"
          aria-expanded="${i === open}" aria-controls="wkx-${w}">${WARN_ICON}${esc(x.short)}</button>`).join("")}</div>` : "";
      html += `<div class="wk" id="week-${w}"><h2><span class="wk-w">Week</span> <span class="wk-n">${w}</span></h2>${label ? `<p class="lab">${esc(label)}</p>` : ""}<p class="tot">${tots.join("")}</p>${wkDone}${wkWarn}</div>`;
      if (open >= 0 && warn[open]) {
        const x = warn[open], involved = (x.keys || []).map(k => PLAN.sessions.find(s => s.key === k)).filter(Boolean);
        html += `<div class="wkx" id="wkx-${w}" role="region" aria-label="Week ${w} warning">
            <p class="wkx-t">${WARN_ICON}<span>${esc(x.long)}</span></p>
            ${x.basis ? `<p class="wkx-b">${esc(x.basis)}</p>` : ""}
            ${involved.length ? `<p class="wkx-acts">${involved.map(s => `<button type="button" class="wkx-open" data-key="${esc(s.key)}">
              <span style="color:${sportColor(s.sport)}">${sportIcon(s.sport, 14)}</span>${esc(shortDay(parse(s.date)))} ${esc(dayMonth(parse(s.date)))}: ${esc(s.title)}</button>`).join("")}</p>` : ""}
            <button type="button" class="tp-x wkx-x" data-wkx-close aria-label="Close this warning">×</button>
          </div>`;
      }
      for (const d of days) {
        const k = iso(d), list = byDate[k] || [];
        const outside = d < start || d > end;
        const inWin = k >= today && k <= winEnd && !outside;
        const cls = ["day", outside ? "out" : "", inWin ? "win" : "", k === today ? "today" : "", !list.length ? "empty-day" : "",
          PLAN.goal && PLAN.goal.date === k ? "goal-day" : ""].join(" ");
        const aria = outside ? `aria-hidden="true"` : `role="group" aria-label="${esc(longDate(d))}${k === today ? ", today" : ""}${PLAN.goal && PLAN.goal.date === k ? `, goal: ${esc(PLAN.goal.name)}` : ""}: ${list.length ? `${list.length} workout${list.length > 1 ? "s" : ""}` : "no workouts"}"`;
        const why = !LIVE ? "" : blockedDay(d) ? "kept free in this plan" : d < start ? "before the plan starts" : "";
        // "+" (shown on hover) adds a new workout on this day: from today on, from the plan's start, not on a day kept free
        const canAdd = LIVE && k >= today && d >= start && !blockedDay(d);
        const add = canAdd ? `<button type="button" class="day-add" data-add-date="${k}" aria-label="Add a workout on ${esc(longDate(d))}" title="Add a workout">+</button>` : "";
        html += `<div class="${cls}" ${aria} data-date="${k}" ${why ? `data-nodrop="${esc(why)}"` : ""}><div class="dnum" aria-hidden="true"><span><span class="dl">${esc(shortDay(d))} </span>${esc(dayMonth(d))}</span>${k === today ? `<span class="tdy">Today</span>` : ""}</div>${PLAN.goal && PLAN.goal.date === k ? `<p class="goal-flag" title="Goal">${GOAL_FLAG}${esc(PLAN.goal.name)}</p>` : ""}`;
        html += `<div class="chips">` + list.map(s => `
          <button class="chip${statusOf(s.key) ? ` st-${statusOf(s.key)}` : ""}${flagged.has(s.key) ? " flagged" : ""}" data-key="${esc(s.key)}" aria-pressed="${state.selected === s.key}" ${LIVE ? 'draggable="true"' : ""}
            aria-label="${esc(sportLabel(s.sport))}: ${esc(s.title)}, about ${esc(amount(s))}${statusText(s.key) ? `. ${esc(statusText(s.key))}` : ""}">
            <span class="m"><span class="sp" style="color:${sportColor(s.sport)}">${sportIcon(s.sport, 14)}${esc(sportLabel(s.sport))}</span><span class="r"><span class="mono" aria-hidden="true">${esc(amountShort(s))}</span>${statusMark(s.key, 15)}</span></span>
            <span class="t">${esc(s.title)}</span>
            ${profileSvg(s, 16, false)}
          </button>`).join("") + `</div>${add}</div>`;  // the "+" sits below the day's workouts
      }
    }
    $("cal").innerHTML = html;
    $("foot").textContent = `Durations are estimates. On Garmin, these workouts are named "${PLAN.tag} …".`;
    renderAbout();
    renderSheet();
  }

  function stepsHtml(s) {
    return s.lines.map(l => {
      const t = stepText(l, s.sport);
      return `<li class="${l.kind}" style="padding-left:${l.depth * 18}px">
        <span class="n" aria-hidden="true">${esc(l.num)}</span>
        <span><span class="x">${esc(t.head)}</span>${t.target ? `<br><span class="tg">${esc(t.target)}</span>` : ""}${t.detail ? ` <span class="dt">· ${esc(t.detail)}</span>` : ""}${t.note ? `<br><span class="dt">${esc(t.note)}</span>` : ""}</span>
      </li>`;
    }).join("");
  }

  const PENCIL = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z"/><path d="M13.5 6.5l4 4"/></svg>`;
  const MI = (path) => `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${path}</svg>`;
  const MENU_ICONS = {
    done: MI('<path d="M4.5 12.5l5 5L19.5 7"/>'),                                                  // checkmark
    undone: MI('<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>'),                            // undo arrow
    skip: MI('<circle cx="12" cy="12" r="9"/><path d="M5.6 18.4 18.4 5.6"/>'),                      // circle with slash (as the Skipped mark)
    unskip: MI('<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>'),
    move: MI('<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4M10 15h5m-2-2 2 2-2 2"/>'),  // calendar with arrow
  };
  const DOTS = `<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true" focusable="false"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>`;
  function renderSheet() {
    const s = PLAN.sessions.find(x => x.key === state.selected);
    if (!s) { $("sheet").innerHTML = `<p class="empty">Select a workout to see its steps, targets and intensity chart.</p>`; return; }
    const d = parse(s.date);
    const pool = s.distance_m ? ` · ${dist(s.distance_m, s.sport)} in a ${s.pool_m} m pool` : "";
    $("sheet").innerHTML = `
      <button class="close" type="button" data-close>Close</button>
      <div class="sheet-head"><div>
        <div class="when"><span class="eyebrow sheet-sport" style="color:${sportColor(s.sport)}">${sportIcon(s.sport, 16)}${esc(sportLabel(s.sport))}</span><span>${esc(longDate(d))}</span><span class="mono">about ${esc(dur(s.est))}${esc(pool)}</span>${sheetStatus(s.key)}</div>
        <h2 id="sheet-title">${esc(s.title)}</h2>
      </div>${LIVE ? `<div class="sheet-tools">
        <a class="icon-btn" href="#edit/${encodeURIComponent(s.key)}" aria-label="Edit workout" title="Edit workout">${PENCIL}</a>
        <details class="pop more" id="sheet-more">
          <summary class="icon-btn" aria-label="More actions" title="More actions">${DOTS}</summary>
          <div class="menu">
            ${s.skipped ? "" : s.completed ? `<button type="button" class="menu-item" data-act="undone">${MENU_ICONS.undone}Unmark as done</button>`
              : s.date <= todayIn(PLAN.timezone) ? `<button type="button" class="menu-item done-on" data-act="done">${MENU_ICONS.done}Mark as done</button>` : ""}
            ${s.skipped ? `<button type="button" class="menu-item" data-act="unskip">${MENU_ICONS.unskip}Un-skip</button>` : s.completed ? "" : `<button type="button" class="menu-item" data-act="skip">${MENU_ICONS.skip}Skip…</button>`}
            <form class="move" id="move-form">
              <label for="move-date">${MENU_ICONS.move}Move to</label>
              <span class="move-row"><input type="date" id="move-date" value="${s.date}" min="${PLAN.start}" required>
              <button type="submit">Move</button></span>
            </form>
          </div>
        </details>
      </div>` : ""}</div>
      ${s.skipped ? `<div class="skipbox"><p><b>Skipped:</b> ${esc(s.skipped)}</p><p class="fine">Kept in the plan, but not sent to Garmin and not counted in the totals.</p></div>` : resultHtml(s)}
      ${LIVE && !s.skipped ? `<div id="sheet-reps"></div>` : ""}
      ${s.notes ? `<p class="notes">${esc(s.notes)}</p>` : ""}
      ${profileSvg(s, 110, true)}
      <p class="profcap" id="prof-cap">Intensity over time (taller is harder). Every step is listed below.</p>
      <ol class="steps" aria-label="Steps">${stepsHtml(s)}</ol>
      <p class="garmin-name">Name on Garmin: ${esc(s.name)}</p>`;
    if (window.GP_LIVE && window.GP_LIVE.sheetRendered) window.GP_LIVE.sheetRendered(s);
  }

