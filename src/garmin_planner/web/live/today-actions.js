    // ---------------------------------------------------------------- Today strip: what to do on a low-readiness day
    // Garmin's bands: Poor (1-24, red) offers it for any workout today; Low (25-49, orange) only for a tough one
    // (intense or long for this athlete); Moderate (50-74, green) and up never.
    function todayWorkouts() {  // in the order they're done in
      const t = todayIso(), prog = view.state.progress || {};
      return (view.PLAN.sessions || []).filter(s => s.date === t && !s.skipped && !["done", "partial"].includes((prog[s.key] || {}).status));
    }
    // Days in the coming week to move a workout to: inside the plan, not kept free, no hard session that day,
    // and (for a hard workout) no hard session the day before or after. Free days first.
    function moveTargets(s) {
      const hard = view.isHard(s), t = view.parse(todayIso()), out = [];
      const on = (iso) => (view.PLAN.sessions || []).filter(x => x.date === iso && !x.skipped && x.key !== s.key);
      for (let n = 1; n <= 6; n++) {
        const d = addDays(t, n), iso = isoDay(d);
        if (iso > view.PLAN.end || view.blockedDay(d)) continue;
        const there = on(iso);
        if (there.some(view.isHard)) continue;
        if (hard && [-1, 1].some(k => on(isoDay(addDays(d, k))).some(view.isHard))) continue;
        out.push({ iso, d, free: !there.length });
      }
      return out.sort((a, b) => b.free - a.free || a.iso.localeCompare(b.iso)).slice(0, 2);
    }
    // the same rules the server uses to make a workout easier: interval targets, repeats of 3+, gym sets / loads
    const canEase = (s) => (s.lines || []).some(l =>
      (l.kind === "interval" && l.tgt && !(/zone$/.test(l.tgt.kind) && l.tgt.zone <= 1) && l.tgt.kind !== "swim_intensity")
      || (l.kind === "repeat" && l.count >= 3) || (l.kind === "exercise" && (l.sets >= 3 || l.kg || l.rpe)));
    // Tough for this athlete: from /api/checks (intense or long for their fitness) once it's in; until then, or
    // without Garmin history, a hard session (the plan's own rule) or 90 minutes and up.
    const LONG_S = 90 * 60;
    function tough(s) {
      const d = view.state.demanding;
      if (d && s.key in d) return d[s.key];
      return view.isHard(s) ? "intense" : (s.est || 0) >= LONG_S ? "long" : null;
    }
    function todayActions(w) {
      const r = w.readiness;
      if (!r || r.score == null || !["LOW", "POOR"].includes(r.level)) return "";
      const list = todayWorkouts().filter(s => r.level === "POOR" || tough(s));
      if (!list.length) return "";
      const day = (d) => d.toLocaleDateString(navigator.language || "en", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
      // one row per workout today; with several, each gets its best day to move to (one alone gets two)
      const rows = list.map(s => {
        const moves = moveTargets(s).slice(0, list.length > 1 ? 1 : 2)
          .map(m => `<button type="button" class="btn ghost" data-tdact="move" data-to="${m.iso}">Move to ${esc(day(m.d))}</button>`).join("");
        return `<div class="td-act" data-key="${esc(s.key)}"><p>${list.length > 1 ? "" : "Today's workout: "}<b>${esc(s.title)}</b>${tough(s) === "intense" ? " (a hard session for you)" : tough(s) === "long" ? " (a long session for you)" : ""}</p>
            <div class="td-acts-row">${canEase(s) ? `<button type="button" class="btn" data-tdact="ease">Make it easier…</button>` : ""}${moves}
            <button type="button" class="btn ghost" data-tdact="skip">Skip…</button></div></div>`;
      }).join("");
      return `<div class="td-acts">${list.length > 1 ? `<p>Today's workouts:</p>` : ""}${rows}</div>`;
    }
    $("dash").addEventListener("click", (e) => {
      const b = e.target.closest("[data-tdact]");
      if (!b) return;
      const key = b.closest(".td-act").dataset.key, s = view.PLAN.sessions.find(x => x.key === key);
      if (b.dataset.tdact === "ease") easeDialog(key);
      else if (b.dataset.tdact === "skip") skipWorkout(key);
      else cfg.move(key, b.dataset.to, `Moved ${s.title} to ${view.longDate(view.parse(b.dataset.to))}.`);
    });
    async function easeDialog(key) {
      let r;
      try { r = await api("/api/ease", { plan: cfg.plan, key }); }
      catch (e) { view.showToast(cleanErr(e.message), null, true); return; }
      openDialog(`Make ${r.title} easier?`, `
        <p>For a day your body is still recovering, this workout changes to:</p>
        <ul class="chg-list">${r.changes.map(c => `<li>${esc(c)}</li>`).join("")}</ul>
        <p class="fine">Warm-up, recoveries and cool-down stay as they are. You can undo this straight after.
          ${inWindow(key) ? "Send it to Garmin afterwards to update your watch." : ""}</p>`,
        [{ label: "Cancel", kind: "ghost", close: true },
         { label: "Make it easier", run: async () => {
            dlgBusy(true); dlgSay("Updating the plan…");
            try {
              const x = await api("/api/ease", { plan: cfg.plan, key, confirm: true });
              dlg.close();
              reloadWith(`Made ${x.title} easier.${inWindow(key) ? " Send it to Garmin to update your watch." : ""}`, key, x.undo);
            } catch (e) { dlgBusy(false); dlgSay(cleanErr(e.message), true); }
          } }]);
    }

