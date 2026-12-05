"""Endpoints that read from or write to Garmin Connect (writes only with a confirmation code)."""

from __future__ import annotations

import json
import logging
import time
from datetime import timedelta
from typing import TYPE_CHECKING

from .. import service
from ..fitness import HISTORY_DAYS, fitness_series
from ..loadcheck import check_items, demanding
from ..garmin_client import AuthRequired, GarminError, summarize_activity
from ..intervals import compare
from ..plan import PlanError, load_plan_file, validate
from ..progress import progress_report
from ..retarget import _walk_timed
from ..strength import lifts, logged_points, main_lifts, planned_points

if TYPE_CHECKING:
    from .app import PlannerApp

log = logging.getLogger(__name__)


class GarminApi:
    """Mixed into PlannerApp; uses its load() and client_factory."""

    THRESHOLDS_TTL_S = 15 * 60
    OVERVIEW_TTL_S = 10 * 60
    OVERVIEW_WEEKS = 8
    HISTORY_TTL_S = 10 * 60

    def api_preview(self: PlannerApp, body: dict) -> dict:
        _, plan = self.load(body.get("plan"))
        cs = service.compute_changes(plan, self.client_factory(), horizon_days=self.settings.horizon_days)
        statuses = {s.key: "on_garmin" for s, _ in cs.keep}
        statuses.update({s.key: ("will_update" if reason == "updated" else "will_create") for s, reason in cs.create})
        return {"text": cs.render(), "has_changes": cs.has_changes, "code": cs.confirmation_code,
                "create": len(cs.create), "remove": len(cs.remove), "keep": len(cs.keep), "statuses": statuses,
                "window": [cs.today.isoformat(), cs.window_end.isoformat()],
                # Plain lists for the review dialog.
                "create_items": [{"key": s.key, "date": s.date.isoformat(), "sport": s.sport, "title": s.title,
                                  "update": reason == "updated"} for s, reason in cs.create],
                "remove_items": [{"date": r.scheduled.date, "name": r.scheduled.name, "reason": r.reason}
                                 for r in cs.remove],
                "later": len(cs.later)}

    def api_apply(self: PlannerApp, body: dict) -> dict:
        _, plan = self.load(body.get("plan"))
        text = service.apply_plan(plan, self.client_factory(), horizon_days=self.settings.horizon_days,
                                  confirm=True, confirmation_code=body.get("code"))
        ok = "ERRORS" not in text
        (log.info if ok else log.warning)("Apply %s: %s", plan.id, text.strip())
        return {"text": text, "ok": ok}

    def api_clear(self: PlannerApp, body: dict) -> dict:
        _, plan = self.load(body.get("plan"))
        confirm = bool(body.get("confirm"))
        today = service.today_in(plan.timezone)
        if not confirm:
            future, _, code = service.clear_set(plan.id, self.client_factory(), today=today)
            return {"code": code if future else None,
                    "items": [{"date": w.date, "name": w.name} for w in future]}
        text = service.clear_plan(plan.id, self.client_factory(), today=today,
                                  confirm=True, confirmation_code=body.get("code"))
        return {"text": text, "code": None}

    def api_activities(self: PlannerApp, n: int) -> list[dict]:
        return [summarize_activity(a) for a in self.client_factory().recent_activities(n)]

    def api_progress(self: PlannerApp, body: dict) -> dict:
        """Planned vs. done: each session up to today marked done / partial / missed."""
        _, plan = self.load(body.get("plan"))
        today = service.today_in(plan.timezone)
        if today < plan.start_date - timedelta(days=1):
            return progress_report(plan, [], today)  # plan has not started: nothing to fetch
        # One day either side, so a workout shifted by a day still counts.
        start, end = plan.start_date - timedelta(days=1), min(today, plan.end_date + timedelta(days=1))
        acts = [summarize_activity(a) for a in self.client_factory().activities_between(start, end)]
        return progress_report(plan, acts, today)

    def api_scheduled(self: PlannerApp, body: dict) -> dict:
        _, plan = self.load(body.get("plan"))
        today = service.today_in(plan.timezone)
        items = self.client_factory().list_scheduled(today, today + timedelta(days=13))
        return {"items": [{"date": w.date, "name": w.name, "managed": w.name.startswith("[plan:"),
                           "sport": w.sport} for w in items]}

    def _garmin_thresholds(self: PlannerApp, refresh: bool = False) -> tuple[float, dict]:
        if refresh or self._thresholds is None or time.time() - self._thresholds[0] > self.THRESHOLDS_TTL_S:
            self._thresholds = (time.time(), self.client_factory().thresholds())
        return self._thresholds

    def api_thresholds(self: PlannerApp, body: dict) -> dict:
        """Thresholds stored in Garmin Connect, next to what this plan uses."""
        _, plan = self.load(body.get("plan"))
        read_at, garmin = self._garmin_thresholds(bool(body.get("refresh")))
        today = service.today_in(plan.timezone)
        pct = pace = 0
        for s in plan.sessions:
            if s.date < today:
                continue
            for _, st in _walk_timed(s.steps):
                if st.target is not None:
                    pct += st.target.power_pct_ftp is not None
                    pace += st.target.pace is not None
        return {"garmin": garmin, "read_at": read_at,
                "plan": {"ftp_w": plan.athlete.ftp_w, "run_5k": plan.athlete.run_5k,
                         "threshold_pace_s": plan.athlete.threshold_pace_s, "threshold_hr": plan.athlete.threshold_hr,
                         "pct_ftp_steps": pct, "pace_steps": pace}}

    def api_overview(self: PlannerApp, body: dict) -> dict:
        """Top of the Activities tab: Garmin's readiness/load numbers for today and the last 8 weeks of activities."""
        _, plan = self.load(body.get("plan"))
        today = service.today_in(plan.timezone)
        c = self._overview
        if body.get("refresh") or c is None or c[1] != today.isoformat() or time.time() - c[0] > self.OVERVIEW_TTL_S:
            client = self.client_factory()
            start = today - timedelta(days=7 * self.OVERVIEW_WEEKS + 6)  # whole weeks, whatever day the week starts
            data = {"wellness": client.wellness(today),
                    "activities": [summarize_activity(a) for a in client.activities_between(start, today)],
                    "from": start.isoformat(), "today": today.isoformat()}
            self._overview = c = (time.time(), today.isoformat(), data)
        return {**c[2], "read_at": c[0]}

    def api_intervals(self: PlannerApp, body: dict) -> dict:
        """Planned vs. actual per interval for one done workout (its matched activity's laps)."""
        _, plan = self.load(body.get("plan"))
        s = next((x for x in plan.sessions if x.key == body.get("key")), None)
        if s is None:
            raise ValueError(f"No workout {body.get('key')!r} in this plan")
        try:
            aid = int(body.get("activity_id"))
        except (TypeError, ValueError):
            raise ValueError("activity_id must be a number") from None
        if aid not in self._laps:
            self._laps[aid] = self.client_factory().activity_laps(aid)
        return compare(s, plan.athlete, self._laps[aid])

    # ------------------------------------------------------------------ Progress tab
    def _history(self: PlannerApp, today, refresh: bool = False) -> tuple[float, list[dict]]:
        """The last HISTORY_DAYS of activities (summarized), read once per HISTORY_TTL_S."""
        c = self._hist
        if refresh or c is None or c[1] != today.isoformat() or time.time() - c[0] > self.HISTORY_TTL_S:
            acts = self.client_factory().activities_between(today - timedelta(days=HISTORY_DAYS), today)
            self._hist = c = (time.time(), today.isoformat(), [summarize_activity(a) for a in acts])
        return c[0], c[2]

    def api_checks(self: PlannerApp, body: dict) -> dict:
        """The calendar's workout checks judged on the athlete's own fitness (loadcheck.check_items with the forecast)."""
        _, plan = self.load(body.get("plan"))
        series = self.api_fitness(body)
        return {"checks": check_items(plan, series), "demanding": demanding(series), "read_at": series["read_at"]}

    def api_fitness(self: PlannerApp, body: dict) -> dict:
        """Fitness / fatigue / form per day: from Garmin's load for days done, estimated for the plan ahead."""
        _, plan = self.load(body.get("plan"))
        today = service.today_in(plan.timezone)
        read_at, acts = self._history(today, bool(body.get("refresh")))
        try:
            garmin = self._garmin_thresholds()[1]
        except AuthRequired:
            raise
        except GarminError as e:  # the plan's own thresholds may be enough
            log.info("Garmin thresholds unavailable for the fitness chart: %s", e)
            garmin = {}
        return {**fitness_series(plan, acts, today, garmin), "read_at": read_at}

    def api_strength(self: PlannerApp, body: dict) -> dict:
        """Squat, bench press and deadlift: planned weights x reps from the plan files, and sets logged on the
        watch where there are any.

        Plans: this one, plus other plan files' workouts from before it starts (earlier blocks). Works without
        Garmin; then only the planned side is shown."""
        path, plan = self.load(body.get("plan"))
        planned = planned_points(plan, path.name)
        for f in self.plan_files():
            if f == path:
                continue
            try:
                other = validate(load_plan_file(f))
            except PlanError:
                continue
            if other.ok and other.plan.start_date < plan.start_date:
                planned += planned_points(other.plan, f.name, before=plan.start_date)
        logged, garmin = [], {"ok": True}
        try:
            _, acts = self._history(service.today_in(plan.timezone), bool(body.get("refresh")))
            for a in acts:
                if a.get("sport") == "strength" and a.get("id") is not None:
                    logged += logged_points(a, self._exercise_sets(int(a["id"])))
            garmin["strength_activities"] = sum(a.get("sport") == "strength" for a in acts)
        except AuthRequired:
            garmin = {"ok": False, "signed_in": False}
        except GarminError as e:
            garmin = {"ok": False, "error": str(e)}
        everything = lifts(planned, logged)
        # "lifts": the default squat / bench / deadlift slots; "all": every lift with sessions, for choosing others
        return {"today": service.today_in(plan.timezone).isoformat(), "lifts": main_lifts(everything), "all": everything,
                "garmin": garmin, "history_days": HISTORY_DAYS}

    def _exercise_sets(self: PlannerApp, activity_id: int) -> list[dict]:
        """Sets of one strength activity; kept on disk, since a finished activity doesn't change."""
        f = self.settings.home / "cache" / "exercise-sets" / f"{activity_id}.json"
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        sets = self.client_factory().exercise_sets(activity_id)
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(sets), encoding="utf-8")
        except OSError as e:
            log.info("Could not cache exercise sets of %s: %s", activity_id, e)
        return sets
