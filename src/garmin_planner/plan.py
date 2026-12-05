"""Plan file format (YAML/JSON), parsing and validation.

A plan is plain data so it can be versioned in git. Example (YAML):

    version: 1
    id: 5k-block-2026-11-30          # lowercase slug; tags every Garmin workout as [plan:<id>]
    name: 6-week 5k block
    start_date: 2026-11-30
    timezone: Europe/Amsterdam
    athlete:
      ftp_w: 295
      blocked_weekdays: []           # only days with no training at all
    sessions:
      - date: 2026-12-02
        sport: running               # see sports.py: running, cycling, swimming, strength, hiit, ...
        title: 5x1km @ 5k pace
        steps:
          - {type: warmup, duration: 15min, target: {pace: "5:30-5:50"}}
          - type: repeat
            count: 5
            steps:
              - {type: interval, distance: 1km, target: {pace: "3:56-4:02"}}
              - {type: recovery, duration: 2min, target: {hr: "120-150"}}
          - {type: cooldown, duration: 10min, target: {pace: "5:30-6:00"}}

Step types: warmup, interval, recovery, rest, cooldown (end by ``duration``,
``distance`` or ``lap_button: true``), ``repeat`` (count + nested steps) and,
for strength/HIIT/cardio, ``exercise`` (Garmin catalog name, sets, reps or
duration, rest). Swim steps may add ``stroke`` and ``equipment``.

Targets (exactly one per step): ``pace`` "m:ss-m:ss" min/km, ``hr`` "lo-hi"
bpm, ``hr_zone`` 1-5, ``power`` "lo-hi" W, ``power_pct_ftp`` "lo-hi" % FTP,
``power_zone`` 1-7, ``swim_intensity`` (easy, hard, ...), ``css_offset``
(s/100 m vs CSS). Which targets each sport accepts is defined in sports.py.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import exercises
from .sports import SPORTS, SWIM_EQUIPMENT, SWIM_INTENSITY, SWIM_STROKES

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
PLAN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
MAX_NAME_LEN = 60  # longer workout names get truncated on many watches


class PlanError(Exception):
    """Plan could not be parsed or failed validation."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


# --------------------------------------------------------------------------- units


def parse_duration(text: str | int | float) -> int:
    """'15min', '90s', '1h', '1h30min', '4:30' (m:ss), or plain seconds -> seconds."""
    if isinstance(text, (int, float)):
        return int(text)
    s = str(text).strip().lower().replace(" ", "")
    if m := re.fullmatch(r"(\d+):(\d{2})", s):
        return int(m[1]) * 60 + int(m[2])
    m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)(?:min|m))?(?:(\d+)s)?", s)
    if not m or not any(m.groups()):
        raise ValueError(f"bad duration {text!r} (use e.g. '15min', '90s', '1h', '4:30')")
    h, mi, se = (float(g) if g else 0.0 for g in m.groups())
    return int(round(h * 3600 + mi * 60 + se))


def parse_distance(text: str | int | float) -> float:
    """'1km', '400m', '1.5km', or plain meters -> meters."""
    if isinstance(text, (int, float)):
        return float(text)
    s = str(text).strip().lower().replace(" ", "")
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)km", s):
        return float(m[1]) * 1000
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)m", s):
        return float(m[1])
    raise ValueError(f"bad distance {text!r} (use e.g. '1km', '400m')")


def parse_pace(text: str) -> int:
    """'4:05' min/km -> seconds per km."""
    m = re.fullmatch(r"(\d{1,2}):([0-5]\d)", str(text).strip())
    if not m:
        raise ValueError(f"bad pace {text!r} (use m:ss per km, e.g. '4:05')")
    return int(m[1]) * 60 + int(m[2])


def parse_clock(text: str) -> int:
    """'20:00' (m:ss) or '1:05:30' (h:mm:ss) -> seconds."""
    m = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):([0-5]\d)", str(text).strip())
    if not m:
        raise ValueError(f"bad time {text!r} (use m:ss, e.g. '20:00', or h:mm:ss)")
    return int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3])


