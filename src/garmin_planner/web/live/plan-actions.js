    // ---------------------------------------------------------------- calendar actions: add, reorder and move workouts
    // The calendar's "+": pick a sport and a title, then build the workout in the workout builder.
    cfg.addWorkout = (dateIso) => {
      const all = view.PLAN.all_sports || {};
      const count = {};
      (view.PLAN.sessions || []).forEach(s => { count[s.sport] = (count[s.sport] || 0) + 1; });
      const first = Object.keys(count).sort((a, b) => count[b] - count[a])[0] || "running";
      const opts = Object.keys(all).map(k => `<option value="${k}"${k === first ? " selected" : ""}>${esc(all[k].label)}</option>`).join("");
      openDialog(`New workout on ${view.longDate(view.parse(dateIso))}`, `<div class="ef">
          <label class="big">Sport <select id="nw-sport">${opts}</select></label>
          <label class="big">Title <input id="nw-title" maxlength="50" value="${esc((all[first] || {}).label || "")}"></label>
          <p class="fine" style="margin:0">It starts as a simple workout (for most sports a warm-up, main part and cool-down, with
            targets like your other workouts of that sport). You then shape it in the workout builder.</p></div>`,
        [{ label: "Cancel", kind: "ghost", close: true }, { label: "Create and edit", run: create }]);
      let titleTouched = false;
      $("nw-title").oninput = () => { titleTouched = true; };
      $("nw-sport").onchange = () => { if (!titleTouched) $("nw-title").value = (all[$("nw-sport").value] || {}).label || ""; };
      enterSaves(create);
      $("nw-title").select();
      async function create() {
        const title = $("nw-title").value.trim();
        if (!title) { dlgSay("Give the workout a title.", true); $("nw-title").focus(); return; }
        dlgBusy(true); dlgSay("Adding the workout…");
        try {
          const r = await api("/api/add_session", { plan: cfg.plan, date: dateIso, sport: $("nw-sport").value, title });
          try { sessionStorage.setItem("gp-toast", JSON.stringify({ text: `Added ${title}. Shape it here, then save.`, undo: { token: r.undo } })); } catch {}
          history.replaceState(null, "", "#edit/" + encodeURIComponent(r.key));
          location.reload();  // the page reloads with the new workout open in the builder
        } catch (e) { dlgBusy(false); dlgSay(cleanErr(e.message), true); }
      }
    };
    // Dragging within a day: change the order of that day's workouts (saved straight away, with Undo).
    cfg.reorder = async (key, before) => {
      try {
        const r = await api("/api/reorder", { plan: cfg.plan, key, before });
        const s = view.PLAN.sessions.find(x => x.key === key), b = before && view.PLAN.sessions.find(x => x.key === before);
        try { sessionStorage.setItem("gp-toast", JSON.stringify({ text: b ? `${s.title} now comes before ${b.title}.` : `${s.title} is now last that day.`, undo: { token: r.undo } })); } catch {}
        history.replaceState(null, "", "#" + key);
        location.reload();
      } catch (e) { view.showToast(cleanErr(e.message), null, true); }
    };
    // Moving a workout to another day (drag and drop, or "Move to" in the details panel or the Today strip).
    cfg.move = async (key, to, undoText) => {
      try {
        const r = await api("/api/move", { plan: cfg.plan, key, to });
        const text = typeof undoText === "string" ? undoText : `Moved ${r.title} to ${view.longDate(view.parse(r.to))}.`;
        try { sessionStorage.setItem("gp-toast", JSON.stringify({ text, undo: typeof undoText === "string" ? null : { key: r.key, to: r.from } })); } catch {}
        history.replaceState(null, "", "#" + r.key);
        location.reload();
      } catch (e) {
        view.showToast(e.message.replace(/^Plan is invalid:\s*-\s*/, "").replace(/\n-\s*/g, " "), null, true);
      }
    };
    try {  // message (and Undo) left by the move or edit that caused this reload
      const t = JSON.parse(sessionStorage.getItem("gp-toast") || "null");
      sessionStorage.removeItem("gp-toast");
      const undo = !t || !t.undo ? null : t.undo.token ? () => undoEdit(t.undo.token) : () => cfg.move(t.undo.key, t.undo.to, "Moved back.");
      if (t) view.showToast(t.text, undo);
    } catch {}

