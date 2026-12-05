    // ---------------------------------------------------------------- workout editor: fields
    // The inputs of the inspector panes: target picker, time / distance, an exercise's load, plain values.
    // Each input carries its plan-file path (data-path) and its original value (data-orig); hidden inputs
    // hold what a compound widget will save. `ed` is the editor's shared state (see buildEditor), `V` its values.
    function makeEditorFields(ed, V) {
      const { LBL, THR_NAME, RANGES, ZONES, range, zoneLabel, convert, equiv, missing, toSec, toMeters } = V;
      const changedAgain = () => { ed.msg(""); ed.drawList(); ed.schedulePreview(); };

      // once Garmin's zones are in, put their ranges in the zone dropdowns and the lines under them
      function refreshZones() {
        ed.form.querySelectorAll("[data-tzonesel]").forEach(sel => {
          [...sel.options].forEach(o => { o.textContent = zoneLabel(sel.dataset.tkindof, o.value); });
          const { kind, v } = targetValue(sel.dataset.tid);
          $(`${sel.dataset.tid}-eq`).textContent = equiv(kind, v);
        });
      }
      function valueHtml(id, kind, v) {
        if (RANGES[kind]) {
          const [unit, p1, p2, w1, w2] = RANGES[kind], [lo, hi] = range(v);
          const box = (part, ph, val, what) => `<input data-tpart="${part}" data-tid="${id}" value="${esc(val)}" placeholder="${esc(ph)}" inputmode="decimal"
              autocomplete="off" spellcheck="false" aria-label="${esc(`${LBL[kind]}, ${what}`)}" title="${esc(what)}">`;
          return `<div class="wb-range-in">${box("lo", p1, lo, w1)}<span class="wb-to" aria-hidden="true">–</span>${box("hi", p2, hi, w2)}</div><span class="wb-unit-t">${esc(unit)}</span>`;
        }
        if (ZONES[kind]) {
          // a dropdown, each zone with its range: "Z4 Threshold · 176–189 bpm"
          return `<select class="wb-zone-sel" data-tzonesel data-tkindof="${kind}" data-tid="${id}" aria-label="${esc(LBL[kind])}">${Object.keys(ZONES[kind]).map(z =>
            `<option value="${z}"${+v === +z ? " selected" : ""}>${esc(zoneLabel(kind, z))}</option>`).join("")}</select>`;
        }
        if (kind === "swim_intensity")
          return `<select data-tswim data-tid="${id}" aria-label="Effort">${(ed.f.swim_intensities || []).map(o => `<option${o === String(v).replace(/_/g, " ") ? " selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
        if (kind === "css_offset")
          return `<input data-tpart="lo" data-tid="${id}" value="${esc(v)}" inputmode="numeric" aria-label="Seconds per 100 m versus CSS"><span class="wb-unit-t">s / 100 m vs CSS</span>`;
        return "";
      }
      const targetHtml = (x) => {
        const id = `t${Math.random().toString(36).slice(2, 8)}`;
        const [kind, v] = Object.entries(x.value)[0] || [x.options[0], ""];
        const opts = x.options.map(o => `<option value="${o}"${o === kind ? " selected" : ""}${missing(o) && o !== kind ? " disabled" : ""} title="${missing(o) ? esc(`Needs your ${THR_NAME[missing(o)]}: add it in Settings`) : ""}">${esc(LBL[o] || o)}${missing(o) ? " (no threshold)" : ""}</option>`).join("");
        const orig = JSON.stringify(x.value);
        return `<div class="wb-field wb-target" data-tid="${id}" data-step-kind="${esc(x.stepKind || "")}">
            <label class="wb-k" for="${id}-kind">Target</label>
            <div class="wb-tgt-row"><select id="${id}-kind" data-tkind data-tid="${id}" data-prev="${esc(kind)}">${opts}</select>
              <div class="wb-tgt-val" id="${id}-val">${valueHtml(id, kind, v)}</div></div>
            <p class="wb-equiv" id="${id}-eq">${esc(equiv(kind, v))}</p>
            <input type="hidden" id="${id}" data-json data-path='${esc(JSON.stringify(x.path))}' data-orig="${esc(orig)}" value="${esc(orig)}"></div>`;
      };
      // read the widget back into {kind: value}
      function targetValue(id) {
        const form = ed.form;
        const kind = form.querySelector(`[data-tkind][data-tid="${id}"]`).value;
        const lo = form.querySelector(`[data-tpart="lo"][data-tid="${id}"]`)?.value.trim() ?? "";
        const hi = form.querySelector(`[data-tpart="hi"][data-tid="${id}"]`)?.value.trim() ?? "";
        let v;
        if (ZONES[kind]) v = +(form.querySelector(`[data-tzonesel][data-tid="${id}"]`)?.value || 0) || "";
        else if (kind === "swim_intensity") v = form.querySelector(`[data-tswim][data-tid="${id}"]`).value.replace(/ /g, "_");
        else if (kind === "css_offset") v = lo === "" ? "" : parseInt(lo, 10);
        else v = lo && hi ? `${lo}-${hi}` : lo || hi;
        return { kind, v };
      }
      function targetChanged(id, switched) {
        const form = ed.form, sel = form.querySelector(`[data-tkind][data-tid="${id}"]`);
        if (switched) {  // new way of setting it: carry the effort over, then redraw the value boxes
          const prevKind = sel.dataset.prev, prevVal = JSON.parse($(id).value || "{}")[prevKind];
          const stepKind = form.querySelector(`.wb-target[data-tid="${id}"]`).dataset.stepKind;
          const v = convert(prevKind, prevVal, sel.value, stepKind);
          $(`${id}-val`).innerHTML = valueHtml(id, sel.value, v);
          sel.dataset.prev = sel.value;
        }
        const { kind, v } = targetValue(id);
        $(id).value = JSON.stringify(v === "" ? { [kind]: "" } : { [kind]: v });
        $(`${id}-eq`).textContent = equiv(kind, v);
        form.querySelector(`.wb-target[data-tid="${id}"]`).classList.toggle("changed", ed.changed($(id)));
        changedAgain();
      }
      const endHtml = (x) => {
        const id = `e${Math.random().toString(36).slice(2, 8)}`, both = !!x.alt;
        let num = "", unit = "min";
        if (x.kind === "distance") {
          const m = toMeters(x.value);
          if (m != null) [num, unit] = m >= 1000 && m % 100 === 0 ? [m / 1000, "km"] : [m, "m"];
        } else {
          const s = toSec(x.value);
          if (s != null) [num, unit] = s >= 60 && s % 60 === 0 ? [s / 60, "min"] : [s, "s"];
        }
        const units = both ? [["min", "min"], ["s", "sec"], ["km", "km"], ["m", "m"]] : [["min", "min"], ["s", "sec"]];
        const durPath = x.kind === "distance" ? x.alt : x.path, distPath = x.kind === "distance" ? x.path : x.alt;
        const hidden = (suffix, p, orig) => p ? `<input type="hidden" id="${id}-${suffix}" data-path='${esc(JSON.stringify(p))}' data-orig="${esc(orig)}" value="${esc(orig)}">` : "";
        const label = both ? "Length" : x.kind === "rest" ? "Rest" : "Time";
        return `<div class="wb-field wb-end"><label class="wb-k" for="${id}">${label}</label>
            <div class="wb-unit">
              <input id="${id}" type="number" min="0" step="any" inputmode="decimal" data-end="${id}" data-orig="${esc(num)}" value="${esc(num)}" autocomplete="off">
              <select data-end="${id}" data-prev="${unit}" aria-label="${label} unit">${units.map(([v, t]) => `<option value="${v}"${v === unit ? " selected" : ""}>${t}</option>`).join("")}</select>
            </div>
            ${hidden("t", durPath, x.kind !== "distance" ? x.value : "")}${hidden("d", distPath, x.kind === "distance" ? x.value : "")}
          </div>`;
      };
      // number or unit of a time / distance changed: write it into the duration or distance field
      function endChanged(end) {
        const form = ed.form, id = end.dataset.end, numEl = $(id), unitEl = form.querySelector(`select[data-end="${id}"]`);
        const prev = unitEl.dataset.prev, unit = unitEl.value;
        if (end === unitEl && numEl.value !== "" && prev !== unit) {  // same kind: convert (15 min -> 900 sec)
          const f = { "min>s": 60, "s>min": 1 / 60, "km>m": 1000, "m>km": 1 / 1000 }[`${prev}>${unit}`];
          if (f) numEl.value = +(Number(numEl.value) * f).toFixed(3);
        }
        unitEl.dataset.prev = unit;
        const text = V.fmtEnd(numEl.value, unit), isDist = unit === "km" || unit === "m";
        const t = $(`${id}-t`), d = $(`${id}-d`);
        if (t) t.value = isDist ? "" : text;
        if (d) d.value = isDist ? text : "";
        numEl.classList.toggle("changed", [t, d].some(h => h && ed.changed(h)));
        changedAgain();
      }
      // Load of an exercise: a weight in kg, or an RPE (effort 1-10), or none. One dropdown picks which; the
      // other value is removed from the plan file when you save. RPE has quick buttons 6-10 and a box for 7-8 etc.
      const RPE_HINT = { 6: "6: easy, 4+ reps left", 7: "7: 3 reps left", 8: "8: 2 reps left", 9: "9: 1 rep left", 10: "10: nothing left" };
      const loadHtml = (w, r) => {
        const id = `l${Math.random().toString(36).slice(2, 8)}`;
        const kg = String(w.value).replace(/\.0$/, ""), rpe = r ? String(r.value) : "";
        const mode = kg !== "" ? "kg" : rpe !== "" ? "rpe" : "none";
        const hidden = (suffix, f) => f ? `<input type="hidden" id="${id}-${suffix}" data-path='${esc(JSON.stringify(f.path))}' data-orig="${esc(f.value)}" value="${esc(f.value)}">` : "";
        return `<div class="wb-field wb-load" data-lid="${id}"><label class="wb-k" for="${id}-mode">Load</label>
            <div class="wb-load-row">
              <select id="${id}-mode" data-lmode data-lid="${id}">${[["kg", "Weight (kg)"], ["rpe", "RPE (effort 1–10)"], ["none", "None"]]
                .map(([v, t]) => `<option value="${v}"${v === mode ? " selected" : ""}>${t}</option>`).join("")}</select>
              <span class="wb-load-kg"${mode === "kg" ? "" : " hidden"}><input id="${id}-kgv" data-lkg data-lid="${id}" value="${esc(kg)}" inputmode="decimal"
                placeholder="e.g. 80" autocomplete="off" aria-label="Weight in kg"><span class="wb-unit-t">kg</span></span>
              <span class="wb-load-rpe wb-rpe"${mode === "rpe" ? "" : " hidden"}><span class="wb-rpe-quick" role="group" aria-label="Quick RPE">${[6, 7, 8, 9, 10].map(n =>
                `<button type="button" data-rpe="${n}" data-for="${id}-rpev" aria-pressed="${String(rpe === String(n))}" title="${esc(RPE_HINT[n])}">${n}</button>`).join("")}</span>
                <input id="${id}-rpev" data-lrpe data-lid="${id}" value="${esc(rpe)}" inputmode="decimal" placeholder="e.g. 7-8" autocomplete="off" aria-label="RPE"></span>
            </div>${hidden("w", w)}${hidden("r", r)}</div>`;
      };
      function loadChanged(id) {
        const form = ed.form, mode = form.querySelector(`[data-lmode][data-lid="${id}"]`).value;
        const box = form.querySelector(`.wb-load[data-lid="${id}"]`);
        box.querySelector(".wb-load-kg").hidden = mode !== "kg";
        box.querySelector(".wb-load-rpe").hidden = mode !== "rpe";
        const w = $(`${id}-w`), r = $(`${id}-r`);
        if (w) w.value = mode === "kg" ? $(`${id}-kgv`).value.trim() : "";
        if (r) r.value = mode === "rpe" ? $(`${id}-rpev`).value.trim() : "";
        box.classList.toggle("changed", [w, r].some(h => h && ed.changed(h)));
        changedAgain();
      }
      const inputHtml = (x) => x.kind === "target" ? targetHtml(x) : (x.kind === "duration" || x.kind === "distance" || x.kind === "rest") ? endHtml(x) : `<label class="wb-field">
          <span class="wb-k">${esc(x.label.charAt(0).toUpperCase() + x.label.slice(1))}</span>
          <input class="${x.number ? "num" : ""}" data-path='${esc(JSON.stringify(x.path))}' data-orig="${esc(x.value)}" value="${esc(x.value)}"
            ${x.number ? 'inputmode="decimal"' : ""} placeholder="${esc(x.hint)}" title="${esc(x.hint)}" autocomplete="off" spellcheck="false"></label>`;
      // All step inputs live in the inspector panes (one pane per top-level step; only the selected one is shown),
      // so values typed for one step survive selecting another. A repeat block is one pane: its count, then
      // each of its steps (effort, recovery, ...) as a section of that pane.
      const stepKindOf = (num) => (ed.live.lines || []).find(l => l.num === num)?.kind || "";
      // an exercise's weight and RPE are one "Load" field
      const fieldsHtml = (r) => `<div class="wb-fields">${r.fields.filter(x => x.kind !== "rpe").map(x => x.kind === "weight_kg"
          ? loadHtml(x, r.fields.find(y => y.kind === "rpe")) : inputHtml({ ...x, stepKind: stepKindOf(r.num) })).join("")
        || `<p class="fine" style="margin:0">Nothing to change on this step.</p>`}</div>`;
      const SUB_PRESETS = ADD_PRESETS.filter(([k]) => k === "interval" || k === "recovery" || k === "rest");
      const panesHtml = () => ed.rows.filter(r => r.depth === 0).map(r => `<div class="wb-pane" data-num="${esc(r.num)}" hidden>
          <div class="wb-pane-head"><span class="wb-num">${esc(r.num)}</span><h3>${esc(r.label === "Repeat" ? "Repeat block" : r.label)}</h3>
            <button type="button" class="wb-del" data-del="${esc(r.num)}">${r.label === "Repeat" ? "Remove block" : "Remove step"}</button></div>
          ${r.label === "Repeat" ? `<p class="fine" style="margin:0">The steps below run this many times, in order.</p>` : ""}
          ${fieldsHtml(r)}
          ${ed.kidsOf(r.num).map(k => `<section class="wb-sub" data-sub="${esc(k.num)}" style="--c:${ed.color}">
              <div class="wb-sub-head"><span class="wb-sw k-${esc((ed.live.lines || []).find(l => l.num === k.num)?.kind || "")}" aria-hidden="true"></span>
                <span class="wb-num">${esc(k.num)}</span><h4>${esc(k.label)}</h4>
                <button type="button" class="wb-del" data-del="${esc(k.num)}">Remove</button></div>
              ${fieldsHtml(k)}
            </section>`).join("")}
          ${r.label === "Repeat" ? `<div class="wb-add wb-add-in" data-in="${esc(r.num)}"><span class="wb-add-h">Add to this block</span>
              ${SUB_PRESETS.map(([k, label]) => `<button type="button" class="wb-add-b k-${k}" data-add="${k}" style="--c:${ed.color}"><i aria-hidden="true"></i>${esc(label)}</button>`).join("")}</div>` : ""}
        </div>`).join("");

      return { panesHtml, refreshZones, targetChanged, endChanged, loadChanged };
    }

