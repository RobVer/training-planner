    // ---------------------------------------------------------------- Progress tab
    // Two sections. Fitness: one timeline, the plan's phases on top and lanes that share its date axis (fitness and
    // fatigue, form); a day-line runs through both, hovering or the arrow keys move it, and each lane's right column
    // reads out that day. Strength: squat, bench press and deadlift side by side on their own date axis. Data: /api/fitness (Garmin's load for days done, an estimate
    // for the plan ahead; fitness.py) and /api/strength (planned and logged sets; strength.py).
    $("tabs").insertAdjacentHTML("beforeend", `<a href="#progress" data-view="progress">Progress</a>`);

    let fit = null, fitErr = null, lifts = null, liftsErr = null, pgLoaded = false, pgSel = null;
    // Form zones, per week (TrainingPeaks' daily zones x 7).
    const PG_ZONES = [
      { lo: 175, hi: Infinity, name: "Very fresh", says: "rested, but fitness starts to slip", you: "very fresh" },
      { lo: 35, hi: 175, name: "Fresh", says: "ready to race", you: "fresh" },
      { lo: -70, hi: 35, name: "Neutral", says: "neither building nor resting", you: "in balance" },
      { lo: -210, hi: -70, name: "Building", says: "the load that builds fitness", you: "building" },
      { lo: -Infinity, hi: -210, name: "Overreaching", says: "more load than you can absorb for long", you: "overreaching" },
    ];
    const pgZone = (v) => PG_ZONES.find(z => v >= z.lo && v < z.hi) || PG_ZONES[2];
    const PG_PAST_DAYS = 56;  // shown before today (fitness.SHOW_PAST_DAYS)
    const pgFmt = (iso, o) => view.parse(iso).toLocaleDateString(navigator.language || "en", { timeZone: "UTC", ...o });
    const pgShort = (iso) => pgFmt(iso, { day: "numeric", month: "short" });
    const pgDay = (iso) => pgFmt(iso, { weekday: "short", day: "numeric", month: "short" });
    const pgSigned = (v) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(Math.round(v));
    const pgIso = (dt) => dt.toISOString().slice(0, 10);
    const pgAdd = (iso, n) => pgIso(new Date(view.parse(iso).getTime() + n * 864e5));
    const pgDiff = (a, b) => Math.round((view.parse(b) - view.parse(a)) / 864e5);
    function pgNice(v) {  // 1, 2, 2.5 or 5 x a power of ten, at least v
      const p = 10 ** Math.floor(Math.log10(Math.max(v, 1e-9))), f = v / p;
      return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
    }
    function setsText(sets) {
      const groups = [];
      for (const s of sets) {
        const g = groups[groups.length - 1];
        if (g && g.reps === s.reps && g.kg === s.kg) g.n++; else groups.push({ ...s, n: 1 });
      }
      return groups.map(g => `${g.n} × ${g.reps}${g.kg ? ` @ ${g.kg} kg` : ""}`).join(", ");
    }

    // ---- the shared date axis: 8 weeks back to the end of the plan (at least two weeks ahead)
    function pgDomain() {
      const today = (fit && fit.today) || (lifts && lifts.today) || todayIso();
      const from = pgAdd(today, -PG_PAST_DAYS);
      const to = [view.PLAN.end, pgAdd(today, 14)].sort()[1];
      return { today, from, to, n: pgDiff(from, to) + 1 };
    }
    const pgX = (D, iso) => pgDiff(D.from, iso) / (D.n - 1);  // 0..1 across the plot

    // The plan's weeks, as the calendar counts them (week 1 holds the start date), with their labels.
    function pgPhases(D) {
      const P = view.PLAN, ws = Number(view.prefs.week), start = P.start;
      const first = pgAdd(start, -((view.parse(start).getUTCDay() - ws + 7) % 7));
      const out = [];
      if (D.from < first) out.push({ a: D.from, b: pgAdd(first, -1), label: "Before this plan", before: true });
      for (let w = 1, a = first; a <= P.end && a <= D.to; w++, a = pgAdd(a, 7)) {
        out.push({ a: a < D.from ? D.from : a, b: [pgAdd(a, 6), D.to].sort()[0], w, label: (P.week_labels || {})[String(w)] || `Week ${w}` });
      }
      return out;
    }

    // ---- drawing helpers: the plot is a 1000 x H viewBox stretched to the lane; strokes stay crisp
    const pgPath = (pts) => pts.map(([x, y], i) => `${i ? "L" : "M"}${(x * 1000).toFixed(1)} ${y.toFixed(4)}`).join("");  // y is 0..1
    const pgSvg = (H, inner) => `<svg class="tl-svg" viewBox="0 0 1000 ${H}" preserveAspectRatio="none" aria-hidden="true">${inner}</svg>`;
    const pgLine = (pts, cls, H) => pts.length > 1 ? `<path class="tl-line ${cls}" vector-effect="non-scaling-stroke" d="${pgPath(pts.map(([x, v]) => [x, v * H]))}"/>` : "";
    const pgTick = (frac, text) => `<span class="tl-tick" style="top:${(frac * 100).toFixed(2)}%">${esc(text)}</span>`;

    function fitnessLanes(D) {
      if (fitErr) {
        const msg = fitErr.auth
          ? `Connect Garmin to see your fitness, fatigue and form. <button type="button" class="btn ghost" id="pg-connect">Connect Garmin</button>`
          : `Couldn't read your training history from Garmin: ${esc(fitErr.message)}`;
        return `<div class="tl-row lane wide"><div class="tl-name"><h3>Fitness and form</h3></div><div class="tl-plot tl-empty"><p>${msg}</p></div><div class="tl-read"></div></div>`;
      }
      if (!fit) return `<div class="tl-row lane wide"><div class="tl-name"><h3>Fitness and form</h3></div><div class="tl-plot tl-empty"><p>Reading 8 weeks of training from Garmin…</p></div><div class="tl-read"></div></div>`;
      const days = fit.days.filter(d => d.date >= D.from && d.date <= D.to);
      const ti = days.findIndex(d => d.date === D.today);
      const split = (key, y, cls, H) => pgLine(days.slice(0, ti + 1).map(d => [pgX(D, d.date), y(d[key])]), cls, H)
        + pgLine(days.slice(Math.max(0, ti)).map(d => [pgX(D, d.date), y(d[key])]), `${cls} ahead`, H);
      // fitness and fatigue: one scale (same unit)
      // fitted to the data: a line chart needs no zero baseline, and fitness moves in a narrow band
      const all1 = days.flatMap(d => [d.fitness, d.fatigue]), st = pgNice((Math.max(...all1) - Math.min(...all1)) / 3 || 10);
      const bot = Math.floor(Math.min(...all1) / st) * st, top = Math.ceil(Math.max(...all1) / st) * st;
      const y1 = (v) => 0.04 + 0.92 * (top - v) / (top - bot || 1);
      const grid1 = [...Array(Math.round((top - bot) / st) + 1)].map((_, k) => bot + k * st);
      const lane1 = pgSvg(1, `${grid1.map(v => `<line class="tl-grid" vector-effect="non-scaling-stroke" x1="0" x2="1000" y1="${y1(v)}" y2="${y1(v)}"/>`).join("")}
          ${split("fatigue", y1, "fat", 1)}${split("fitness", y1, "fit", 1)}`);
      // form: its own scale, it goes below zero; the zones shaded where they matter
      const fmin = Math.min(-140, ...days.map(d => d.form)), fmax = Math.max(140, ...days.map(d => d.form));
      const st2 = pgNice((fmax - fmin) / 3), lo2 = Math.floor(fmin / st2) * st2, hi2 = Math.ceil(fmax / st2) * st2;
      const y2 = (v) => (hi2 - v) / (hi2 - lo2);
      const bands = PG_ZONES.filter(z => z.name === "Fresh" || z.name === "Building").map(z => {
        const a = y2(Math.min(hi2, z.hi)), b = y2(Math.max(lo2, z.lo));
        return b > a ? `<rect class="tl-zone" x="0" width="1000" y="${a}" height="${b - a}"/>` : "";
      }).join("");
      const lane2 = pgSvg(1, `${bands}<line class="tl-zero" vector-effect="non-scaling-stroke" x1="0" x2="1000" y1="${y2(0)}" y2="${y2(0)}"/>${split("form", y2, "form", 1)}`);
      const zoneTicks = PG_ZONES.filter(z => z.name === "Fresh" || z.name === "Building").map(z => {
        const a = y2(Math.min(hi2, z.hi)), b = y2(Math.max(lo2, z.lo));
        return b > a ? `<span class="tl-zl" style="top:${((a + b) / 2 * 100).toFixed(2)}%">${z.name}</span>` : "";
      }).join("");
      const left = fit.left_out.map(k => sportMeta(k).label);
      return `<div class="tl-row lane wide" data-lane="fit">
          <div class="tl-name"><h3>Fitness and fatigue</h3>
            <p class="tl-key"><span><i class="k fit"></i>Fitness, 6 weeks</span><span><i class="k fat"></i>Fatigue, 1 week</span></p>
            ${fit.load_source === "estimated" ? `<p class="tl-aside">Your watch doesn't record Garmin's training load, so these are estimates from pace, power and heart rate.</p>` : ""}
            ${left.length ? `<p class="tl-aside">${esc(left.join(" and "))} workouts ahead aren't counted: there are too few in your history to go on.</p>` : ""}</div>
          <div class="tl-plot">${lane1}${grid1.map(v => pgTick(y1(v), v)).join("")}</div>
          <div class="tl-read" id="r-fit"></div></div>
        <div class="tl-row lane" data-lane="form">
          <div class="tl-name"><h3>Form</h3><p class="tl-aside">Fitness minus fatigue. Below zero you are building, above it you are fresh.</p></div>
          <div class="tl-plot">${lane2}${pgTick(y2(hi2), pgSigned(hi2))}${pgTick(y2(0), "0")}${pgTick(y2(lo2), pgSigned(lo2))}${zoneTicks}</div>
          <div class="tl-read" id="r-form"></div></div>`;
    }

    // ---- strength: the lifts you track side by side (squat, bench press and deadlift unless you choose others), on
    // their own shared date axis (gym sessions only). The choice is kept in this browser; a slot of the default three
    // without sessions is {slot, lift: null, points: []}.
    const PG_LIFTS_KEY = "gp-lifts", PG_MAX_LIFTS = 6;
    let pgLiftsMem = null;  // this visit's choice, for when the browser keeps no storage
    function pgPicked() {
      try { const v = JSON.parse(localStorage.getItem(PG_LIFTS_KEY) || "null"); if (Array.isArray(v)) return v; } catch { /* no storage */ }
      return pgLiftsMem;
    }
    function pgSavePicked(list) {
      pgLiftsMem = list;
      try { if (list) localStorage.setItem(PG_LIFTS_KEY, JSON.stringify(list)); else localStorage.removeItem(PG_LIFTS_KEY); } catch { /* this visit only */ }
    }
    const pgChoosable = () => ((lifts && lifts.all) || []).filter(l => l.unit === "kg");  // a weight to chart
    function pgChosen() {
      if (!lifts || liftsErr) return [];
      const by = new Map(pgChoosable().map(l => [l.lift, l]));
      const slotOf = (name) => (lifts.lifts.find(s => s.variants.some(v => v.lift === name)) || {}).slot || name;
      const picked = (pgPicked() || []).filter(n => by.has(n)).slice(0, PG_MAX_LIFTS);
      if (picked.length) return picked.map(n => ({ ...by.get(n), slot: slotOf(n) }));
      return lifts.lifts.map(s => s.variants[0] ? { ...s.variants[0], slot: s.slot } : { slot: s.slot, lift: null, points: [] });
    }
    // The chooser: every lift with a weight in your plans or watch logs, the tracked ones first.
    function pickHtml() {
      const shown = pgChosen().filter(l => l.lift).map(l => l.lift);
      const rest = pgChoosable().map(l => l.lift).filter(n => !shown.includes(n));
      const count = (n) => (pgChoosable().find(l => l.lift === n) || { points: [] }).points.length;
      const full = shown.length >= PG_MAX_LIFTS;
      return `<div class="pp-info ps-pick" id="pp-info-pick" role="dialog" aria-label="Choose the lifts to track" hidden>
          <button type="button" class="pp-x" data-info-close aria-label="Close">×</button>
          <p class="ps-pick-h">Track up to ${PG_MAX_LIFTS} lifts. These are the ones with a weight in your plans or on your watch.</p>
          <ul class="ps-pick-list">${[...shown, ...rest].map(n => `<li><label><input type="checkbox" value="${esc(n)}"${shown.includes(n) ? " checked" : full ? " disabled" : ""}>
            <span>${esc(n)}</span><span class="fine">${count(n)} session${count(n) === 1 ? "" : "s"}</span></label></li>`).join("")}</ul>
          ${pgPicked() ? `<p class="ps-pick-reset"><button type="button" class="linkbtn" id="ps-reset">Back to squat, bench and deadlift</button></p>` : ""}
        </div>`;
    }
    function liftDomain(list) {
      const today = (lifts && lifts.today) || todayIso();
      const dates = list.flatMap(l => l.points.map(p => p.date)).concat(today).sort();
      const from = dates[0], to = dates[dates.length - 1] === from ? pgAdd(from, 7) : dates[dates.length - 1];
      return { today, from, to, n: pgDiff(from, to) + 1 };
    }
    function liftHtml(l, L, li) {
      const sub = l.lift && l.lift.toLowerCase() !== l.slot.toLowerCase() ? `<p class="ps-sub">${esc(l.lift)}</p>` : "";
      if (!l.points.length) return `<article class="ps-lift"><h3>${esc(l.slot)}</h3>${sub}<p class="ps-none">Not in your plans yet, and none logged on your watch.</p></article>`;
      const pts = l.points;
      const vals = pts.flatMap(p => [p.top_kg, p.est_max]).filter(v => v != null);
      const lo = Math.floor(Math.min(...vals) / 5) * 5, hi = Math.max(lo + 10, Math.ceil(Math.max(...vals) / 5) * 5);  // plate-sized steps
      const y = (v) => 0.08 + 0.84 * (hi - v) / (hi - lo || 1);
      // solid between two logged workouts, dashed wherever a planned one is involved
      const lines = (key, cls) => {
        const p2 = pts.filter(p => p[key] != null);
        return p2.slice(1).map((b, k) => pgLine([[pgX(L, p2[k].date), y(p2[k][key])], [pgX(L, b.date), y(b[key])]],
          `${cls}${p2[k].source === "logged" && b.source === "logged" ? "" : " ahead"}`, 1)).join("");
      };
      const dots = (key, cls) => pts.map((p, i) => p[key] == null ? "" :
        `<i class="tl-dot ${cls} ${p.source}" data-i="${i}" style="left:${(pgX(L, p.date) * 100).toFixed(2)}%;top:${(y(p[key]) * 100).toFixed(2)}%"></i>`).join("");
      const withMax = pts.filter(p => p.est_max);
      const start = [...withMax].reverse().find(p => p.date <= L.today) || withMax[0], last = withMax[withMax.length - 1];
      const gain = start && last && last !== start ? last.est_max - start.est_max : 0;
      const head = start ? `<p class="ps-big"><b>${start.est_max}${last !== start ? ` → ${last.est_max}` : ""} kg</b></p>
          <p class="ps-cap">Estimated max ${start.date <= L.today ? "now" : `from ${esc(pgShort(start.date))}`}${last !== start ? `, by ${esc(pgShort(last.date))}${gain ? ` (${pgSigned(gain)} kg)` : ""}` : ""}</p>` : "";
      return `<article class="ps-lift" data-li="${li}">
          <h3>${esc(l.slot)}</h3>${sub}${head}
          <div class="ps-plot" tabindex="0" role="group" aria-label="${esc(l.slot)}: ${pts.length} sessions. Left and right arrow keys step through them.">
            ${pgSvg(1, lines("est_max", "max") + lines("top_kg", "top"))}${dots("est_max", "max")}${dots("top_kg", "top")}
            ${pgTick(y(hi), `${hi}`)}${pgTick(y(lo), `${lo} kg`)}
            ${L.today >= L.from && L.today <= L.to ? `<i class="tl-now" style="left:${(pgX(L, L.today) * 100).toFixed(2)}%" aria-hidden="true"></i>` : ""}
            ${view.PLAN.goal && view.PLAN.goal.date >= L.from && view.PLAN.goal.date <= L.to ? `<i class="tl-goal" style="left:${(pgX(L, view.PLAN.goal.date) * 100).toFixed(2)}%" aria-hidden="true"></i>` : ""}
            <i class="tl-cur" aria-hidden="true" hidden></i>
            <span class="ps-val max" aria-hidden="true" hidden></span><span class="ps-val top" aria-hidden="true" hidden></span>
          </div>
          <div class="ps-axis"><span>${esc(pgShort(L.from))}</span><span>${esc(pgShort(L.to))}</span></div>
          <p class="ps-read" id="ps-r-${li}" aria-live="polite"></p>
        </article>`;
    }
    // The readout under a lift: one session (the next one by default), and what it says about the max.
    function liftSelect(card, l, L, i) {
      const p = l.points[i];
      card.dataset.sel = i;
      card.querySelectorAll(".tl-dot.on").forEach(d => d.classList.remove("on"));
      card.querySelectorAll(`.tl-dot[data-i="${i}"]`).forEach(d => d.classList.add("on"));
      const cur = card.querySelector(".tl-cur");
      cur.style.left = `${(pgX(L, p.date) * 100).toFixed(2)}%`; cur.hidden = false;
      // the session's numbers on the chart, beside their dots: estimated max above (it is always the higher one), top set below
      const x = pgX(L, p.date), side = x > 0.82 ? "end" : x < 0.12 ? "start" : "mid";
      for (const [cls, text] of [["max", p.est_max != null ? `${p.est_max}` : ""], ["top", p.top_kg != null ? `${p.top_kg} × ${p.top_reps}` : ""]]) {
        const v = card.querySelector(`.ps-val.${cls}`), dot = card.querySelector(`.tl-dot.${cls}[data-i="${i}"]`);
        v.hidden = !text || !dot;
        if (v.hidden) continue;
        // estimated max above its dot and top set below, unless that would leave the plot: then the other side
        const yy = parseFloat(dot.style.top) / 100;
        v.textContent = text; v.dataset.side = side;
        v.dataset.v = cls === "max" ? (yy > 0.2 ? "above" : "below") : (yy < 0.75 ? "below" : "above");
        v.style.left = dot.style.left; v.style.top = dot.style.top;
      }
      const when = p.date === L.today ? "Today" : pgDay(p.date);
      card.querySelector(".ps-read").innerHTML = `<b>${esc(when)}</b>, ${p.source === "logged" ? "logged" : "planned"}: ${esc(setsText(p.sets))}
        <span class="ps-read-m"><i class="k max"></i>Estimated max ${p.est_max ?? "–"} kg${p.e1rm != null && p.est_max > p.e1rm ? `; this lighter session implies ${p.e1rm} kg` : ""}</span>`;
    }
    function strengthHtml() {
      if (liftsErr) return `<section class="ps"><h2 class="pp-h">Strength</h2><p class="ps-none">${esc(liftsErr.message)}</p></section>`;
      if (!lifts) return "";
      const list = pgChosen(), L = liftDomain(list);
      return `<section class="ps" aria-labelledby="ps-h">
          <div class="pp-hrow"><div class="pp-ht"><h2 class="pp-h" id="ps-h">Strength</h2>${infoBtn("str", "the estimated maxes")}${strengthInfo()}
              <button type="button" class="linkbtn ps-choose" data-info="pick" aria-expanded="false" aria-controls="pp-info-pick">Choose lifts</button>${pickHtml()}</div>
            <p class="tl-key"><span><i class="k top"></i>Top set</span><span><i class="k max"></i>Estimated max</span><span><i class="k dot"></i>Hollow: planned, filled: logged</span></p></div>
          <div class="ps-grid">${list.map((l, li) => liftHtml(l, L, li)).join("")}</div>
          ${liftTable()}
        </section>`;
    }
    function wireStrength() {
      if (!lifts || liftsErr) return;
      // ticking a lift redraws the cards at once; the chooser stays open, with focus where it was
      const pick = $("pp-info-pick");
      pick?.addEventListener("change", (e) => {
        const box = e.target.closest("input[type=checkbox]");
        if (!box) return;
        const now = pgChosen().filter(l => l.lift).map(l => l.lift);
        const next = box.checked ? [...now.filter(n => n !== box.value), box.value] : now.filter(n => n !== box.value);
        pgSavePicked(next.length ? next.slice(0, PG_MAX_LIFTS) : null);
        renderProgressTab();
        document.querySelector(`#pp-info-pick input[value="${CSS.escape(box.value)}"]`)?.focus();
      });
      $("ps-reset")?.addEventListener("click", () => { pgSavePicked(null); renderProgressTab(); document.querySelector("#pp-info-pick input")?.focus(); });
      const chosen = pgChosen(), L = liftDomain(chosen);
      document.querySelectorAll(".ps-lift[data-li]").forEach(card => {
        const l = chosen[Number(card.dataset.li)], plot = card.querySelector(".ps-plot");
        const nextI = Math.max(0, l.points.findIndex(p => p.date >= L.today));
        const home = () => liftSelect(card, l, L, nextI === -1 ? l.points.length - 1 : nextI);
        home();
        plot.addEventListener("pointermove", (e) => {
          const r = plot.getBoundingClientRect(), f = (e.clientX - r.left) / r.width;
          let best = 0;
          l.points.forEach((p, i) => { if (Math.abs(pgX(L, p.date) - f) < Math.abs(pgX(L, l.points[best].date) - f)) best = i; });
          if (String(best) !== card.dataset.sel) liftSelect(card, l, L, best);
        });
        plot.addEventListener("pointerleave", home);
        plot.addEventListener("keydown", (e) => {
          const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key], cur = Number(card.dataset.sel);
          if (step) liftSelect(card, l, L, Math.max(0, Math.min(l.points.length - 1, cur + step)));
          else if (e.key === "Home") liftSelect(card, l, L, 0);
          else if (e.key === "End") liftSelect(card, l, L, l.points.length - 1);
          else if (e.key === "Escape") home();
          else return;
          e.preventDefault();
        });
      });
    }

    // ---- the readouts for the selected day
    function readFitness(D, iso) {
      if (!fit || fitErr) return;
      const d = fit.days.find(x => x.date === iso);
      const rf = $("r-fit"), rm = $("r-form");
      if (!d || !rf) return;
      const ahead = iso > D.today, planned = fit.sessions.filter(s => s.date === iso);
      const load = ahead ? (d.planned ? `${d.planned} planned` : "nothing planned") : iso === D.today && d.planned ? `${d.done} done, ${d.planned} planned` : d.done ? `${d.done}` : "rest day";
      rf.innerHTML = `<p class="rd-v"><i class="k fit"></i><b>${d.fitness}</b> fitness</p><p class="rd-v"><i class="k fat"></i><b>${d.fatigue}</b> fatigue</p>
        <p class="rd-s">Load that day: ${esc(load)}${planned.map(s => `<br>${esc(s.title)}${s.load == null ? " (not counted)" : `, ${s.load}`}`).join("")}</p>`;
      const z = pgZone(d.form);
      rm.innerHTML = `<p class="rd-v"><b>${pgSigned(d.form)}</b> ${esc(z.name.toLowerCase())}</p><p class="rd-s">${esc(z.says[0].toUpperCase() + z.says.slice(1))}</p>`;
    }
    function pgSelect(iso, announce) {
      const D = pgDomain();
      pgSel = iso < D.from ? D.from : iso > D.to ? D.to : iso;
      const x = (pgX(D, pgSel) * 100).toFixed(3) + "%";
      document.querySelectorAll("#tl .tl-cur").forEach(c => { c.style.left = x; c.hidden = pgSel === D.today; });
      const ph = pgPhases(D).find(p => pgSel >= p.a && pgSel <= p.b);
      const chip = $("tl-date");
      if (chip) chip.innerHTML = `<b>${pgSel === D.today ? "Today" : esc(pgDay(pgSel))}${view.PLAN.goal && view.PLAN.goal.date === pgSel ? `: ${esc(view.PLAN.goal.name)}` : ""}</b>${ph && !ph.before ? `<span>Week ${ph.w}${ph.label !== `Week ${ph.w}` ? `, ${esc(ph.label)}` : ""}</span>` : ph ? `<span>${esc(ph.label)}</span>` : ""}`;
      readFitness(D, pgSel);
      if (announce) {
        const d = fit && fit.days.find(x => x.date === pgSel);
        $("tl-say").textContent = `${pgDay(pgSel)}${d ? `: fitness ${d.fitness}, fatigue ${d.fatigue}, form ${pgSigned(d.form)}` : ""}`;
      }
    }

    // ---- the opening sentence: where you are, and where the plan takes you
    function pgLede(D) {
      const goal = view.PLAN.goal && view.PLAN.goal.date > D.today ? view.PLAN.goal : null;
      const endIso = goal ? goal.date : view.PLAN.end, parts = [];
      const t = fit && fit.days.find(d => d.date === D.today), e = fit && fit.days.find(d => d.date === endIso);
      if (t && e) parts.push(goal
        ? `Today you're ${pgZone(t.form).you}, with fitness at ${t.fitness}. For the ${goal.name} on ${pgDay(endIso)} this plan has you ${pgZone(e.form).you} (form ${pgSigned(e.form)}), with fitness at ${e.fitness}`
        : `Today you're ${pgZone(t.form).you}, with fitness at ${t.fitness}. By ${pgDay(endIso)} this plan takes it to ${e.fitness}`);
      const maxes = pgChosen().filter(l => l.points.some(p => p.est_max)).map(l => {
        const best = [...l.points].reverse().find(p => p.est_max && p.date <= endIso);
        const main = /^Barbell (Back Squat|Bench Press|Deadlift)$/.test(l.lift);
        const name = l.lift.replace(/^Barbell /, "").toLowerCase().replace("romanian", "Romanian");
        return best ? `${best.est_max} kg ${main ? l.slot.toLowerCase() : name}` : null;
      }).filter(Boolean);
      const list = maxes.length > 1 ? `${maxes.slice(0, -1).join(", ")} and ${maxes[maxes.length - 1]}` : maxes[0];
      if (parts.length && list) return `${parts[0]}, and your estimated maxes to ${list}.`;
      if (parts.length) return `${parts[0]}.`;
      if (list) return `By ${pgDay(endIso)} this plan takes your estimated maxes to ${list}.`;
      return "Reading your training…";
    }

    // ---- the explanations: behind an "i" button next to each section title; the tables under each section
    let pgInfo = null;  // the open explanation ("fit" or "str"), kept across re-renders
    const infoBtn = (id, what) => `<button type="button" class="pp-i" data-info="${id}" aria-expanded="false" aria-controls="pp-info-${id}"
        aria-label="How ${what} are worked out"><span aria-hidden="true">i</span></button>`;
    function fitnessInfo() {
      const th = (fit && fit.thresholds) || {}, src = fit ? fit.load_source : "garmin";
      return `<div class="pp-info" id="pp-info-fit" role="dialog" aria-label="How fitness, fatigue and form are worked out" hidden>
          <button type="button" class="pp-x" data-info-close aria-label="Close">×</button>
          <p>Solid lines are what you did; dashed lines are your plan. ${src === "estimated"
            ? "Your watch doesn't record Garmin's training load, so every workout, done or planned, gets the same estimate: its time, and how hard it was (or is planned to be) against your thresholds"
            : "Days done use the training load Garmin gave each activity. Planned workouts get an estimate from their steps: time, and how hard each target is against your thresholds"}
            (FTP ${th.ftp_w ?? "–"} W, threshold pace ${th.threshold_pace_s ? mmss(th.threshold_pace_s) + " /km" : "–"}, threshold heart rate
            ${th.threshold_hr ?? "–"} bpm)${src === "estimated" ? ", from average pace, power or heart rate for the days done." : ", scaled so the same sum over your own past runs and rides matches what Garmin gave them."}
            ${src === "mixed" ? ` ${fit.estimated_activities} ${fit.estimated_activities === 1 ? "activity had" : "activities had"} no Garmin load and ${fit.estimated_activities === 1 ? "is" : "are"} estimated the same way.` : ""}</p>
          <p>Fitness is your average load over 6 weeks, fatigue over 1 week, both per week${src === "estimated" ? ", on roughly Garmin's scale" : " so they match Garmin's chronic and acute load"}.
            Form is yesterday's fitness minus yesterday's fatigue: how fresh you start the day.</p>
        </div>`;
    }
    function strengthInfo() {
      const g = (lifts && lifts.garmin) || {};
      const gymNote = !g.ok ? (g.signed_in === false ? "Garmin isn't connected, so these are the weights from your plans." : "Your logged sets couldn't be read from Garmin, so these are the weights from your plans.")
        : !g.strength_activities ? "None of your gym sessions in the last 6 months were recorded on your watch, so these are the weights from your plans. Record gym workouts on the watch and the sets you actually did replace the planned ones." : "";
      return `<div class="pp-info" id="pp-info-str" role="dialog" aria-label="How the estimated max is worked out" hidden>
          <button type="button" class="pp-x" data-info-close aria-label="Close">×</button>
          <p>Each session's heaviest set implies a one-rep max: weight × (1 + reps / 30). The estimated max is the best of those
            over the last 6 weeks, so a deload or taper week doesn't lower it; a drop that lasts longer does. Sets above 12 reps are left out.</p>
          ${gymNote ? `<p>${esc(gymNote)}</p>` : ""}
          <p>Squat, bench press and deadlift are shown unless you choose others with Choose lifts (up to 6). When you train
            a variant instead (front squat, trap-bar or Romanian deadlift, ...), it stands in and keeps its own max.</p>
        </div>`;
    }
    function fitnessTable(D) {
      if (!fit) return "";
      const rows = fit.days.filter(d => d.date >= D.from && (pgDiff(D.from, d.date) % 7 === 0 || d.date === D.today)).map(d =>
        `<tr><td>${esc(pgDay(d.date))}${d.date === D.today ? " (today)" : d.date > D.today ? " (planned)" : ""}</td><td>${d.fitness}</td><td>${d.fatigue}</td><td>${pgSigned(d.form)} ${esc(pgZone(d.form).name.toLowerCase())}</td></tr>`).join("");
      return `<details class="pp-table"><summary>Show as a table</summary><table><thead><tr><th>Day</th><th>Fitness</th><th>Fatigue</th><th>Form</th></tr></thead><tbody>${rows}</tbody></table></details>`;
    }
    function liftTable() {
      const rows = pgChosen().flatMap(l => l.points.map(p =>
        `<tr><td>${esc(l.slot)}</td><td>${esc(pgDay(p.date))}</td><td>${p.source}</td><td>${esc(setsText(p.sets))}</td><td>${p.e1rm ?? "–"}</td><td>${p.est_max ?? "–"}</td></tr>`)).join("");
      return rows ? `<details class="pp-table"><summary>Show as a table</summary><table><thead><tr><th>Lift</th><th>Day</th><th></th><th>Sets</th><th>Implies (kg)</th><th>Estimated max (kg)</th></tr></thead><tbody>${rows}</tbody></table></details>` : "";
    }
    function infoToggle(id, focusBack) {
      document.querySelectorAll("#progress-content [data-info]").forEach(b => {
        const on = b.dataset.info === id;
        b.setAttribute("aria-expanded", String(on));
        const panel = $(`pp-info-${b.dataset.info}`);
        if (panel) panel.hidden = !on;
        if (!on && focusBack && b.dataset.info === pgInfo) b.focus();
      });
      pgInfo = id;
    }
    // one set of document listeners: a click outside an open explanation or Escape closes it
    document.addEventListener("click", (e) => {
      const b = e.target.closest("#progress-content [data-info]");
      if (b) { infoToggle(pgInfo === b.dataset.info ? null : b.dataset.info); return; }
      if (e.target.closest("[data-info-close]")) { infoToggle(null, true); return; }
      if (pgInfo && !e.target.closest(".pp-info")) infoToggle(null);
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && pgInfo) { e.preventDefault(); infoToggle(null, true); } });

    // ---- the tab
    function renderProgressTab() {
      const box = $("progress-content"), D = pgDomain();
      const x = (iso) => (pgX(D, iso) * 100).toFixed(3) + "%";
      const phases = pgPhases(D).map(p => `<span class="tl-ph${p.before ? " before" : ""}${D.today >= p.a && D.today <= p.b ? " now" : ""}"
          style="left:${x(p.a)};width:calc(${((pgDiff(p.a, p.b) + 1) / (D.n - 1) * 100).toFixed(3)}% - 2px)" title="${esc(p.label)}"><span class="ph-l">${esc(p.label.replace(/\s*\(.*\)\s*$/, ""))}</span>${p.before ? "" : `<span class="ph-n" aria-hidden="true">${p.w}</span>`}</span>`).join("");
      const months = [];
      for (let d = D.from; d <= D.to; d = pgAdd(d, 1)) if (d.endsWith("-01")) months.push(`<span style="left:${x(d)}">${esc(pgFmt(d, { month: "short" }))}</span>`);
      const lanes = fitnessLanes(D);
      box.innerHTML = `<div class="pp">
          <div class="pp-head"><p class="pp-lede">${esc(pgLede(D))}</p>
            <button type="button" class="btn ghost" id="pg-refresh">Refresh</button></div>
          <div class="pp-hrow"><div class="pp-ht"><h2 class="pp-h">Fitness</h2>${infoBtn("fit", "fitness, fatigue and form")}${fitnessInfo()}</div></div>
          <div class="tl" id="tl" tabindex="0" role="group" aria-roledescription="timeline"
              aria-label="Your training from ${esc(pgDay(D.from))} to ${esc(pgDay(D.to))}. Left and right arrow keys move the day; page up and page down move a week.">
            <div class="tl-row tl-top"><div class="tl-name"></div><div class="tl-plot tl-phases">${phases}</div><div class="tl-read tl-date" id="tl-date"></div></div>
            ${lanes}
            <div class="tl-row tl-axis"><div class="tl-name"></div><div class="tl-plot">${months.join("")}</div><div class="tl-read"></div></div>
          </div>
          <p class="sr-only" id="tl-say" aria-live="polite"></p>
          ${fitnessTable(D)}
          ${strengthHtml()}
        </div>`;
      infoToggle(pgInfo);  // keep an open explanation open
      // the today line and the selected-day line, in every plot
      const goal = view.PLAN.goal && view.PLAN.goal.date >= D.from && view.PLAN.goal.date <= D.to ? view.PLAN.goal : null;
      box.querySelectorAll("#tl .tl-plot:not(.tl-empty)").forEach(p => p.insertAdjacentHTML("beforeend",
        `<i class="tl-now" style="left:${x(D.today)}" aria-hidden="true"></i><i class="tl-cur" aria-hidden="true" hidden></i>`
        + (goal ? `<i class="tl-goal" style="left:${x(goal.date)}" aria-hidden="true"></i>` : "")));
      if (goal) box.querySelector(".tl-phases").insertAdjacentHTML("beforeend",
        `<span class="tl-goal-flag" style="left:${x(goal.date)}" title="${esc(goal.name)}, ${esc(pgDay(goal.date))}">${esc(goal.name)}</span>`);
      pgSelect(pgSel || D.today);
      wireTimeline(D);
      wireStrength();
      const c = $("pg-connect"); if (c) c.onclick = connectHelp;
      $("pg-refresh").onclick = () => loadProgressTab(true);
    }
    function wireTimeline(D) {
      const tl = $("tl");
      const plot = () => tl.querySelector(".tl-phases").getBoundingClientRect();
      tl.addEventListener("pointermove", (e) => {
        const r = plot();
        if (e.clientX < r.left - 4 || e.clientX > r.right + 4) return;
        pgSelect(pgAdd(D.from, Math.round(Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * (D.n - 1))));
      });
      tl.addEventListener("pointerleave", () => pgSelect(D.today));
      tl.addEventListener("keydown", (e) => {
        const step = { ArrowLeft: -1, ArrowRight: 1, PageUp: -7, PageDown: 7 }[e.key];
        if (step) pgSelect(pgAdd(pgSel, step), true);
        else if (e.key === "Home") pgSelect(D.from, true);
        else if (e.key === "End") pgSelect(D.to, true);
        else if (e.key === "Escape") pgSelect(D.today, true);
        else return;
        e.preventDefault();
      });
    }
    async function loadProgressTab(refresh) {
      pgLoaded = true;
      if (refresh) { const b = $("pg-refresh"); if (b) { b.disabled = true; b.textContent = "Refreshing…"; } }
      const body = { plan: cfg.plan, refresh: !!refresh };
      // each part shows as soon as it arrives (strength comes from the plan files, fitness waits on Garmin)
      await Promise.all([
        api("/api/fitness", body).then(r => { fit = r; fitErr = null; }, e => { if (e.auth) failed(e); fitErr = e; fit = null; }).then(renderProgressTab),
        api("/api/strength", body).then(r => { lifts = r; liftsErr = null; }, e => { liftsErr = e; lifts = null; }).then(renderProgressTab),
      ]);
    }
    window.addEventListener("gp:view", (e) => { if (e.detail === "progress" && !pgLoaded) { renderProgressTab(); loadProgressTab(false); } });
    for (const id of ["pref-week"]) $(id).addEventListener("change", () => { if (pgLoaded) renderProgressTab(); });
    if (location.hash === "#progress") view.showView("progress");  // after the listener above, so the tab loads
