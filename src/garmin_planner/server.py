"""MCP server (stdio) for designing training plans and scheduling them on Garmin Connect.

Launch:  uv run --directory <project> python -m garmin_planner.server
Sign in first, outside the server:  uv run --directory <project> garmin-planner login
"""

from __future__ import annotations

import functools
import logging
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from . import exercises, service
from .config import Settings, load_settings, setup_logging
from .garmin_client import AuthRequired, GarminClient, GarminError, RealGarminClient, summarize_activity
from .mapping import build_workout, parse_marker, plan_preview, session_block
from .plan import Plan, PlanError, load_plan_file, tag_for, validate

log = logging.getLogger("garmin_planner.server")

INSTRUCTIONS = """\
Designs structured training plans (running, cycling, strength) and schedules them as workouts on the
user's Garmin Connect calendar, which syncs them to the watch.

Workflow: when the user asks for a workout program, do the intake below first (Garmin sign-in, start date,
how the program should be shaped), then write a plan (YAML, see the save_plan description for the format)
and call save_plan; it validates the plan and automatically opens it in the visual planner
web app in the user's browser (or switches an open planner tab to it). Then summarise it in chat.
To schedule: apply_plan (dry run) -> show the user the preview ->
only after the user explicitly agrees, call apply_plan again with confirm=true and the returned
confirmation_code. Deleting works the same way. Never pass confirm=true without the user's go-ahead.

Starting a new program: never draft a plan straight from the first request. First:
1. Call check_garmin_connection. If they aren't signed in it opens the planner on the Connect Garmin window;
   tell them to sign in there while you ask your questions (never ask for the password in the chat).
2. Always ask the start date (when the first workout should be), even if the request seems to imply one.
3. Ask how the program should be shaped, in one short round of questions (skip what they already said or
   what their Garmin data answers; offer a sensible default for each, so a quick "yes" is enough):
   - the goal: an event or test and its date, a time goal (e.g. 5k in 19:30) or another target, and their
     current level for it (recent race or best time, if the data doesn't show it);
   - length of the program and how many sessions a week, which days they can train and how long on each
     day, the day for the long session, and fixed commitments (a class or team training counts as load);
   - sports to combine and how much each matters; strength work and its preferences (see below);
   - equipment (power meter or smart trainer, HR strap, gym), injuries or limits, and how they like their
     targets (pace, heart rate, power or % of FTP).
   Then build the plan, and say which of their numbers you used.

Planning well. Build every plan for the user who is asking, not for a template athlete:
- Start from their actual level: get_thresholds (FTP, threshold pace and HR, race predictions, VO2 max),
  get_recent_activities and get_fitness_forecast (how much they train now), once they are signed in. Set
  every target from their own numbers. Check that a time goal is realistic for their current level and
  the time until the goal, and say so kindly if it isn't (suggest a realistic target or a longer program).
  Don't carry another plan's weekly layout or targets over unless this user asked for it.
- Give every plan that builds towards something a goal (goal: {date, name}): build towards it and taper, so
  they start it fresh but not detrained.
- Easy / hard split: aim for roughly 80% of the endurance time easy (below about 85% of threshold) and 20%
  at tempo or harder. It is a guide, not a rule: anything close is fine, and save_plan reports the split.
- save_plan checks the load and returns warnings; read them and fix the plan before presenting it, or tell
  the user why a warning is acceptable. With the user's Garmin history these checks are personal: a workout
  is "hard" when it has real intensity for them (5+ min at 90% of their threshold or above) and a big load
  for their fitness; hard days back to back only warn when they would drop form below -30% of fitness (a
  fit, well-recovered athlete can take more than a beginner). Also: a full leg day (6+ leg sets over 2+ exercises, isolation work counting half; one lift of a few sets is fine) before key sessions, fatigue
  vs fitness, fitness ramp (about 10% a week at most), form on the goal day. get_fitness_forecast shows the
  fitness, fatigue and form curve week by week.
- As the plan goes, adjust it to how the user is actually doing: get_plan_progress (planned vs done, with
  the recorded pace, HR and power), get_thresholds (a new FTP or threshold pace) and get_training_readiness.
  Raise or lower targets that are clearly too easy or too hard, don't cram missed sessions back in, and
  propose the changes rather than making them silently.
- Strength alongside running/cycling: BEFORE drafting, ask the user about their preferences: progression
  scheme (linear, double progression, %1RM waves such as 5/3/1, RPE-based), days per week, priority lifts,
  current maxes or recent working weights, equipment, and how much the strength work matters next to the
  endurance goal. Then follow established programs and evidence-based dosing: strength 3-6 reps x 3-5 sets
  at about 80-90% 1RM (RPE 7-9) with 2-5 min rests; hypertrophy 6-12 reps, roughly 10-20 hard sets per
  muscle per week; progress in small steps and deload every 4-6 weeks or with the endurance deload.
- Combine the whole plan: keep hard days hard and easy days easy (put heavy lower-body work on the same day
  as a hard run or ride, after it and a few hours later, or the day after; never the day before a key
  session); upper-body work can go almost anywhere; cut lower-body volume in peak weeks and taper strength
  with the endurance taper (keep intensity, drop volume); count the gym in the weekly load.

Only use athlete.blocked_weekdays when the user says they cannot train at all on that day; a fixed
activity on a day (e.g. an evening class) does not block it.

Scheduling uses a rolling window (default 7 days): only sessions in the next week are put on the
calendar; run apply_plan again later to roll the window forward. Only workouts named "[plan:<id>] ..."
are ever modified; the user's own workouts are never touched.
If a tool says the Garmin session is missing or expired, tell the user to connect Garmin in the planner
(open_planner_app, then Settings > Garmin > Connect Garmin), or to run `garmin-planner login` in a terminal.
Never ask for their Garmin password in the chat. Do not retry after a rate-limit (429) error.
"""