def _range(text: str | int, what: str) -> tuple[str, str]:
    parts = [p.strip() for p in str(text).split("-")]
    if len(parts) != 2 or not all(parts):
        raise ValueError(f"bad {what} range {text!r} (use 'low-high')")
    return parts[0], parts[1]


def fmt_pace(sec_per_km: float) -> str:
    sec = int(round(sec_per_km))
    return f"{sec // 60}:{sec % 60:02d}"


def fmt_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def fmt_distance(meters: float) -> str:
    return f"{meters / 1000:g}km" if meters >= 1000 else f"{meters:g}m"


# --------------------------------------------------------------------------- targets


@dataclass(frozen=True)
class ResolvedTarget:
    """A target in Garmin units.

    kind: pace | hr | hr_zone | power | power_zone | swim_intensity | css_offset."""

    kind: str
    low: float | None = None  # pace: m/s (slow end); hr: bpm; power: W; css_offset: s/100m
    high: float | None = None
    zone: int | None = None  # zone number, or the swim intensity id
    label: str = ""


# Running pace zones as % of threshold SPEED (100 = threshold pace; higher = faster).
PACE_ZONES = {1: ("Recovery", 70, 78), 2: ("Endurance", 78, 88), 3: ("Tempo", 88, 95),
              4: ("Threshold", 95, 101), 5: ("VO2max", 101, 112)}


