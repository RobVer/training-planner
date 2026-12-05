    // ---------------------------------------------------------------- Activities tab
    // Loaded when shown; re-rendered (without refetching) when units, week start or the filter change.
    let actsLoaded = false, acts = [], actsN = 20, actsFilter = "all";
    const ALL = (view.PLAN && view.PLAN.all_sports) || {};
    const sportMeta = (k) => ALL[k] || ALL.other || { label: k, color: "other" };
    const imperial = () => view.prefs && view.prefs.units === "imperial";
    const isoDay = (dt) => dt.toISOString().slice(0, 10);
    const addDays = (dt, n) => new Date(dt.getTime() + n * 86400000);
    function todayIso() {
      try { return new Intl.DateTimeFormat("en-CA", { timeZone: view.PLAN.timezone || undefined, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()); }
      catch { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); }  // local date
    }
    const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
    const hhmm = (s) => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? `${h} h ${String(m).padStart(2, "0")} min` : `${m} min`; };
    function distText(a) {
      if (!a.distance_m) return null;
      if (a.sport === "swimming") return a.distance_m >= 1000 ? `${(a.distance_m / 1000).toFixed(2).replace(/\.?0+$/, "")} km` : `${a.distance_m} m`;
      return imperial() ? `${(a.distance_m / 1609.344).toFixed(2)} mi` : `${(a.distance_m / 1000).toFixed(2)} km`;
    }
    function stats(a) {
      const out = [];
      const d = distText(a); if (d) out.push(["Distance", d]);
      out.push(["Time", hhmm(a.duration_s ?? a.duration_min * 60)]);
      if (a.pace_s_per_km) out.push(["Pace", imperial() ? `${mmss(a.pace_s_per_km * 1.609344)} /mi` : `${mmss(a.pace_s_per_km)} /km`]);
      if (a.pace_s_per_100m) out.push(["Pace", `${mmss(a.pace_s_per_100m)} /100 m`]);
      if (a.speed_kmh && a.sport === "cycling") out.push(["Speed", imperial() ? `${(a.speed_kmh / 1.609344).toFixed(1)} mph` : `${a.speed_kmh} km/h`]);
      if (a.avg_power_w != null) out.push(["Power", `${Math.round(a.avg_power_w)} W`]);
      if (a.avg_hr != null) out.push(["Heart rate", `${Math.round(a.avg_hr)} bpm`]);
      if (a.aerobic_te != null) out.push(["Training effect", `${a.aerobic_te}${a.anaerobic_te ? ` / ${a.anaerobic_te}` : ""}`]);
      return out;
    }
    // Pair activities with planned workouts: same day and sport, each used once.
    function matchPlan(list) {
      const used = new Set(), byAct = new Map();
      if (linked) {  // the server's match (same rules as the calendar's done/missed marks)
        const byKey = new Map((view.PLAN.sessions || []).map(s => [s.key, s]));
        for (const a of list) {
          const s = byKey.get(linked[String(a.id)]);
          if (s) { used.add(s.key); byAct.set(a, s); }
        }
        return { byAct, done: used };
      }
      for (const a of list) {
        const s = (view.PLAN.sessions || []).find(s => !used.has(s.key) && s.sport === a.sport && s.date === (a.date || "").slice(0, 10));
        if (s) { used.add(s.key); byAct.set(a, s); }
      }
      return { byAct, done: used };
    }
    function dayLabel(iso, today) {
      if (iso === today) return "Today";
      if (iso === isoDay(addDays(view.parse(today), -1))) return "Yesterday";
      return view.longDate(view.parse(iso));
    }

    // ---- the tab: this week's planned vs. done, a sport filter, and the activities grouped by day
    function renderActivities() {
      const box = $("activities-content");
      const today = todayIso();
      const { byAct, done } = matchPlan(acts);

      // This week (follows the "week starts on" setting)
      const t = view.parse(today), ws = Number(view.prefs.week);
      const wStart = addDays(t, -((t.getUTCDay() - ws + 7) % 7)), wEnd = addDays(wStart, 6);
      const inWeek = (iso) => iso >= isoDay(wStart) && iso <= isoDay(wEnd);
      const planned = (view.PLAN.sessions || []).filter(s => inWeek(s.date));
      const doneWeek = acts.filter(a => inWeek((a.date || "").slice(0, 10)));
      const sports = [...new Set([...planned.map(s => s.sport), ...doneWeek.map(a => a.sport)])];
      const rows = sports.map(k => {
        const p = planned.filter(s => s.sport === k), m = p.filter(s => done.has(s.key)).length;
        const extra = doneWeek.filter(a => a.sport === k && !byAct.has(a)).length;
        const meta = sportMeta(k);
        const bar = p.length
          ? `<span class="wk-bar" role="img" aria-label="${m} of ${p.length} planned done"><i style="width:${Math.round(m / p.length * 100)}%;background:var(--${meta.color})"></i></span>`
          : "";
        const text = p.length ? `${m} of ${p.length} planned done${extra ? ` · ${extra} extra` : ""}` : `${extra} done, not in the plan`;
        return `<li class="wk-row${p.length ? "" : " nobar"}">
          <span class="wk-sport" style="color:var(--${meta.color})">${(view.sportIcon ? view.sportIcon(k, 15) : "")}${esc(meta.label)}</span>${bar}<span class="wk-num">${text}</span>
        </li>`;
      }).join("");
      const secs = doneWeek.reduce((x, a) => x + (a.duration_s ?? a.duration_min * 60), 0);
      const meters = doneWeek.filter(a => a.sport !== "swimming").reduce((x, a) => x + (a.distance_m || 0), 0);
      const shortDate = (dt) => dt.toLocaleDateString(navigator.language || "en", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
      const weekHtml = `<section class="wk-card" aria-labelledby="wk-h">
        <h2 id="wk-h">This week <span class="fine">${esc(shortDate(wStart))} – ${esc(shortDate(wEnd))}</span></h2>
        <p class="wk-tot"><b>${doneWeek.length}</b> ${doneWeek.length === 1 ? "activity" : "activities"} · <b>${hhmm(secs)}</b>${meters ? ` · <b>${imperial() ? (meters / 1609.344).toFixed(1) + " mi" : (meters / 1000).toFixed(1) + " km"}</b>` : ""}</p>
        ${rows ? `<ul class="wk-list">${rows}</ul>` : `<p class="fine">Nothing planned or done yet this week.</p>`}
      </section>`;

      // Filters: only sports that appear in the loaded activities
      const present = [...new Set(acts.map(a => a.sport))];
      if (actsFilter !== "all" && !present.includes(actsFilter)) actsFilter = "all";
      const filters = present.length > 1 ? `<div class="filters" role="group" aria-label="Show">${["all", ...present].map(k =>
        `<button type="button" class="chipbtn" data-f="${k}" aria-pressed="${actsFilter === k}">${k === "all" ? "All" : `<span style="color:var(--${sportMeta(k).color})">${(view.sportIcon ? view.sportIcon(k, 15) : "")}</span>${esc(sportMeta(k).label)}`}</button>`).join("")}</div>` : "";

      // List grouped by day
      const shown = acts.filter(a => actsFilter === "all" || a.sport === actsFilter);
      const groups = [];
      for (const a of shown) {
        const d = (a.date || "").slice(0, 10);
        if (!groups.length || groups[groups.length - 1][0] !== d) groups.push([d, []]);
        groups[groups.length - 1][1].push(a);
      }
      const card = (a) => {
        const meta = sportMeta(a.sport), s = byAct.get(a);
        const st = stats(a);
        const sub = a.type_label && a.type_label.toLowerCase() !== meta.label.toLowerCase() ? ` · ${esc(a.type_label)}` : "";
        return `<li class="act">
          <div class="act-head"><span class="act-sport" style="color:var(--${meta.color})">${(view.sportIcon ? view.sportIcon(a.sport, 16) : "")}${esc(meta.label)}</span>
            <span class="fine">${esc((a.date || "").slice(11, 16))}${sub}</span></div>
          <h3 class="act-name">${esc(a.name || a.type_label || "Activity")}</h3>
          <dl class="act-stats">${st.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
          ${s ? `<p class="act-plan"><span aria-hidden="true">✓</span> Planned workout: <a href="#${esc(s.key)}">${esc(s.title)}</a></p>` : ""}
        </li>`;
      };
      const list = groups.length ? groups.map(([d, items]) => `<section class="act-day" aria-labelledby="d-${d}">
          <h2 id="d-${d}">${esc(dayLabel(d, today))}</h2><ul class="act-list">${items.map(card).join("")}</ul></section>`).join("")
        : `<p class="fine">No ${actsFilter === "all" ? "" : esc(sportMeta(actsFilter).label.toLowerCase()) + " "}activities in this list.</p>`;
      const more = acts.length >= actsN && actsN < 100 ? `<button type="button" class="btn ghost" id="acts-more">Show older activities</button>` : "";

      box.innerHTML = `${overviewHtml(today)}
        <h2 class="ov-section">Recent activities</h2>
        <p class="lead">Newest first. Activities that match a planned workout are linked to it.</p>
        ${weekHtml}${filters}<div class="act-days">${list}</div>${more}`;
      box.querySelectorAll(".chipbtn").forEach(b => b.onclick = () => { actsFilter = b.dataset.f; renderActivities(); box.querySelector(`[data-f="${actsFilter}"]`)?.focus(); });
      const m = $("acts-more"); if (m) m.onclick = () => { actsN = Math.min(actsN + 20, 100); loadActivities(); };
    }

    async function loadActivities() {
      const box = $("activities-content");
      if (!signedIn) {
        box.innerHTML = `<div class="empty-state"><p>Connect your Garmin account to see your recent activities and how they compare with your plan.</p>
          <button type="button" class="btn" id="gp-acts-connect">Connect Garmin</button></div>`;
        $("gp-acts-connect").onclick = connectHelp; return;
      }
      if (!actsLoaded) box.innerHTML = `<p class="fine">Loading your recent activities…</p>`;
      if (!overview && !ovLoading) loadOverview(false);
      try {
        acts = await api(`/api/activities?n=${actsN}`);
        actsLoaded = true;
        renderActivities();
      } catch (e) { if (e.auth) failed(e); box.innerHTML = `<p class="msg err">${esc(e.message)}</p>`; }
    }
    window.addEventListener("gp:view", (e) => { if (e.detail === "activities" && !actsLoaded) loadActivities(); });
    for (const id of ["pref-units", "pref-week"]) $(id).addEventListener("change", () => { if (actsLoaded) renderActivities(); });

