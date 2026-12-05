    // ---------------------------------------------------------------- Today strip (Plan page) + Garmin overview data
    // Garmin's readiness and load numbers for today, read with the 8-week history (trend.js) in one call.
    let overview = null, ovErr = null, ovLoading = false;
    const human = (code) => code ? code.charAt(0) + code.slice(1).toLowerCase().replace(/_/g, " ") : "";
    const LEVEL = { PRIME: "ok", HIGH: "ok", MODERATE: "ok", LOW: "warn", POOR: "bad" };  // Garmin's colours: Moderate is green
    const STATUS_TONE = { PRODUCTIVE: "ok", PEAKING: "ok", MAINTAINING: "ok", RECOVERY: "warn", UNPRODUCTIVE: "warn",
      DETRAINING: "bad", OVERREACHING: "bad", STRAINED: "bad" };
    const STATUS_MEANS = { PRODUCTIVE: "Your load is raising your fitness.", MAINTAINING: "Your load keeps your fitness where it is.",
      RECOVERY: "A lighter spell; your body is catching up.", UNPRODUCTIVE: "Load is fine, but fitness is slipping. Often sleep or stress.",
      DETRAINING: "Load has been too low to hold your fitness.", PEAKING: "Fresh and fit: good timing for a race.",
      OVERREACHING: "Load is too high to recover from.", STRAINED: "Recovery is lagging; take it easy.", NO_STATUS: "Not enough data yet." };
    const tone = (t, label) => `<span class="ov-tone ${t || ""}"><i aria-hidden="true"></i>${esc(label)}</span>`;
    const hm = (s) => { const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`; };
    const km = (m) => imperial() ? `${(m / 1609.344).toFixed(1)} mi` : `${(m / 1000).toFixed(1)} km`;
    // A value against a "normal" band (e.g. HRV baseline, optimal load range).
    function rangeBar(value, lo, hi, label, scale) {
      if (value == null || lo == null || hi == null) return "";
      const max = scale || Math.max(value, hi) * 1.2, pct = (x) => `${Math.min(100, x / max * 100).toFixed(1)}%`;
      return `<span class="ov-range" role="img" aria-label="${esc(label)}">
        <span class="band" style="left:${pct(lo)};width:calc(${pct(hi)} - ${pct(lo)})"></span><span class="mark" style="left:${pct(value)}"></span></span>`;
    }
    // A 270° gauge for a 0–100 score, open at the bottom like the readiness gauge on the watch.
    function dial(score, t) {
      const C = 2 * Math.PI * 40, arc = C * 0.75, v = arc * Math.max(0, Math.min(100, score)) / 100;
      return `<span class="dial" role="img" aria-label="${score} of 100">
        <svg viewBox="0 0 100 100" aria-hidden="true" focusable="false"><g transform="rotate(135 50 50)" fill="none" stroke-width="9" stroke-linecap="round">
          <circle class="trk" cx="50" cy="50" r="40" stroke-dasharray="${arc.toFixed(1)} ${C.toFixed(1)}"/>
          <circle class="val ${t || ""}" cx="50" cy="50" r="40" stroke-dasharray="${v.toFixed(1)} ${C.toFixed(1)}"/></g></svg>
        <b>${score}</b></span>`;
    }

    // ---- the readout: readiness (dial) and training status on the left, four signals on the right. Every part
    // opens a popover with the details; the popovers' html is kept in todayPops, by tile id.
    // Garmin Connect pages behind each tile (read from Garmin Connect's own menu).
    const GC = "https://connect.garmin.com/app/";
    const GC_PAGE = { readiness: (d) => `${GC}training-readiness/${d}`, status: () => `${GC}report/-1/all/current`,
      load: () => `${GC}report/-1/all/current`, hrv: () => `${GC}hrv-status`, sleep: (d) => `${GC}sleep/${d}`,
      battery: () => `${GC}body-battery` };
    let todayPops = {};  // tile id -> popover html
    function popHtml(id, title, big, rows, text, extra) {
      const list = rows.filter(r => r && r[1] != null && r[1] !== "" && !String(r[1]).startsWith("undefined"));
      return `<div class="tp-head"><h3 id="td-pop-h">${esc(title)}</h3><button type="button" class="tp-x" data-popclose aria-label="Close">×</button></div>
        ${big ? `<p class="tp-big">${big}</p>` : ""}${extra || ""}
        ${list.length ? `<dl class="tp-rows">${list.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>` : ""}
        ${text ? `<p class="tp-text">${text}</p>` : ""}
        <a class="tp-link" href="${GC_PAGE[id](todayIso())}" target="_blank" rel="noopener">Open in Garmin Connect<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg></a>`;
    }
    function readinessPop(r) {
      const when = r.after_workout ? `after your workout${r.time ? ` at ${r.time}` : ""}` : r.time ? `at ${r.time}` : "";
      return popHtml("readiness", "Training readiness", `${r.score}<small>/100</small> ${tone(LEVEL[r.level], human(r.level))}`, [
        ["Updated", esc(when)], ["This morning", r.morning_score != null ? `${r.morning_score}/100` : null],
        ["Garmin says", r.feedback ? esc(human(r.feedback)) : null]],
        "Garmin's 0–100 score for how ready you are for a hard session. It combines last night's sleep, recovery time, HRV, your recent load and stress. It drops after a workout and recovers through the day and overnight.");
    }
    function statusPop(w) {
      return popHtml("status", "Training status", tone(STATUS_TONE[w.training_status], human(w.training_status)), [
        ["VO2 max (run)", w.vo2max_run ?? null], ["VO2 max (bike)", w.vo2max_bike ?? null]],
        `${STATUS_MEANS[w.training_status] || ""} Garmin sets the status from how your VO2 max and your training load have moved over the last weeks.`);
    }
    // Load focus (low / high aerobic, anaerobic) against Garmin's targets, in the acute load popover.
    function loadFocusHtml(w) {
      const b = w.load_balance;
      if (!b) return "";
      const parts = [["low", "Low aerobic"], ["high", "High aerobic"], ["anaerobic", "Anaerobic"]].filter(([k]) => b[k]);
      if (!parts.length) return "";
      const scale = Math.max(...parts.map(([k]) => Math.max(b[k].value, b[k].max || 0))) * 1.1;
      return `<p class="tp-sub">Load focus, last 4 weeks${w.load_balance_phrase ? `: <b>${esc(human(w.load_balance_phrase))}</b>` : ""}</p>
          <ul class="ov-lb">${parts.map(([k, l]) => { const x = b[k], st = x.value < x.min ? ["warn", "short"] : x.value > x.max ? ["", "above target"] : ["ok", "in range"];
            return `<li><span class="lb-k">${l}</span>${rangeBar(x.value, x.min, x.max, `${l} ${x.value}, target ${x.min} to ${x.max}`, scale)}<span class="lb-v">${x.value} ${tone(st[0], st[1])}</span></li>`; }).join("")}</ul>`;
    }
    // The four signals: {id, label, value, sub, pop, bar}, or null when Garmin sent nothing for it today.
    function loadSignal(w) {
      if (w.acute_load == null) return null;
      const st = w.load_status === "OPTIMAL" ? "ok" : w.load_status === "HIGH" || w.load_status === "VERY_HIGH" ? "bad" : "warn";
      const bar = rangeBar(w.acute_load, w.load_min, w.load_max, `Acute load ${w.acute_load}, optimal range ${w.load_min} to ${w.load_max}`);
      const value = `${w.acute_load} ${w.load_status ? tone(st, human(w.load_status)) : ""}`;
      return { id: "load", label: "Acute load", value, sub: "", bar,
        pop: popHtml("load", "Acute load", value, [
          ["Optimal range", w.load_min != null ? `${w.load_min}–${w.load_max}` : null],
          ["Chronic load (4 weeks)", w.chronic_load ?? null], ["Acute / chronic", w.load_ratio ?? null]],
          "Your training load over the last 7 days, with the most recent days counting most. In the green band your fitness builds without piling up fatigue; well above it, injury risk goes up.",
          (bar ? `<div class="tp-bar">${bar}</div>` : "") + loadFocusHtml(w)) };
    }
    function hrvSignal(w) {
      const h = w.hrv;
      if (!h) return null;
      const st = h.status === "BALANCED" ? "ok" : h.status === "UNBALANCED" ? "warn" : "bad";
      const bar = rangeBar(h.weekly, h.low, h.high, `7-day HRV average ${h.weekly} ms, your normal range ${h.low} to ${h.high}`);
      const where = h.weekly == null || h.low == null ? "" : h.weekly < h.low
        ? "Your 7-day average is <b>below</b> your normal range. That often follows hard training, poor sleep, stress or a coming illness."
        : h.weekly > h.high ? "Your 7-day average is <b>above</b> your normal range. That can follow a rest spell, but an unusual jump is also worth watching."
        : "Your 7-day average is inside your normal range.";
      const status = h.status ? tone(st, human(h.status)) : "";
      return { id: "hrv", label: "HRV", value: `<span>${h.last_night ?? "–"}<small> ms</small></span> ${status}`, sub: "", bar,
        pop: popHtml("hrv", "Heart rate variability", `${h.last_night ?? "–"}<small> ms last night</small> ${status}`, [
          ["7-day average", h.weekly != null ? `${h.weekly} ms` : null], ["Your normal range", h.low != null ? `${h.low}–${h.high} ms` : null]],
          `${where} The bar shows the 7-day average against your normal range (green).`, bar ? `<div class="tp-bar">${bar}</div>` : "") };
    }
    function sleepSignal(w) {
      const s = w.sleep;
      if (!s) return null;
      return { id: "sleep", label: "Sleep", value: `${esc(hm(s.seconds))}`, sub: s.score != null ? `score ${s.score}` : "",
        bar: rangeBar(s.score, 80, 100, `Sleep score ${s.score} of 100; 80 and up is good`, 100),
        pop: popHtml("sleep", "Last night's sleep", esc(hm(s.seconds)), [
          ["Sleep score", s.score != null ? `${s.score}/100` : null], ["Quality", s.quality ? esc(human(s.quality)) : null]],
          "Sleep is the biggest single input to your readiness score. Stages, restlessness and the night's HRV are on the Garmin Connect sleep page. The bar shows the score; the green part is 80 and up (good to excellent).") };
    }
    function batterySignal(w) {
      const b = w.body_battery;
      if (!b) return null;
      return { id: "battery", label: "Body battery", value: b.now != null ? `${b.now}` : "–",
        sub: b.charged != null ? `+${b.charged} / −${b.drained ?? 0} today` : "",
        bar: b.now != null ? `<span class="ov-range fill" role="img" aria-label="Body battery ${b.now} of 100"><span class="lvl" style="width:${Math.max(0, Math.min(100, b.now))}%"></span></span>` : "",
        pop: popHtml("battery", "Body Battery", b.now != null ? `${b.now}<small>/100 now</small>` : "", [
          ["Charged today", b.charged != null ? `+${b.charged}` : null], ["Used today", b.drained != null ? `−${b.drained}` : null]],
          "Your energy reserve from 0 to 100. Sleep and rest charge it; exercise, stress and a long day drain it.") };
    }
    const signalTile = (x) => `<button type="button" class="td" data-pop="${x.id}" aria-haspopup="dialog" aria-expanded="false"><span class="td-k">${x.label}</span>
        <span class="td-v">${x.value}</span>${x.sub ? `<span class="td-s">${x.sub}</span>` : ""}${x.bar || ""}</button>`;

    function todayHtml(w) {
      const r = w.readiness, open = `aria-haspopup="dialog" aria-expanded="false"`;
      todayPops = {};
      if (r) todayPops.readiness = readinessPop(r);
      if (w.training_status) todayPops.status = statusPop(w);
      const signals = [loadSignal(w), hrvSignal(w), sleepSignal(w), batterySignal(w)].filter(Boolean);
      signals.forEach(x => { todayPops[x.id] = x.pop; });
      const sig = signals.map(signalTile).join("");
      // readiness is the answer (a dial, like the watch's own gauge) with the training status under it
      const ready = r ? `<button type="button" class="td rd-ready" data-pop="readiness" ${open}>
          <span class="td-k">Readiness</span>${dial(r.score, LEVEL[r.level])}
          <span class="rd-level">${tone(LEVEL[r.level], human(r.level))}</span>
          ${r.morning_score != null ? `<span class="td-s">${r.morning_score} this morning</span>` : r.feedback ? `<span class="td-s">${esc(human(r.feedback))}</span>` : ""}</button>` : "";
      const status = w.training_status ? `<button type="button" class="td rd-status" data-pop="status" ${open}>
          <span class="td-k">Training status</span>${tone(STATUS_TONE[w.training_status], human(w.training_status))}</button>` : "";
      const hero = ready || status ? `<div class="rd-hero">${ready}${status}</div>` : "";
      if (!hero && !sig) return `<p class="fine" style="margin:0">Garmin returned no readiness or load data for today.</p>`;
      return `<div class="rd${hero ? "" : " no-hero"}">${hero}${sig ? `<div class="rd-sig">${sig}</div>` : ""}</div>`;
    }
    // One sentence on what today's numbers mean for training, led by Garmin's training readiness.
    function todayVerdict(w) {
      const r = w.readiness;
      if (!r || r.score == null) return "";
      const lvl = LEVEL[r.level] || "";
      // The score itself is on the dial below; this line only says what it means for today.
      // Garmin's own reading of each band
      const text = { PRIME: "Peak readiness: a great day for a hard or demanding workout.",
        HIGH: "Well recovered: ready for a challenge or a high-intensity session.",
        MODERATE: "Good to go. Before pushing hard, check the signals on the right.",
        LOW: "Time to dial back: keep it easy, or make a tough session lighter.",
        POOR: "Let your body recover: rest or very light movement today." }[r.level]
        || (lvl === "ok" ? "A good day for the planned session." : "Keep today easy.");
      return `<p class="td-verdict"><span class="ov-tone ${lvl}"><i aria-hidden="true"></i></span><span>${esc(text)}</span></p>`;
    }

    // "Today" strip on the Plan page, between the header and the calendar: readiness before you train.
    $("dash").insertAdjacentHTML("afterbegin",
      `<section class="today-strip" id="gp-today" aria-labelledby="gp-today-h" hidden></section>`);
    function renderToday() {
      const box = $("gp-today");
      if (!signedIn) { box.hidden = true; return; }
      box.hidden = false;
      closePop(false);
      const head = (extra) => `<div class="today-head"><h2 id="gp-today-h">Today</h2><span class="fine">${extra}</span>
        <button type="button" class="today-rf" id="ov-refresh" aria-label="Refresh from Garmin" title="Refresh from Garmin"${ovLoading ? " disabled" : ""}><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/></svg></button></div>`;
      if (ovErr && !overview) box.innerHTML = head("") + `<p class="msg err" style="margin:0">Couldn't read today's numbers from Garmin: ${esc(ovErr)}</p>`;
      else if (!overview) box.innerHTML = head("") + `<p class="fine" style="margin:0">Reading readiness, load and sleep from Garmin…</p>`;
      else {
        const ago = Math.max(0, Math.round((Date.now() / 1000 - overview.read_at) / 60));
        const w = overview.wellness || {};
        box.innerHTML = head(`from Garmin, ${ago < 1 ? "just now" : `${ago} min ago`}`) + todayVerdict(w) + todayActions(w) + todayHtml(w);
      }
      $("ov-refresh").onclick = () => loadOverview(true);
      box.insertAdjacentHTML("beforeend", `<div class="td-pop" id="td-pop" role="dialog" aria-labelledby="td-pop-h" hidden></div>`);
    }
    // ---- tile popovers: one at a time, under the tile; Esc, the ×, a click outside or on the tile again closes it
    let popTile = null;
    function closePop(focusTile) {
      const pop = $("td-pop");
      if (pop) pop.hidden = true;
      if (popTile) { popTile.setAttribute("aria-expanded", "false"); if (focusTile) popTile.focus(); }
      popTile = null;
    }
    function openPop(tile) {
      const box = $("gp-today"), pop = $("td-pop");
      if (!pop || !todayPops[tile.dataset.pop]) return;
      closePop(false);
      pop.innerHTML = todayPops[tile.dataset.pop];
      pop.hidden = false;
      popTile = tile; tile.setAttribute("aria-expanded", "true");
      const b = box.getBoundingClientRect(), r = tile.getBoundingClientRect();
      const w = Math.min(340, b.width - 16);
      pop.style.width = `${w}px`;
      pop.style.left = `${Math.max(8, Math.min(r.left - b.left, b.width - w - 8))}px`;
      pop.style.top = `${r.bottom - b.top + 6}px`;
      pop.querySelector("[data-popclose]").focus();
    }
    document.addEventListener("click", (e) => {
      const tile = e.target.closest("#gp-today .td[data-pop]");
      if (tile) { tile === popTile ? closePop(true) : openPop(tile); return; }
      if (e.target.closest("[data-popclose]")) { closePop(true); return; }
      if (popTile && !e.target.closest("#td-pop")) closePop(false);
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && popTile) { e.preventDefault(); closePop(true); } });

    // The calendar's workout checks judged on the athlete's own fitness (needs the 6-month history: a slower read,
    // so the general checks show until it is in). A failure leaves the general ones up.
    function loadChecks(refresh) {
      api("/api/checks", { plan: cfg.plan, refresh: !!refresh })
        .then(r => { view.state.checks = r.checks; view.state.demanding = r.demanding || {}; view.render(); renderToday(); }, e => { console.info("personal checks unavailable:", e.message); view.state.checksFailed = true; view.render(); });
    }

    async function loadOverview(refresh) {
      if (ovLoading) return;
      ovLoading = true; ovErr = null;
      view.state.historyPending = !view.state.history;  // hold back load warnings until the real history is in
      renderToday();
      try {
        overview = await api("/api/overview", { plan: cfg.plan, refresh: !!refresh });
        // Real training history for the weekly-load warnings on the Plan page.
        view.state.history = overview.activities || []; view.state.historyFrom = overview.from;
        view.render();
        loadChecks(refresh);
      } catch (e) { if (e.auth) failed(e); ovErr = e.message; }
      finally { ovLoading = false; if (view.state.historyPending) { view.state.historyPending = false; view.render(); } }
      renderToday();
      if (actsLoaded) renderActivities();
    }

