    // ---------------------------------------------------------------- workout editor: drag to reorder
    // In the graph a step (or a whole repeat block) moves among the top-level steps; in the list a row moves
    // among its siblings (top-level steps, or the steps of one repeat block). A drop saves straight away.
    function wireEditorDrag(ed) {
      const { rows, rowBy, order, topOf, form } = ed, graph = $("wb-graph"), list = $("wb-list");
      const parentOf = (num) => num.includes(".") ? num.slice(0, num.lastIndexOf(".")) : "";
      const siblings = (num) => rows.filter(r => parentOf(r.num) === parentOf(num)).map(r => r.num);
      const nameOf = (num) => rowBy[num].label === "Repeat" ? `repeat block ${num}` : `${rowBy[num].label.toLowerCase()} (step ${num})`;
      let drag = null;  // {num, from}
      function moveTo(num, to) {
        const from = siblings(num).indexOf(num);
        drag = null; clearMarks();
        if (to === from || to < 0) return;
        ed.structural({ op: "move", path: ed.pathOf(num), to }, () => `Moved the ${nameOf(num)} to position ${to + 1}${parentOf(num) ? ` in block ${parentOf(num)}` : ""}.`);
      }
      function clearMarks() {
        graph.classList.remove("dragging");
        graph.querySelector(".wb-drop")?.remove();
        form.querySelectorAll(".wb-row.drop-before, .wb-row.drop-after, .wb-row.drag-src").forEach(li => li.classList.remove("drop-before", "drop-after", "drag-src"));
      }
      const startDrag = (e, num) => {
        drag = { num, from: siblings(num).indexOf(num) };
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", num);
      };

      // graph: the top-level units, each with its left/right edge in pixels
      function units() {
        const g = graph.getBoundingClientRect();
        return order.map(num => {
          const els = [...graph.querySelectorAll(".wb-blk")].filter(b => topOf(b.dataset.num) === num);
          const rs = els.map(b => b.getBoundingClientRect());
          return rs.length ? { num, l: Math.min(...rs.map(r => r.left)) - g.left, r: Math.max(...rs.map(r => r.right)) - g.left } : null;
        }).filter(Boolean);
      }
      function graphTarget(e) {
        const x = e.clientX - graph.getBoundingClientRect().left;
        const others = units().filter(u => u.num !== drag.num);
        const to = others.filter(u => (u.l + u.r) / 2 < x).length;
        const edge = to === 0 ? (others[0] ? others[0].l : 0) : others[to - 1].r;
        return { to, edge };
      }
      graph.addEventListener("dragstart", (e) => {
        const b = e.target.closest("[data-num]");
        if (!b) return;
        startDrag(e, topOf(b.dataset.num));
        graph.classList.add("dragging");
      });
      graph.addEventListener("dragover", (e) => {
        if (!drag || parentOf(drag.num)) return;
        e.preventDefault();
        const { edge } = graphTarget(e);
        let m = graph.querySelector(".wb-drop");
        if (!m) { m = document.createElement("i"); m.className = "wb-drop"; graph.append(m); }
        m.style.left = `${edge}px`;
      });
      graph.addEventListener("drop", (e) => {
        if (!drag || parentOf(drag.num)) return;
        e.preventDefault();
        moveTo(drag.num, graphTarget(e).to);
      });

      // list
      list.addEventListener("dragstart", (e) => {
        const b = e.target.closest("[data-num]");
        if (!b) return;
        startDrag(e, b.dataset.num);
        b.closest(".wb-row").classList.add("drag-src");
      });
      function listTarget(e) {
        const b = e.target.closest("[data-num]");
        if (!b || !drag) return null;
        // over a step inside a block while moving a top-level step: aim at the block itself
        let num = b.dataset.num;
        if (!parentOf(drag.num)) num = topOf(num);
        if (parentOf(num) !== parentOf(drag.num) || num === drag.num) return null;
        // the target's rows: one row, or for a repeat block (when moving top-level steps) the block and its steps
        const lis = [...form.querySelectorAll(".wb-row button")]
          .filter(x => parentOf(drag.num) ? x.dataset.num === num : topOf(x.dataset.num) === num).map(x => x.closest(".wb-row"));
        const top = lis[0].getBoundingClientRect().top, bottom = lis[lis.length - 1].getBoundingClientRect().bottom;
        const after = e.clientY > (top + bottom) / 2;
        const sibs = siblings(drag.num), j = sibs.indexOf(num);
        let to = after ? j + 1 : j;
        if (to > drag.from) to--;
        return { to, li: after ? lis[lis.length - 1] : lis[0], after };
      }
      list.addEventListener("dragover", (e) => {
        const t = listTarget(e);
        form.querySelectorAll(".wb-row.drop-before, .wb-row.drop-after").forEach(li => li.classList.remove("drop-before", "drop-after"));
        if (!t) return;
        e.preventDefault();
        t.li.classList.add(t.after ? "drop-after" : "drop-before");
      });
      list.addEventListener("drop", (e) => {
        const t = listTarget(e);
        if (!t) return;
        e.preventDefault();
        moveTo(drag.num, t.to);
      });
      form.addEventListener("dragend", () => { drag = null; clearMarks(); });
    }

