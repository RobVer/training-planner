  // ---------------------------------------------------------------- moving workouts (local app only)
  function blockedDay(d) {
    const name = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"][d.getUTCDay()];
    return (PLAN.blocked || []).includes(name);
  }
  function requestMove(key, to) {
    const s = PLAN.sessions.find(x => x.key === key);
    if (!s || s.date === to) return;
    if (window.GP_LIVE && typeof window.GP_LIVE.move === "function") window.GP_LIVE.move(key, to, s);
  }
  let dragKey = null;
  const clearDrop = () => document.querySelectorAll(".drop-ok, .drop-no").forEach(el => el.classList.remove("drop-ok", "drop-no"));
  $("cal").addEventListener("dragstart", (e) => {
    const c = e.target.closest(".chip[draggable='true']");
    if (!c) return;
    dragKey = c.dataset.key;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", dragKey);
    c.classList.add("dragging");
  });
  $("cal").addEventListener("dragend", (e) => {
    const c = e.target.closest(".chip"); if (c) c.classList.remove("dragging");
    dragKey = null; clearDrop();
  });
  // Within the same day, dropping on another workout puts it before or after that one (the order of a day's
  // workouts is the order they're done in); anywhere else in the day puts it last. On another day: a date move.
  const sameDayTarget = (e, day) => {
    const s = PLAN.sessions.find(x => x.key === dragKey);
    if (!s || s.date !== day.dataset.date) return null;
    const chip = e.target.closest(".chip");
    if (!chip || chip.dataset.key === dragKey) return { before: null, chip: null };
    const r = chip.getBoundingClientRect(), after = e.clientY > r.top + r.height / 2;
    // the day's other workouts in order; drop before this one, or before the one after it (null = last)
    const others = [...day.querySelectorAll(".chip")].map(c => c.dataset.key).filter(k => k !== dragKey);
    const i = others.indexOf(chip.dataset.key);
    return { before: after ? (others[i + 1] || null) : chip.dataset.key, chip, after };
  };
  $("cal").addEventListener("dragover", (e) => {
    const day = e.target.closest(".day[data-date]");
    if (!dragKey || !day) return;
    clearDrop();
    document.querySelectorAll(".chip.drop-before, .chip.drop-after").forEach(c => c.classList.remove("drop-before", "drop-after"));
    if (day.dataset.nodrop) { day.classList.add("drop-no"); e.dataTransfer.dropEffect = "none"; return; }
    e.preventDefault();  // allow the drop
    e.dataTransfer.dropEffect = "move";
    const t = sameDayTarget(e, day);
    if (t && t.chip) t.chip.classList.add(t.after ? "drop-after" : "drop-before");
    else day.classList.add("drop-ok");
  });
  $("cal").addEventListener("dragleave", (e) => {
    const day = e.target.closest(".day"); if (day && !day.contains(e.relatedTarget)) day.classList.remove("drop-ok", "drop-no");
  });
  $("cal").addEventListener("drop", (e) => {
    const day = e.target.closest(".day[data-date]");
    const key = dragKey || e.dataTransfer.getData("text/plain");
    const t = day && dragKey ? sameDayTarget(e, day) : null;
    clearDrop();
    document.querySelectorAll(".chip.drop-before, .chip.drop-after").forEach(c => c.classList.remove("drop-before", "drop-after"));
    if (!day || !key) return;
    e.preventDefault();
    if (t) {  // same day: change the order
      const list = PLAN.sessions.filter(x => x.date === day.dataset.date).map(x => x.key);
      const now = list.indexOf(key), next = list[now + 1] || null;
      if ((t.before || null) === next || t.before === key) return;  // dropped where it already is
      if (window.GP_LIVE && window.GP_LIVE.reorder) window.GP_LIVE.reorder(key, t.before || null);
      return;
    }
    if (day.dataset.nodrop) { showToast(`Can't move it there: ${day.dataset.nodrop}.`, null, true); return; }
    requestMove(key, day.dataset.date);
  });
  $("sheet").addEventListener("submit", (e) => {
    if (e.target.id !== "move-form") return;
    e.preventDefault();
    const to = $("move-date").value;
    if (!to) return;
    if (blockedDay(parse(to))) { showToast("That day is kept free in this plan; pick another day.", null, true); return; }
    if ($("sheet-more")) $("sheet-more").open = false;
    requestMove(state.selected, to);
  });

  // Toast with optional Undo (also used by the local app after a move)
  let toastTimer = null;
  function showToast(text, undo, isError) {
    $("toast-text").textContent = text;
    $("toast").className = "toast" + (isError ? " err" : "");
    $("toast-undo").hidden = !undo;
    $("toast-undo").onclick = () => { hideToast(); undo(); };
    $("toast").hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(hideToast, undo ? 12000 : 6000);
  }
  function hideToast() { $("toast").hidden = true; }
