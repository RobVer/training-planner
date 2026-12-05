  // ---------------------------------------------------------------- weekly load
  // "Hard" = at least 5 minutes of work clearly above this plan's usual (median, mostly easy) intensity
  // for that sport. Sports counted in sessions (gym, yoga, ...) are left out.
  const HARD_MARGIN = 0.2, HARD_MIN_S = 300, JUMP = 0.15, JUMP_MIN_S = 1800;
  // With Garmin history: a week is compared with the 4 weeks before it (what you actually did for weeks
  // that are over, the plan for weeks still to come). More than 30% above that average is a warning.
  const RAMP = 0.3, REF_WEEKS = 4;
  const easyLevel = (() => {
    const out = {};
    for (const k of Object.keys(SPORTS)) {
      const segs = (PLAN ? PLAN.sessions : []).filter(s => s.sport === k).flatMap(s => s.profile)
        .filter(g => g.type !== "rest" && g.type !== "recovery").sort((a, b) => a.lvl - b.lvl);
      const tot = segs.reduce((a, g) => a + g.s, 0);
      let acc = 0;
      out[k] = (segs.find(g => (acc += g.s) >= tot / 2) || { lvl: 0.3 }).lvl;
    }
    return out;
  })();
  const isHard = (s) => (SPORTS[s.sport] || {}).volume !== "count"
    && s.profile.filter(g => g.type === "interval" && g.lvl >= easyLevel[s.sport] + HARD_MARGIN).reduce((a, g) => a + g.s, 0) >= HARD_MIN_S;
  const anyColor = (k) => `var(--${((PLAN.all_sports || {})[k] || SPORTS[k] || {}).color || "other"})`;
  const km = (m) => prefs.units === "imperial" ? `${trim(m / MILE, 1)} mi` : `${Math.round(m / 1000)} km`;
  const WARN_ICON = `<span class="warn-ico" aria-hidden="true"><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.5v.01"/></svg></span>`;

  // Recorded activities from every source we have (plan-period progress + the Activities history), once each.
  function recordedAll() {
    const byId = new Map();
    for (const a of [...(state.history || []), ...(state.recorded || [])]) byId.set(a.id ?? `${a.date}|${a.sport}|${a.duration_s}`, a);
    return [...byId.values()];
  }
  // Actual training time in a date range, or null when we have no history reaching back that far.
  function actualTime(from, to) {
    const all = recordedAll();
    if (!state.history || !state.historyFrom || from < state.historyFrom) return null;
    return all.filter(a => (a.date || "").slice(0, 10) >= from && (a.date || "").slice(0, 10) <= to).reduce((x, a) => x + (a.duration_s || 0), 0);
  }
  // Average of the REF_WEEKS weeks before the week starting at `start` (actual if over, else planned).
  function refLoad(start, today, plannedByStart) {
    const vals = [];
    for (let k = 1; k <= REF_WEEKS; k++) {
      const s = addDays(start, -7 * k), from = iso(s), to = iso(addDays(s, 6));
      let v = null;
      if (to < today) v = actualTime(from, to);
      else if (plannedByStart.has(from)) v = Math.max(plannedByStart.get(from), actualTime(from, to) || 0);
      if (v !== null) vals.push(v);
    }
    return vals.length >= 2 ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
  }
  // "Your recent average": the last REF_WEEKS full weeks before the current one.
  function recentAverage(weekStart) {
    const vals = [];
    for (let k = 1; k <= REF_WEEKS; k++) {
      const s = addDays(weekStart, -7 * k), v = actualTime(iso(s), iso(addDays(s, 6)));
      if (v !== null) vals.push(v);
    }
    return vals.length >= 2 ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
  }

  // The first thing on the page: the next workout still to do, with its shape and what to do about it.
  function renderNext(today) {
    const box = $("next");
    const finished = (k) => ["done", "partial"].includes(((state.progress || {})[k] || {}).status);
    const s = PLAN.sessions.filter(x => !x.skipped && x.date >= today && !finished(x.key))
      .sort((a, b) => a.date.localeCompare(b.date))[0];
    box.hidden = false;
    if (!s) {
      box.className = "next done";
      box.innerHTML = `<h2 id="next-title">No workouts left in this plan</h2><p class="next-when">Everything up to ${esc(fmtDate(parse(PLAN.end), { day: "numeric", month: "long" }))} is behind you. Ask Claude for the next block when you're ready.</p>`;
      return;
    }
    const d = parse(s.date), diff = Math.round((d - parse(today)) / 86400000);
    const dayText = fmtDate(d, { weekday: "long", day: "numeric", month: "long" });
    const st = statusOf(s.key);
    const unsent = LIVE && (st === "will_create" || st === "will_update");
    const meta = `<p class="next-meta"><span class="sp" style="color:${sportColor(s.sport)}">${sportIcon(s.sport, 16)}${esc(sportLabel(s.sport))}</span>
          <span>about ${esc(amount(s))}</span>${st && STATUS[st] ? `<span class="next-st">${statusMark(s.key, 16)}${esc(STATUS[st][1])}</span>` : ""}</p>`;
    const acts = unsent ? `<div class="next-acts"><button type="button" class="btn" data-next="send">Send to Garmin</button></div>` : "";
    // Edit sits on the workout itself (top right), like the pencil in the side panel.
    const edit = LIVE ? `<a class="next-edit icon-btn" href="#edit/${encodeURIComponent(s.key)}" aria-label="Edit ${esc(s.title)}" title="Edit workout">${PENCIL}</a>` : "";
    if (diff === 0) {  // a workout today: it gets the full block; the day's other workouts are listed under it
      const also = PLAN.sessions.filter(x => x.date === today && x.key !== s.key && !x.skipped && !finished(x.key));
      box.className = "next";
      box.innerHTML = `${edit}
        <div class="next-main">
          <p class="next-when">Today, ${esc(dayText)}${also.length ? `: ${also.length + 1} workouts` : ""}</p>
          <h2 id="next-title">${esc(s.title)}</h2>
          ${meta}
          ${s.notes ? `<p class="next-notes" title="${esc(s.notes)}">${esc(s.notes)}</p>` : ""}
          ${also.length ? `<p class="next-also">Also today: ${also.map(x => `<button type="button" class="next-also-b" data-open="${esc(x.key)}"><span style="color:${sportColor(x.sport)}">${sportIcon(x.sport, 14)}</span>${esc(x.title)}</button>`).join(", ")}</p>` : ""}
        </div>
        <div class="next-prof" aria-hidden="true">${profileSvg(s, 56, false)}</div>
        ${acts}`;
      return;
    }
    // Nothing (left) to do today: say so first, then the first upcoming workout, smaller and with its date.
    const doneToday = PLAN.sessions.some(x => !x.skipped && x.date === today);
    const when = diff === 1 ? `Tomorrow, ${dayText}` : `${dayText}, in ${diff} days`;
    box.className = "next later";
    // The upcoming workout is a larger copy of its calendar card; clicking it opens the steps like a calendar card.
    box.innerHTML = `
      <h2 id="next-title">Today:<span class="next-sub">${doneToday ? "Workout done" : "No workout planned"}</span></h2>
      <p class="next-pre">First upcoming workout: <b>${esc(when)}</b></p>
      <div class="chip chip-lg${st ? ` st-${st}` : ""}">
        <button type="button" class="chip-open" data-key="${esc(s.key)}" aria-pressed="${state.selected === s.key}"
          aria-label="${esc(when)}. ${esc(sportLabel(s.sport))}: ${esc(s.title)}, about ${esc(amount(s))}${st && STATUS[st] ? `. ${esc(STATUS[st][1])}` : ""}. Show the steps">
          <span class="m"><span class="sp" style="color:${sportColor(s.sport)}">${sportIcon(s.sport, 16)}${esc(sportLabel(s.sport))}</span>
            <span class="r"><span class="mono">about ${esc(amount(s))}</span>${st && STATUS[st] ? `${statusMark(s.key, 16)}<span>${esc(STATUS[st][1])}</span>` : ""}</span></span>
          <span class="t">${esc(s.title)}</span>
          ${s.notes ? `<span class="nt" title="${esc(s.notes)}">${esc(s.notes)}</span>` : ""}
          ${profileSvg(s, 30, false)}
        </button>
        ${edit}
      </div>
      ${acts}`;
  }
  $("next").addEventListener("click", (e) => {
    if (e.target.closest(".next-edit")) return;  // the link opens the editor
    const also = e.target.closest("[data-open]");
    if (also) { select(also.dataset.open); return; }
    const card = e.target.closest(".chip-open");
    if (card) { select(card.dataset.key); return; }
    if (!e.target.closest('[data-next="send"]')) return;
    const pill = document.getElementById("gp-pill");
    if (pill) pill.click();
  });

  function weekLoads(weeks, today) {
    const rec = state.recorded || null;
    const plannedByStart = new Map(weeks.map(wk => [iso(wk.days[0]), wk.list.filter(s => !s.skipped).reduce((a, s) => a + s.est, 0)]));
    // What you can already handle: your actual average over the 4 full weeks before the current (or first) plan week.
    // A week is only a jump when it is well above both that and the rolling 4-week average (e.g. after a deload).
    const curWk = weeks.find(wk => iso(wk.days[0]) <= today && today <= iso(wk.days[6])) || weeks.find(wk => iso(wk.days[0]) > today) || weeks[0];
    const baseline = state.history && curWk ? recentAverage(curWk.days[0]) : null;
    const sum = (list, f) => list.reduce((a, x) => a + (f(x) || 0), 0);
    let prev = null;
    return weeks.map(wk => {
      const from = iso(wk.days[0]), to = iso(wk.days[6]);
      const list = wk.list.filter(s => !s.skipped);
      const byS = {};
      for (const s of list) byS[s.sport] = (byS[s.sport] || 0) + s.est;
      const planned = sum(list, s => s.est), planM = sum(list, s => s.plan_m);
      let done = null, doneBy = null, doneM = 0;
      if (rec && from <= today) {
        const acts = rec.filter(a => a.date >= from && a.date <= to);
        doneBy = {};
        for (const a of acts) doneBy[a.sport] = (doneBy[a.sport] || 0) + a.duration_s;
        done = sum(acts, a => a.duration_s);
        // Marked as done without a recording on Garmin (most gym sessions): counts with its planned time.
        for (const s of list) {
          if (!s.completed || ((state.progress || {})[s.key] || {}).activity) continue;
          doneBy[s.sport] = (doneBy[s.sport] || 0) + s.est;
          done += s.est;
        }
        doneM = sum(acts.filter(a => a.sport === "running"), a => a.distance_m);
      }
      const warn = [];
      const rolling = to >= today ? refLoad(wk.days[0], today, plannedByStart) : null;
      const ref = rolling === null ? null : Math.max(rolling, baseline || 0);
      if (ref !== null) {
        if (planned > ref * (1 + RAMP) && planned - ref >= JUMP_MIN_S) {
          const pct = Math.round((planned / ref - 1) * 100);
          const what = baseline && ref === baseline ? "what you've averaged recently" : "the 4 weeks before";
          warn.push({ short: `+${pct}% vs recent`, long: `${pct}% more than ${what} (${dur(ref)} a week → ${dur(planned)}).` });
        }
      } else if (!state.history && !state.historyPending && prev && prev.planned > 0 && planned > prev.planned * (1 + JUMP) && planned - prev.planned >= JUMP_MIN_S) {
        const pct = Math.round((planned / prev.planned - 1) * 100);
        warn.push({ short: `+${pct}% time`, long: `${pct}% more training time than week ${prev.w} (${dur(prev.planned)} → ${dur(planned)}).` });
      }
      // How the workouts fit together (loadcheck.py, the same checks Claude gets): each on the week of its last day,
      // with the workouts involved, so the week header can point at them. Judged on the athlete's own fitness once
      // /api/checks is in (state.checks), the general rules until then (PLAN.checks, offline).
      for (const c of state.checks || PLAN.checks || []) {
        const last = c.dates[c.dates.length - 1];
        if (last >= from && last <= to) warn.push({ short: c.short, long: c.long[0].toUpperCase() + c.long.slice(1) + ".", keys: c.keys,
          basis: c.kind === "legs-goal" ? "A general rule for the last days before a goal."
            : c.basis === "you" && c.kind !== "hard-days" ? "Whether that session is hard is judged on your own fitness and thresholds; whether it is a full leg day is a general rule (6+ leg sets over 2+ exercises)."
            : c.basis === "you" ? "Judged on your own fitness and thresholds, from your Garmin training load."
            : state.checks ? "General rule: there is no load estimate for this workout (done already, or a sport without enough history on Garmin)."
            : state.checksFailed ? "General rule: your Garmin history could not be read, so this is not judged on your own fitness."
            : LIVE ? "General rule for now: once your Garmin history is in, this is judged on your own fitness."
            : "General rule, not judged on your own fitness (open the plan in the planner app, signed in to Garmin, for that)." });
      }
      prev = { w: wk.w, planned };
      return { ...wk, from, to, byS, planned, planM, done, doneBy, doneM, warn, current: from <= today && today <= to };
    });
  }

  function renderLoad(loads) {
    const box = $("load");
    box.hidden = !loads.length;
    if (!loads.length) return;
    const cur = loads.find(l => l.current) || loads.find(l => l.from > iso(parse(todayIn(PLAN.timezone)))) || loads[0];
    const avg = state.history ? recentAverage(parse(cur.from)) : null;
    // Heights in % of the bar area, so the chart grows with the card.
    const max = Math.max(1, avg || 0, ...loads.map(l => Math.max(l.planned, l.done || 0))) * 1.04;
    const pc = (v) => `${(v / max * 100).toFixed(2)}%`;
    const refLine = avg ? `<span class="lw-ref" style="bottom:${pc(avg)}"></span>` : "";
    const order = Object.keys(PLAN.all_sports || SPORTS);
    const stack = (by) => order.filter(k => by[k]).map(k => `<i style="height:${pc(by[k])};background:${anyColor(k)}"></i>`).join("");
    const hasDone = loads.some(l => l.done !== null);
    const cols = loads.map(l => {
      const kmText = l.planM ? (l.done !== null ? `${km(l.doneM).replace(/ .*/, "")}/${km(l.planM).replace(/ .*/, "")}` : km(l.planM).replace(/ .*/, "")) : "";
      const aria = `Week ${l.w}: planned ${dur(l.planned)}${l.planM ? `, ${km(l.planM)} running` : ""}`
        + (l.done !== null ? `; done ${dur(l.done)}${l.doneM ? `, ${km(l.doneM)} running` : ""}` : "")
        + (l.warn.length ? `. ${l.warn.map(x => x.long).join(" ")}` : "");
      return `<button type="button" class="lw${l.current ? " cur" : ""}" data-week="${l.w}" aria-label="${esc(aria)}" title="${esc(aria)}">
        <span class="lw-top" aria-hidden="true">${l.warn.length ? WARN_ICON : ""}${esc(l.planned ? durShort(l.planned).replace(" min", "m") : "–")}</span>
        <span class="lw-bars" aria-hidden="true">${refLine}<span class="lw-plan">${stack(l.byS)}</span>${l.done !== null ? `<span class="lw-done">${stack(l.doneBy)}</span>` : ""}</span>
        <span class="lw-lab" aria-hidden="true"><b>${l.current ? "Now" : `W${l.w}`}</b>${kmText ? ` ${esc(kmText)}` : ""}</span>
      </button>`;
    }).join("");
    const unit = prefs.units === "imperial" ? "mi" : "km";
    const all = loads.flatMap(l => l.warn.map(x => ({ w: l.w, x })));
    // The warnings live behind one button in the heading (a popover, like the Today tiles), so the chart gets the room.
    // It always says what the check found, so "no warnings" reads as "checked, all fine" rather than "missing".
    const checkedVs = avg ? "what you've done recently" : "the weeks before";
    const rule = `Checked: no week more than ${Math.round(RAMP * 100)}% above ${checkedVs}, ${state.checks ? "no back-to-back hard workouts that would drop your form too far for your fitness" : "no hard workouts on back-to-back days"}, and no full leg day right before a hard session${PLAN.goal ? " or the goal" : ""}.`;
    const chip = state.historyPending ? `<span class="lw-chip wait">Checking…</span>`
      : `<button type="button" class="lw-chip ${all.length ? "warn" : "ok"}" id="lw-chip" aria-haspopup="dialog" aria-expanded="false" aria-controls="lw-pop">${all.length
          ? `${WARN_ICON}${all.length} warning${all.length > 1 ? "s" : ""}` : `<span class="ov-tone ok"><i aria-hidden="true"></i></span>No warnings`}</button>`;
    warnPop = `<div class="tp-head"><h3 id="lw-pop-h">${all.length ? `${all.length} warning${all.length > 1 ? "s" : ""}` : "No warnings"}</h3><button type="button" class="tp-x" data-lwclose aria-label="Close">×</button></div>
      ${all.length ? `<ul class="lw-list">${loads.flatMap(l => l.warn.map((x, i) => `<li><button type="button" data-week="${l.w}" data-wi="${i}"><b>Week ${l.w}</b><span>${esc(x.long)}</span></button></li>`)).join("")}</ul>` : ""}
      <p class="tp-text">${esc(rule)}${all.length ? " Click a warning to see it on the calendar." : ""}</p>`;
    box.innerHTML = `<div class="load-side"><h2 id="load-h">Weekly load</h2>${chip}</div>
      <div class="load-cols">${cols}</div>
      <ul class="load-key"><li><i class="pl"></i>Planned time</li>${hasDone ? `<li><i></i>Done (recorded, or marked done)</li>` : ""}<li>Run ${unit}${hasDone ? " done/planned" : ""}</li>${avg ? `<li><i class="ref"></i>Your recent average, ${esc(dur(avg))} a week</li>` : ""}</ul>
      <div class="td-pop lw-pop" id="lw-pop" role="dialog" aria-labelledby="lw-pop-h" hidden></div>`;
  }
  let warnPop = "";
  function closeWarnPop(focusChip) {
    const pop = $("lw-pop"), chip = $("lw-chip");
    if (!pop || pop.hidden) return;
    pop.hidden = true;
    if (chip) { chip.setAttribute("aria-expanded", "false"); if (focusChip) chip.focus(); }
  }
  $("load").addEventListener("click", (e) => {
    if (e.target.closest("#lw-chip")) {
      const pop = $("lw-pop"), chip = $("lw-chip");
      if (!pop.hidden) { closeWarnPop(true); return; }
      pop.innerHTML = warnPop; pop.hidden = false; chip.setAttribute("aria-expanded", "true");
      pop.querySelector("[data-lwclose]").focus();
      return;
    }
    if (e.target.closest("[data-lwclose]")) { closeWarnPop(true); return; }
    const b = e.target.closest("[data-week]");
    const target = b && document.getElementById(`week-${b.dataset.week}`);
    if (b && b.closest("#lw-pop")) closeWarnPop(false);
    if (b && b.dataset.wi !== undefined) { openWeekWarn(Number(b.dataset.week), Number(b.dataset.wi)); return; }  // calendar.js
    if (target) target.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: no-preference)").matches ? "smooth" : "auto", block: "start" });
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#lw-pop, #lw-chip")) closeWarnPop(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("lw-pop") && !$("lw-pop").hidden) closeWarnPop(true); });

