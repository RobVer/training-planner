    // ---------------------------------------------------------------- state + pill
    let signedIn = false, preview = null;
    // action: the button wording when there is something to send ("Send 4 workouts"); the status text stays for Settings.
    function setPill(kind, text, action) {
      $("gp-pill").className = "pill " + kind;  // ok | todo | bad | busy
      $("gp-pill").querySelector(".dot").className = "dot " + (kind === "ok" ? "ok" : kind === "bad" ? "bad" : kind === "todo" ? "warn" : "");
      const rest = text.replace(/^Garmin: /, "");
      $("gp-pill-text").innerHTML = kind === "todo" && action
        ? `${esc(action)}<span class="pfx"> to Garmin</span>`
        : `<span class="pfx">Garmin: </span>${esc(rest)}`;
      $("gp-pill").title = kind === "todo" ? `Garmin: ${rest}. Review the changes before anything is sent.` : "";
      $("gp-set-dot").className = $("gp-pill").querySelector(".dot").className;
      $("gp-set-status").textContent = kind === "bad" ? "Not connected to Garmin." : kind === "busy" ? "Checking your Garmin calendar…"
        : `Connected: ${rest}.`;
      if (kind === "bad") renderCells(null);
      $("gp-connect").hidden = signedIn;
      $("gp-signout").hidden = !signedIn;
      $("gp-set-send").hidden = kind !== "todo";
    }
    // The watch window in the top bar: a cell per day of the rolling window, filled when that day's workouts are
    // on the watch, outlined when one still has to be sent, faint on a day without workouts.
    function renderCells(p) {
      const box = $("gp-cells");
      if (!p || !p.window) { box.innerHTML = ""; return; }
      const next = (iso) => new Date(Date.parse(iso + "T00:00:00Z") + 864e5).toISOString().slice(0, 10);
      const cells = [];
      for (let d = p.window[0]; d <= p.window[1] && cells.length < 14; d = next(d)) {
        const list = (view.PLAN.sessions || []).filter(s => s.date === d && !s.skipped).map(s => p.statuses[s.key]);
        cells.push(!list.length ? "rest" : list.some(x => x === "will_create" || x === "will_update") ? "send" : list.every(x => x === "on_garmin") ? "on" : "rest");
      }
      box.innerHTML = cells.map(c => `<i class="${c}"></i>`).join("");
    }
    function changesText(p) {
      const parts = [];
      if (p.create) parts.push(plural(p.create, "workout", "workouts") + " to send");
      if (p.remove) parts.push(plural(p.remove, "to remove", "to remove"));
      return parts.join(", ");
    }

    async function check() {
      if (!signedIn) return;
      setPill("busy", "Garmin: checking…");
      try {
        preview = await api("/api/preview", { plan: cfg.plan });
        view.state.status = preview.statuses; view.render();
        renderCells(preview);
        if (preview.has_changes) setPill("todo", `Garmin: ${changesText(preview)}`,
          preview.create && !preview.remove ? `Send ${plural(preview.create, "workout", "workouts")}` : `Review ${(preview.create || 0) + (preview.remove || 0)} changes`);
        else setPill("ok", "Garmin: up to date");
      } catch (e) { preview = null; failed(e); }
    }
    // Planned vs. done: which past workouts have a matching Garmin activity.
    let linked = null, progressAt = 0;
    async function loadProgress() {
      if (!signedIn) return;
      progressAt = Date.now();
      try {
        const r = await api("/api/progress", { plan: cfg.plan });
        view.state.progress = r.sessions; view.state.recorded = r.activities || []; linked = r.linked;
        view.render();
        if (actsLoaded) renderActivities();
      } catch (e) { if (e.auth) failed(e); }  // the calendar works without it
    }
    // Pick up newly synced activities when you come back to the tab (at most every 2 minutes).
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && Date.now() - progressAt > 120000) loadProgress();
    });

    function failed(e) {
      if (e.auth) { signedIn = false; setPill("bad", "Garmin: not connected"); }
      else { setPill("bad", "Garmin: problem"); setNote(e.message, true); }
    }

    // ---------------------------------------------------------------- dialogs
    // Sign in to Garmin Connect: email and password, then the code Garmin sends if the account uses MFA.
    // The password goes from this page to the planner on this computer and on to Garmin; nothing keeps it.
    function connectHelp() {
      const intro = `<p>The planner sends workouts to your watch through your Garmin Connect account.</p>`;
      const privacy = `<p class="fine">Your password goes from this computer straight to Garmin and isn't stored. The planner keeps only
        Garmin's sign-in session, on this computer, until you sign out.</p>`;
      openDialog("Connect Garmin", `${intro}
        <div class="gp-form">
          <label class="field" for="gp-email">Garmin email<input type="email" id="gp-email" autocomplete="username" spellcheck="false" required></label>
          <label class="field" for="gp-pass">Password<input type="password" id="gp-pass" autocomplete="current-password" required></label>
        </div>${privacy}`,
        [{ label: "Cancel", kind: "ghost", close: true }, { label: "Sign in", run: () => signInStep() }]);
      enterRuns(["gp-email", "gp-pass"], signInStep);
      $("gp-email").focus();
    }
    // Enter in a field signs in (the dialog's own form would otherwise just close).
    function enterRuns(ids, fn) {
      for (const id of ids) $(id).addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); fn(); } });
    }
    async function signInStep() {
      const email = $("gp-email").value.trim(), pass = $("gp-pass");
      if (!email || !pass.value) { dlgSay("Enter your Garmin email and password.", true); (email ? pass : $("gp-email")).focus(); return; }
      dlgBusy(true); dlgSay("Signing in to Garmin…");
      try {
        const r = await api("/api/signin", { email, password: pass.value });
        pass.value = "";
        if (r.mfa) return mfaStep(r.pending);
        signedInNow(r.name);
      } catch (e) { pass.value = ""; dlgBusy(false); dlgSay(e.message, true); pass.focus(); }
    }
    function mfaStep(pending) {
      openDialog("Enter your Garmin code", `<p>Garmin sent a sign-in code to your email or authenticator app.</p>
        <div class="gp-form"><label class="field" for="gp-code">Code<input type="text" id="gp-code" inputmode="numeric"
          autocomplete="one-time-code" spellcheck="false" maxlength="12" required></label></div>`,
        [{ label: "Cancel", kind: "ghost", close: true }, { label: "Sign in", run: () => codeStep(pending) }]);
      enterRuns(["gp-code"], () => codeStep(pending));
      $("gp-code").focus();
    }
    async function codeStep(pending) {
      const code = $("gp-code").value.trim();
      if (!code) { dlgSay("Enter the code Garmin sent you.", true); $("gp-code").focus(); return; }
      dlgBusy(true); dlgSay("Checking the code…");
      try { signedInNow((await api("/api/signin_mfa", { pending, code })).name); }
      catch (e) { dlgBusy(false); dlgSay(e.message, true); $("gp-code").select(); }
    }
    // Signed in: say so, then reload so every part of the page reads from the new account.
    function signedInNow(name) {
      dlgSay(`Signed in${name ? ` as ${name}` : ""}. Loading your Garmin data…`);
      setTimeout(() => location.reload(), 700);
    }
    function signOut() {
      openDialog("Sign out of Garmin?", `<p>The planner forgets your Garmin session on this computer. Workouts already on your
        Garmin calendar and watch stay where they are. You can connect again at any time.</p>`,
        [{ label: "Cancel", kind: "ghost", close: true }, { label: "Sign out", kind: "warnbtn", run: async () => {
          dlgBusy(true);
          try { await api("/api/signout", {}); location.reload(); } catch (e) { dlgBusy(false); dlgSay(e.message, true); }
        } }]);
    }

    function reviewSend() {
      if (!preview) return check();
      const p = preview;
      if (!p.has_changes) {
        openDialog("Your Garmin is up to date", `<p>${plural(p.keep, "workout", "workouts")} for ${day(p.window[0])} to ${day(p.window[1])} ${p.keep === 1 ? "is" : "are"} already on your Garmin.</p>
          ${p.later ? `<p>The other ${plural(p.later, "workout", "workouts")} will be added as the days come closer: open this page again in a few days.</p>` : ""}`,
          [{ label: "Close", kind: "ghost", close: true }]);
        return;
      }
      if (!p.create_items) {  // older server: show its plain-text list
        openDialog("Send to your Garmin", `<pre class="raw">${esc(p.text)}</pre>`,
          [{ label: "Cancel", kind: "ghost", close: true }, { label: "Make these changes", run: doSend }]);
        return;
      }
      const sendList = p.create_items.map(i => `<li><span class="d">${esc(day(i.date))}</span> <span class="s">${(view.sportIcon ? view.sportIcon(i.sport, 14) : "")}${esc(sportName(i.sport))}</span> ${esc(i.title)}${i.update ? ` <span class="tag">updated</span>` : ""}</li>`).join("");
      const removeList = p.remove_items.map(i => `<li><span class="d">${esc(day(i.date))}</span> ${esc(stripTag(i.name))} <span class="why">(${esc(i.reason)})</span></li>`).join("");
      openDialog(`Send to your Garmin`, `
        ${p.create ? `<h3>Will be added (${p.create})</h3><ul class="list">${sendList}</ul>` : ""}
        ${p.remove ? `<h3>Will be removed (${p.remove})</h3><ul class="list">${removeList}</ul>` : ""}
        <p class="fine">Only workouts from this plan are changed; workouts you made yourself are never touched.
        ${p.later ? `The other ${plural(p.later, "workout", "workouts")} are added as the days come closer.` : ""}</p>`,
        [{ label: "Cancel", kind: "ghost", close: true },
         { label: p.create && !p.remove ? `Send ${plural(p.create, "workout", "workouts")}` : "Make these changes", run: doSend }]);
    }

    async function doSend() {
      dlgBusy(true); dlgSay("Sending to Garmin…");
      try {
        const r = await api("/api/apply", { plan: cfg.plan, code: preview.code });
        if (r.ok) {
          openDialog("Sent to your Garmin", `<p>Done. Sync your watch, or open the Garmin Connect app, to load the workouts.</p>`,
            [{ label: "Close", kind: "ghost", close: true }]);
        } else {
          openDialog("Something went wrong", `<p>Part of the changes could not be made. Details:</p><pre class="raw">${esc(r.text)}</pre>`,
            [{ label: "Close", kind: "ghost", close: true }]);
        }
      } catch (e) {
        dlgBusy(false);
        dlgSay(e.message.includes("confirmation_code") ? "Your Garmin calendar changed since this list was made. Close this and try again." : e.message, true);
      }
      check();
    }

    $("gp-pill").onclick = () => signedIn ? reviewSend() : connectHelp();
    $("gp-connect").onclick = () => connectHelp();
    $("gp-signout").onclick = () => signOut();
    $("gp-set-send").onclick = () => reviewSend();

    $("gp-clear").onclick = async () => {
      openDialog("Remove this plan from your Garmin", `<p>Looking up this plan's workouts on your Garmin…</p>`, [{ label: "Cancel", kind: "ghost", close: true }]);
      try {
        const r = await api("/api/clear", { plan: cfg.plan });
        if (!r.items) {  // older server: plain-text list
          if (!r.code) { openDialog("Nothing to remove", `<p>None of this plan's workouts are on your Garmin from today on.</p>`, [{ label: "Close", kind: "ghost", close: true }]); return; }
          r.items = (r.text.match(/^\s+- (\d{4}-\d{2}-\d{2})\s+(.+?)\s+\(schedule/gm) || [])
            .map(line => { const m = line.match(/(\d{4}-\d{2}-\d{2})\s+(.+?)\s+\(schedule/); return { date: m[1], name: m[2] }; });
        }
        if (!r.items.length) {
          openDialog("Nothing to remove", `<p>None of this plan's workouts are on your Garmin from today on.</p>`, [{ label: "Close", kind: "ghost", close: true }]);
          return;
        }
        const list = r.items.map(i => `<li><span class="d">${esc(day(i.date))}</span> ${esc(stripTag(i.name))}</li>`).join("");
        openDialog("Remove this plan from your Garmin", `
          <p>These upcoming workouts will be removed from your Garmin calendar and watch:</p><ul class="list">${list}</ul>
          <p class="fine">Your recorded activities and your own workouts are not affected. The plan itself stays here.</p>`,
          [{ label: "Cancel", kind: "ghost", close: true },
           { label: `Remove ${plural(r.items.length, "workout", "workouts")}`, kind: "danger", run: async () => {
              dlgBusy(true); dlgSay("Removing…");
              try {
                await api("/api/clear", { plan: cfg.plan, confirm: true, code: r.code });
                openDialog("Removed", `<p>This plan's upcoming workouts were removed from your Garmin.</p>`, [{ label: "Close", kind: "ghost", close: true }]);
              } catch (e) { dlgBusy(false); dlgSay(e.message, true); }
              check();
            } }]);
      } catch (e) { if (e.auth) { failed(e); connectHelp(); } else dlgSay(e.message, true); }
    };