mcp = MCPServer("garmin-planner", instructions=INSTRUCTIONS)
_settings: Settings | None = None
_client: GarminClient | None = None

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
LOCAL_READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True)
DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True)


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def client() -> GarminClient:
    global _client
    if _client is None:
        _client = RealGarminClient(settings())
    return _client


def set_client(c: GarminClient | None) -> None:
    """Testing hook: inject a fake Garmin client."""
    global _client
    _client = c


def guarded(fn):
    """Turn expected failures into readable tool errors (not opaque crashes)."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except PlanError as e:
            raise ToolError("Plan is invalid:\n" + "\n".join(f"- {x}" for x in e.errors)) from None
        except (GarminError, service.ConfirmationError, ValueError, FileNotFoundError) as e:
            raise ToolError(str(e)) from None

    return wrapper


def _resolve_plan_path(plan: str) -> Path:
    p = Path(plan).expanduser()
    if not p.is_absolute():
        p = settings().plans_dir / plan
    if not p.suffix:
        for ext in (".yaml", ".yml", ".json"):
            if p.with_suffix(ext).exists():
                return p.with_suffix(ext)
    if not p.exists():
        raise FileNotFoundError(f"Plan file not found: {p}. Use list_plans to see available plans.")
    return p


def _load(plan: str) -> Plan:
    report = validate(load_plan_file(_resolve_plan_path(plan)))
    if not report.ok:
        raise PlanError(report.errors)
    return report.plan  # type: ignore[return-value]


def _plan_timezone(plan_id: str) -> str | None:
    """The timezone of the plan file with this id, if there is one (else None: this computer's timezone)."""
    for p in sorted(settings().plans_dir.glob("*")):
        if p.suffix.lower() not in (".yaml", ".yml", ".json"):
            continue
        try:
            plan = load_plan_file(p)
        except (PlanError, OSError):
            continue
        if plan.id == plan_id:
            return plan.timezone
    return None


def _parse_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} must be YYYY-MM-DD, got {value!r}") from None


PlanRef = Annotated[str, Field(description="Plan file name in the plans directory (e.g. '5k-block.yaml') or an absolute path")]
Confirm = Annotated[bool, Field(description="false = dry run (default). true = actually write; only after the user approved the preview")]
Code = Annotated[str | None, Field(description="The confirmation_code returned by the dry run; required when confirm=true")]


# ----------------------------------------------------------------------------- plan files


@mcp.tool(annotations=LOCAL_READ)
@guarded
def list_plans() -> str:
    """List plan files in the configured plans directory, with id, name, dates and session count."""
    d = settings().plans_dir
    if not d.exists():
        return f"Plans directory {d} does not exist yet. Use save_plan to create a plan."
    rows = []
    for p in sorted(d.glob("*.y*ml")) + sorted(d.glob("*.json")):
        try:
            plan = load_plan_file(p)
            rows.append(f"- {p.name}: id={plan.id} '{plan.name}' {plan.start_date}..{plan.end_date}, {len(plan.sessions)} sessions")
        except PlanError as e:
            rows.append(f"- {p.name}: INVALID ({e.errors[0]})")
    return f"Plans in {d}:\n" + ("\n".join(rows) or "(none)")


