"""Thin adapter around Garmin Connect.

The planner only uses the ``GarminClient`` protocol below. ``RealGarminClient``
implements it with python-garminconnect; tests use a fake. If the library
breaks, only this module needs to change.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from .config import Settings
from .tokens import TokenStore

log = logging.getLogger(__name__)
LOGIN_HINT = ("Connect Garmin in the planner (Settings, then Garmin), or run `garmin-planner login` in a terminal "
              "(both handle MFA).")


class GarminError(Exception):
    """Any failure talking to Garmin. Message is safe to show to the user."""


class AuthRequired(GarminError):
    """No valid stored session; the user must run the login command."""


class RateLimited(GarminError):
    """Garmin returned 429 / Cloudflare block."""


@dataclass(frozen=True)
class ScheduledWorkout:
    schedule_id: int
    workout_id: int | None
    date: str  # YYYY-MM-DD
    name: str
    sport: str | None = None


@dataclass(frozen=True)
class LibraryWorkout:
    workout_id: int
    name: str
    sport: str | None = None


class GarminClient(Protocol):
    def list_scheduled(self, start: date, end: date) -> list[ScheduledWorkout]: ...
    def list_workouts(self) -> list[LibraryWorkout]: ...
    def get_workout_description(self, workout_id: int) -> str | None: ...
    def create_workout(self, payload: dict[str, Any]) -> int: ...
    def schedule_workout(self, workout_id: int, on: date) -> int: ...
    def unschedule(self, schedule_id: int) -> None: ...
    def delete_workout(self, workout_id: int) -> None: ...
    def recent_activities(self, n: int) -> list[dict[str, Any]]: ...
    def activities_between(self, start: date, end: date) -> list[dict[str, Any]]: ...
    def thresholds(self) -> dict[str, Any]: ...
    def wellness(self, day: date) -> dict[str, Any]: ...
    def activity_laps(self, activity_id: int) -> list[dict[str, Any]]: ...
    def exercise_sets(self, activity_id: int) -> list[dict[str, Any]]: ...


def month_range(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


class RealGarminClient:
    """python-garminconnect implementation. Logs in lazily from stored tokens."""

    MIN_INTERVAL_S = 0.6  # be gentle: Garmin rate-limits aggressively

    def __init__(self, settings: Settings):
        self.settings = settings
        self.tokens = TokenStore(settings)
        self._api = None
        self._last_call = 0.0
        self._lock = threading.Lock()

    def reset(self) -> None:
        """Forget the connection, so the next call signs in from the stored session again (after a sign-in or out)."""
        with self._lock:
            self._api = None

    # ------------------------------------------------------------------ plumbing
    def _connect(self):
        if self._api is not None:
            return self._api
        from garminconnect import Garmin

        token_json = self.tokens.load()
        if not token_json:
            raise AuthRequired(f"Not signed in to Garmin. {LOGIN_HINT}")
        api = Garmin()  # no credentials: the server never logs in interactively
        try:
            api.login(tokenstore=token_json)
        except Exception as e:  # noqa: BLE001 - classify below
            raise self._translate(e, during_login=True) from None
        self._api = api
        self._persist_if_refreshed(token_json)
        return api

    def _persist_if_refreshed(self, old: str | None = None) -> None:
        try:
            new = self._api.client.dumps()
        except Exception:  # noqa: BLE001
            return
        if new and new != (old if old is not None else self.tokens.load()):
            self.tokens.save(new)
            log.info("Stored refreshed Garmin session")

    def _translate(self, e: Exception, during_login: bool = False) -> GarminError:
        from garminconnect import (
            GarminConnectAuthenticationError,
            GarminConnectConnectionError,
            GarminConnectTooManyRequestsError,
        )

        if isinstance(e, GarminConnectTooManyRequestsError):
            return RateLimited("Garmin is rate-limiting requests (HTTP 429). Wait at least an hour before "
                               "retrying; repeated attempts can lock the account for longer.")
        if isinstance(e, GarminConnectAuthenticationError) or during_login:
            return AuthRequired(f"Garmin session is missing or expired. {LOGIN_HINT}")
        if isinstance(e, GarminConnectConnectionError):
            return GarminError(f"Garmin request failed: {e}")
        return GarminError(f"Unexpected Garmin error ({type(e).__name__}): {e}")

    def _call(self, fn_name: str, *args, **kwargs):
        api = self._connect()
        with self._lock:
            wait = self.MIN_INTERVAL_S - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            try:
                return getattr(api, fn_name)(*args, **kwargs)
            except Exception as e:  # noqa: BLE001
                raise self._translate(e) from None
            finally:
                self._last_call = time.monotonic()
                self._persist_if_refreshed()

    # ------------------------------------------------------------------ protocol
    def list_scheduled(self, start: date, end: date) -> list[ScheduledWorkout]:
        out: list[ScheduledWorkout] = []
        seen: set[int] = set()
        for y, m in month_range(start, end):
            data = self._call("get_scheduled_workouts", y, m) or {}
            for item in data.get("calendarItems") or []:
                if item.get("itemType") != "workout":
                    continue
                # Garmin's month view is a full calendar grid, so items in a week that spans two months
                # come back in both months' answers. Count each scheduled workout once.
                if int(item["id"]) in seen:
                    continue
                seen.add(int(item["id"]))
                d = (item.get("date") or "")[:10]
                if not (start.isoformat() <= d <= end.isoformat()):
                    continue
                out.append(ScheduledWorkout(
                    schedule_id=int(item["id"]),
                    workout_id=int(item["workoutId"]) if item.get("workoutId") else None,
                    date=d,
                    name=item.get("title") or "",
                    sport=item.get("sportTypeKey"),
                ))
        return sorted(out, key=lambda s: (s.date, s.name))

    def list_workouts(self) -> list[LibraryWorkout]:
        out: list[LibraryWorkout] = []
        start, limit = 0, 100
        while True:
            page = self._call("get_workouts", start, limit, my_workouts_only=True) or []
            for w in page:
                out.append(LibraryWorkout(
                    workout_id=int(w["workoutId"]),
                    name=w.get("workoutName") or "",
                    sport=(w.get("sportType") or {}).get("sportTypeKey"),
                ))
            if len(page) < limit:
                return out
            start += limit

    def get_workout_description(self, workout_id: int) -> str | None:
        return (self._call("get_workout_by_id", workout_id) or {}).get("description")

    def create_workout(self, payload: dict[str, Any]) -> int:
        resp = self._call("upload_workout", payload) or {}
        wid = resp.get("workoutId")
        if not wid:
            raise GarminError(f"Garmin did not return a workout id (response keys: {sorted(resp)})")
        return int(wid)

    def schedule_workout(self, workout_id: int, on: date) -> int:
        resp = self._call("schedule_workout", workout_id, on.isoformat()) or {}
        sid = resp.get("workoutScheduleId") or resp.get("id") or resp.get("scheduleId")
        if not sid:
            raise GarminError(f"Garmin did not return a schedule id (response keys: {sorted(resp)})")
        return int(sid)

    def unschedule(self, schedule_id: int) -> None:
        self._call("unschedule_workout", schedule_id)

    def delete_workout(self, workout_id: int) -> None:
        self._call("delete_workout", workout_id)

    def recent_activities(self, n: int) -> list[dict[str, Any]]:
        return self._call("get_activities", 0, n) or []

    def activities_between(self, start: date, end: date) -> list[dict[str, Any]]:
        return self._call("get_activities_by_date", start.isoformat(), end.isoformat()) or []

    def thresholds(self) -> dict[str, Any]:
        """Training thresholds stored in Garmin Connect (read-only). Missing parts are left out."""
        raw: dict[str, Any] = {}
        for name in ("get_cycling_ftp", "get_lactate_threshold", "get_race_predictions",
                     "get_heart_rate_zones", "get_power_zones", "get_user_profile"):
            try:
                raw[name] = self._call(name)
            except AuthRequired:
                raise
            except GarminError as e:
                log.info("Garmin %s unavailable: %s", name, e)
        return normalize_thresholds(raw)

    def activity_laps(self, activity_id: int) -> list[dict[str, Any]]:
        """Laps of one activity, tagged with the workout step they belong to (read-only)."""
        return (self._call("get_activity_splits", activity_id) or {}).get("lapDTOs") or []

    def exercise_sets(self, activity_id: int) -> list[dict[str, Any]]:
        """Sets logged in one strength activity (read-only): exercise, reps and weight per set."""
        return (self._call("get_activity_exercise_sets", activity_id) or {}).get("exerciseSets") or []

    def wellness(self, day: date) -> dict[str, Any]:
        """Garmin's daily readiness and load numbers for one day (read-only). Missing parts are left out."""
        raw: dict[str, Any] = {}
        d = day.isoformat()
        for name, args in (("get_training_status", (d,)), ("get_training_readiness", (d,)), ("get_hrv_data", (d,)),
                           ("get_sleep_data", (d,)), ("get_body_battery", (d, d))):
            try:
                raw[name] = self._call(name, *args)
            except AuthRequired:
                raise
            except GarminError as e:
                log.info("Garmin %s unavailable: %s", name, e)
        return normalize_wellness(raw)


