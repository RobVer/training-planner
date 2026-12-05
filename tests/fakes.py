"""In-memory stand-in for Garmin Connect. Nothing in the tests touches the real API."""

from __future__ import annotations

import itertools
from datetime import date
from typing import Any

from garmin_planner.garmin_client import GarminError, LibraryWorkout, ScheduledWorkout


class FakeGarmin:
    def __init__(self, max_scheduled: int | None = None):
        self.workouts: dict[int, dict[str, Any]] = {}
        self.schedule: dict[int, tuple[int, str]] = {}  # schedule_id -> (workout_id, date)
        self._ids = itertools.count(1000)
        self.calls: list[str] = []
        self.max_scheduled = max_scheduled
        self.month_grid = False  # like Garmin: a week spanning two months is listed in both months' answers
        self.activities: list[dict[str, Any]] = []  # raw Garmin activity dicts for activities_between
        self.threshold_values: dict[str, Any] = {"ftp_w": 285, "ftp_date": "2025-05-10", "ftp_source": "MANUAL",
                                                 "ftp_stale": True, "lt_hr": 175, "lt_pace_s": 263,
                                                 "race_5k_s": 1236, "max_hr": 194, "resting_hr": 64}

    # helpers for tests
    def add_manual(self, name: str, on: str, sport: str = "running") -> int:
        wid = next(self._ids)
        self.workouts[wid] = {"workoutName": name, "sportType": {"sportTypeKey": sport}, "description": None}
        sid = next(self._ids)
        self.schedule[sid] = (wid, on)
        return sid

    def names_on(self, on: str) -> list[str]:
        return sorted(self.workouts[w]["workoutName"] for w, d in self.schedule.values() if d == on)

    # protocol
    def list_scheduled(self, start: date, end: date) -> list[ScheduledWorkout]:
        self.calls.append("list_scheduled")
        out = []
        for sid, (wid, d) in self.schedule.items():
            if start.isoformat() <= d <= end.isoformat():
                w = self.workouts[wid]
                out.append(ScheduledWorkout(sid, wid, d, w["workoutName"], w["sportType"]["sportTypeKey"]))
        if self.month_grid:
            out += [w for w in out if w.date[:7] != start.isoformat()[:7]]
        return sorted(out, key=lambda s: (s.date, s.name))

    def list_workouts(self) -> list[LibraryWorkout]:
        return [LibraryWorkout(wid, w["workoutName"], w["sportType"]["sportTypeKey"]) for wid, w in self.workouts.items()]

    def get_workout_description(self, workout_id: int) -> str | None:
        return self.workouts[workout_id].get("description")

    def create_workout(self, payload: dict[str, Any]) -> int:
        self.calls.append("create")
        wid = next(self._ids)
        self.workouts[wid] = payload
        return wid

    def schedule_workout(self, workout_id: int, on: date) -> int:
        self.calls.append("schedule")
        if self.max_scheduled is not None and len(self.schedule) >= self.max_scheduled:
            raise GarminError("Maximum number of scheduled workouts reached")
        sid = next(self._ids)
        self.schedule[sid] = (workout_id, on.isoformat())
        return sid

    def unschedule(self, schedule_id: int) -> None:
        self.calls.append("unschedule")
        if schedule_id not in self.schedule:
            raise GarminError(f"Garmin request failed: 404 for schedule {schedule_id}")
        del self.schedule[schedule_id]

    def delete_workout(self, workout_id: int) -> None:
        self.calls.append("delete")
        del self.workouts[workout_id]
        for sid in [s for s, (w, _) in self.schedule.items() if w == workout_id]:
            del self.schedule[sid]

    def recent_activities(self, n: int) -> list[dict[str, Any]]:
        return [{"startTimeLocal": "2026-11-25 07:00:00", "activityType": {"typeKey": "running"},
                 "activityName": "Easy run", "distance": 10000.0, "duration": 3000.0, "averageHR": 142.0}][:n]

    def activities_between(self, start: date, end: date) -> list[dict[str, Any]]:
        return [a for a in self.activities if start.isoformat() <= a["startTimeLocal"][:10] <= end.isoformat()]

    def thresholds(self) -> dict[str, Any]:
        return dict(self.threshold_values)

    def activity_laps(self, activity_id: int) -> list[dict[str, Any]]:
        return list(getattr(self, "laps", {}).get(activity_id, []))

    def exercise_sets(self, activity_id: int) -> list[dict[str, Any]]:
        self.calls.append(f"exercise_sets:{activity_id}")
        return list(getattr(self, "sets", {}).get(activity_id, []))

    def wellness(self, day: date) -> dict[str, Any]:
        return {"training_status": "PRODUCTIVE", "acute_load": 800, "chronic_load": 600, "load_ratio": 1.3,
                "readiness": {"score": 68, "level": "MODERATE"}}