def pct_of_threshold_pace(threshold_s: int, pct: float) -> float:
    """Seconds per km at `pct` % of threshold speed (105 = 5 % faster than threshold)."""
    return threshold_s / (pct / 100)


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pace: str | None = Field(None, description="'m:ss-m:ss' per km, e.g. '3:56-4:02'")
    pace_pct_threshold: str | None = Field(None, description="Run: % of threshold speed, e.g. '102-105' "
                                                             "(above 100 is faster than threshold); needs athlete.threshold_pace")
    pace_zone: int | None = Field(None, ge=1, le=5, description="Run: pace zone from athlete.threshold_pace: "
                                  + ", ".join(f"{z} {n} {a}-{b}%" for z, (n, a, b) in PACE_ZONES.items()))
    hr: str | None = Field(None, description="bpm range, e.g. '150-165'")
    hr_zone: int | None = Field(None, ge=1, le=5)
    hr_pct_threshold: str | None = Field(None, description="% of threshold heart rate, e.g. '90-95'; needs athlete.threshold_hr")
    power: str | None = Field(None, description="watts range, e.g. '250-270'")
    power_pct_ftp: str | None = Field(None, description="% FTP range, e.g. '88-94'")
    power_zone: int | None = Field(None, ge=1, le=7)
    swim_intensity: str | None = Field(None, description="Swim: " + ", ".join(SWIM_INTENSITY))
    css_offset: int | None = Field(None, ge=-30, le=60,
                                   description="Swim: seconds per 100 m relative to the CSS set in Garmin (-5 = 5 s faster)")

    def chosen(self) -> list[str]:
        return [k for k, v in self.model_dump().items() if v is not None]

    def resolve(self, ref) -> ResolvedTarget:
        """In Garmin units. `ref` is the plan's athlete (for FTP and thresholds), or just an FTP in watts."""
        ftp_w = getattr(ref, "ftp_w", ref if isinstance(ref, (int, float)) else None)
        thr_pace = getattr(ref, "threshold_pace_s", None)
        thr_hr = getattr(ref, "threshold_hr", None)
        keys = self.chosen()
        if len(keys) != 1:
            raise ValueError("target must set exactly one of " + "/".join(type(self).model_fields)
                             + f", got {keys or 'none'}")
        if self.pace_pct_threshold is not None or self.pace_zone is not None:
            if not thr_pace:
                raise ValueError(f"{keys[0]} needs athlete.threshold_pace in the plan (set it in Settings)")
            if self.pace_zone is not None:
                name, lo_p, hi_p = PACE_ZONES[self.pace_zone]
                what = f"zone {self.pace_zone} {name}"
            else:
                lo_p, hi_p = sorted(float(x) for x in _range(self.pace_pct_threshold, "pace_pct_threshold"))
                if not 50 <= lo_p < hi_p <= 130:
                    raise ValueError(f"pace_pct_threshold {self.pace_pct_threshold!r} must be within 50-130")
                what = f"{lo_p:g}-{hi_p:g}% threshold"
            slow, fast = (pct_of_threshold_pace(thr_pace, p) for p in (lo_p, hi_p))
            return ResolvedTarget("pace", low=1000 / slow, high=1000 / fast,
                                  label=f"{fmt_pace(round(fast))}-{fmt_pace(round(slow))} /km ({what})")
        if self.hr_pct_threshold is not None:
            if not thr_hr:
                raise ValueError("hr_pct_threshold needs athlete.threshold_hr in the plan (set it in Settings)")
            lo_p, hi_p = sorted(float(x) for x in _range(self.hr_pct_threshold, "hr_pct_threshold"))
            if not 50 <= lo_p < hi_p <= 110:
                raise ValueError(f"hr_pct_threshold {self.hr_pct_threshold!r} must be within 50-110")
            lo, hi = round(thr_hr * lo_p / 100), round(thr_hr * hi_p / 100)
            return ResolvedTarget("hr", low=lo, high=hi, label=f"HR {lo}-{hi} bpm ({lo_p:g}-{hi_p:g}% threshold)")
        if self.swim_intensity is not None:
            key = self.swim_intensity.strip().lower().replace(" ", "_").replace("-", "_")
            if key not in SWIM_INTENSITY:
                raise ValueError(f"swim_intensity {self.swim_intensity!r} must be one of {', '.join(SWIM_INTENSITY)}")
            return ResolvedTarget("swim_intensity", zone=SWIM_INTENSITY[key], label=key.replace("_", " "))
        if self.css_offset is not None:
            off = self.css_offset
            label = "CSS pace" if off == 0 else f"CSS {off:+d} s/100m"
            return ResolvedTarget("css_offset", low=float(off), high=0.0, label=label)
        if self.pace is not None:
            a, b = (parse_pace(x) for x in _range(self.pace, "pace"))
            fast, slow = min(a, b), max(a, b)
            if not 120 <= fast <= slow <= 900:
                raise ValueError(f"pace {self.pace!r} outside 2:00-15:00 /km")
            return ResolvedTarget("pace", low=1000 / slow, high=1000 / fast,
                                  label=f"{fmt_pace(fast)}-{fmt_pace(slow)} /km")
        if self.hr is not None:
            lo, hi = sorted(int(x) for x in _range(self.hr, "hr"))
            if not 60 <= lo < hi <= 220:
                raise ValueError(f"hr {self.hr!r} must be a range within 60-220 bpm")
            return ResolvedTarget("hr", low=lo, high=hi, label=f"HR {lo}-{hi} bpm")
        if self.hr_zone is not None:
            return ResolvedTarget("hr_zone", zone=self.hr_zone, label=f"HR zone {self.hr_zone}")
        if self.power is not None:
            lo, hi = sorted(int(x) for x in _range(self.power, "power"))
            if not 0 < lo < hi <= 2000:
                raise ValueError(f"power {self.power!r} must be a range within 1-2000 W")
            pct = f" ({lo / ftp_w * 100:.0f}-{hi / ftp_w * 100:.0f}% FTP)" if ftp_w else ""
            return ResolvedTarget("power", low=lo, high=hi, label=f"{lo}-{hi} W{pct}")
        if self.power_pct_ftp is not None:
            if not ftp_w:
                raise ValueError("power_pct_ftp needs athlete.ftp_w in the plan")
            lo_p, hi_p = sorted(float(x) for x in _range(self.power_pct_ftp, "power_pct_ftp"))
            if not 0 < lo_p < hi_p <= 200:
                raise ValueError(f"power_pct_ftp {self.power_pct_ftp!r} must be within 1-200")
            lo, hi = round(ftp_w * lo_p / 100), round(ftp_w * hi_p / 100)
            return ResolvedTarget("power", low=lo, high=hi,
                                  label=f"{lo}-{hi} W ({lo_p:g}-{hi_p:g}% FTP)")
        return ResolvedTarget("power_zone", zone=self.power_zone, label=f"power zone {self.power_zone}")