def normalize_thresholds(raw: dict[str, Any]) -> dict[str, Any]:
    """Turn Garmin's threshold responses into plain values (W, bpm, seconds per km, seconds)."""
    out: dict[str, Any] = {}
    ftp = raw.get("get_cycling_ftp")
    ftp = ftp[0] if isinstance(ftp, list) and ftp else ftp
    if isinstance(ftp, dict) and ftp.get("functionalThresholdPower"):
        out.update(ftp_w=int(ftp["functionalThresholdPower"]), ftp_date=(ftp.get("calendarDate") or "")[:10] or None,
                   ftp_source=ftp.get("biometricSourceType"), ftp_stale=bool(ftp.get("isStale")))
    lt = (raw.get("get_lactate_threshold") or {}).get("speed_and_heart_rate") or {}
    if lt.get("heartRate"):
        out["lt_hr"] = int(lt["heartRate"])
    speed = lt.get("speed")
    if speed:
        mps = speed * 10 if speed < 1.5 else speed  # Garmin stores this speed in units of 10 m/s
        out["lt_pace_s"] = round(1000 / mps)
    if lt.get("calendarDate"):
        out["lt_date"] = lt["calendarDate"][:10]
    rp = raw.get("get_race_predictions") or {}
    for src, dst in (("time5K", "race_5k_s"), ("time10K", "race_10k_s"), ("timeHalfMarathon", "race_half_s")):
        if rp.get(src):
            out[dst] = int(rp[src])
    if rp.get("calendarDate"):
        out["race_date"] = rp["calendarDate"][:10]
    zones = raw.get("get_heart_rate_zones") or []
    z = next((x for x in zones if x.get("sport") == "DEFAULT"), zones[0] if zones else None)
    if isinstance(z, dict):
        for src, dst in (("maxHeartRateUsed", "max_hr"), ("restingHeartRateUsed", "resting_hr")):
            if z.get(src):
                out[dst] = int(z[src])
        out["hr_zone_method"] = z.get("trainingMethod")
        # each zone as [low, high] bpm, from the zone floors (zone 5 runs to max heart rate)
        floors = [z.get(f"zone{i}Floor") for i in range(1, 6)]
        if all(isinstance(f, (int, float)) and f > 0 for f in floors):
            top = z.get("maxHeartRateUsed") or floors[-1]
            out["hr_zones"] = [[int(f), int(floors[i + 1] - 1 if i < 4 else top)] for i, f in enumerate(floors)]
    pz = raw.get("get_power_zones") or []
    cyc = next((x for x in pz if isinstance(x, dict) and x.get("sport") == "CYCLING"), None)
    if cyc:
        floors = [cyc.get(f"zone{i}Floor") for i in range(1, 8)]
        if all(isinstance(f, (int, float)) for f in floors) and floors[1]:
            # each power zone as [low, high] W; zone 7 has no top
            out["power_zones"] = [[int(f), int(floors[i + 1] - 1) if i < 6 else None] for i, f in enumerate(floors)]
    ud = (raw.get("get_user_profile") or {}).get("userData") or {}
    for src, dst in (("vo2MaxRunning", "vo2max_run"), ("vo2MaxCycling", "vo2max_bike")):
        if ud.get(src):
            out[dst] = round(float(ud[src]))
    if "lt_hr" not in out and ud.get("lactateThresholdHeartRate"):
        out["lt_hr"] = int(ud["lactateThresholdHeartRate"])
    return out


