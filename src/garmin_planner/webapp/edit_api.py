"""Endpoints that change the plan file. Every write can be undone (until the file changes again)."""

from __future__ import annotations

import logging
import secrets
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from .. import service
from ..export import plan_data
from ..plan import PlanError, fmt_pace, parse_pace, parse_plan_text
from ..plan_edit import (add_session_text, delete_step_text, ease_session_text, edit_paths_text, edit_session,
                         edit_session_text, insert_step_text, move_session, move_step_text, preset_step,
                         reorder_session_text, session_fields, write_atomic)
from ..retarget import _walk_timed, _with_athlete, retarget_text

if TYPE_CHECKING:
    from .app import PlannerApp

log = logging.getLogger(__name__)
UNDO_KEEP = 20  # the most recent edits that can still be undone


def _changes(body: dict) -> list[dict]:
    changes = body.get("changes") or []
    if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
        raise ValueError("'changes' must be a list of {path, value}")
    return changes


def _date(value, error: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ValueError(error) from None


class EditApi:
    """Mixed into PlannerApp; uses its plan_path(), load() and _undo."""

    def _write(self: PlannerApp, path: Path, before: str, after: str) -> str:
        """Write the new text and remember the old one; returns the undo token."""
        write_atomic(path, after)
        return self._remember(path, before, after)

    def _remember(self: PlannerApp, path: Path, before: str, after: str) -> str:
        token = secrets.token_hex(8)
        self._undo[token] = (path, before, after)
        while len(self._undo) > UNDO_KEEP:
            self._undo.pop(next(iter(self._undo)))
        return token

    def api_move(self: PlannerApp, body: dict) -> dict:
        """Move one workout to another date in the plan file (drag and drop / 'Move to')."""
        path = self.plan_path(body.get("plan"))
        r = move_session(path, str(body.get("key")), _date(body.get("to"), "'to' must be a date (YYYY-MM-DD)"))
        log.info("Moved %s (%s) from %s to %s in %s", r.title, r.sport, r.old_date, r.new_date, path.name)
        return {"key": r.new_key, "old_key": r.old_key, "title": r.title, "sport": r.sport,
                "from": r.old_date.isoformat(), "to": r.new_date.isoformat()}

    def api_session(self: PlannerApp, body: dict) -> dict:
        """Editable values of one workout (for the edit form)."""
        _, plan = self.load(body.get("plan"))
        return session_fields(plan, str(body.get("key")))

    def api_edit(self: PlannerApp, body: dict) -> dict:
        """Change values of one workout in the plan file (title, notes, steps, skipped)."""
        path = self.plan_path(body.get("plan"))
        if not isinstance(body.get("changes"), list):
            raise ValueError("'changes' must be a list of {path, value}")
        changes, key = _changes(body), str(body.get("key"))
        if body.get("preview"):
            return self._edit_preview(path, key, changes)
        r, before, after = edit_session(path, key, changes)
        log.info("Edited %s in %s: %s", r.key, path.name, ", ".join(r.changed))
        return {"key": r.key, "title": r.title, "changed": r.changed, "undo": self._remember(path, before, after)}

    @staticmethod
    def _edit_preview(path: Path, key: str, changes: list[dict]) -> dict:
        """What the workout would look like with these changes (steps, profile, duration), without saving.

        Lets the editor redraw its graph while you type. Invalid values raise like a real save would."""
        text = path.read_bytes().decode("utf-8")
        try:
            _, plan, _ = edit_session_text(text, key, changes)
        except PlanError as e:
            if e.errors != ["nothing changed"]:
                raise
            plan = parse_plan_text(text)
        s = next((x for x in plan_data(plan)["sessions"] if x["key"] == key), None)
        if s is None:
            raise ValueError(f"No workout '{key}' in this plan.")
        return {"session": s}

    def api_steps(self: PlannerApp, body: dict) -> dict:
        """Add a preset step after a step (op "add"), remove one (op "delete") or move one within its list
        (op "move", with "to"), saving any value changes typed in the builder first, in the same write."""
        path = self.plan_path(body.get("plan"))
        key, op, changes = str(body.get("key")), body.get("op"), _changes(body)
        before = path.read_bytes().decode("utf-8")
        text = edit_session_text(before, key, changes)[0] if changes else before
        if op == "add":
            step = preset_step(parse_plan_text(text), key, str(body.get("preset")))
            after = body.get("after")
            text, plan, new_path = insert_step_text(text, key, after if isinstance(after, list) else None, step)
        elif op == "delete":
            text, plan = delete_step_text(text, key, body.get("path") or [])
            new_path = None
        elif op == "move":
            text, plan, new_path = move_step_text(text, key, body.get("path") or [], body.get("to"))
        else:
            raise ValueError("'op' must be 'add', 'delete' or 'move'")
        token = self._write(path, before, text)
        log.info("%s a step in %s of %s", {"add": "Added", "delete": "Removed", "move": "Moved"}[op], key, path.name)
        s = next(x for x in plan.sessions if x.key == key)
        return {"key": key, "title": s.title, "path": new_path, "undo": token}

    def api_undo(self: PlannerApp, body: dict) -> dict:
        """Put a plan file back as it was before one edit, if nothing changed it since."""
        token = str(body.get("token"))
        entry = self._undo.get(token)
        if entry is None:
            raise ValueError("This change can no longer be undone.")
        path, before, after = entry
        if path.read_bytes().decode("utf-8") != after:
            raise ValueError("The plan was changed again since, so this can't be undone here.")
        write_atomic(path, before)
        del self._undo[token]
        log.info("Undid an edit in %s", path.name)
        return {"ok": True}

    def api_retarget(self: PlannerApp, body: dict) -> dict:
        """Preview (default) or apply (confirm=true) new FTP / 5k-based paces to this plan's future workouts."""
        path = self.plan_path(body.get("plan"))
        text = path.read_bytes().decode("utf-8")
        _, plan = self.load(body.get("plan"))
        ftp = body.get("ftp_w")
        try:
            ftp = int(ftp) if ftp not in (None, "") else None
        except (TypeError, ValueError):
            raise ValueError("FTP must be a whole number of watts") from None
        new_text, r = retarget_text(text, today=service.today_in(plan.timezone), ftp_w=ftp,
                                    pace_from=body.get("pace_from") or None, pace_to=body.get("pace_to") or None)
        out = {"groups": r.summary(), "sessions": len(r.sessions)}
        if not body.get("confirm"):
            return out
        token = self._write(path, text, new_text)
        log.info("Retargeted %s (ftp=%s, 5k %s -> %s): %d workouts", path.name, ftp, body.get("pace_from"),
                 body.get("pace_to"), len(r.sessions))
        return {**out, "undo": token}

    def api_add_session(self: PlannerApp, body: dict) -> dict:
        """Add a new workout on a date (the calendar's +): a starter workout to build on in the editor."""
        path = self.plan_path(body.get("plan"))
        day = _date(body.get("date"), "date must be YYYY-MM-DD")
        before = path.read_bytes().decode("utf-8")
        after, _, key = add_session_text(before, day, str(body.get("sport")), str(body.get("title") or ""))
        token = self._write(path, before, after)
        log.info("Added workout %s to %s", key, path.name)
        return {"key": key, "undo": token}

    def api_reorder(self: PlannerApp, body: dict) -> dict:
        """Change the order of a day's workouts: put `key` before `before` (or last of the day when before is null)."""
        path = self.plan_path(body.get("plan"))
        before = path.read_bytes().decode("utf-8")
        after, plan = reorder_session_text(before, str(body.get("key")), body.get("before") or None)
        token = self._write(path, before, after)
        log.info("Reordered %s in %s", body.get("key"), path.name)
        s = next(x for x in plan.sessions if x.key == body.get("key"))
        return {"key": s.key, "title": s.title, "undo": token}

    def api_ease(self: PlannerApp, body: dict) -> dict:
        """'Make it easier' for one workout (low readiness): the changes in words (dry run), or, with confirm,
        written to the plan file."""
        path = self.plan_path(body.get("plan"))
        key = str(body.get("key"))
        before = path.read_bytes().decode("utf-8")
        after, plan, said = ease_session_text(before, key)
        s = next(x for x in plan.sessions if x.key == key)
        out = {"key": key, "title": s.title, "changes": said}
        if not body.get("confirm"):
            return out
        token = self._write(path, before, after)
        log.info("Made %s easier in %s: %s", key, path.name, "; ".join(said))
        return {**out, "undo": token}

    def api_set_thresholds(self: PlannerApp, body: dict) -> dict:
        """Store run threshold pace and/or threshold heart rate in the plan (dry run unless confirm).
        Targets in % of threshold and pace zones follow them; the preview counts those steps from today on."""
        path = self.plan_path(body.get("plan"))
        text = path.read_bytes().decode("utf-8")
        _, plan = self.load(body.get("plan"))
        wanted = []
        if body.get("threshold_pace_s"):
            wanted.append((("athlete", "threshold_pace"), fmt_pace(int(body["threshold_pace_s"]))))
        if body.get("threshold_hr"):
            wanted.append((("athlete", "threshold_hr"), int(body["threshold_hr"])))
        a = plan.athlete
        wanted = [(p, v) for p, v in wanted
                  if not (p[1] == "threshold_pace" and a.threshold_pace and parse_pace(a.threshold_pace) == parse_pace(v))
                  and not (p[1] == "threshold_hr" and a.threshold_hr == v)]
        if not wanted:
            raise PlanError(["nothing to change: the plan already uses these thresholds"])
        today = service.today_in(plan.timezone)
        pace_steps = hr_steps = 0
        for s in plan.sessions:
            if s.date >= today:
                for _, st in _walk_timed(s.steps):
                    t = st.target
                    if t is not None:
                        pace_steps += t.pace_pct_threshold is not None or t.pace_zone is not None
                        hr_steps += t.hr_pct_threshold is not None
        out = {"old": {"threshold_pace": a.threshold_pace, "threshold_hr": a.threshold_hr},
               "new": {p[1]: v for p, v in wanted}, "pace_steps": pace_steps, "hr_steps": hr_steps}
        if not body.get("confirm"):
            return out
        new_text, _ = edit_paths_text(text, _with_athlete(text, wanted))
        token = self._write(path, text, new_text)
        log.info("Set thresholds in %s: %s", path.name, out["new"])
        return {**out, "undo": token}