@mcp.tool(annotations=LOCAL_READ)
@guarded
def get_plan(plan: PlanRef) -> str:
    """Return the raw text of a plan file."""
    return _resolve_plan_path(plan).read_text(encoding="utf-8")


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
@guarded
def save_plan(
    filename: Annotated[str, Field(description="File name only, e.g. '5k-block-2026-11-30.yaml'")],
    content: Annotated[str, Field(description="Plan YAML (or JSON) text; see tool description for the format")],
    overwrite: Annotated[bool, Field(description="Replace an existing file with the same name")] = False,
    show_in_app: Annotated[bool, Field(description="Show the saved plan in the visual planner (opens the browser, or switches an already open planner tab)")] = True,
) -> str:
    """Validate a plan, save it to the plans directory (local file only; nothing is sent to Garmin) and,
    by default, show it in the visual planner app in the user's browser.

    When the user asks for a training program/plan/block: write the plan in this format, call save_plan
    (which opens it in the planner), then summarise it briefly in chat. Do not schedule it on Garmin
    until the user asks (apply_plan dry run first).

    Plan format (YAML), version 1:
      version: 1
      id: 5k-block-2026-11-30        # lowercase slug; Garmin workouts are named "[plan:<id>] <title>"
      name: 6-week 5k block
      start_date: 2026-11-30
      timezone: Europe/Amsterdam     # optional; default this computer's timezone
      athlete: {ftp_w: 295, threshold_pace: "4:10", threshold_hr: 170, swim_css: "1:45", pool_length_m: 25}   # all optional; blocked_weekdays (see below)
      goal: {date: 2027-01-09, name: 5k time trial}   # optional: the day the plan builds towards; load checks aim to have you fresh then
      week_labels: {1: Deload, 6: Taper}              # optional; shown on the calendar
      sessions:
        - date: 2026-12-02
          sport: running             # running | cycling | swimming | strength | hiit | cardio | yoga | pilates | mobility | other
          title: 5x1km @ 5k pace     # max 50 chars
          notes: optional text shown with the workout
          steps:
            - {type: warmup, duration: 15min, target: {pace: "5:30-5:50"}}
            - type: repeat
              count: 5
              skip_last_rest: false
              steps:
                - {type: interval, distance: 1km, target: {pace: "3:56-4:02"}}
                - {type: recovery, duration: 2min, target: {hr: "120-150"}}
            - {type: cooldown, duration: 10min, target: {pace: "5:30-6:00"}}
        - date: 2026-11-30
          sport: strength
          title: Bench day
          steps:
            - {type: warmup, duration: 8min}
            - {type: exercise, exercise: Barbell Bench Press, sets: 4, reps: 5, rest: 3min, weight_kg: 80}
        - date: 2026-12-05
          sport: swimming
          title: CSS 10x100
          pool_length_m: 25          # optional; default athlete.pool_length_m
          steps:
            - {type: warmup, distance: 300m, stroke: free, target: {swim_intensity: easy}}
            - type: repeat
              count: 10
              steps:
                - {type: interval, distance: 100m, stroke: free, equipment: pull_buoy, target: {css_offset: -2}}
                - {type: rest, duration: 15s}       # rest at the wall
            - {type: cooldown, distance: 200m, stroke: any}
    Step types: warmup | interval | recovery | rest | cooldown (end with duration '90s'/'15min'/'4:30',
    distance '400m'/'1km', or lap_button: true), repeat (count + steps), exercise (strength, hiit and
    cardio only; use find_exercises for valid names; reps or duration; rest).
    Targets, exactly one per step: pace 'm:ss-m:ss' (min/km), pace_pct_threshold 'lo-hi' (% of threshold
    SPEED, 105 = 5% faster than threshold; needs athlete.threshold_pace 'm:ss'), pace_zone 1-5 (from
    athlete.threshold_pace: 1 Recovery 70-78%, 2 Endurance 78-88%, 3 Tempo 88-95%, 4 Threshold 95-101%,
    5 VO2max 101-112% of threshold speed), hr 'lo-hi' bpm, hr_zone 1-5, hr_pct_threshold 'lo-hi' (% of
    athlete.threshold_hr), power 'lo-hi' W, power_pct_ftp 'lo-hi', power_zone 1-7, swim_intensity (recovery,
    very_easy, easy, moderate, hard, very_hard, all_out, fast, ascend, descend), css_offset (seconds per
    100 m vs the CSS set in Garmin, -30..60). Relative targets (% of threshold, pace zones, % FTP) follow the
    athlete's thresholds, so prefer them when the user thinks in zones or percentages.
    Per sport: running = pace or HR (required on every non-rest step); cycling = power or HR (required);
    swimming = swim_intensity or css_offset (optional), plus stroke (free, backstroke, breaststroke, fly,
    im, mixed, any, drill, ...) and equipment (fins, kickboard, paddles, pull_buoy, snorkel); hiit/cardio/
    yoga/pilates/mobility/other = optional HR; strength = no targets. Swim distances should be whole pool
    lengths.
    athlete.blocked_weekdays rejects every session on those weekdays. Only set it when the user says they
    cannot train at all on that day. A fixed commitment (a club session, a class, BJJ, a team practice) is
    NOT a reason to block the day: workouts can still go there; just avoid stacking a hard session on it.
    """
    name = Path(filename).name
    if name != filename or not name.endswith((".yaml", ".yml", ".json")):
        raise ValueError("filename must be a bare name ending in .yaml, .yml or .json")
    report = validate(content)
    if not report.ok:
        raise PlanError(report.errors)
    d = settings().plans_dir
    d.mkdir(parents=True, exist_ok=True)
    path = d / name
    if path.exists() and not overwrite:
        raise ValueError(f"{path} already exists; pass overwrite=true to replace it")
    path.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
    note, personal = _forecast_note(report.plan)
    warnings = report.warnings
    if personal is not None:  # the general workout checks give way to the ones on the user's own fitness
        from .loadcheck import plan_checks

        general = set(plan_checks(report.plan))
        warnings = [w for w in warnings if w not in general] + personal
    split, split_warning = _split(report.plan)
    if split_warning:
        warnings = [*warnings, split_warning]
    warn = ("\nWarnings:\n" + "\n".join(f"- {w}" for w in warnings)) if warnings else ""
    note = (f"\n{split}." if split else "") + note
    shown = ""
    if show_in_app:
        try:
            shown = "\n" + _show_in_app(path.name)
        except Exception as e:  # noqa: BLE001 - saving succeeded; showing is best effort
            log.warning("Could not show plan in app: %s", e)
            shown = f"\nCould not open the planner app ({e}); call open_planner_app to retry."
    return f"Saved {path} ({len(report.plan.sessions)} sessions).{warn}{note}{shown}{_update_note()}"


