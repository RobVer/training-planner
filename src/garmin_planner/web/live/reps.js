    // ---------------------------------------------------------------- planned vs. done per interval (side panel)
    const repsCache = new Map();  // "<key>|<activity id>" -> result
    const VERDICT = { on: ["ok", "✓", "On target"], fast: ["warn", "▲", "Too fast"], slow: ["warn", "▼", "Too slow"],
      over: ["warn", "▲", "Above"], under: ["warn", "▼", "Below"] };
    function repsHtml(r) {
      if (!r.reps.length) return r.note ? `<div class="reps"><h3>Intervals</h3><p class="fine">${esc(r.note)}</p></div>` : "";
      const judged = r.reps.filter(x => x.verdict), hit = judged.filter(x => x.verdict === "on").length;
      const rows = r.reps.map(x => {
        const v = VERDICT[x.verdict];
        const byDistance = /\d\s*k?m$/i.test(x.amount);
        const extra = [byDistance ? mmss(x.duration_s) : x.distance_m ? `${(x.distance_m / 1000).toFixed(2)} km` : "",
          x.actual && !x.actual.includes("/km") && x.pace_s_km ? `${mmss(x.pace_s_km)} /km` : "",
          x.hr ? `${x.hr} bpm` : ""].filter(Boolean).join(" · ");
        return `<tr><td class="n">${x.n}</td><td class="t">${esc(x.amount)}<small>${esc(x.target || "no target")}</small></td>
          <td class="a">${esc(x.actual || "–")}${extra ? `<small>${esc(extra)}</small>` : ""}</td>
          <td>${v ? `<span class="rv ${v[0]}"><span aria-hidden="true">${v[1]}</span>${v[2]}</span>` : ""}</td></tr>`;
      }).join("");
      return `<div class="reps"><h3>Intervals: planned vs done${judged.length ? `<span>${hit} of ${judged.length} on target</span>` : ""}</h3>
        <table><thead><tr><th></th><th>Planned</th><th>Done</th><th></th></tr></thead><tbody>${rows}</tbody></table>
        ${r.note ? `<p class="fine">${esc(r.note)}</p>` : ""}</div>`;
    }
    cfg.sheetRendered = async (s) => {
      const box = $("sheet-reps");
      if (!box || !linked || !s.profile.some(g => g.type === "interval")) return;
      const aid = Object.keys(linked).find(a => linked[a] === s.key);
      if (!aid) return;
      const ck = `${s.key}|${aid}`;
      if (repsCache.has(ck)) { box.innerHTML = repsHtml(repsCache.get(ck)); return; }
      box.innerHTML = `<p class="fine" style="margin:0">Reading the laps from Garmin…</p>`;
      try {
        const r = await api("/api/intervals", { plan: cfg.plan, key: s.key, activity_id: aid });
        repsCache.set(ck, r);
        if ($("sheet-reps") === box) box.innerHTML = repsHtml(r);
      } catch (e) { if ($("sheet-reps") === box) box.innerHTML = `<p class="msg err" style="margin:0">${esc(e.message)}</p>`; }
    };
    cfg._repsHtml = repsHtml;  // used by the in-browser check

    $("gp-print").onclick = () => { history.replaceState(null, "", "#plan"); view.showView("plan"); window.print(); };

