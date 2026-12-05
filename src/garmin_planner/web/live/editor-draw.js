    // ---------------------------------------------------------------- workout editor: graph, list, totals
    // Drawn from ed.live (the session as the last preview returned it) and ed.sel (the selected top-level step).
    function makeEditorDraw(ed) {
      const { s, rows, color, topOf, isInside } = ed;

      // A step's effort as a bar: solid up to the easy end of its target (the minimum), then a lighter band with
      // a line on top up to the hard end (the maximum). Steps without a range are one solid bar.
      const barHtml = (g) => {
        const lo = Math.max(4, (g.lo ?? g.lvl) * 100), hi = Math.max(lo, (g.hi ?? g.lvl) * 100);
        return `<i class="b" style="height:${lo}%"></i>${hi - lo >= 1 ? `<i class="r" style="bottom:${lo}%;height:${hi - lo}%"></i>` : ""}`;
      };
      // What one round of a repeat is: the main (interval) step, then the recovery / rest after it,
      // e.g. "1 km @ 4:01–4:05/km, 2:00 @ 6:00/km"
      const roundText = (num) => {
        const kids = (ed.live.lines || []).filter(x => x.num.startsWith(num + ".") && x.kind !== "repeat");
        const main = kids.find(x => x.kind === "interval") || kids[0];
        if (!main) return "";
        if (main.kind === "exercise") return main.name;
        const mss = (v) => `${Math.floor(v / 60)}:${String(v % 60).padStart(2, "0")}`;
        const secs = (v) => v < 60 ? `${v} s` : v % 60 === 0 ? (v >= 3600 ? view.dur(v) : `${v / 60} min`) : mss(v);
        const part = (l, isMain) => {
          const len = !l.end ? "" : l.end.t === "time" ? (isMain ? secs(l.end.v) : l.end.v < 60 ? `${l.end.v} s` : mss(l.end.v))
            : l.end.t === "dist" ? view.dist(l.end.v, s.sport) : "to lap";
          const tg = (view.stepText(l, s.sport).target || "").replace(/ per km$/, "/km").replace(/ per mile$/, "/mi");
          if (tg && tg !== "No target") return `${len} @ ${tg}`;
          return l.kind === "rest" ? `${len} rest` : len;
        };
        return [part(main, true), ...kids.filter(x => x !== main).map(x => part(x, false))].filter(Boolean).join(", ");
      };

      // ---- graph: one block per profile segment; repeat blocks get a band with "N×" behind their steps
      function drawGraph() {
        const live = ed.live, sel = ed.sel;
        const prof = live.profile || [];
        const total = prof.reduce((a, x) => a + x.s, 0) || 1;
        let t = 0;
        const segs = prof.map((g, i) => { const x = { ...g, i, x0: t / total * 100, w: g.s / total * 100 }; t += g.s; return x; });
        // bands for repeat lines: the span of segments that belong to that block
        const bands = (live.lines || []).filter(l => l.kind === "repeat").map(l => {
          const inBlock = segs.filter(g => g.ln.startsWith(l.num + "."));
          if (!inBlock.length) return "";
          const a = inBlock[0].x0, b = inBlock[inBlock.length - 1].x0 + inBlock[inBlock.length - 1].w;
          const what = roundText(l.num), label = `${l.count}×${what ? " " + what : ""}`;
          return `<button type="button" class="wb-band${sel === l.num ? " on" : ""}" data-num="${esc(l.num)}" draggable="true" style="left:${a}%;width:${b - a}%"
            tabindex="-1" title="${esc(label)}" aria-label="Repeat block ${esc(l.num)}: ${esc(label)}"><span>${esc(label)}</span></button>`;
        }).join("");
        const lineBy = Object.fromEntries((live.lines || []).map(l => [l.num, l]));
        const blocks = segs.map(g => {
          const l = lineBy[g.ln], txt = l ? view.stepText(l, s.sport) : { head: g.type };
          const soft = g.type === "recovery" || g.type === "rest" ? " soft" : g.type === "warmup" || g.type === "cooldown" ? " easy" : "";
          const on = sel && isInside(g.ln, sel) ? " on" : "";
          const tip = `${txt.head}${txt.target ? " · " + txt.target : ""} (${view.dur(g.s)})`;
          return `<button type="button" class="wb-blk${soft}${on}" data-num="${esc(g.ln)}" draggable="true" tabindex="-1" role="option" aria-selected="${!!on}"
            style="left:${g.x0}%;width:${g.w}%;--c:${color}" title="${esc(tip)}" aria-label="${esc(tip)}">${barHtml(g)}</button>`;
        }).join("");
        // one selection marker for the selected step or block (a shaded column + a bar under the axis),
        // instead of an outline around every bar it contains
        const chosen = segs.filter(g => sel && isInside(g.ln, sel));
        const mark = chosen.length ? (() => {
          const a = chosen[0].x0, b = chosen[chosen.length - 1].x0 + chosen[chosen.length - 1].w;
          return `<div class="wb-sel" aria-hidden="true" style="left:${a}%;width:${b - a}%"></div>`;
        })() : "";
        $("wb-graph").innerHTML = `<div class="wb-grid" aria-hidden="true"><i></i><i></i><i></i></div>${mark}${bands}${blocks}`;
        // time axis
        const step = total > 5400 ? 1800 : total > 2700 ? 900 : total > 1200 ? 600 : 300;
        let ticks = "";
        for (let x = 0; x <= total + 1; x += step) ticks += `<span style="left:${x / total * 100}%">${Math.round(x / 60)} min</span>`;
        $("wb-axis").innerHTML = ticks;
        $("wb-err").hidden = !ed.previewErr; $("wb-err").textContent = ed.previewErr;
      }

      // ---- list: the steps in order, repeat blocks as brackets around their steps
      function drawList() {
        const lineBy = Object.fromEntries((ed.live.lines || []).map(l => [l.num, l]));
        $("wb-list").innerHTML = rows.map(r => {
          const l = lineBy[r.num], txt = l ? view.stepText(l, s.sport) : { head: r.label };
          const edited = r.fields.some(x => { const el = ed.form.querySelector(`[data-path='${CSS.escape(JSON.stringify(x.path))}']`); return el && ed.changed(el); });
          const kind = l ? l.kind : "";
          const summary = r.label === "Repeat" ? `${l ? l.count : "?"} times` : [txt.target, txt.detail].filter(Boolean).join(" · ");
          const head = r.label === "Repeat" ? "Repeat" : txt.head;
          const on = ed.sel === topOf(r.num);
          return `<li class="wb-row k-${esc(kind)}${on ? " on" : ""}${edited ? " edited" : ""}" style="--d:${r.depth};--c:${color}">
            <button type="button" data-num="${esc(r.num)}" draggable="true" aria-current="${on}">
              <span class="wb-num">${esc(r.num)}</span><span class="wb-sw" aria-hidden="true"></span>
              <span class="wb-row-t"><b>${esc(head)}</b>${summary ? `<span>${esc(summary)}</span>` : ""}</span>
              ${edited ? `<span class="wb-dot" title="Changed, not saved yet" aria-label="changed"></span>` : ""}
            </button></li>`;
        }).join("");
      }

      function drawTotals() {
        const live = ed.live;
        const steps = (live.lines || []).filter(l => l.kind !== "repeat").length;
        const parts = [`about ${view.dur(live.est || 0)}`];
        if (live.plan_m) parts.push(`about ${view.dist(live.plan_m, s.sport, true)}`);
        if (live.distance_m) parts.push(view.dist(live.distance_m, s.sport, true));
        parts.push(`${steps} step${steps === 1 ? "" : "s"}`);
        $("wb-totals").innerHTML = parts.map(p => `<span>${esc(p)}</span>`).join("");
      }

      return { drawGraph, drawList, drawTotals };
    }