@mcp.tool(annotations=LOCAL_READ)
@guarded
def validate_plan(
    plan: Annotated[str, Field(description="Plan file name/path, OR the plan YAML/JSON text itself")],
) -> str:
    """Check a plan against the format and training rules, and return the exact preview
    (every date -> session -> steps with targets) of the workouts that would be created.
    Offline: does not contact Garmin."""
    text = plan if ("\n" in plan or plan.lstrip().startswith("{")) else _resolve_plan_path(plan).read_text(encoding="utf-8")
    report = validate(text)
    if not report.ok:
        raise PlanError(report.errors)
    warn = ("Warnings:\n" + "\n".join(f"- {w}" for w in report.warnings) + "\n\n") if report.warnings else ""
    return "VALID.\n\n" + warn + plan_preview(report.plan)


@mcp.tool(annotations=LOCAL_READ)
@guarded
def find_exercises(
    term: Annotated[str, Field(description="Part of an exercise name, e.g. 'bench', 'squat', 'row'")],
) -> str:
    """Search Garmin's strength exercise catalog for names usable in 'exercise' steps."""
    hits = exercises.search(term)
    return "\n".join(hits) if hits else f"No Garmin exercise matches '{term}'."


# ----------------------------------------------------------------------------- load forecast


_history: tuple[float, str, list[dict], dict] | None = None  # (read at, day, activities, thresholds)
HISTORY_TTL_S = 10 * 60


def _forecast(plan: Plan) -> dict:
    """fitness.fitness_series for this plan, from the last HISTORY_DAYS of activities (read at most every 10 min)."""
    global _history
    from .fitness import HISTORY_DAYS, fitness_series

    today = service.today_in(plan.timezone)
    if _history is None or _history[1] != today.isoformat() or time.time() - _history[0] > HISTORY_TTL_S:
        acts = [summarize_activity(a) for a in client().activities_between(today - timedelta(days=HISTORY_DAYS), today)]
        try:
            thresholds = client().thresholds()
        except GarminError as e:  # the plan's own thresholds may do
            if isinstance(e, AuthRequired):
                raise
            thresholds = {}
        _history = (time.time(), today.isoformat(), acts, thresholds)
    return fitness_series(plan, _history[2], today, _history[3])


def _split(plan: Plan) -> tuple[str | None, str | None]:
    """The plan's easy / hard split (loadcheck.intensity_note), on Garmin's thresholds when they were read."""
    from .loadcheck import intensity_note

    return intensity_note(plan, _history[3] if _history else None)


def _personal(plan: Plan, series: dict) -> list[str]:
    """The workout checks judged on the user's own fitness, each saying what it is based on."""
    from .loadcheck import check_items

    return [f"{x['long']} [{'on your fitness' if x['basis'] == 'you' else 'general rule'}]" for x in check_items(plan, series)]


