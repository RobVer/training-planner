    // ---------------------------------------------------------------- plans list + live reload
    // Reload when the plan file changes (e.g. Claude edited it); switch when Claude shows another plan.
    let lastPlans = "", pollFails = 0, stopped = false;
    // A newer release of the extension (checked against GitHub once a day): a bar at the top, until dismissed.
    function showUpdate(u) {
      if (!u || document.getElementById("gp-update") || sessionStorage.getItem("gp-update-hide") === u.latest) return;
      const bar = document.createElement("div");
      bar.id = "gp-update"; bar.setAttribute("role", "status");
      bar.innerHTML = `<span><b>Training Planner ${esc(u.latest)} is available</b> (you have ${esc(u.current)}). Download it and install it over this one:
        Settings → Desktop app → Extensions → Advanced settings → Install Extension. Your settings and plans are kept.</span>
        <a href="${esc(u.download || u.page)}" target="_blank" rel="noopener">Download ${esc(u.latest)}</a>
        <a href="${esc(u.page)}" target="_blank" rel="noopener">What's new</a>
        <button type="button" class="gp-update-stop">Stop the planner to update</button>
        <button type="button" class="gp-update-x" aria-label="Hide this notice">×</button>`;
      bar.querySelector(".gp-update-x").onclick = () => { sessionStorage.setItem("gp-update-hide", u.latest); bar.remove(); };
      // A running planner holds the extension's files, so Windows refuses to install over it (EPERM).
      bar.querySelector(".gp-update-stop").onclick = async () => {
        try { await api("/api/shutdown", {}); } catch { /* it is stopping */ }
        stopped = true;
        bar.querySelector("span").innerHTML = `<b>The planner has stopped.</b> Install the new version now: Settings → Desktop app → Extensions →
          Advanced settings → Install Extension. Then ask Claude to open the planner again.`;
        bar.querySelector(".gp-update-stop").remove();
      };
      document.body.prepend(bar);
    }
    // "#connect" (Claude opened the planner to sign in): the Connect Garmin window, unless already signed in.
    let statusKnown = false, pendingConnect = location.hash === "#connect";
    function openConnect() {
      if (location.hash === "#connect") history.replaceState(null, "", location.pathname + location.search + "#plan");
      if (!statusKnown) { pendingConnect = true; return; }
      pendingConnect = false;
      if (!signedIn && !(dlg && dlg.open)) connectHelp();
    }
    async function poll() {
      try {
        const r = await api("/api/poll?viewing=" + encodeURIComponent(cfg.plan));
        if (r.navigate) { location.href = "/?plan=" + encodeURIComponent(r.navigate) + (r.connect || pendingConnect ? "#connect" : ""); return; }
        if (r.connect) openConnect();  // Claude asked for the sign-in (check_garmin_connection)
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
        if (!stopped && ++pollFails === 3) setNote("The planner app has stopped. Ask Claude to open the planner again, or run garmin-planner ui, then reload this page.", true);
      }
      if (!stopped) setTimeout(poll, 3000);  // stopped for an update: don't keep it awake
    }
    poll();

    api("/api/status").then(s => {
      if (s.code_updated) setNote("This planner was updated after it started. Restart Claude Desktop or Claude Code (or rerun garmin-planner ui) to use the new version.");
      signedIn = s.signed_in;
      statusKnown = true;
      showUpdate(s.update);
      if (pendingConnect) openConnect();
      if (signedIn) { check(); loadProgress(); loadOverview(false); }
      else { setPill("bad", "Garmin: not connected"); view.state.historyPending = false; view.render(); }
      if (view.view === "activities") loadActivities();
      if (view.view === "settings") loadThresholds(false);
    }).catch((e) => { view.state.historyPending = false; view.render(); failed(e); });
