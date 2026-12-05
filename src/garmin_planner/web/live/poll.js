    // ---------------------------------------------------------------- plans list + live reload
    // Reload when the plan file changes (e.g. Claude edited it); switch when Claude shows another plan.
    let lastPlans = "", pollFails = 0;
    async function poll() {
      try {
        const r = await api("/api/poll?viewing=" + encodeURIComponent(cfg.plan));
        if (r.navigate) { location.href = "/?plan=" + encodeURIComponent(r.navigate); return; }
        // The app restarted into a newer version: reload so this page matches it.
        if (r.version && cfg.version && r.version !== cfg.version && !(dlg && dlg.open)) { location.reload(); return; }
        const others = r.plans.filter(p => p.file !== cfg.plan);
        const span = (p) => p.start && p.end ? `${day(p.start)} – ${day(p.end)}` : "";
        const html = r.plans.map(p => p.file === cfg.plan
          ? `<li aria-current="true"><span><b>${esc(p.name || p.file)}</b><p class="fine">${esc(span(p))}</p></span><span class="fine">Showing now</span></li>`
          : `<li><span><b>${esc(p.name || p.file)}</b><p class="fine">${p.error ? "Has errors" : esc(span(p))}</p></span><a href="/?plan=${encodeURIComponent(p.file)}">Open</a></li>`).join("");
        if (html !== lastPlans) { $("gp-plans").innerHTML = html; lastPlans = html; }
        const me = r.plans.find(p => p.file === cfg.plan);
        if (me && Math.abs(me.mtime - cfg.mtime) > 1e-6) { location.reload(); return; }
        if (pollFails >= 3) setNote("");
        pollFails = 0;
      } catch {
        // Keep the page; after ~10 s without an answer, say so (an update restart takes only a few seconds).
        if (++pollFails === 3) setNote("The planner app has stopped. Ask Claude to open the planner again, or run garmin-planner ui, then reload this page.", true);
      }
      setTimeout(poll, 3000);
    }
    poll();

    api("/api/status").then(s => {
      if (s.code_updated) setNote("This planner was updated after it started. Restart Claude Desktop or Claude Code (or rerun garmin-planner ui) to use the new version.");
      signedIn = s.signed_in;
      if (signedIn) { check(); loadProgress(); loadOverview(false); }
      else { setPill("bad", "Garmin: not connected"); view.state.historyPending = false; view.render(); }
      if (view.view === "activities") loadActivities();
      if (view.view === "settings") loadThresholds(false);
    }).catch((e) => { view.state.historyPending = false; view.render(); failed(e); });