def _forecast_note(plan: Plan) -> tuple[str, list[str] | None]:
    """The load checks that need the training history, for save_plan's answer (skipped when Garmin can't be read),
    and the workout checks on the user's own fitness (None when Garmin can't be read: the general ones stand)."""
    from .loadcheck import forecast_checks, goal_summary

    try:
        series = _forecast(plan)
    except GarminError as e:
        return f"\nLoad forecast skipped ({e}). The plan's own checks above still apply.", None
    personal = _personal(plan, series)
    checks = forecast_checks(plan, series)
    goal = goal_summary(plan, series)
    lines = ([goal] if goal else []) + [f"- {c}" for c in checks]
    if not lines:
        return "\nLoad forecast: no problems (fatigue stays within 1.5x fitness, fitness ramps at most 10% a week).", personal
    return "\nLoad forecast:\n" + "\n".join(lines), personal


@mcp.tool(annotations=READ)
@guarded
def get_fitness_forecast(plan: PlanRef) -> str:
    """Fitness, fatigue and form for this plan, week by week from 8 weeks ago to its end, on Garmin's training-load
    scale: past days from Garmin's load, planned workouts estimated from their steps and scaled to the user's own
    history. Fitness = 6-week average load, fatigue = 1-week average (both per week, like Garmin's chronic and
    acute load); form = fitness - fatigue (below zero: building; about +35 to +175: fresh, race-ready). Also the
    load warnings (fatigue far ahead of fitness, steep fitness ramps, form on the goal day), and how the workouts fit
    together judged on the user's own fitness (hard = real intensity and a big load for them; hard days back to back
    only warn when form would drop below -30% of fitness; a full leg day before a hard session). Use it to shape a
    plan's load and taper, and after changing one."""
    from .loadcheck import forecast_checks, goal_summary

    p = _load(plan)
    r = _forecast(p)
    zone = lambda f: ("very fresh" if f >= 175 else "fresh" if f >= 35 else "neutral" if f >= -70  # noqa: E731
                      else "building" if f >= -210 else "overreaching")
    rows = []
    for d in r["days"]:
        dt = date.fromisoformat(d["date"])
        if dt.weekday() == 0 or d["date"] == r["today"]:
            week = [x for x in r["days"] if dt <= date.fromisoformat(x["date"]) < dt + timedelta(days=7)]
            load = sum(x["done"] if x["date"] <= r["today"] else x["planned"] for x in week)
            rows.append(f"{d['date']}{' (today)' if d['date'] == r['today'] else ''}: fitness {d['fitness']}, "
                        f"fatigue {d['fatigue']}, form {d['form']:+d} ({zone(d['form'])}); load that week {load}")
    goal = goal_summary(p, r)
    checks = forecast_checks(p, r)
    est = {"garmin": "", "mixed": f" {r['estimated_activities']} past activities had no Garmin load and are estimated.",
           "estimated": " The watch records no Garmin training load: past days are estimates too."}[r["load_source"]]
    workouts = _personal(p, r)
    split, split_warning = _split(p)
    if split_warning:
        checks = [*checks, split_warning]
    return ("\n".join(rows) + (f"\n{goal}" if goal else "") + (f"\n{split}." if split else "")
            + ("\nWarnings:\n" + "\n".join(f"- {c}" for c in checks) if checks else "\nNo load warnings.")
            + ("\nHow the workouts fit together:\n" + "\n".join(f"- {c}" for c in workouts) if workouts
               else "\nHow the workouts fit together: no problems for your fitness.")
            + f"\nScaled from: " + ", ".join(f"{v['activities']} {k}" for k, v in r["scale"].items()) + "." + est)


# ----------------------------------------------------------------------------- Garmin reads


@mcp.tool(annotations=READ)
@guarded
def list_scheduled_workouts(
    start: Annotated[str, Field(description="First date, YYYY-MM-DD")],
    end: Annotated[str, Field(description="Last date, YYYY-MM-DD (max 92 days after start)")],
) -> str:
    """List all workouts on the Garmin calendar between two dates, including ones the user created
    manually. Workouts created by this tool are marked with their plan id."""
    s, e = _parse_date(start, "start"), _parse_date(end, "end")
    if e < s or (e - s).days > 92:
        raise ValueError("end must be on/after start and at most 92 days later")
    items = client().list_scheduled(s, e)
    if not items:
        return f"No scheduled workouts between {s} and {e}."
    lines = [f"{len(items)} scheduled workout(s) {s}..{e}:"]
    for w in items:
        owner = "managed" if w.name.startswith("[plan:") else "manual (never modified)"
        lines.append(f"- {w.date}  {w.name}  [{w.sport or '?'}] schedule_id={w.schedule_id} workout_id={w.workout_id}  ({owner})")
    return "\n".join(lines)


@mcp.tool(annotations=READ)
@guarded
def get_recent_activities(
    n: Annotated[int, Field(ge=1, le=50, description="Number of most recent activities")] = 10,
) -> str:
    """Return the user's most recent recorded activities (date, type, distance, duration, pace, HR,
    power, training effect) so plans can be adapted to what was actually done."""
    import json

    acts = [summarize_activity(a) for a in client().recent_activities(n)]
    return json.dumps(acts, indent=1, ensure_ascii=False)