def _first_device(by_device: Any) -> dict[str, Any]:
    """Garmin keys some metrics by device id; use the primary device, else the first one."""
    if not isinstance(by_device, dict) or not by_device:
        return {}
    vals = [v for v in by_device.values() if isinstance(v, dict)]
    return next((v for v in vals if v.get("primaryTrainingDevice")), vals[0] if vals else {})


def _phrase(code: Any) -> str | None:
    """'PRODUCTIVE_2' -> 'PRODUCTIVE' (Garmin numbers its feedback variants)."""
    if not isinstance(code, str) or not code:
        return None
    parts = code.split("_")
    while parts and parts[-1].isdigit():
        parts.pop()
    return "_".join(parts) or None


def normalize_wellness(raw: dict[str, Any]) -> dict[str, Any]:
    """Turn Garmin's readiness / status / HRV / sleep / body-battery responses into plain values."""
    out: dict[str, Any] = {}
    ts = raw.get("get_training_status") or {}
    st = _first_device(((ts.get("mostRecentTrainingStatus") or {}).get("latestTrainingStatusData")))
    if st:
        out["training_status"] = _phrase(st.get("trainingStatusFeedbackPhrase"))
        out["training_status_date"] = st.get("calendarDate")
        acute = st.get("acuteTrainingLoadDTO") or {}
        for src, dst in (("dailyTrainingLoadAcute", "acute_load"), ("dailyTrainingLoadChronic", "chronic_load"),
                         ("minTrainingLoadChronic", "load_min"), ("maxTrainingLoadChronic", "load_max"),
                         ("dailyAcuteChronicWorkloadRatio", "load_ratio")):
            if acute.get(src) is not None:
                out[dst] = round(float(acute[src]), 1) if dst == "load_ratio" else round(float(acute[src]))
        if acute.get("acwrStatus"):
            out["load_status"] = acute["acwrStatus"]
    bal = _first_device(((ts.get("mostRecentTrainingLoadBalance") or {}).get("metricsTrainingLoadBalanceDTOMap")))
    if bal:
        parts = {}
        for key, src in (("low", "AerobicLow"), ("high", "AerobicHigh"), ("anaerobic", "Anaerobic")):
            v = bal.get(f"monthlyLoad{src}")
            lo, hi = bal.get(f"monthlyLoad{src}TargetMin"), bal.get(f"monthlyLoad{src}TargetMax")
            if v is not None:
                parts[key] = {"value": round(float(v)), "min": lo, "max": hi}
        if parts:
            out["load_balance"] = parts
            out["load_balance_phrase"] = _phrase(bal.get("trainingBalanceFeedbackPhrase"))
    vo2 = ts.get("mostRecentVO2Max") or {}
    for src, dst in (("generic", "vo2max_run"), ("cycling", "vo2max_bike")):
        v = (vo2.get(src) or {}).get("vo2MaxPreciseValue") or (vo2.get(src) or {}).get("vo2MaxValue")
        if v:
            out[dst] = round(float(v), 1)

    tr = raw.get("get_training_readiness") or []
    tr = [x for x in (tr if isinstance(tr, list) else [tr]) if isinstance(x, dict) and x.get("score") is not None]
    tr.sort(key=lambda x: x.get("timestampLocal") or "", reverse=True)
    if tr:
        now = tr[0]
        out["readiness"] = {"score": now["score"], "level": now.get("level"), "feedback": _phrase(now.get("feedbackShort")),
                            "time": (now.get("timestampLocal") or "")[11:16] or None,
                            "after_workout": now.get("inputContext") == "AFTER_POST_EXERCISE_RESET"}
        morning = next((x for x in tr if x.get("inputContext") == "AFTER_WAKEUP_RESET"), None)
        if morning is not None and morning is not now:
            out["readiness"]["morning_score"] = morning["score"]

    hrv = (raw.get("get_hrv_data") or {}).get("hrvSummary") or {}
    if hrv.get("lastNightAvg") or hrv.get("weeklyAvg"):
        base = hrv.get("baseline") or {}
        out["hrv"] = {"last_night": hrv.get("lastNightAvg"), "weekly": hrv.get("weeklyAvg"), "status": hrv.get("status"),
                      "low": base.get("balancedLow"), "high": base.get("balancedUpper")}

    sl = (raw.get("get_sleep_data") or {}).get("dailySleepDTO") or {}
    if sl.get("sleepTimeSeconds"):
        overall = (sl.get("sleepScores") or {}).get("overall") or {}
        out["sleep"] = {"seconds": sl["sleepTimeSeconds"], "score": overall.get("value"), "quality": overall.get("qualifierKey")}

    bb = raw.get("get_body_battery") or []
    bb = bb[-1] if isinstance(bb, list) and bb else bb
    if isinstance(bb, dict):
        vals = [v for v in (bb.get("bodyBatteryValuesArray") or []) if isinstance(v, list) and len(v) > 1 and v[1] is not None]
        if vals or bb.get("charged") is not None:
            out["body_battery"] = {"now": vals[-1][1] if vals else None, "charged": bb.get("charged"), "drained": bb.get("drained")}
    return out


