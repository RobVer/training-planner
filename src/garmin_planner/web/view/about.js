  // ---------------------------------------------------------------- glossary (only terms this plan uses)
  const GLOSSARY = [
    ["FTP", /\bFTP\b/i, "Functional Threshold Power: roughly the highest power you can hold on the bike for an hour. Ride targets are given in watts or as a percentage of it."],
    ["CSS", /\bCSS\b/, "Critical Swim Speed: roughly the fastest pace per 100 m you can keep up over a longer swim. Swim targets say how many seconds faster or slower than it to go. Set it in Garmin Connect."],
    ["RPE", /\bRPE\b/, "Rate of Perceived Exertion: how hard it feels on a 1–10 scale. RPE 7 means hard but with a few reps or minutes left in the tank."],
    ["Zone 2", /zone ?2|\bZ2\b/i, "Easy, steady effort. You can breathe through your nose and talk in full sentences."],
    ["Heart-rate and power zones", /"kind":"(hr_zone|power_zone)"/, "Zones are effort bands your watch calculates from your own heart-rate or power settings, from zone 1 (very easy) upwards."],
    ["Threshold", /threshold/i, "The hardest effort you could keep up for about an hour. Comfortably hard: you can only speak a few words."],
    ["Tempo", /tempo/i, "A steady, moderately hard effort, a little easier than threshold."],
    ["Strides", /stride/i, "Short, relaxed accelerations of 15–30 seconds to fast but not all-out speed. Walk or jog fully back between them."],
    ["5k / 10k pace", /\b(3k|5k|10k)\b[^"]{0,20}pace|goal pace/i, "The pace you could hold in a race of that distance."],
    ["Recovery", /"kind":"recovery"/, "Easy jogging, spinning or swimming between hard efforts so you are ready for the next one."],
    ["Deload", /deload/i, "A lighter week to absorb the training so far."],
    ["Taper", /taper/i, "Reducing training before a race or test so you start it fresh."],
    ["Time trial", /time trial|\bTT\b/i, "A solo, race-effort test over a set distance to measure your fitness."],
    ["Lap button", /"t":"lap"/, "The step ends when you press the lap button on your watch."],
  ];
  function glossary() {
    const corpus = JSON.stringify([PLAN.notes, PLAN.sessions]);  // the workouts and notes, not settings like FTP
    return GLOSSARY.filter(([, re]) => re.test(corpus));
  }

  function renderAbout() {
    const terms = glossary();
    const active = PLAN.sessions.filter(x => !x.skipped);
    const today = todayIn(PLAN.timezone);

    // An annotated card: the next hard workout (or the next one at all) as it looks in the calendar.
    const ex = active.find(x => x.date >= today && isHard(x)) || active.find(x => x.date >= today) || active[0];
    const pin = (n) => `<b class="pin" data-k="${n}" aria-hidden="true">${n}</b>`;
    const sample = !ex ? "" : `
      <div class="ab-anat">
        <div class="ab-chip-wrap" aria-hidden="true">
          <div class="chip ab-chip">
            <span class="m"><span class="sp" data-part="1" style="color:${sportColor(ex.sport)}">${pin(1)}${sportIcon(ex.sport, 14)}${esc(sportLabel(ex.sport))}</span><span class="r" data-part="2"><span class="mono">${esc(amountShort(ex))}</span>${LIVE ? `<span class="st ok">${stIcon("on_garmin", 15)}</span>` : ""}${pin(2)}</span></span>
            <span class="t" data-part="3">${pin(3)}${esc(ex.title)}</span>
            <span class="ab-prof" data-part="4">${pin(4)}${profileSvg(ex, 16, false)}</span>
          </div>
        </div>
        <ol class="ab-key">
          <li data-k="1" tabindex="0"><b>Sport.</b> The colour is the same everywhere: card, chart and totals.</li>
          <li data-k="2" tabindex="0"><b>Planned time or distance.</b> Times are estimates from the step targets.${LIVE ? " The icon next to it is the status (see below)." : ""}</li>
          <li data-k="3" tabindex="0"><b>Name.</b> On your watch the name starts with <code>${esc(PLAN.tag)}</code>, so plan workouts and your own don't get mixed up.</li>
          <li data-k="4" tabindex="0"><b>Shape of the workout.</b> Each bar is a step. Taller is harder; faded bars are warm-up, cool-down and recovery.</li>
        </ol>
      </div>`;

    // Today plus the next 13 days; the first HORIZON are on the watch.
    const t0 = parse(today), days = [...Array(14)].map((_, i) => addDays(t0, i));
    const byDate = {};
    for (const x of active) (byDate[x.date] ||= []).push(x);
    const strip = `
      <div class="ab-strip" style="--n:${HORIZON}" role="img" aria-label="Today and the next ${HORIZON - 1} days are on your watch; the days after that are added one by one.">
        ${days.map((d, i) => `<div class="ab-day${i < HORIZON ? " on" : ""}">
          <span class="dw">${esc(fmtDate(d, { weekday: "narrow" }))}</span><span class="dn">${d.getUTCDate()}</span>
          <span class="dots">${(byDate[iso(d)] || []).map(x => `<i style="background:${sportColor(x.sport)}"></i>`).join("")}</span></div>`).join("")}
        <span class="lab on">On your watch</span><span class="lab">Added as the days come</span>
      </div>`;

    const ICON = (path) => `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${path}</svg>`;
    const GEAR = `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path fill="currentColor" d="M19.4 13a7.6 7.6 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7 7 0 0 0-1.7-1L15 3.4h-4l-.4 2.6a7 7 0 0 0-1.7 1l-2.4-1-2 3.4 2 1.6a7.6 7.6 0 0 0 0 2l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 1.7 1l.4 2.6h4l.4-2.6a7 7 0 0 0 1.7-1l2.4 1 2-3.4-2-1.6ZM12 15.5A3.5 3.5 0 1 1 12 8.5a3.5 3.5 0 0 1 0 7Z"/></svg>`;
    const actions = [
      [PENCIL, "Change a workout", "Use the pencil next to the title in the side panel. You can edit the name, the notes, and the duration and target of every step. Only the fields you change are written to the plan file."],
      [DOTS, "Skip, move or mark it done", "All three are in the ⋯ menu next to the pencil. Mark as done is for a workout you did without recording it on your watch, like most gym sessions; it then counts as done. You can also drag a card to another day. A skipped workout stays in the calendar, faded, but it is not sent to your watch and does not count in the totals."],
      [ICON('<rect x="6" y="6" width="12" height="12" rx="3"/><path d="M9 6V2.5h6V6M9 18v3.5h6V18"/>'), "Send it to your watch", "The Garmin button in the top bar tells you whether your watch matches the plan. Click it to see what would be sent or removed, then confirm. Workouts you made yourself in Garmin are left alone."],
      [ICON('<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>'), "Undo", "After a move, skip or edit, the message at the bottom of the screen has an Undo button for about 12 seconds."],
      [GEAR, "Units, thresholds and other plans", "All under Settings. Your FTP, threshold pace and heart rate are read from Garmin. If they have changed, the plan's targets can be refitted to the new values."],
    ];
    const marks = [
      ["Is it on your watch?", [
        ["on_garmin", "On your watch and the same as the plan."],
        ["will_create", `Due in the next ${HORIZON} days, but not sent yet.`],
        ["will_update", "On your watch, but you changed it here since. Send again to update it."]]],
      ["Did you do it?", [
        ["done", "A recorded activity of that sport matches it and lasted at least 80% of the planned time. One a day early or late also counts."],
        ["partial", "Matched, but shorter than 80% of the plan."],
        ["missed", "The day is over and nothing was recorded for it."],
        ["skipped", "You skipped it on purpose. The reason is in the side panel."]]],
    ];

    $("about-content").innerHTML = `
      <section class="ab-sec ab-intro" aria-label="What this is">
        <p class="ab-lead">Training Planner connects Claude to your Garmin account. You describe the training you want in a chat with Claude, in Claude Code or Claude Desktop. Claude writes it as a plan file and checks every step. This page shows the plan as a calendar and puts the workouts on your watch.</p>
        <ol class="ab-flow">
          <li><h3>Ask Claude</h3><p>For example: <q>Six weeks towards a sub-20 5k, four runs a week, Mondays off.</q> Ask again later to change it.</p></li>
          <li><h3>Look it over here</h3><p>Check the workouts, adjust a step, or skip or move a day.</p></li>
          <li><h3>Send it to Garmin</h3><p>After you confirm, the next ${HORIZON} days go to Garmin Connect and sync to your watch.</p></li>
        </ol>
        <p class="fine">Garmin's own training API is only open to businesses, so this uses an unofficial connection to Garmin Connect.</p>
      </section>

      <section class="ab-sec" aria-labelledby="ab-card">
        <h2 id="ab-card">Reading a card</h2>
        ${sample}
        <p class="fine">Click a card to see every step with its exact target in the side panel.</p>
      </section>

      <section class="ab-sec" aria-labelledby="ab-watch">
        <h2 id="ab-watch">What is on your watch</h2>
        <p>Garmin only gets the next ${HORIZON} days, which are highlighted in the calendar. Each day the window moves on by one: the next workout is added and a finished one drops off. Your watch doesn't fill up with old workouts, and a change made here still has time to reach it.</p>
        ${strip}
      </section>

      ${LIVE ? `<section class="ab-sec" aria-labelledby="ab-do">
        <h2 id="ab-do">Changing things</h2>
        <ul class="ab-acts">${actions.map(([ic, h, d]) => `<li><span class="ab-ic">${ic}</span><div><h3>${h}</h3><p>${d}</p></div></li>`).join("")}</ul>
      </section>

      <section class="ab-sec" aria-labelledby="ab-marks">
        <h2 id="ab-marks">Status marks</h2>
        <div class="ab-marks">${marks.map(([h, list]) => `<div><h3>${h}</h3><ul>${list.map(([k, d]) =>
          `<li><span class="st ${STATUS[k][0]}">${stIcon(k, 18)}</span><div><b>${esc(STATUS[k][1])}</b><span>${esc(d)}</span></div></li>`).join("")}</ul></div>`).join("")}</div>
      </section>` : ""}

      ${terms.length ? `<section class="ab-sec" aria-labelledby="ab-terms">
        <h2 id="ab-terms">Terms in this plan</h2>
        <dl class="ab-terms">${terms.map(([t, , d]) => `<div><dt>${esc(t)}</dt><dd>${esc(d)}</dd></div>`).join("")}</dl>
      </section>` : ""}

      <section class="ab-sec" aria-labelledby="ab-data">
        <h2 id="ab-data">Your data</h2>
        <p>${LIVE ? "This app runs on your own computer, and the plan is a file in your project folder. Garmin is only contacted to read your status and activities, and to send workouts after you confirm. Your Garmin password is not stored; the login session is kept in your system keychain."
                  : "This page is a read-only copy of the plan. Units, week start and text size are saved in this browser only."}</p>
      </section>`;
  }

  // "Reading a card": pointing at a number (on the card or in the list) highlights that part and its explanation.
  function abHighlight(e) {
    const box = e.target.closest && e.target.closest(".ab-anat");
    if (!box) return;
    const k = e.type === "mouseout" || e.type === "focusout" ? null : (e.target.closest("[data-k], [data-part]") || {}).dataset;
    const n = k ? (k.k || k.part) : null;
    if (n) box.dataset.hl = n; else delete box.dataset.hl;
  }
  for (const ev of ["mouseover", "mouseout", "focusin", "focusout"]) $("about-content").addEventListener(ev, abHighlight);

