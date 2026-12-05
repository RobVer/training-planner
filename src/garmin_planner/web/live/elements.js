    // ---------------------------------------------------------------- page elements
    // Top bar: the watch window (the next days, and what's on the watch or still to send) before About and
    // Settings; an Activities tab after Plan.
    $("nav-quiet").insertAdjacentHTML("beforebegin", `
      <button type="button" class="pill" id="gp-pill" aria-haspopup="dialog">
        <span class="wcells" id="gp-cells" aria-hidden="true"></span>
        <span class="dot" aria-hidden="true"></span><span id="gp-pill-text">Garmin: checking…</span>
      </button>`);
    $("tabs").insertAdjacentHTML("beforeend", `<a href="#activities" data-view="activities">Activities</a>`);
    if (location.hash === "#activities") view.showView("activities");
    // Settings: sections on a rule, title and purpose on the left, the settings on the right; one main button
    // per section, everything else a quiet text button.
    $("settings-extra").innerHTML = `
      <section class="set-sec" aria-labelledby="set-garmin">
        <div class="set-h"><h2 id="set-garmin">Garmin</h2><p>Your calendar and watch.</p></div>
        <div class="set-b">
          <p class="set-status"><span class="dot" id="gp-set-dot" aria-hidden="true"></span><span id="gp-set-status">Checking the connection…</span></p>
          <p class="set-note">Today and the next ${cfg.horizon - 1} days go to your watch; later workouts follow as the days come closer.
            Nothing is sent without your OK, and workouts you made yourself are never touched.</p>
          <div class="set-row">
            <button type="button" class="btn" id="gp-set-send" hidden>Review and send…</button>
            <button type="button" class="btn" id="gp-connect" hidden>Connect Garmin</button>
          </div>
          <div class="set-quiet">
            <button type="button" class="linkbtn" id="gp-signout" hidden>Sign out of Garmin…</button>
            <button type="button" class="linkbtn bad" id="gp-clear">Remove this plan from my Garmin…</button>
          </div>
        </div>
      </section>
      <section class="set-sec" aria-labelledby="set-thr" id="thr-card">
        <div class="set-h"><h2 id="set-thr">Thresholds</h2>
          <p>From your Garmin account; your watch's zones use them. Change one with its pencil in Garmin Connect, then come back: it refreshes here.</p>
          <p class="set-links"><a class="linkbtn" href="${GARMIN_SETTINGS}" target="_blank" rel="noopener noreferrer">Garmin Connect settings ↗</a>
            <button type="button" class="linkbtn" id="thr-refresh">Refresh</button></p></div>
        <div class="set-b"><div id="thr-body"><p class="set-note">Connect Garmin to see your thresholds.</p></div></div>
      </section>
      <section class="set-sec" aria-labelledby="set-plan">
        <div class="set-h"><h2 id="set-plan">Plans</h2><p>The plan files in your plans folder.</p>
          <p class="set-links"><button type="button" class="linkbtn" id="gp-print">Print this plan</button></p></div>
        <div class="set-b"><ul class="set-plans" id="gp-plans"></ul></div>
      </section>`;
    document.body.insertAdjacentHTML("beforeend", `
      <dialog class="dlg" id="gp-dlg" aria-labelledby="gp-dlg-title">
        <form method="dialog" class="dlg-in">
          <h2 id="gp-dlg-title"></h2>
          <div id="gp-dlg-body" class="dlg-body"></div>
          <p id="gp-dlg-msg" class="msg" role="status"></p>
          <div class="dlg-actions" id="gp-dlg-actions"></div>
        </form>
      </dialog>`);
    const dlg = $("gp-dlg");
    const note = $("live-note");
    function setNote(text, err) { note.hidden = !text; note.textContent = text || ""; note.className = "note" + (err ? " err" : ""); }

    function openDialog(title, bodyHtml, actions) {
      $("gp-dlg-title").textContent = title;
      $("gp-dlg-body").innerHTML = bodyHtml;
      $("gp-dlg-msg").textContent = "";
      $("gp-dlg-actions").innerHTML = actions.map((a, i) =>
        `<button type="${a.close ? "submit" : "button"}" class="btn ${a.kind || ""}" data-i="${i}" ${a.close ? 'value="cancel"' : ""}>${esc(a.label)}</button>`).join("");
      actions.forEach((a, i) => { if (a.run) $("gp-dlg-actions").querySelector(`[data-i="${i}"]`).onclick = () => a.run(); });
      document.querySelectorAll("details.pop[open]").forEach(d => d.open = false);
      if (!dlg.open) dlg.showModal();
      // Start on the first (least destructive) button, so pressing Enter right away never sends or deletes.
      const first = $("gp-dlg-actions").querySelector(".btn");
      if (first) first.focus();
    }
    const dlgSay = (t, err) => { $("gp-dlg-msg").textContent = t; $("gp-dlg-msg").className = "msg" + (err ? " err" : ""); };
    const dlgBusy = (on) => $("gp-dlg-actions").querySelectorAll("button").forEach(b => b.disabled = on);