@mcp.tool(annotations=READ)
@guarded
def get_plan_progress(plan: PlanRef) -> str:
    """How the plan is going so far: every workout up to today as done / partial / missed (or marked done by hand),
    with what was actually recorded next to what was planned (duration, distance, pace, heart rate, power).
    Use it with get_thresholds and get_fitness_forecast to adjust the rest of a running plan to the user's
    actual level: targets that were clearly too easy or too hard, missed sessions, a new FTP or threshold pace."""
    import json

    from .progress import progress_report

    p = _load(plan)
    today = service.today_in(p.timezone)
    if today < p.start_date:
        return f"The plan starts on {p.start_date}; nothing to compare yet."
    acts = [summarize_activity(a) for a in client().activities_between(p.start_date - timedelta(days=1),
                                                                        min(today, p.end_date + timedelta(days=1)))]
    r = progress_report(p, acts, today)
    by_key = {s.key: s for s in p.sessions}
    rows = []
    for key, m in sorted(r["sessions"].items(), key=lambda kv: (by_key[kv[0]].date.isoformat(), kv[0])):
        s = by_key[key]
        row = {"date": s.date.isoformat(), "sport": s.sport, "title": s.title, "status": m["status"],
               "planned_min": round(m["planned_s"] / 60)}
        if m.get("manual"):
            row["marked_done_by_hand"] = True
        if m.get("activity"):
            a = m["activity"]
            row["done"] = {k: v for k, v in a.items() if k not in ("id", "type", "name") and v not in (None, "", 0)}
            if m.get("shifted"):
                row["done_on_another_day"] = True
        rows.append(row)
    unplanned = [a for a in acts if str(a.get("id")) not in r["linked"]]
    return json.dumps({"today": r["today"], "sessions": rows,
                       "recorded_but_not_in_plan": [{k: a.get(k) for k in ("date", "sport", "duration_min", "distance_km")}
                                                    for a in unplanned]}, indent=1, ensure_ascii=False)


@mcp.tool(annotations=READ)
@guarded
def get_training_readiness(
    day: Annotated[str | None, Field(description="Date, YYYY-MM-DD. Default: today")] = None,
) -> str:
    """Garmin's recovery and load picture for one day: training readiness (0-100, latest reading and
    this morning's), training status, acute vs chronic load with the optimal range, 4-week load focus
    (low aerobic / high aerobic / anaerobic vs Garmin's targets), HRV vs the user's normal range,
    sleep and body battery. Use it before suggesting today's or this week's training, and to decide
    whether to ease off, swap or move workouts."""
    import json

    d = _parse_date(day, "day") if day else service.today_in(None)  # this computer's date
    w = client().wellness(d)
    if not w:
        return f"Garmin returned no readiness or load data for {d}."
    notes = {
        "readiness": "score 0-100; level POOR/LOW/MODERATE/HIGH/PRIME; 'after_workout' means it was recalculated after "
                     "today's activity, 'morning_score' is the wake-up value",
        "acute_load": "7-day training load; load_min..load_max is Garmin's optimal range; load_ratio = acute/chronic",
        "load_balance": "4-week load per intensity with Garmin's target range (min..max)",
        "hrv": "ms; last_night average and 7-day 'weekly' average vs the user's normal range low..high",
        "sleep": "seconds asleep and Garmin sleep score 0-100",
        "body_battery": "current level 0-100, charged/drained today",
    }
    return json.dumps({"date": d.isoformat(), **w, "field_notes": notes}, indent=1, ensure_ascii=False)


@mcp.tool(annotations=READ)
@guarded
def get_thresholds() -> str:
    """Training thresholds stored in Garmin Connect: cycling FTP (W, date, whether Garmin marks it stale),
    running lactate threshold (pace s/km and HR), race predictions (5k/10k/half, seconds), max and resting
    HR with the HR-zone method, and VO2 max. Use these to set or check plan targets (watts, paces)."""
    import json

    return json.dumps(client().thresholds(), indent=1, ensure_ascii=False)


# ----------------------------------------------------------------------------- Garmin writes


@mcp.tool(annotations=WRITE)
@guarded
def apply_plan(
    plan: PlanRef,
    confirm: Confirm = False,
    confirmation_code: Code = None,
    horizon_days: Annotated[int | None, Field(ge=1, le=14, description="Rolling window length in days (default from config, 7)")] = None,
) -> str:
    """Create and schedule the plan's sessions that fall in the rolling window (today .. today+horizon-1)
    on the Garmin calendar. Idempotent: identical sessions already on Garmin are kept, changed or moved
    ones are replaced, and sessions removed from the plan are deleted - but only workouts tagged with this
    plan's [plan:<id>] prefix; manual workouts are never touched. Past dates are never changed.

    Defaults to a DRY RUN that returns the full preview (removals, creations with all steps) and a
    confirmation_code. Show the preview to the user; only after they approve, call again with
    confirm=true and that code."""
    p = _load(plan)
    return service.apply_plan(p, client(), horizon_days=horizon_days or settings().horizon_days,
                              confirm=confirm, confirmation_code=confirmation_code)


