    // ---------------------------------------------------------------- Activities tab: last 8 weeks + last 4 weeks
    // From the history read with the Today numbers (today.js): training time per week, by sport, and 4-week totals.
    const trendDay = (d) => d.toLocaleDateString(navigator.language || "en", { timeZone: "UTC", day: "numeric", month: "short" });
    const actSeconds = (x) => x.duration_s ?? x.duration_min * 60;

    // The 8 weeks up to this one (following the "week starts on" setting), each with its activities and
    // per-sport totals: by[sport] = {s: seconds, m: metres, n: count}.
    function weekBuckets(list, today) {
      const t = view.parse(today), ws = Number(view.prefs.week);
      const cur = addDays(t, -((t.getUTCDay() - ws + 7) % 7));
      const weeks = [...Array(8)].map((_, i) => ({ start: addDays(cur, -7 * (7 - i)) }));
      for (const wk of weeks) {
        const a = isoDay(wk.start), b = isoDay(addDays(wk.start, 6));
        wk.acts = list.filter(x => (x.date || "").slice(0, 10) >= a && (x.date || "").slice(0, 10) <= b);
        wk.by = {};
        for (const x of wk.acts) { const o = (wk.by[x.sport] ||= { s: 0, m: 0, n: 0 }); o.s += actSeconds(x); o.m += x.distance_m || 0; o.n++; }
        wk.total = Object.values(wk.by).reduce((z, o) => z + o.s, 0);
      }
      return weeks;
    }
    // Stacked bars per week (one colour per sport, in a fixed order so colours never shift), a legend,
    // a tooltip per week and the same numbers as a table.
    function trendChartHtml(weeks, list) {
      const order = Object.keys(ALL);  // the order Garmin sports are listed in
      const sports = [...new Set(list.map(x => x.sport))].sort((a, b) => order.indexOf(a) - order.indexOf(b));
      const maxS = Math.max(3600, ...weeks.map(w => w.total));
      const stepH = maxS > 10 * 3600 ? 4 : maxS > 5 * 3600 ? 2 : 1, top = Math.ceil(maxS / 3600 / stepH) * stepH;
      const ticks = [...Array(top / stepH + 1)].map((_, i) => i * stepH);
      const legend = sports.length > 1 ? `<ul class="tr-legend">${sports.map(k => `<li><i style="background:var(--${sportMeta(k).color})"></i>${esc(sportMeta(k).label)}</li>`).join("")}</ul>` : "";
      const cols = weeks.map((wk, i) => {
        const now = i === 7;
        const segs = sports.filter(k => wk.by[k]).map(k => `<i style="height:${(wk.by[k].s / (top * 3600) * 100).toFixed(2)}%;background:var(--${sportMeta(k).color})"></i>`).join("");
        const tip = `<b>Week of ${esc(trendDay(wk.start))}${now ? " (so far)" : ""}</b><span>${wk.acts.length} ${wk.acts.length === 1 ? "activity" : "activities"} · ${hm(wk.total)}</span>`
          + sports.filter(k => wk.by[k]).map(k => `<span><i style="background:var(--${sportMeta(k).color})"></i>${esc(sportMeta(k).label)}: ${hm(wk.by[k].s)}${wk.by[k].m ? ` · ${km(wk.by[k].m)}` : ""}</span>`).join("");
        return `<div class="tr-col${now ? " now" : ""}" tabindex="0" aria-label="Week of ${esc(trendDay(wk.start))}: ${hm(wk.total)}">
          <div class="tr-bar">${segs}</div><span class="tr-x">${now ? "This week" : esc(trendDay(wk.start))}</span><div class="tr-tip" role="tooltip">${tip}</div></div>`;
      }).join("");
      const table = `<details class="tr-table"><summary>Show as a table</summary><table><thead><tr><th>Week of</th>${sports.map(k => `<th>${esc(sportMeta(k).label)}</th>`).join("")}<th>Total</th></tr></thead><tbody>
        ${weeks.map(wk => `<tr><td>${esc(trendDay(wk.start))}</td>${sports.map(k => `<td>${wk.by[k] ? `${hm(wk.by[k].s)}${wk.by[k].m ? ` · ${km(wk.by[k].m)}` : ""}` : "–"}</td>`).join("")}<td>${hm(wk.total)}</td></tr>`).join("")}</tbody></table></details>`;
      const chart = `<div class="tr-chart" style="--top:${top}">
          <div class="tr-grid" aria-hidden="true">${ticks.map(h => `<span style="bottom:${(h / top * 100).toFixed(2)}%">${h} h</span>`).join("")}</div>
          <div class="tr-cols">${cols}</div></div>`;
      return `${legend}${chart}${table}`;
    }
    // 4-week totals (the last four full weeks plus this one would be uneven: use the 28 days up to today)
    function last4WeeksHtml(list, today) {
      const from = isoDay(addDays(view.parse(today), -27));
      const last4 = list.filter(x => (x.date || "").slice(0, 10) >= from);
      const secs = last4.reduce((z, x) => z + actSeconds(x), 0);
      const dist = (k) => last4.filter(x => x.sport === k).reduce((z, x) => z + (x.distance_m || 0), 0);
      const load = last4.reduce((z, x) => z + (x.training_load || 0), 0);
      const easy = last4.filter(x => x.sport === "running" && x.avg_hr && x.aerobic_te != null && x.aerobic_te < 3);
      const easyHr = easy.length ? Math.round(easy.reduce((z, x) => z + x.avg_hr, 0) / easy.length) : null;
      const tot = [
        ["Activities", `${last4.length}`, `${(last4.length / 4).toFixed(1)} a week`],
        ["Time", hm(secs), `${hm(secs / 4)} a week`],
        ...["running", "cycling", "swimming"].filter(k => dist(k)).map(k => [`${sportMeta(k).label} distance`, km(dist(k)), `${km(dist(k) / 4)} a week`]),
        ...(load ? [["Training load", `${Math.round(load)}`, `${Math.round(load / 4)} a week`]] : []),
        ...(easyHr ? [["Easy-run heart rate", `${easyHr} bpm`, `average of ${easy.length} run${easy.length > 1 ? "s" : ""} with training effect under 3`]] : []),
      ];
      return `<dl class="ov-totals">${tot.map(([k, v, s]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd><span>${esc(s)}</span></div>`).join("")}</dl>`;
    }

    function overviewHtml(today) {
      if (ovErr) return `<section class="wk-card"><p class="msg err" style="margin:0">Couldn't read your training history from Garmin: ${esc(ovErr)}</p></section>`;
      if (!overview) return `<section class="wk-card"><p class="fine" style="margin:0">Reading the last 8 weeks from Garmin…</p></section>`;
      const list = overview.activities || [];
      return `<section class="wk-card ov" aria-labelledby="ov-trend">
          <h2 id="ov-trend">Last 8 weeks <span class="fine">training time per week</span></h2>
          ${trendChartHtml(weekBuckets(list, today), list)}
          <h3 class="ov-h3">Last 4 weeks</h3>
          ${last4WeeksHtml(list, today)}
        </section>`;
    }

