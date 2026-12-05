  // ---------------------------------------------------------------- sports + steps
  const sportLabel = (k) => (SPORTS[k] || {}).label || k;
  const sportColor = (k) => `var(--${(SPORTS[k] || {}).color || "other"})`;
  const amount = (s) => s.distance_m ? dist(s.distance_m, s.sport) : dur(s.est);
  const durShort = (x) => { x = Math.round(x); const h = Math.floor(x / 3600), m = Math.round((x % 3600) / 60); return h ? `${h}h${String(m).padStart(2, "0")}` : `${m} min`; };
  const amountShort = (s) => s.distance_m ? dist(s.distance_m, s.sport) : durShort(s.est);  // compact, for calendar cards

  // ---------------------------------------------------------------- sport icons (24x24 line drawings, currentColor)
  const ICONS = {
    run: '<circle cx="15" cy="4.5" r="2"/><path d="M13.5 8 10.5 13.5l3.5 3-1 5"/><path d="M10.5 13.5 8 17H4.5"/><path d="M8 10l4-2.5 3.5 3 3-.5"/>',
    bike: '<circle cx="5.5" cy="16" r="3.5"/><circle cx="18.5" cy="16" r="3.5"/><path d="M5.5 16 9.5 8.5h6l3 7.5"/><path d="M9.5 8.5 12 16H5.5"/><path d="M15.5 8.5V6h2.5"/><path d="M8 6h3"/>',
    swim: '<circle cx="17" cy="6" r="2"/><path d="M4 11 9 8.5l3 3 3.5-1.5"/><path d="M2 15.5c1.7 0 2.3-1.5 4-1.5s2.3 1.5 4 1.5 2.3-1.5 4-1.5 2.3 1.5 4 1.5 2.3-1.5 4-1.5"/><path d="M2 20c1.7 0 2.3-1.5 4-1.5s2.3 1.5 4 1.5 2.3-1.5 4-1.5 2.3 1.5 4 1.5 2.3-1.5 4-1.5"/>',
    dumbbell: '<path d="M6.5 6.5v11"/><path d="M17.5 6.5v11"/><path d="M3.5 9.5v5"/><path d="M20.5 9.5v5"/><path d="M6.5 12h11"/>',
    bolt: '<path d="M13 2.5 5 13.5h6l-1 8 8-11h-6z"/>',
    heart: '<path d="M19.8 6.2a4.4 4.4 0 0 0-6.2 0L12 7.8l-1.6-1.6a4.4 4.4 0 0 0-6.2 6.2L12 20.2l7.8-7.8a4.4 4.4 0 0 0 0-6.2z"/><path d="M4 12.5h3.5l1.5-2.5 2.5 4.5 1.5-2h3"/>',
    flex: '<circle cx="12" cy="4.5" r="2"/><path d="M12 7.5v6"/><path d="M12 9.5 7 7"/><path d="M12 9.5l5-2.5"/><path d="M5 19.5c2.5-1.5 4.5-3 7-6 2.5 3 4.5 4.5 7 6"/><path d="M8 19.5h8"/>',
    stopwatch: '<circle cx="12" cy="13.5" r="7.5"/><path d="M12 10v3.5l2.5 2"/><path d="M10 2.5h4"/><path d="M12 2.5V6"/>',
  };
  function sportIcon(k, size = 16) {
    const meta = (PLAN && ((PLAN.all_sports || {})[k] || (PLAN.sports || {})[k])) || {};
    const paths = ICONS[meta.icon] || ICONS.stopwatch;
    return `<svg class="ico" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${paths}</svg>`;
  }

  const KIND = { warmup: "Warm-up", cooldown: "Cool-down", interval: "Interval", recovery: "Recovery", rest: "Rest" };

  function target(t) {
    if (!t) return "No target";
    switch (t.kind) {
      case "pace": return pace(t.low, t.high);
      case "hr": return `Heart rate ${Math.round(t.low)}–${Math.round(t.high)} bpm`;
      case "hr_zone": return `Heart-rate zone ${t.zone}`;
      case "power": return t.label.replace(/^(\d+)-(\d+)/, "$1–$2");
      case "power_zone": return `Power zone ${t.zone}`;
      case "swim_intensity": return `Effort: ${t.label}`;
      case "css_offset": return t.low === 0 ? "At your CSS pace" : `${Math.abs(t.low)} s per 100 m ${t.low < 0 ? "faster" : "slower"} than CSS`;
      default: return t.label || "";
    }
  }
  function endText(e, sport) {
    if (e.t === "time") return clock(e.v);
    if (e.t === "dist") return dist(e.v, sport);
    return "until you press lap";
  }
  // -> {head, target, detail, note}
  function stepText(l, sport) {
    // Older data format (pre-formatted text): show it as-is rather than failing.
    if (l.text !== undefined && !l.end) return { head: l.text, target: l.target, detail: l.detail, note: l.note };
    if (l.kind === "repeat") return { head: `Repeat ${l.count}×`, detail: l.skip ? "skip the last rest" : "", note: l.note };
    if (l.kind === "exercise") {
      const work = l.reps != null ? `${l.reps} reps` : clock(l.dur);
      return { head: l.name, target: `${l.sets} sets × ${work}${l.kg != null ? ` at ${kg(l.kg)}` : ""}${l.rpe ? `, RPE ${l.rpe}` : ""}`, detail: `rest ${clock(l.rest)}`, note: l.note };
    }
    return { head: `${KIND[l.kind] || l.kind} ${endText(l.end, sport)}${l.stroke ? `, ${l.stroke}` : ""}`, target: target(l.tgt), note: l.note };
  }

  function profileSvg(s, h, big) {
    const total = s.profile.reduce((a, x) => a + x.s, 0) || 1;
    const byNum = Object.fromEntries(s.lines.map(l => [l.num, l]));
    const W = 300, padB = big ? 16 : 0, H = h;
    let x = 0, bars = "";
    for (const seg of s.profile) {
      const w = seg.s / total * W, bh = Math.max(2, seg.lvl * (H - padB - 2));
      const easy = seg.type === "warmup" || seg.type === "cooldown";
      const rest = seg.type === "recovery" || seg.type === "rest";
      const l = byNum[seg.ln];
      const tip = !big ? "" : l ? (seg.type === "rest" && l.kind === "exercise" ? "Rest" : (({ head, target }) => `${head}${target ? " · " + target : ""}`)(stepText(l, s.sport))) : seg.type;
      bars += `<rect x="${x.toFixed(2)}" y="${(H - padB - bh).toFixed(2)}" width="${Math.max(w - (big ? 0.6 : 0.3), 0.4).toFixed(2)}" height="${bh.toFixed(2)}" fill="${sportColor(s.sport)}" fill-opacity="${rest ? 0.28 : easy ? 0.55 : 1}">${big ? `<title>${esc(tip)} (${dur(seg.s)})</title>` : ""}</rect>`;
      x += w;
    }
    let axis = "";
    if (big) {
      const step = total > 5400 ? 1800 : total > 2400 ? 900 : 600;
      for (let t = 0; t <= total; t += step) {
        const tx = t / total * W;
        axis += `<text x="${Math.min(tx, W - 2).toFixed(1)}" y="${H - 3}" text-anchor="${t === 0 ? "start" : tx > W - 20 ? "end" : "middle"}">${Math.round(t / 60)} min</text>`;
      }
      axis = `<line x1="0" x2="${W}" y1="${H - padB}" y2="${H - padB}" stroke="var(--line)" />` + axis;
      return `<svg class="prof" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-labelledby="prof-cap">${bars}${axis}</svg>`;
    }
    return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true" focusable="false">${bars}</svg>`;
  }

  // Status icons. Watch shape = whether it is on your Garmin; circle = planned vs. done.
  const WATCH = '<rect x="6" y="6" width="12" height="12" rx="3"/><path d="M9 6V2.5h6V6M9 18v3.5h6V18"/>';
  const ST_ICONS = {
    on_garmin: WATCH + '<path d="m9.4 12.2 1.8 1.8 3.4-3.5"/>',
    will_create: WATCH + '<path d="M12 14.6V9.4M9.8 11.4 12 9.2l2.2 2.2"/>',
    will_update: WATCH + '<path d="M14.6 10.6a2.9 2.9 0 1 0 .2 2.6"/><path d="M15 8.9v1.9h-1.9"/>',
    done: '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.8 2.8 5.2-5.6"/>',
    partial: '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor"/>',
    missed: '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6M15 9l-6 6"/>',
    skipped: '<circle cx="12" cy="12" r="9"/><path d="M5.6 18.4 18.4 5.6"/>',
  };
  const STATUS = {  // [colour class, short label]
    on_garmin: ["ok", "On your Garmin"], will_create: ["warn", "Not sent yet"], will_update: ["warn", "Changed, not sent yet"],
    done: ["ok", "Done"], partial: ["warn", "Partly done"], missed: ["bad", "Missed"], skipped: ["muted", "Skipped"],
  };
  const stIcon = (k, size = 15) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${ST_ICONS[k]}</svg>`;
  // Planned vs. done wins over the send status (a finished workout no longer needs sending).
  const SKIPPED = new Set(((PLAN && PLAN.sessions) || []).filter(s => s.skipped).map(s => s.key));
  const COMPLETED = new Set(((PLAN && PLAN.sessions) || []).filter(s => s.completed && !s.skipped).map(s => s.key));
  const statusOf = (key) => SKIPPED.has(key) ? "skipped" : ((state.progress || {})[key] || {}).status || (COMPLETED.has(key) ? "done" : null) || state.status[key] || null;
  const statusMark = (key, size) => { const k = statusOf(key); return k && STATUS[k] ? `<span class="st ${STATUS[k][0]}" title="${STATUS[k][1]}">${stIcon(k, size)}</span>` : ""; };
  const statusText = (key) => (STATUS[statusOf(key)] || [])[1] || "";