@mcp.tool(annotations=WRITE)
@guarded
def create_workout(
    plan: PlanRef,
    session_date: Annotated[str, Field(description="Date of the session in the plan, YYYY-MM-DD")],
    sport: Annotated[str | None, Field(description="running | cycling | strength; needed if several sessions share the date")] = None,
    confirm: Confirm = False,
    confirmation_code: Code = None,
) -> str:
    """Create ONE session from a plan as a workout in the Garmin library WITHOUT scheduling it
    (use schedule_workout afterwards, or prefer apply_plan for whole plans). Dry run by default."""
    p = _load(plan)
    d = _parse_date(session_date, "session_date")
    matches = [s for s in p.sessions if s.date == d and (sport is None or s.sport == sport)]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one session on {d}{' for ' + sport if sport else ''}, found {len(matches)}")
    s = matches[0]
    payload = build_workout(p, s)
    code = service.code_for([p.id, s.key, payload["description"]])
    if not confirm:
        return (f"DRY RUN: would create (not schedule):\n{session_block(p, s)}\n\n"
                f"Call again with confirm=true and confirmation_code=\"{code}\".")
    if confirmation_code != code:
        raise ValueError(f"confirmation_code mismatch; nothing created. New code: \"{code}\"")
    wid = client().create_workout(payload)
    return f"Created workout_id={wid}: {payload['workoutName']} (not scheduled yet)."


@mcp.tool(annotations=WRITE)
@guarded
def schedule_workout(
    workout_id: Annotated[int, Field(description="Garmin workout id of a workout created by this tool")],
    on_date: Annotated[str, Field(description="YYYY-MM-DD")],
    confirm: Confirm = False,
) -> str:
    """Schedule an existing garmin-planner workout (name starts with [plan:...]) on a calendar date.
    Dry run by default."""
    d = _parse_date(on_date, "on_date")
    desc = client().get_workout_description(workout_id)
    meta = parse_marker(desc)
    if not meta:
        raise ValueError(f"workout {workout_id} was not created by garmin-planner; refusing to schedule it")
    if not confirm:
        return f"DRY RUN: would schedule workout {workout_id} (plan {meta['plan']}, session {meta['session']}) on {d}. Call again with confirm=true."
    sid = client().schedule_workout(workout_id, d)
    return f"Scheduled workout {workout_id} on {d} (schedule_id={sid})."


@mcp.tool(annotations=DESTRUCTIVE)
@guarded
def delete_scheduled_workout(
    schedule_id: Annotated[int, Field(description="schedule_id from list_scheduled_workouts")],
    near_date: Annotated[str | None, Field(description="Approximate date of the workout (YYYY-MM-DD); default today")] = None,
    confirm: Confirm = False,
    confirmation_code: Code = None,
) -> str:
    """Unschedule and delete ONE workout created by this tool ([plan:...] name). Manual workouts are
    refused. Dry run by default: lists exactly what will be removed and returns a confirmation_code."""
    around = _parse_date(near_date, "near_date") if near_date else service.today_in(None)
    return service.delete_scheduled(schedule_id, client(), around=around, confirm=confirm,
                                    confirmation_code=confirmation_code)


@mcp.tool(annotations=DESTRUCTIVE)
@guarded
def clear_plan(
    plan_id: Annotated[str, Field(description="The plan id (the part inside [plan:...]), not the file name")],
    include_unscheduled: Annotated[bool, Field(description="Also delete this plan's past/unscheduled workouts from the Garmin library")] = False,
    confirm: Confirm = False,
    confirmation_code: Code = None,
) -> str:
    """Remove everything this tool scheduled for a plan from today onward (and optionally the plan's
    past/unscheduled library workouts). Dry run by default: returns the exact list and a
    confirmation_code. Recorded activities are never deleted."""
    tag_for(plan_id)
    return service.clear_plan(plan_id, client(), today=service.today_in(_plan_timezone(plan_id)),
                              include_unscheduled=include_unscheduled, confirm=confirm,
                              confirmation_code=confirmation_code)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