# --------------------------------------------------------------------------- steps


class _StepBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(None, description="Shown on the watch for this step")


class TimedStep(_StepBase):
    type: Literal["warmup", "interval", "recovery", "rest", "cooldown"]
    duration: str | int | None = None
    distance: str | int | float | None = None
    lap_button: bool = False
    target: Target | None = None
    stroke: str | None = Field(None, description="Swim only: " + ", ".join(SWIM_STROKES))
    equipment: str | None = Field(None, description="Swim only: " + ", ".join(SWIM_EQUIPMENT))


class RepeatStep(_StepBase):
    type: Literal["repeat"]
    count: int = Field(ge=1, le=50)
    steps: list["Step"] = Field(min_length=1)
    skip_last_rest: bool = False


class ExerciseStep(_StepBase):
    type: Literal["exercise"]
    exercise: str = Field(description="Garmin exercise display name, e.g. 'Barbell Bench Press'")
    sets: int = Field(ge=1, le=20)
    reps: int | None = Field(None, ge=1, le=100)
    duration: str | int | None = None
    rest: str | int = "2min"
    weight_kg: float | None = Field(None, ge=0, le=500)
    rpe: str | int | float | None = Field(None, description="Effort 1-10 (RPE), e.g. 8 or '7-8'; Garmin has no RPE "
                                                           "field, so it is shown on the watch with the exercise")

    @field_validator("rpe")
    @classmethod
    def _rpe(cls, v):
        if v is None:
            return v
        try:
            parts = [float(x) for x in str(v).replace(" ", "").split("-")]
        except ValueError:
            raise ValueError(f"rpe {v!r} must be a number from 1 to 10, or a range like '7-8'") from None
        if not (1 <= len(parts) <= 2 and all(1 <= p <= 10 for p in parts) and parts == sorted(parts)):
            raise ValueError(f"rpe {v!r} must be a number from 1 to 10, or a range like '7-8'")
        return v

    @property
    def rpe_text(self) -> str:
        return f"RPE {self.rpe:g}" if isinstance(self.rpe, (int, float)) else f"RPE {self.rpe}" if self.rpe else ""


Step = Annotated[Union[TimedStep, RepeatStep, ExerciseStep], Field(discriminator="type")]
RepeatStep.model_rebuild()