def summarize_activity(a: dict[str, Any]) -> dict[str, Any]:
    """Compact, metric summary of a Garmin activity for planning decisions and the Activities tab."""
    from .sports import activity_sport

    dist_m = a.get("distance") or 0
    dist_km = dist_m / 1000
    dur = a.get("duration") or a.get("movingDuration") or 0
    type_key = (a.get("activityType") or {}).get("typeKey") or ""
    sport = activity_sport(type_key)
    out: dict[str, Any] = {
        "id": a.get("activityId"),
        "date": (a.get("startTimeLocal") or "")[:16],
        "type": type_key,
        "type_label": type_key.replace("_", " ").strip().capitalize() or "Activity",
        "sport": sport,
        "name": a.get("activityName"),
        "duration_min": round(dur / 60, 1),
        "duration_s": round(dur),
    }
    if dist_km:
        out["distance_km"] = round(dist_km, 2)
        out["distance_m"] = round(dist_m)
        if dur:
            if sport == "running":
                pace = dur / dist_km
                out["avg_pace_per_km"] = f"{int(pace // 60)}:{int(pace % 60):02d}"
                out["pace_s_per_km"] = round(pace, 1)
            elif sport == "swimming":
                out["pace_s_per_100m"] = round(dur / dist_m * 100, 1)
            else:
                out["speed_kmh"] = round(dist_km / (dur / 3600), 1)
    for src, dst in (("averageHR", "avg_hr"), ("maxHR", "max_hr"), ("avgPower", "avg_power_w"),
                     ("normPower", "norm_power_w"), ("aerobicTrainingEffect", "aerobic_te"),
                     ("anaerobicTrainingEffect", "anaerobic_te"), ("activityTrainingLoad", "training_load"),
                     ("calories", "calories")):
        if a.get(src) is not None:
            out[dst] = round(a[src], 1) if isinstance(a[src], float) else a[src]
    return out
