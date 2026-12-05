    // ---------------------------------------------------------------- editing a workout (title, notes, steps, skip)
    function reloadWith(text, key, token) {
      try { sessionStorage.setItem("gp-toast", JSON.stringify({ text, undo: token ? { token } : null })); } catch {}
      if (key) history.replaceState(null, "", "#" + key);
      location.reload();
    }
    async function undoEdit(token) {
      try { await api("/api/undo", { plan: cfg.plan, token }); reloadWith("Change undone."); }
      catch (e) { view.showToast(e.message, null, true); }
    }
    const cleanErr = (m) => m.replace(/^Plan is invalid:\s*-\s*/, "").replace(/\n-\s*/g, " ").replace(/sessions\[\d+\] \S+ \S+ '[^']*' /g, "");
    async function saveEdit(key, changes, doneText) {
      dlgBusy(true); dlgSay("Saving…");
      try {
        const r = await api("/api/edit", { plan: cfg.plan, key, changes });
        dlg.close();
        reloadWith(doneText(r), r.key, r.undo);
      } catch (e) { dlgBusy(false); dlgSay(cleanErr(e.message), true); }
    }
    // Enter in a text field saves instead of closing the dialog.
    function enterSaves(save) {
      $("gp-dlg-body").onkeydown = (e) => {
        if (e.key === "Enter" && e.target.matches("input")) { e.preventDefault(); save(); }
      };
    }

    // Full-page editor at #edit/<key> (opened from the pencil icon next to the workout title).
    const backTo = (key) => { location.hash = key ? "#" + encodeURIComponent(key) : "#plan"; };
    async function editPage(key) {
      const box = $("edit-content");
      const s = view.PLAN.sessions.find(x => x.key === key);
      if (!s) { backTo(); return; }
      box.innerHTML = `<p class="empty">Loading…</p>`;
      let f;
      try { f = await api("/api/session", { plan: cfg.plan, key }); }
      catch (e) { box.innerHTML = `<p class="msg err">${esc(cleanErr(e.message))}</p><p><a class="back" href="#${esc(encodeURIComponent(key))}">← Back to the plan</a></p>`; return; }
      if (view.editKey() !== key) return;  // navigated away while loading
      buildEditor(key, s, f);
    }

    // Workout builder: the workout's shape across the top (time across, effort up), each block clickable;
    // the steps as a list on the left; the selected step's values on the right. Every change redraws the
    // shape from the server (preview, nothing saved) so what you see is what Save will write.
    // Its parts share `ed`, the editor's state: makeEditorValues (target maths, editor-values.js),
    // makeEditorFields (the inputs, editor-fields.js), makeEditorDraw (graph, list, totals, editor-draw.js)
    // and wireEditorDrag (drag to reorder, editor-drag.js).
    const ADD_PRESETS = [["warmup", "Warm-up"], ["interval", "Interval"], ["recovery", "Recovery"],
      ["cooldown", "Cool-down"], ["rest", "Rest"], ["repeat", "Repeat block"]];
    function buildEditor(key, s, f) {
      const box = $("edit-content");
      const back = `#${esc(encodeURIComponent(key))}`;
      const rows = f.steps;                       // editable fields per step, keyed by num ("1", "3.2", ...)
      const rowBy = Object.fromEntries(rows.map(r => [r.num, r]));
      const firstStep = (rows.find(r => r.label !== "Repeat") || rows[0] || {}).num;
      const ed = {
        key, s, f, rows, rowBy,
        color: view.sportColor(s.sport),
        order: rows.filter(r => r.depth === 0).map(r => r.num),  // the top-level steps
        live: s,               // the session as drawn (lines + profile), from the last preview
        sel: firstStep,        // the selected top-level step
        previewErr: "",
        form: null,            // the editor's <form>, once the page is built
        topOf: (num) => String(num).split(".")[0],      // steps inside a repeat belong to the block
        isInside: (ln, num) => ln === num || ln.startsWith(num + "."),
        kidsOf: (num) => rows.filter(x => x.num.startsWith(num + ".")),
        pathOf: (num) => num.split(".").flatMap(n => ["steps", Number(n) - 1]),
        changed: (el) => el.value.trim() !== el.dataset.orig.trim(),
        msg: (t, err) => { $("ef-msg").textContent = t; $("ef-msg").className = "msg" + (err ? " err" : ""); },
        // set below: drawList, schedulePreview, structural
      };
      try {  // after adding a step the page reloads; select the new step again
        const keep = sessionStorage.getItem("gp-wb-sel");
        sessionStorage.removeItem("gp-wb-sel");
        if (keep && rowBy[keep]) ed.sel = keep;
      } catch {}
      const V = makeEditorValues(f, thr && thr.garmin);
      const fields = makeEditorFields(ed, V);
      const { msg, changed, topOf, kidsOf, pathOf, order } = ed;

      box.innerHTML = `
        <form class="wb" id="ef-form" novalidate autocomplete="off">
          <div class="wb-top">
            <a class="back" href="${back}">← Back to the plan</a>
            <div class="wb-acts">
              <p class="msg" id="ef-msg" role="status"></p>
              <a class="btn ghost" href="${back}">Cancel</a>
              <button type="submit" class="btn" id="ef-save">Save changes</button>
            </div>
          </div>
          <p class="wb-when"><span class="sheet-sport" style="color:${ed.color}">${view.sportIcon(s.sport, 16)}${esc(view.sportLabel(s.sport))}</span>
            <span>${esc(view.longDate(view.parse(s.date)))}</span></p>
          <h1 class="sr-only">Edit workout</h1>
          <label class="wb-title"><span class="sr-only">Title</span>
            <input id="ef-title" maxlength="50" data-path='["title"]' data-orig="${esc(f.title)}" value="${esc(f.title)}" autocomplete="off"></label>
          <p class="wb-totals" id="wb-totals" aria-live="polite"></p>
          <label class="wb-notes"><span class="sr-only">Workout notes, shown with the workout in Garmin Connect</span>
            <textarea id="ef-notes" rows="1" maxlength="400" data-path='["notes"]' data-orig="${esc(f.notes)}"
              placeholder="Add notes for this workout (shown with it in Garmin Connect)">${esc(f.notes)}</textarea></label>

          <section class="wb-graph-card" aria-label="Workout shape">
            <div class="wb-graph" id="wb-graph" role="listbox" aria-label="Steps, in order. Use the arrow keys to move between them." tabindex="0"></div>
            <div class="wb-axis" id="wb-axis" aria-hidden="true"></div>
            <p class="wb-err msg err" id="wb-err" role="status" hidden></p>
            <div class="wb-add" role="group" aria-labelledby="wb-add-h">
              <span class="wb-add-h" id="wb-add-h">Add step <span id="wb-add-where"></span></span>
              ${ADD_PRESETS.map(([k, label]) => `<button type="button" class="wb-add-b k-${k}" data-add="${k}" style="--c:${ed.color}"><i aria-hidden="true"></i>${esc(label)}</button>`).join("")}
            </div>
          </section>

          <div class="wb-cols">
            <section class="wb-list-card" aria-labelledby="wb-list-h">
              <h2 id="wb-list-h">Steps</h2>
              <ol class="wb-list" id="wb-list"></ol>
            </section>
            <section class="wb-insp" aria-labelledby="wb-insp-h">
              <h2 id="wb-insp-h" class="sr-only">Selected step</h2>
              ${fields.panesHtml()}
              <p class="fine wb-foot">${rows.some(r => r.fields.some(x => x.kind === "target" && x.options.some(V.missing)))
                ? `<a class="wb-tgt-need" href="#settings">Add your thresholds in Settings</a> to set targets as % of threshold or as pace zones. ` : ""}Only changed values are saved; the rest of the plan file stays as it is.</p>
            </section>
          </div>
        </form>`;

      const form = ed.form = $("ef-form");
      const draw = makeEditorDraw(ed);
      ed.drawList = draw.drawList;
      ed.schedulePreview = schedulePreview;
      ed.structural = structural;
      const inputs = () => [...form.querySelectorAll("[data-path]")];
      const changes = () => inputs().filter(changed).map(el => ({ path: JSON.parse(el.dataset.path),
        value: "json" in el.dataset ? JSON.parse(el.value) : el.value.trim() }));

      // Selecting a step inside a repeat selects the whole block; `num` still says which section to focus.
      function selectStep(num, focus) {
        if (!rowBy[num]) return;
        const top = topOf(num);
        ed.sel = top;
        $("wb-add-where").textContent = `after ${rowBy[top].label === "Repeat" ? "block" : "step"} ${top}`;
        form.querySelectorAll(".wb-pane").forEach(p => p.hidden = p.dataset.num !== top);
        draw.drawGraph(); draw.drawList();
        if (focus) {
          const pane = form.querySelector(`.wb-pane[data-num="${CSS.escape(top)}"]`);
          const sub = num !== top && pane.querySelector(`[data-sub="${CSS.escape(num)}"]`);
          (sub ? sub.querySelector("input:not([type=hidden])") : pane.querySelector("input:not([type=hidden])"))?.focus();
          if (sub) sub.scrollIntoView({ block: "nearest" });
        }
      }
      const redraw = () => { draw.drawGraph(); draw.drawList(); draw.drawTotals(); };

      // ---- live preview: ask the server how the workout looks with the changes so far (not saved)
      let previewSeq = 0, previewTimer = null;
      function schedulePreview() {
        clearTimeout(previewTimer);
        previewTimer = setTimeout(async () => {
          const gone = () => !document.contains(form);  // the editor was closed or replaced meanwhile
          if (gone()) return;
          const seq = ++previewSeq;
          try {
            const r = await api("/api/edit", { plan: cfg.plan, key, changes: changes(), preview: true });
            if (seq !== previewSeq) return;
            ed.live = r.session; ed.previewErr = "";
          } catch (e) {
            if (seq !== previewSeq) return;
            ed.previewErr = `Not shown yet: ${cleanErr(e.message)}`;
          }
          if (!gone()) redraw();
        }, 300);
      }

      form.addEventListener("input", (e) => {
        const end = e.target.closest("[data-end]");
        if (end) { fields.endChanged(end); return; }  // number or unit of a time / distance
        const t = e.target.closest("[data-tkind], [data-tpart], [data-tswim], [data-tzonesel]");
        if (t) { fields.targetChanged(t.dataset.tid, "tkind" in t.dataset); return; }  // the target picker
        const l = e.target.closest("[data-lmode], [data-lkg], [data-lrpe]");
        if (l) { fields.loadChanged(l.dataset.lid); return; }  // an exercise's load (kg or RPE)
        const el = e.target.closest("[data-path]");
        if (!el) return;
        el.classList.toggle("changed", changed(el));
        msg("");
        draw.drawList();
        if (el.id !== "ef-title" && el.id !== "ef-notes") schedulePreview();
      });
      $("wb-graph").addEventListener("click", (e) => { const b = e.target.closest("[data-num]"); if (b) selectStep(b.dataset.num, true); });
      $("wb-list").addEventListener("click", (e) => { const b = e.target.closest("[data-num]"); if (b) selectStep(b.dataset.num, true); });
      $("wb-graph").addEventListener("keydown", (e) => {
        const i = order.indexOf(ed.sel);
        if (e.key === "ArrowRight" || e.key === "ArrowDown") { e.preventDefault(); selectStep(order[Math.min(order.length - 1, i + 1)]); }
        if (e.key === "ArrowLeft" || e.key === "ArrowUp") { e.preventDefault(); selectStep(order[Math.max(0, i - 1)]); }
        if (e.key === "Enter") { e.preventDefault(); selectStep(ed.sel, true); }
      });
      // ---- add / remove / move steps: saved straight away (with any values typed so far) and undoable
      const numOf = (path) => path.filter((_, i) => i % 2 === 1).map(i => i + 1).join(".");
      async function structural(body, doneText) {
        form.querySelectorAll(".wb-add-b, .wb-del").forEach(b => b.disabled = true);
        msg("Saving…");
        try {
          const r = await api("/api/steps", { plan: cfg.plan, key, changes: changes(), ...body });
          try {
            sessionStorage.setItem("gp-wb-sel", r.path ? numOf(r.path) : "");
            sessionStorage.setItem("gp-toast", JSON.stringify({ text: doneText(r), undo: { token: r.undo } }));
          } catch {}
          location.reload();  // the editor opens again on this workout, with the new step selected
        } catch (e) {
          form.querySelectorAll(".wb-add-b, .wb-del").forEach(b => b.disabled = false);
          msg(cleanErr(e.message), true);
        }
      }
      form.addEventListener("click", (e) => {  // quick RPE buttons fill (or clear) the RPE box
        const b = e.target.closest("[data-rpe]");
        if (!b) return;
        const input = $(b.dataset.for);
        input.value = input.value === b.dataset.rpe ? "" : b.dataset.rpe;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      });
      form.addEventListener("input", (e) => {  // keep the quick buttons in step with the box
        const el = e.target.closest(".wb-rpe input");
        if (el) el.closest(".wb-rpe").querySelectorAll("[data-rpe]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.rpe === el.value.trim())));
      });
      form.addEventListener("click", (e) => {
        const b = e.target.closest("[data-add]");
        if (!b) return;
        const label = ADD_PRESETS.find(([k]) => k === b.dataset.add)[1].toLowerCase();
        const inBlock = b.closest("[data-in]")?.dataset.in;  // "Add to this block": after the block's last step
        const kids = inBlock ? kidsOf(inBlock).filter(k => k.depth === 1) : [];
        const after = inBlock && kids.length ? pathOf(kids[kids.length - 1].num) : ed.sel ? pathOf(ed.sel) : null;
        structural({ op: "add", preset: b.dataset.add, after },
          () => `Added ${b.dataset.add === "repeat" ? "a repeat block" : `${/^[aeiou]/.test(label) ? "an" : "a"} ${label} step`}${inBlock ? ` to block ${inBlock}` : ""}. Set its values on the right.`);
      });
      form.addEventListener("click", (e) => {
        const b = e.target.closest("[data-del]");
        if (!b) return;
        const r = rowBy[b.dataset.del];
        structural({ op: "delete", path: pathOf(b.dataset.del) },
          () => `Removed ${r.label === "Repeat" ? "repeat block" : "step"} ${b.dataset.del} (${r.label.toLowerCase()}).`);
      });
      wireEditorDrag(ed);

      form.onsubmit = async (e) => {
        e.preventDefault();
        const list = changes();
        if (!list.length) { msg("Nothing changed yet."); return; }
        $("ef-save").disabled = true; msg("Saving…");
        try {
          const r = await api("/api/edit", { plan: cfg.plan, key, changes: list });
          reloadWith(`Saved ${r.title}.${inWindow(r.key) ? " Send it to Garmin to update your watch." : ""}`, r.key, r.undo);
        } catch (err) { $("ef-save").disabled = false; msg(cleanErr(err.message), true); }
      };

      draw.drawTotals();
      selectStep(ed.sel);
      // Garmin's zone ranges for the zone dropdowns (cached by the app for a few minutes; skipped when offline)
      if (!V.hasGarminZones()) {
        api("/api/thresholds", { plan: cfg.plan }).then(r => {
          thr = r; V.setGarminZones(r.garmin);
          if (document.contains(form)) fields.refreshZones();
        }).catch(() => {});
      }
    }
    window.addEventListener("gp:view", (e) => { if (e.detail === "edit") editPage(view.editKey()); });
    if (view.view === "edit") editPage(view.editKey());

    function skipWorkout(key) {
      const s = view.PLAN.sessions.find(x => x.key === key);
      const quick = ["Sick", "Injury", "Travel", "Tired", "Too busy", "Weather"];
      openDialog(`Skip this workout?`, `<div class="ef">
          <p style="margin:0"><b>${esc(s.title)}</b>, ${esc(view.longDate(view.parse(s.date)))}</p>
          <label class="big">Reason <input id="skip-reason" maxlength="100" placeholder="e.g. sick, travel"></label>
          <div class="quick">${quick.map(q => `<button type="button" class="chipbtn" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>
          <p class="fine" style="margin:0">The workout stays in the plan (greyed out), is left out of the totals, and is not sent to Garmin.
            ${state_on_garmin(key) ? "It is on your Garmin now: it will be removed the next time you send." : ""} You can un-skip it any time.</p>
        </div>`,
        [{ label: "Cancel", kind: "ghost", close: true }, { label: "Skip workout", run: save }]);
      $("gp-dlg-body").querySelectorAll("[data-q]").forEach(b => b.onclick = () => { $("skip-reason").value = b.dataset.q.toLowerCase(); save(); });
      enterSaves(save);
      $("skip-reason").focus();
      function save() {
        const reason = $("skip-reason").value.trim();
        if (!reason) { dlgSay("Give a short reason, or pick one.", true); $("skip-reason").focus(); return; }
        saveEdit(key, [{ path: ["skipped"], value: reason }], (r) => `Skipped ${r.title}.`);
      }
    }

    async function unskipWorkout(key) {
      try {
        const r = await api("/api/edit", { plan: cfg.plan, key, changes: [{ path: ["skipped"], value: "" }] });
        reloadWith(`${r.title} is back in the plan.${inWindow(r.key) ? " Send it to Garmin to put it on your watch." : ""}`, r.key, r.undo);
      } catch (e) { view.showToast(cleanErr(e.message), null, true); }
    }
    async function markDone(key, done) {
      try {
        const r = await api("/api/edit", { plan: cfg.plan, key, changes: [{ path: ["completed"], value: done ? "true" : "" }] });
        reloadWith(done ? `Marked ${r.title} as done.` : `${r.title} is no longer marked as done.`, r.key, r.undo);
      } catch (e) { view.showToast(cleanErr(e.message), null, true); }
    }
    const state_on_garmin = (key) => view.state.status[key] === "on_garmin" || view.state.status[key] === "will_update";
    function inWindow(key) {
      const s = view.PLAN.sessions.find(x => x.key === key);
      if (!s) return false;
      const t0 = todayIso(), end = isoDay(addDays(view.parse(t0), cfg.horizon - 1));
      return s.date >= t0 && s.date <= end;
    }
    cfg.act = (action, key) => {
      if (!key) return;
      if (action === "edit") location.hash = "#edit/" + encodeURIComponent(key);
      else if (action === "skip") skipWorkout(key);
      else if (action === "unskip") unskipWorkout(key);
      else if (action === "done" || action === "undone") markDone(key, action === "done");
    };