class Session(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    sport: Literal["running", "cycling", "swimming", "strength", "hiit", "cardio", "yoga", "pilates", "mobility", "other"]
    title: str = Field(min_length=1, max_length=50)
    id: str | None = Field(None, description="Stable key; defaults to '<date>-<sport>'")
    notes: str | None = Field(None, max_length=400)
    pool_length_m: float | None = Field(None, gt=10, le=100, description="Swim only; default athlete.pool_length_m or 25")
    skipped: str | None = Field(None, min_length=1, max_length=100,
                                description="Reason, e.g. 'sick'. A skipped session stays in the plan but is not put on Garmin")
    completed: bool | None = Field(None, description="Marked as done by hand (e.g. a gym session that wasn't recorded "
                                                     "on the watch). Counts as done even without a Garmin activity")
    steps: list[Step] = Field(min_length=1)

    @property
    def key(self) -> str:
        return self.id or f"{self.date.isoformat()}-{self.sport}"


class Athlete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ftp_w: int | None = Field(None, ge=50, le=600)
    swim_css: str | None = Field(None, description="Critical swim speed, 'm:ss' per 100 m (used for estimates)")
    pool_length_m: float = Field(25.0, gt=10, le=100, description="Default pool length for swim sessions")
    run_5k: str | None = Field(None, description="5k time the run paces were set for, 'm:ss' (e.g. '20:00'); "
                                                 "used by the web app to rescale paces when fitness changes")
    threshold_pace: str | None = Field(None, description="Run threshold pace, 'm:ss' per km (e.g. '4:10'); "
                                                         "targets in % of threshold pace and pace zones follow it")
    threshold_hr: int | None = Field(None, ge=100, le=220, description="Threshold (lactate) heart rate in bpm; "
                                                                        "targets in % of threshold HR follow it")
    blocked_weekdays: list[str] = Field(default_factory=list)
    blocked_labels: dict[str, str] = Field(default_factory=dict, description="e.g. {tuesday: BJJ}; display only")

    @field_validator("swim_css")
    @classmethod
    def _css(cls, v: str | None) -> str | None:
        if v is not None:
            sec = parse_pace(v)
            if not 50 <= sec <= 300:
                raise ValueError("swim_css must be between 0:50 and 5:00 per 100 m")
        return v

    @field_validator("run_5k")
    @classmethod
    def _run_5k(cls, v: str | None) -> str | None:
        if v is not None and not 600 <= parse_clock(v) <= 3600:
            raise ValueError("run_5k must be between 10:00 and 60:00")
        return v

    @field_validator("threshold_pace")
    @classmethod
    def _threshold_pace(cls, v: str | None) -> str | None:
        if v is not None and not 150 <= parse_pace(v) <= 600:
            raise ValueError("threshold_pace must be between 2:30 and 10:00 per km")
        return v

    @property
    def swim_css_s(self) -> int | None:
        return parse_pace(self.swim_css) if self.swim_css else None

    @property
    def threshold_pace_s(self) -> int | None:
        return parse_pace(self.threshold_pace) if self.threshold_pace else None

    @field_validator("blocked_weekdays")
    @classmethod
    def _days(cls, v: list[str]) -> list[str]:
        out = [d.strip().lower() for d in v]
        bad = [d for d in out if d not in WEEKDAYS]
        if bad:
            raise ValueError(f"unknown weekday(s) {bad}; use {WEEKDAYS}")
        return out

    @field_validator("blocked_labels")
    @classmethod
    def _labels(cls, v: dict[str, str]) -> dict[str, str]:
        out = {k.strip().lower(): str(val) for k, val in v.items()}
        bad = [d for d in out if d not in WEEKDAYS]
        if bad:
            raise ValueError(f"unknown weekday(s) {bad}; use {WEEKDAYS}")
        return out


class Goal(BaseModel):
    """The day the plan builds towards: a race, a time trial, a test. Load checks aim to have you fresh that day."""
    model_config = ConfigDict(extra="forbid")

    date: date
    name: str = Field(min_length=1, max_length=60, description="e.g. '5k time trial'")


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    id: str
    name: str
    start_date: date
    timezone: str | None = Field(None, description="IANA name, e.g. 'Europe/Amsterdam', for what 'today' is; "
                                                   "default: this computer's timezone")
    athlete: Athlete = Field(default_factory=Athlete)
    notes: str | None = None
    week_labels: dict[int, str] = Field(default_factory=dict, description="e.g. {4: Deload, 6: Taper}; display only")
    goal: Goal | None = Field(None, description="The day the plan builds towards, e.g. {date: 2027-01-09, name: 5k time trial}: "
                                                "load checks aim to have you fresh that day")
    sessions: list[Session] = Field(min_length=1)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str | None) -> str | None:
        if v is not None:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

            try:
                ZoneInfo(v)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError(f"unknown timezone {v!r}; use a name like 'Europe/Amsterdam' or 'America/New_York'") from None
        return v

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not PLAN_ID_RE.fullmatch(v):
            raise ValueError("id must be a lowercase slug (a-z, 0-9, '-'), 2-40 chars")
        return v

    @property
    def tag(self) -> str:
        return tag_for(self.id)

    def workout_name(self, session: Session) -> str:
        return f"{self.tag} {session.title}"

    @property
    def end_date(self) -> date:
        return max(s.date for s in self.sessions)


