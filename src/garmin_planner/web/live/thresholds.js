    // ---------------------------------------------------------------- training thresholds (Settings)
    let thr = null, thrLoading = false;
    const clockS = (s) => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
      return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`; };
    const paceText = (sPerKm) => imperial() ? `${clockS(sPerKm * 1.609344)} /mi` : `${clockS(sPerKm)} /km`;
    const dateText = (iso) => iso ? view.parse(iso).toLocaleDateString(navigator.language || "en", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" }) : "";
    async function loadThresholds(refresh) {
      const box = $("thr-body");
      if (!signedIn) { box.innerHTML = `<p class="fine">Connect Garmin to see your thresholds.</p>`; return; }
      if (thrLoading) return;
      thrLoading = true;
      if (!thr || refresh) box.innerHTML = `<p class="fine">Reading your thresholds from Garmin…</p>`;
      try { thr = await api("/api/thresholds", { plan: cfg.plan, refresh: !!refresh }); renderThresholds(); }
      catch (e) { if (e.auth) failed(e); box.innerHTML = `<p class="msg err">${esc(e.message)}</p>`; }
      finally { thrLoading = false; }
    }
    // Pencil next to a value that you set in Garmin Connect (opens it in a new tab). Garmin calculates
    // the 5k prediction and VO2 max itself, so those have none.
    const garminEdit = (what) => ` <a class="thr-edit" href="${GARMIN_EDIT[what]}" target="_blank" rel="noopener noreferrer"
        data-garmin-edit aria-label="Change ${esc(what)} in Garmin Connect (opens a new tab)" title="Change in Garmin Connect">${PENCIL_ICON}</a>`;
    function renderThresholds() {
      const g = thr.garmin || {}, p = thr.plan, rows = [];
      if (g.ftp_w) {
        const meta = [g.ftp_source === "MANUAL" ? "entered by you" : g.ftp_source ? "detected by Garmin" : "", g.ftp_date ? dateText(g.ftp_date) : ""].filter(Boolean).join(" · ");
        const plan = p.ftp_w == null ? (p.pct_ftp_steps ? `<span class="warn">Plan has no FTP</span>` : `Plan: no FTP set`)
          : p.ftp_w === g.ftp_w ? `<span class="ok">✓ Plan uses ${p.ftp_w} W</span>` : `<span class="warn">Plan uses ${p.ftp_w} W</span>`;
        const btn = p.ftp_w !== g.ftp_w ? `<button type="button" class="linkbtn" data-thr="ftp">Use ${g.ftp_w} W in this plan…</button>` : "";
        rows.push(["Cycling FTP", `${g.ftp_w} W${garminEdit("FTP")}<small>${esc(meta)}${g.ftp_stale ? ` · <span class="warn">Garmin marks it out of date</span>` : ""}</small>`, `${plan}${btn}`]);
      }
      if (g.race_5k_s) {
        const plan = !p.pace_steps ? "No pace targets from today on"
          : p.run_5k ? (p.run_5k === clockS(g.race_5k_s) ? `<span class="ok">✓ Paces set for ${esc(p.run_5k)}</span>` : `<span class="warn">Paces set for ${esc(p.run_5k)}</span>`)
          : "Plan doesn't say which 5k its paces are for";
        const btn = p.pace_steps && p.run_5k !== clockS(g.race_5k_s) ? `<button type="button" class="linkbtn" data-thr="pace">Fit paces to ${clockS(g.race_5k_s)}…</button>` : "";
        rows.push(["5k prediction", `${clockS(g.race_5k_s)}<small>${paceText(g.race_5k_s / 5)}${g.race_10k_s ? ` · 10k ${clockS(g.race_10k_s)}` : ""}${g.race_half_s ? ` · half ${clockS(g.race_half_s)}` : ""}<br>Garmin race predictor${g.race_date ? `, ${esc(dateText(g.race_date))}` : ""}</small>`, `${plan}${btn}`]);
      }
      if (g.lt_pace_s || g.lt_hr) {
        // the plan's own copy: targets in % of threshold and pace zones follow it
        const same = (!g.lt_pace_s || p.threshold_pace_s === g.lt_pace_s) && (!g.lt_hr || p.threshold_hr === g.lt_hr);
        const has = [p.threshold_pace_s ? paceText(p.threshold_pace_s) : "", p.threshold_hr ? `${p.threshold_hr} bpm` : ""].filter(Boolean).join(" · ");
        const plan = same ? `<span class="ok">✓ Plan uses these</span>` : has ? `<span class="warn">Plan uses ${esc(has)}</span>` : "Plan: no threshold set";
        const btn = same ? "" : `<button type="button" class="linkbtn" data-thr="lt">Use these in this plan…</button>`;
        rows.push(["Lactate threshold", `${[g.lt_pace_s ? paceText(g.lt_pace_s) : "", g.lt_hr ? `${g.lt_hr} bpm` : ""].filter(Boolean).join(" · ")}${garminEdit("lactate threshold")}<small>Running${g.lt_date ? ` · ${esc(dateText(g.lt_date))}` : ""}<br>Targets in % of threshold and pace zones follow the plan's copy</small>`, `${plan}${btn}`]);
      }
      if (g.max_hr || g.resting_hr) rows.push(["Heart rate", `${[g.max_hr ? `max ${g.max_hr}` : "", g.resting_hr ? `resting ${g.resting_hr}` : ""].filter(Boolean).join(" · ")} bpm${garminEdit("heart rate")}<small>${g.hr_zone_method ? `Zones based on ${esc({ HR_MAX: "% of max heart rate", HRR: "% of heart-rate reserve", LACTATE_THRESHOLD: "% of lactate threshold" }[g.hr_zone_method] || g.hr_zone_method)}` : ""}</small>`, ""]);
      const vr = g.vo2max_run, vb = g.vo2max_bike;
      if (vr || vb) rows.push(["VO2 max", [vr ? `run ${vr}` : "", vb ? `bike ${vb}` : ""].filter(Boolean).join(" · ") + "<small>Calculated by Garmin from your runs and rides</small>", ""]);
      const ago = Math.max(0, Math.round((Date.now() / 1000 - thr.read_at) / 60));
      $("thr-body").innerHTML = rows.length
        ? `<ul class="thr">${rows.map(([k, v, pl]) => `<li><span class="k">${k}</span><span class="v">${v}</span><span class="p">${pl}</span></li>`).join("")}</ul>
           <p class="fine" style="margin:6px 0 0">Read from Garmin ${ago < 1 ? "just now" : `${ago} min ago`}.</p>`
        : `<p class="fine">Garmin returned no thresholds for your account.</p>`;
      $("thr-body").querySelectorAll("[data-thr]").forEach(b => b.onclick = () => ({ ftp: ftpDialog, lt: ltDialog }[b.dataset.thr] || paceDialog)());
    }
    $("thr-refresh").onclick = () => loadThresholds(true);
    // After a pencil sent you to Garmin, re-read the values when you come back to this tab.
    let thrEditedAway = false;
    $("thr-body").addEventListener("click", (e) => { if (e.target.closest("[data-garmin-edit]")) thrEditedAway = true; });
    window.addEventListener("focus", () => { if (thrEditedAway && view.view === "settings") { thrEditedAway = false; loadThresholds(true); } });
    window.addEventListener("gp:view", (e) => { if (e.detail === "settings" && !thr) loadThresholds(false); });

    const changeList = (groups, unit) => `<ul class="chg-list">${groups.map(g => `<li><span class="o">${esc(g.old)}</span><span aria-hidden="true">→</span><span class="n">${esc(g.new)}</span>
        <span class="c">${g.steps} step${g.steps > 1 ? "s" : ""} in ${g.sessions} ${unit}${g.sessions > 1 ? "s" : ""}</span></li>`).join("")}</ul>`;
    async function applyRetarget(body, text) {
      dlgBusy(true); dlgSay("Updating the plan…");
      try {
        const r = await api("/api/retarget", { plan: cfg.plan, ...body, confirm: true });
        dlg.close();
        reloadWith(text(r), null, r.undo);
      } catch (e) { dlgBusy(false); dlgSay(cleanErr(e.message), true); }
    }
    async function ftpDialog() {
      const g = thr.garmin, body = { ftp_w: g.ftp_w };
      let r;
      try { r = await api("/api/retarget", { plan: cfg.plan, ...body }); }
      catch (e) { view.showToast(cleanErr(e.message), null, true); return; }
      openDialog(`Use ${g.ftp_w} W in this plan?`, `
        <p>The plan's FTP changes from <b>${thr.plan.ftp_w ?? "not set"}${thr.plan.ftp_w ? " W" : ""}</b> to <b>${g.ftp_w} W</b>, the value in your Garmin account.</p>
        ${r.groups.length ? `<p>Bike targets set as % of FTP change from today on:</p>${changeList(r.groups, "ride")}`
          : `<p class="fine">No workouts from today on use % FTP targets, so only the plan's FTP value changes.</p>`}
        <p class="fine">Targets in fixed watts and past workouts stay as they are. Workouts already on your Garmin are updated the next time you send.</p>`,
        [{ label: "Cancel", kind: "ghost", close: true },
         { label: "Update plan", run: () => applyRetarget(body, (x) => `Plan FTP set to ${g.ftp_w} W${x.sessions ? `; ${x.sessions} rides updated` : ""}.`) }]);
    }
    async function ltDialog() {
      const g = thr.garmin, body = { threshold_pace_s: g.lt_pace_s || null, threshold_hr: g.lt_hr || null };
      let r;
      try { r = await api("/api/set_thresholds", { plan: cfg.plan, ...body }); }
      catch (e) { view.showToast(cleanErr(e.message), null, true); return; }
      const line = (label, o, n) => n == null ? "" : `<li><span class="o">${esc(o ?? "not set")}</span><span aria-hidden="true">→</span><span class="n">${esc(n)}</span><span class="c">${label}</span></li>`;
      const follow = [r.pace_steps ? `${r.pace_steps} step${r.pace_steps > 1 ? "s" : ""} in % of threshold pace or a pace zone` : "",
        r.hr_steps ? `${r.hr_steps} step${r.hr_steps > 1 ? "s" : ""} in % of threshold heart rate` : ""].filter(Boolean);
      openDialog("Use your lactate threshold in this plan?", `
        <ul class="chg-list">${line("threshold pace", r.old.threshold_pace && `${r.old.threshold_pace} /km`, r.new.threshold_pace && `${r.new.threshold_pace} /km`)}
          ${line("threshold heart rate", r.old.threshold_hr && `${r.old.threshold_hr} bpm`, r.new.threshold_hr && `${r.new.threshold_hr} bpm`)}</ul>
        <p>${follow.length ? `From today on, ${follow.join(" and ")} follow the new value.` : "No workouts use relative targets yet. You can now set run targets as % of threshold or as pace zones in the workout editor."}</p>
        <p class="fine">Targets in fixed pace, bpm or Garmin zones and past workouts stay as they are. Workouts already on your Garmin are updated the next time you send.</p>`,
        [{ label: "Cancel", kind: "ghost", close: true },
         { label: "Update plan", run: async () => {
            dlgBusy(true); dlgSay("Updating the plan…");
            try {
              const x = await api("/api/set_thresholds", { plan: cfg.plan, ...body, confirm: true });
              dlg.close();
              reloadWith(`Plan thresholds set${x.new.threshold_pace ? ` to ${x.new.threshold_pace} /km` : ""}${x.new.threshold_hr ? `${x.new.threshold_pace ? " and" : " to"} ${x.new.threshold_hr} bpm` : ""}.`, null, x.undo);
            } catch (e) { dlgBusy(false); dlgSay(cleanErr(e.message), true); }
          } }]);
    }
    function paceDialog() {
      const g = thr.garmin;
      openDialog("Fit run paces to your 5k", `<div class="ef">
          <p style="margin:0">Every pace target from today on is scaled by the change in 5k time, so easy runs, intervals and tempo
            shift by the same percentage. Heart-rate targets and past workouts stay as they are.</p>
          <div class="two">
            <label class="big">Paces in this plan are set for a 5k of
              <input id="pf-from" inputmode="numeric" placeholder="e.g. 20:00" value="${esc(thr.plan.run_5k || "")}"></label>
            <label class="big">New 5k time
              <input id="pf-to" inputmode="numeric" value="${esc(clockS(g.race_5k_s))}"></label>
          </div>
          <p class="fine" style="margin:0">The new time is Garmin's race prediction; you can type a recent race result instead.</p>
          <div id="pf-prev"></div>
        </div>`,
        [{ label: "Cancel", kind: "ghost", close: true }, { label: "Update plan", run: save }]);
      let timer = null, last = null;
      const update = () => { clearTimeout(timer); timer = setTimeout(preview, 300); };
      $("pf-from").oninput = update; $("pf-to").oninput = update;
      enterSaves(save);
      ($("pf-from").value ? $("pf-to") : $("pf-from")).focus();
      async function preview() {
        const body = { pace_from: $("pf-from").value.trim(), pace_to: $("pf-to").value.trim() };
        last = null; dlgSay("");
        if (!body.pace_from || !body.pace_to) { $("pf-prev").innerHTML = `<p class="fine" style="margin:0">Fill in both times to see what changes.</p>`; return; }
        try {
          const r = await api("/api/retarget", { plan: cfg.plan, ...body });
          const pct = (() => { const s = (t) => t.split(":").reduce((a, x) => a * 60 + Number(x), 0); return (s(body.pace_to) / s(body.pace_from) - 1) * 100; })();
          last = { body, r };
          $("pf-prev").innerHTML = r.groups.length
            ? `<p style="margin:0 0 6px"><b>${Math.abs(pct).toFixed(1)}% ${pct > 0 ? "slower" : "faster"}</b> · ${r.sessions} workout${r.sessions > 1 ? "s" : ""} change:</p>${changeList(r.groups, "workout")}`
            : `<p class="fine" style="margin:0">Paces stay the same; the plan just records that they are set for ${esc(body.pace_to)}.</p>`;
        } catch (e) { $("pf-prev").innerHTML = `<p class="msg err" style="margin:0">${esc(cleanErr(e.message))}</p>`; }
      }
      function save() {
        if (!last) { preview(); return; }
        applyRetarget(last.body, (x) => x.sessions ? `Paces updated in ${x.sessions} workouts (now set for a ${last.body.pace_to} 5k).` : `Plan now records paces for a ${last.body.pace_to} 5k.`);
      }
      preview();
    }

