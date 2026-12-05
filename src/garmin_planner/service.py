"""Planner operations on top of a GarminClient: diff, apply, clear.

Safety model
------------
* Only workouts whose name starts with ``[plan:<id>]`` are ever modified.
  Manually created workouts are listed but never touched.
* Every write is two-phase: a dry run returns a full preview plus a short
  ``confirmation_code`` that fingerprints the exact change set. The write
  only runs when called again with ``confirm=True`` and the same code; if the
  plan or the Garmin calendar changed in between, the code no longer matches
  and nothing is written.
* Rolling window: only sessions from today through today + horizon - 1 are
  put on the Garmin calendar, so the watch never holds more than about a
  week of planned workouts. Re-running ``apply`` (e.g. daily) rolls the
  window forward and is idempotent.
* Workouts dated before today are never changed by ``apply``.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .garmin_client import GarminClient, GarminError, ScheduledWorkout
from .mapping import build_workout, content_hash, parse_marker, session_block
from .plan import Plan, Session, tag_for

log = logging.getLogger(__name__)


def today_in(tz: str | None) -> date:
    """Today's date in a timezone (IANA name, e.g. 'Europe/Amsterdam'), or on this computer's clock when None."""
    return datetime.now(ZoneInfo(tz)).date() if tz else datetime.now().astimezone().date()


def code_for(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:8]


class ConfirmationError(Exception):
    pass


# --------------------------------------------------------------------------- apply


@dataclass
class Removal:
    scheduled: ScheduledWorkout
    reason: str


@dataclass
class ChangeSet:
    plan: Plan
    today: date
    window_end: date
    create: list[tuple[Session, str]] = field(default_factory=list)  # (session, reason)
    keep: list[tuple[Session, ScheduledWorkout]] = field(default_factory=list)
    remove: list[Removal] = field(default_factory=list)
    later: list[Session] = field(default_factory=list)  # in plan, after the window
    past: list[Session] = field(default_factory=list)  # in plan, before today (untouched)
    manual_in_window: list[ScheduledWorkout] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.create or self.remove)

    def fingerprint_lines(self) -> list[str]:
        lines = [f"plan={self.plan.id}", f"window={self.today}..{self.window_end}"]
        lines += [f"create {s.date} {s.key} {content_hash(self.plan, s)}" for s, _ in self.create]
        lines += [f"remove {r.scheduled.schedule_id} {r.scheduled.workout_id}" for r in self.remove]
        return lines

    @property
    def confirmation_code(self) -> str:
        return code_for(self.fingerprint_lines())

    def render(self) -> str:
        p = self.plan
        out = [
            f"Plan '{p.name}' (id {p.id}). Rolling window: {self.today} to {self.window_end}.",
            f"Summary: create {len(self.create)}, remove {len(self.remove)}, "
            f"unchanged {len(self.keep)}, later (outside window) {len(self.later)}, past {len(self.past)}.",
            "",
        ]
        if self.remove:
            out.append("WILL REMOVE from Garmin (unschedule + delete the plan's own workout):")
            for r in self.remove:
                s = r.scheduled
                out.append(f"  - {s.date}  {s.name}  (schedule id {s.schedule_id}, workout id {s.workout_id}): {r.reason}")
            out.append("")
        if self.create:
            out.append("WILL CREATE AND SCHEDULE:")
            for s, reason in self.create:
                out.append(session_block(p, s, status=reason))
            out.append("")
        if self.keep:
            out.append("Already on Garmin and identical (no change):")
            out += [f"  - {s.date}  {p.workout_name(s)}" for s, _ in self.keep]
            out.append("")
        if self.manual_in_window:
            out.append("Your other workouts in this window (never touched):")
            out += [f"  - {m.date}  {m.name}" for m in self.manual_in_window]
            out.append("")
        if self.later:
            nxt = min(s.date for s in self.later)
            out.append(f"{len(self.later)} later sessions are not scheduled yet; they are added as the "
                       f"window rolls forward (next: {nxt}). Run apply_plan again on or after "
                       f"{nxt - timedelta(days=(self.window_end - self.today).days)}.")
        return "\n".join(out).rstrip() + "\n"


def compute_changes(plan: Plan, client: GarminClient, *, horizon_days: int, today: date | None = None) -> ChangeSet:
    today = today or today_in(plan.timezone)
    window_end = today + timedelta(days=horizon_days - 1)
    cs = ChangeSet(plan=plan, today=today, window_end=window_end)
    prefix = plan.tag + " "

    active = [s for s in plan.sessions if not s.skipped]  # skipped sessions are kept off Garmin
    skipped = {s.key: s for s in plan.sessions if s.skipped}
    by_key = {s.key: s for s in active}
    in_window = [s for s in active if today <= s.date <= window_end]
    cs.past = [s for s in active if s.date < today]
    cs.later = [s for s in active if s.date > window_end]

    look_until = max(window_end, plan.end_date)
    # One entry per schedule id: removing the same scheduled workout twice fails on the second try
    # and would stop the whole apply before anything new is created.
    scheduled = list({w.schedule_id: w for w in client.list_scheduled(today, look_until)}.values())
    ours =[w for w in scheduled if w.name.startswith(prefix)]
    cs.manual_in_window = [w for w in scheduled if not w.name.startswith(prefix) and w.date <= window_end.isoformat()]

    # Identify which session each of our scheduled workouts belongs to.
    matched: dict[str, list[tuple[ScheduledWorkout, dict | None]]] = {}
    meta_by_schedule: dict[int, dict | None] = {}
    for w in ours:
        meta = parse_marker(client.get_workout_description(w.workout_id)) if w.workout_id else None
        if meta and meta["plan"] != plan.id:
            meta = None
        meta_by_schedule[w.schedule_id] = meta
        matched.setdefault(meta["session"] if meta else f"?{w.schedule_id}", []).append((w, meta))

    claimed: set[int] = set()
    for s in sorted(in_window, key=lambda s: s.date):
        want_hash = content_hash(plan, s)
        candidates = matched.get(s.key, [])
        exact = [(w, m) for w, m in candidates if w.date == s.date.isoformat() and m and m["hash"] == want_hash]
        if exact:
            w, _ = exact[0]
            cs.keep.append((s, w))
            claimed.add(w.schedule_id)
        else:
            cs.create.append((s, "updated" if candidates else "new"))

    for w in ours:
        if w.schedule_id in claimed:
            continue
        meta = meta_by_schedule.get(w.schedule_id)
        session = by_key.get(meta["session"]) if meta else None
        same = bool(session and w.date == session.date.isoformat() and meta["hash"] == content_hash(plan, session))
        if same and w.date > window_end.isoformat():
            continue  # already correct, just beyond the window: leave it
        if session is None and meta and meta["session"] in skipped:
            reason = f"skipped in the plan ({skipped[meta['session']].skipped})"
        elif session is None:
            reason = "no longer in the plan" if meta else "tagged for this plan but not recognised"
        elif same:
            reason = "duplicate copy of a session that is already scheduled"
        elif w.date != session.date.isoformat():
            reason = f"session moved to {session.date}"
        else:
            reason = "session content changed (replaced by new version)"
        cs.remove.append(Removal(w, reason))

    cs.remove.sort(key=lambda r: r.scheduled.date)
    return cs


@dataclass
class ApplyResult:
    created: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def render(self) -> str:
        out = []
        if self.removed:
            out.append("Removed:")
            out += [f"  - {x}" for x in self.removed]
        if self.created:
            out.append("Created and scheduled:")
            out += [f"  - {x}" for x in self.created]
        if self.errors:
            out.append("ERRORS (stopped at first failure; nothing after it was attempted):")
            out += [f"  - {x}" for x in self.errors]
        return "\n".join(out) or "Nothing to do."


def _remove_managed(client: GarminClient, w: ScheduledWorkout, tag: str) -> None:
    if not w.name.startswith(tag + " "):
        raise GarminError(f"refusing to touch unmanaged workout '{w.name}'")
    client.unschedule(w.schedule_id)
    if w.workout_id:
        client.delete_workout(w.workout_id)


def execute(cs: ChangeSet, client: GarminClient) -> ApplyResult:
    res = ApplyResult()
    tag = cs.plan.tag
    try:
        for r in cs.remove:
            _remove_managed(client, r.scheduled, tag)
            res.removed.append(f"{r.scheduled.date} {r.scheduled.name}")
        for s, _ in cs.create:
            payload = build_workout(cs.plan, s)
            wid = client.create_workout(payload)
            try:
                sid = client.schedule_workout(wid, s.date)
            except GarminError as e:
                # Roll back the template so no unscheduled orphan is left behind.
                try:
                    client.delete_workout(wid)
                except GarminError:
                    log.warning("Could not roll back workout %s", wid)
                raise GarminError(f"scheduling '{payload['workoutName']}' on {s.date} failed: {e}. "
                                  "If Garmin mentions a limit, the calendar or watch is full: "
                                  "lower horizon_days or remove old workouts.") from None
            res.created.append(f"{s.date} {payload['workoutName']} (workout {wid}, schedule {sid})")
    except GarminError as e:
        res.errors.append(str(e))
    return res


def apply_plan(plan: Plan, client: GarminClient, *, horizon_days: int, confirm: bool = False,
               confirmation_code: str | None = None, today: date | None = None) -> str:
    cs = compute_changes(plan, client, horizon_days=horizon_days, today=today)
    preview = cs.render()
    if not cs.has_changes:
        return "DRY RUN: nothing to change.\n\n" + preview
    if not confirm:
        return (f"DRY RUN: nothing was written.\n\n{preview}\n"
                f"To write exactly these changes, call again with confirm=true and "
                f"confirmation_code=\"{cs.confirmation_code}\".")
    if confirmation_code != cs.confirmation_code:
        raise ConfirmationError(
            "confirmation_code does not match the current change set (the plan or the Garmin calendar "
            "changed, or no dry run was done). Nothing was written. Current preview:\n\n" + preview
            + f"\nNew confirmation_code: \"{cs.confirmation_code}\"")
    result = execute(cs, client)
    return "APPLIED.\n\n" + result.render()


# --------------------------------------------------------------------------- clear / delete


def find_managed(client: GarminClient, plan_id: str | None, start: date, end: date) -> list[ScheduledWorkout]:
    """Scheduled workouts created by this tool (optionally for one plan) in [start, end]."""
    prefix = tag_for(plan_id) + " " if plan_id else "[plan:"
    return [w for w in client.list_scheduled(start, end) if w.name.startswith(prefix)]


def clear_set(plan_id: str, client: GarminClient, *, today: date, days_ahead: int = 62,
              include_unscheduled: bool = False):
    """What clear_plan would remove: (scheduled from today on, other tagged library workouts, code)."""
    tag = tag_for(plan_id)
    future = find_managed(client, plan_id, today, today + timedelta(days=days_ahead))
    future_ids = {w.workout_id for w in future}
    extra = []
    if include_unscheduled:
        extra = [w for w in client.list_workouts()
                 if w.name.startswith(tag + " ") and w.workout_id not in future_ids]
    lines = [f"unschedule+delete {w.schedule_id} {w.workout_id}" for w in future]
    lines += [f"delete {w.workout_id}" for w in extra]
    return future, extra, code_for([plan_id] + lines)


def clear_plan(plan_id: str, client: GarminClient, *, today: date, days_ahead: int = 62,
               include_unscheduled: bool = False, confirm: bool = False,
               confirmation_code: str | None = None) -> str:
    tag = tag_for(plan_id)
    future, extra, code = clear_set(plan_id, client, today=today, days_ahead=days_ahead,
                                    include_unscheduled=include_unscheduled)

    listing = [f"Plan {plan_id}: {len(future)} scheduled workout(s) from {today} to "
               f"{today + timedelta(days=days_ahead)} will be unscheduled and deleted:"]
    listing += [f"  - {w.date}  {w.name}  (schedule {w.schedule_id}, workout {w.workout_id})" for w in future] or ["  (none)"]
    if include_unscheduled:
        listing.append(f"{len(extra)} other workout(s) with this plan tag in your library (past or unscheduled) "
                       "will be deleted; past calendar entries disappear, recorded activities are kept:")
        listing += [f"  - {w.name}  (workout {w.workout_id})" for w in extra] or ["  (none)"]
    preview = "\n".join(listing)

    if not future and not extra:
        return "Nothing to remove.\n\n" + preview
    if not confirm:
        return (f"DRY RUN: nothing was deleted.\n\n{preview}\n\nTo delete exactly these, call again with "
                f"confirm=true and confirmation_code=\"{code}\".")
    if confirmation_code != code:
        raise ConfirmationError(f"confirmation_code does not match the current list. Nothing was deleted.\n\n"
                                f"{preview}\n\nNew confirmation_code: \"{code}\"")
    done, errors = [], []
    try:
        for w in future:
            _remove_managed(client, w, tag)
            done.append(f"{w.date} {w.name}")
        for w in extra:
            client.delete_workout(w.workout_id)
            done.append(w.name)
    except GarminError as e:
        errors.append(str(e))
    out = "Deleted:\n" + "\n".join(f"  - {x}" for x in done)
    if errors:
        out += "\nERRORS (stopped):\n" + "\n".join(f"  - {x}" for x in errors)
    return out


def delete_scheduled(schedule_id: int, client: GarminClient, *, around: date, confirm: bool = False,
                     confirmation_code: str | None = None, days: int = 62) -> str:
    candidates = [w for w in find_managed(client, None, around - timedelta(days=days), around + timedelta(days=days))
                  if w.schedule_id == schedule_id]
    if not candidates:
        return (f"No workout created by garmin-planner with schedule id {schedule_id} within {days} days of "
                f"{around}. Only workouts tagged [plan:...] can be deleted with this tool.")
    w = candidates[0]
    code = code_for([f"delete {w.schedule_id} {w.workout_id} {w.date}"])
    desc = f"{w.date}  {w.name}  (schedule {w.schedule_id}, workout {w.workout_id})"
    if not confirm:
        return (f"DRY RUN: will unschedule and delete:\n  - {desc}\n\nCall again with confirm=true and "
                f"confirmation_code=\"{code}\".")
    if confirmation_code != code:
        raise ConfirmationError(f"confirmation_code mismatch; nothing deleted. New code: \"{code}\"")
    tag = w.name.split(" ", 1)[0]
    _remove_managed(client, w, tag)
    return f"Deleted: {desc}"