def tag_for(plan_id: str) -> str:
    return f"[plan:{plan_id}]"


# --------------------------------------------------------------------------- load + validate


@dataclass
class ValidationReport:
    plan: Plan | None
    errors: list[str]
    warnings: list[str]

    @property
    def ok(self) -> bool:
        return self.plan is not None and not self.errors


def parse_plan_text(text: str) -> Plan:
    try:
        data = yaml.safe_load(text) if not text.lstrip().startswith("{") else json.loads(text)
    except (yaml.YAMLError, json.JSONDecodeError) as e:
        raise PlanError([f"could not parse plan: {e}"]) from e
    if not isinstance(data, dict):
        raise PlanError(["plan must be a mapping at top level"])
    try:
        return Plan.model_validate(data)
    except ValidationError as e:
        raise PlanError([_fmt_pydantic(err) for err in e.errors()]) from e


def _fmt_pydantic(err: dict) -> str:
    loc = ".".join(str(p) for p in err["loc"] if p not in ("TimedStep", "RepeatStep", "ExerciseStep"))
    return f"{loc}: {err['msg']}"


def load_plan_file(path: Path) -> Plan:
    return parse_plan_text(path.read_text(encoding="utf-8"))


def validate(plan_or_text: Plan | str) -> ValidationReport:
    """Structural + training-rule validation. Never touches Garmin."""
    try:
        plan = plan_or_text if isinstance(plan_or_text, Plan) else parse_plan_text(plan_or_text)
    except PlanError as e:
        return ValidationReport(None, e.errors, [])

    errors: list[str] = []
    warnings: list[str] = []
    seen_keys: dict[str, int] = {}
    blocked = set(plan.athlete.blocked_weekdays)

    for i, s in enumerate(plan.sessions):
        where = f"sessions[{i}] {s.date} {s.sport} '{s.title}'"
        weekday = WEEKDAYS[s.date.weekday()]
        if weekday in blocked:
            errors.append(f"{where}: {weekday} is blocked (athlete.blocked_weekdays)")
        if s.date < plan.start_date:
            errors.append(f"{where}: date is before plan start_date {plan.start_date}")
        if s.key in seen_keys:
            errors.append(f"{where}: duplicate session key '{s.key}' (also sessions[{seen_keys[s.key]}]); "
                          "give one of them an explicit id")
        seen_keys[s.key] = i
        if len(plan.workout_name(s)) > MAX_NAME_LEN:
            warnings.append(f"{where}: workout name longer than {MAX_NAME_LEN} chars may be cut off on the watch")
        if s.pool_length_m is not None and s.sport != "swimming":
            errors.append(f"{where}: pool_length_m is only for swimming sessions")
        _validate_steps(s.steps, s, plan, where, "step ", errors, warnings)

    if plan.goal is not None:
        if plan.goal.date < plan.start_date:
            errors.append(f"goal: {plan.goal.date} is before the plan starts ({plan.start_date})")
        elif plan.goal.date > plan.end_date + timedelta(days=14):
            warnings.append(f"goal: {plan.goal.date} is more than two weeks after the last workout ({plan.end_date})")
    if not errors:  # how the workouts fit together (hard days, leg work before key sessions, the goal)
        from .loadcheck import plan_checks

        warnings += plan_checks(plan)
    return ValidationReport(plan, errors, warnings)


TARGET_HELP = {
    "running": "pace or heart rate", "cycling": "power (W / % FTP) or heart rate",
    "swimming": "swim_intensity or css_offset",
}