@guarded
def move_session(
    plan: PlanRef,
    session_date: Annotated[str, Field(description="Current date of the session, YYYY-MM-DD")],
    to_date: Annotated[str, Field(description="New date, YYYY-MM-DD")],
    sport: Annotated[str | None, Field(description="running | cycling | swimming | strength | ...; needed if several sessions share the date")] = None,
) -> str:
    """Move one session in a plan file to another date (local file only; Garmin is not changed).
    Keeps the file's comments and layout and refuses moves that break the plan's rules (blocked
    weekdays, before the start date, two sessions of the same sport on one day). An open planner
    tab updates by itself. If the session was already sent to Garmin, run apply_plan afterwards
    (dry run first) to move it there too."""
    from .plan_edit import move_session as _move

    path = _resolve_plan_path(plan)
    p = load_plan_file(path)
    d, to = _parse_date(session_date, "session_date"), _parse_date(to_date, "to_date")
    matches = [s for s in p.sessions if s.date == d and (sport is None or s.sport == sport)]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one session on {d}{' for ' + sport if sport else ''}, found {len(matches)}")
    r = _move(path, matches[0].key, to)
    return (f"Moved '{r.title}' ({r.sport}) from {r.old_date} to {r.new_date} in {path.name}. "
            "If it was already on Garmin, run apply_plan (dry run first) to update the watch.")


# ----------------------------------------------------------------------------- visual app


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
@guarded
def open_planner_app(
    plan: Annotated[str | None, Field(description="Plan file name to show (e.g. '5k-block-2026-11-30.yaml'); default: the most recently edited plan")] = None,
    open_browser: Annotated[bool, Field(description="Open the page in the user's default browser")] = True,
) -> str:
    """Open the visual training planner in the user's browser: a calendar of the plan with each session's
    steps, targets and intensity profile, live Garmin status per session, and buttons to check against,
    write to, or remove from Garmin (each with an in-page confirmation step). Use this whenever the user
    asks to see, show, open or view a plan, the calendar, or the planner app. The page runs locally
    (127.0.0.1) and reloads automatically when the plan file changes. If a planner tab is already open
    it switches to this plan instead of opening another tab. save_plan already does this by itself."""
    name = None
    if plan:
        name = _resolve_plan_path(plan).name
    return _show_in_app(name, browser=open_browser) + _update_note()


_update_told = False


def _update_note() -> str:
    """Once per session: a newer release of the extension, for Claude to pass on (empty otherwise)."""
    global _update_told
    if _update_told:
        return ""
    _update_told = True
    from .updates import check, notice

    try:
        info = check(settings())
    except Exception:  # noqa: BLE001 - never let the update check break a tool
        return ""
    return f"\n\n{notice(info)} Tell the user once." if info else ""


@mcp.tool(annotations=LOCAL_READ)
@guarded
def check_garmin_connection(
    open_signin: Annotated[bool, Field(description="If not signed in, open the planner on its Connect Garmin window")] = True,
) -> str:
    """Whether the user is signed in to Garmin Connect in this planner. Call it at the start of every new training
    program, before the intake questions: when they are not signed in it opens the planner in their browser on the
    Connect Garmin window (email, password, then the code Garmin sends, if any), so they can sign in while you ask
    your questions; their thresholds and training history can then shape the plan. Never ask for the password
    in the chat."""
    from .tokens import TokenStore

    if TokenStore(settings()).load() is not None:
        try:
            client().thresholds()  # a cheap read: is the stored session still accepted?
            return ("Signed in to Garmin Connect: get_thresholds, get_recent_activities and get_fitness_forecast "
                    "will work." + _update_note())
        except AuthRequired:
            pass  # stored but expired: sign in again below
        except GarminError as e:
            return f"Signed in to Garmin Connect, but Garmin didn't answer just now ({e}). Try the reads again later."
    if not open_signin:
        return "Not signed in to Garmin Connect."
    shown = _show_in_app(None, connect=True)
    return ("Not signed in to Garmin Connect. " + shown + " Ask the user to sign in there (email, password, and the "
            "code Garmin sends if it asks); meanwhile go on with the intake questions, and read their Garmin data "
            "once they say they're signed in." + _update_note())


def _show_in_app(plan_file: str | None, *, browser: bool = True, connect: bool = False) -> str:
    """The planner web app runs as its own background program (it restarts itself on updates),
    so this only starts it if needed and asks it to show the plan (connect: on the sign-in window)."""
    from . import launcher

    if plan_file and not (settings().plans_dir / plan_file).exists():
        raise FileNotFoundError(f"{plan_file} is not in the plans directory {settings().plans_dir}")
    try:
        return launcher.show(settings(), plan_file, browser=browser, connect=connect)
    except RuntimeError as e:
        raise GarminError(f"Could not open the planner app: {e}") from None


def main() -> None:
    setup_logging(settings())
    log.info("garmin-planner MCP server starting (config %s, plans %s)", settings().home, settings().plans_dir)
    from .launcher import keep_alive

    keep_alive(settings())
    mcp.run("stdio")


if __name__ == "__main__":
    main()