def pool_length(plan: Plan, session: Session) -> float:
    return session.pool_length_m or plan.athlete.pool_length_m


def _validate_steps(steps, session: Session, plan: Plan, where: str, prefix: str,
                    errors: list[str], warnings: list[str]) -> None:
    sport = SPORTS[session.sport]
    for n, step in enumerate(steps, 1):
        loc = f"{where} {prefix}{n}"
        if isinstance(step, RepeatStep):
            if session.sport == "strength":
                errors.append(f"{loc}: use 'exercise' steps with sets for strength, not 'repeat'")
            _validate_steps(step.steps, session, plan, where, f"{prefix}{n}.", errors, warnings)
            continue
        if isinstance(step, ExerciseStep):
            if not sport.exercises:
                allowed = ", ".join(k for k, s in SPORTS.items() if s.exercises)
                errors.append(f"{loc}: 'exercise' steps are only allowed in {allowed} sessions")
            if (step.reps is None) == (step.duration is None):
                errors.append(f"{loc}: exercise needs exactly one of reps or duration")
            if exercises.resolve(step.exercise) is None:
                hint = exercises.suggest(step.exercise)
                errors.append(f"{loc}: unknown Garmin exercise '{step.exercise}'"
                              + (f"; did you mean: {', '.join(hint)}" if hint else ""))
            for field in ("duration", "rest"):
                value = getattr(step, field)
                if value is not None:
                    try:
                        parse_duration(value)
                    except ValueError as e:
                        errors.append(f"{loc}: {e}")
            continue

        # Timed step
        ends = [step.duration is not None, step.distance is not None, step.lap_button]
        if sum(ends) != 1:
            errors.append(f"{loc}: set exactly one of duration, distance or lap_button")
        try:
            if step.duration is not None and parse_duration(step.duration) <= 0:
                errors.append(f"{loc}: duration must be positive")
            if step.distance is not None and parse_distance(step.distance) <= 0:
                errors.append(f"{loc}: distance must be positive")
        except ValueError as e:
            errors.append(f"{loc}: {e}")

        # Swim-only fields
        if session.sport == "swimming":
            if step.stroke is not None and step.stroke.strip().lower() not in SWIM_STROKES:
                errors.append(f"{loc}: stroke must be one of {', '.join(SWIM_STROKES)}")
            if step.equipment is not None and step.equipment.strip().lower() not in SWIM_EQUIPMENT:
                errors.append(f"{loc}: equipment must be one of {', '.join(SWIM_EQUIPMENT)}")
            if step.distance is not None:
                try:
                    meters, pool = parse_distance(step.distance), pool_length(plan, session)
                    if abs(meters / pool - round(meters / pool)) > 1e-6:
                        warnings.append(f"{loc}: {meters:g} m is not a whole number of {pool:g} m lengths")
                except ValueError:
                    pass
        elif step.stroke is not None or step.equipment is not None:
            errors.append(f"{loc}: stroke/equipment are only for swimming steps")

        if session.sport == "strength" and step.type != "rest" and step.target is not None:
            errors.append(f"{loc}: strength warmup/cooldown steps take no target")
        if step.target is not None:
            try:
                resolved = step.target.resolve(plan.athlete)
            except ValueError as e:
                errors.append(f"{loc}: {e}")
                continue
            if sport.targets and resolved.kind not in sport.targets:
                help_ = TARGET_HELP.get(session.sport, "heart rate")
                errors.append(f"{loc}: {session.sport} targets must be {help_}")
            elif not sport.targets and session.sport != "strength":
                errors.append(f"{loc}: {session.sport} steps take no target")
        elif sport.target_required and step.type != "rest":
            if session.sport == "running":
                errors.append(f"{loc}: running {step.type} needs an exact target (pace or hr range), never 'easy'")
            else:
                errors.append(f"{loc}: {session.sport} {step.type} needs a target ({TARGET_HELP.get(session.sport, 'heart rate')})")
