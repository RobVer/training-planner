"""How a plan's workouts fit together. Warnings, never errors: the athlete and Claude decide.

check_items / plan_checks (validate runs plan_checks on every save, offline):
* hard endurance days back to back. Offline, "hard" is at least HARD_MIN_S of intervals clearly above the plan's
  usual intensity for that sport, and any two in a row warn. With the training history (check_items(plan, series))
  it is personal: hard = real intensity for you and a big load for your fitness (personal_hard), and two in a row
  only warn when they would push your form below FORM_FLOOR x fitness;
* a full leg day the day before a hard run or ride, or earlier on the same day: it takes the edge off the session
  that matters (do it after the hard session, a few hours later, or after an easy day). A full leg day is
  LEG_DAY_SETS or more leg sets across LEG_DAY_EXERCISES or more leg exercises, isolation work counting half; a
  single leg exercise of a few sets (3 x 5 squats) is not one;
* a full leg day in the last LEGS_BEFORE_GOAL_DAYS before the goal.

forecast_checks (needs the training history; fitness.fitness_series):
* fatigue far ahead of fitness (FATIGUE_RATIO), the zone where injury and illness risk climb;
* fitness rising more than FITNESS_RAMP a week;
* form on the goal day: below zero you start it tired; very high, the taper is long enough to cost fitness.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from .exercises import resolve
from .export import _walk
from .plan import ExerciseStep, Plan, RepeatStep, Session
from .sports import SPORTS

HARD_MARGIN, HARD_MIN_S = 0.2, 300  # as the Weekly load card (load.js)
# Leg exercises: big compound ones (much muscle, much fatigue) count a set as 1, isolation ones as ISOLATION.
LEG_COMPOUND = {"SQUAT", "DEADLIFT", "LUNGE", "OLYMPIC_LIFT", "PLYO", "SLED"}
LEG_ISOLATION = {"LEG_CURL", "CALF_RAISE", "HIP_RAISE"}
LEG_COMPOUND_NAME = re.compile(r"squat|lunge|deadlift|step-up|leg press|good morning|clean|snatch|jump|sled", re.I)
LEG_NAME = re.compile(r"\bleg\b|hip thrust|glute bridge|calf|hamstring|quad|adductor|abductor", re.I)  # catalog gaps ("Leg Extensions")
ISOLATION = 0.5
LEG_DAY_SETS = 6  # weighted leg sets in one session, across at least:
LEG_DAY_EXERCISES = 2  # different leg exercises: a full leg day, not one lift
LEGS_BEFORE_GOAL_DAYS = 4
HARD_LOAD_X = 1.25  # personal "hard": load at least this many times the athlete's average day (fitness / 7)
LONG_LOAD_X = 2.0  # a long session: load at least this many times the athlete's average day (e.g. a long easy run)
FORM_FLOOR = -0.3  # personal back to back: form the morning after, as a fraction of fitness, below which it warns
FATIGUE_RATIO = 1.5  # fatigue / fitness; Garmin's own optimal acute/chronic range tops out here too
FITNESS_RAMP = 0.10  # per week
FRESH_MAX = 0.4  # form / fitness on the goal day above this: fitness is starting to slip


def _day(d: date) -> str:
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


# ---------------------------------------------------------------------------- sessions


def _profile(plan: Plan, s: Session) -> list[dict]:
    lines: list = []
    profile: list = []
    _walk(plan, s.sport, s.steps, 0, lines, profile)
    return profile


def _easy_levels(plan: Plan, profiles: dict[str, list[dict]]) -> dict[str, float]:
    """Per sport, the time-weighted median intensity of its work (not rest or recovery): the plan's usual level."""
    out = {}
    for sport in {s.sport for s in plan.sessions}:
        segs = sorted((g for s in plan.sessions if s.sport == sport for g in profiles[s.key]
                       if g["type"] not in ("rest", "recovery")), key=lambda g: g["lvl"])
        total, acc = sum(g["s"] for g in segs), 0.0
        level = 0.3
        for g in segs:
            acc += g["s"]
            if acc >= total / 2:
                level = g["lvl"]
                break
        out[sport] = level
    return out


def hard_sessions(plan: Plan) -> set[str]:
    """Keys of the hard endurance workouts (not skipped)."""
    profiles = {s.key: _profile(plan, s) for s in plan.sessions}
    easy = _easy_levels(plan, profiles)
    return {s.key for s in plan.sessions
            if not s.skipped and SPORTS[s.sport].volume != "count"
            and sum(g["s"] for g in profiles[s.key] if g["type"] == "interval" and g["lvl"] >= easy[s.sport] + HARD_MARGIN) >= HARD_MIN_S}


def leg_weight(exercise: str) -> float:
    """How much one set of this exercise counts towards a leg day: 1 compound, ISOLATION isolation, 0 not legs."""
    cat = (resolve(exercise) or {}).get("category")
    if cat in LEG_COMPOUND or LEG_COMPOUND_NAME.search(exercise):
        return 1.0
    if cat in LEG_ISOLATION or LEG_NAME.search(exercise):
        return ISOLATION
    return 0.0


def _leg_work(steps, times: int = 1, names: set[str] | None = None) -> tuple[float, set[str]]:
    """(weighted leg sets, the leg exercises) in these steps."""
    names = set() if names is None else names
    n = 0.0
    for st in steps:
        if isinstance(st, RepeatStep):
            n += _leg_work(st.steps, times * st.count, names)[0]
        elif isinstance(st, ExerciseStep) and (w := leg_weight(st.exercise)):
            n += w * st.sets * times
            names.add(st.exercise.lower())
    return n, names


def heavy_leg_sessions(plan: Plan) -> set[str]:
    """Keys of the full leg days (not skipped): LEG_DAY_SETS weighted leg sets over LEG_DAY_EXERCISES exercises."""
    out = set()
    for s in plan.sessions:
        if not s.skipped and s.sport == "strength":
            sets, names = _leg_work(s.steps)
            if sets >= LEG_DAY_SETS and len(names) >= LEG_DAY_EXERCISES:
                out.add(s.key)
    return out


def personal_hard(series: dict[str, Any]) -> dict[str, bool]:
    """{key: hard for this athlete} for the workouts the forecast estimated (ahead, sport with enough history).

    Hard = some real intensity (at least HARD_MIN_S at INTENSE x the athlete's own threshold or above) AND a load well
    above what they are used to (HARD_LOAD_X x their average day, from fitness). The same session is hard at low
    fitness and routine at high fitness; a long easy run is never hard, however big its load."""
    fit_on = {d["date"]: d["fitness"] / 7 for d in series["days"]}
    out = {}
    for x in series["sessions"]:
        daily = fit_on.get(x["date"])
        if x["load"] is not None and daily:
            out[x["key"]] = x.get("intense_s", 0) >= HARD_MIN_S and x["load"] >= HARD_LOAD_X * daily
    return out


def demanding(series: dict[str, Any]) -> dict[str, str | None]:
    """{key: "intense" | "long" | None} for every workout ahead the forecast could judge: hard for this athlete
    (personal_hard), else a load of LONG_LOAD_X times their average day or more (a long run or ride), else None
    (not tough for them). For the planner's low-readiness advice; workouts left out have no estimate."""
    fit_on = {d["date"]: d["fitness"] / 7 for d in series["days"]}
    hard = personal_hard(series)
    out: dict[str, str | None] = {}
    for x in series["sessions"]:
        if x["key"] in hard:
            out[x["key"]] = "intense" if hard[x["key"]] else "long" if x["load"] >= LONG_LOAD_X * fit_on[x["date"]] else None
    return out


def check_items(plan: Plan, series: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The checks as items for the planner page: {kind, short, long, keys, dates, basis}. `keys` are the workouts
    involved (the page outlines them), `dates` their days (the page shows the item on the week of the last one).

    With `series` (fitness.fitness_series, from the athlete's history) the checks are personal (basis "you"):
    "hard" is personal_hard, and hard days back to back only warn when they would drop form below
    FORM_FLOOR x fitness the morning after. Workouts the forecast can't judge (done already, or a sport without
    enough history) fall back to the general rule (basis "general"), as does everything without `series`."""
    general = hard_sessions(plan)
    mine = personal_hard(series) if series else {}
    hard = {s.key for s in plan.sessions if (mine[s.key] if s.key in mine else s.key in general)}
    legs = heavy_leg_sessions(plan)
    days = {d["date"]: d for d in series["days"]} if series else {}
    by_key = {s.key: s for s in plan.sessions}
    order = {s.key: i for i, s in enumerate(plan.sessions)}  # same-day workouts are done in file order
    hard_days: dict[date, Session] = {}
    for s in sorted((by_key[k] for k in hard), key=lambda s: (s.date, order[s.key])):
        hard_days.setdefault(s.date, s)
    out: list[dict[str, Any]] = []

    def basis(*sessions: Session) -> str:
        """"you" when every hard workout in it was judged on the athlete's own numbers (leg days stay a general rule)."""
        judged = [x.key in mine for x in sessions if x.key in hard]
        return "you" if judged and all(judged) else "general"

    def item(kind: str, short: str, long: str, *sessions: Session) -> None:
        out.append({"kind": kind, "short": short, "long": long, "keys": [x.key for x in sessions],
                    "dates": sorted({x.date.isoformat() for x in sessions}), "basis": basis(*sessions)})

    for d, s in sorted(hard_days.items()):
        prev = hard_days.get(d - timedelta(days=1))
        if not prev:
            continue
        short = f"hard days back to back, {prev.date.strftime('%a')}-{d.strftime('%a')}"
        after = days.get(d.isoformat())
        if basis(prev, s) == "you" and after and after["fitness"] > 0:
            form = after["fitness"] - after["fatigue"]  # the next morning
            if form < FORM_FLOOR * after["fitness"]:
                item("hard-days", short,
                     f"hard days back to back: {prev.title} ({_day(prev.date)}) and {s.title} ({_day(d)}) take your form "
                     f"to {form:+d} the morning after, {round(form / after['fitness'] * 100)}% of your fitness ({after['fitness']}), "
                     f"deeper than you'd recover from quickly at your fitness; put an easy day between them, or make one easy",
                     prev, s)
        else:
            item("hard-days", short,
                 f"hard days back to back: {prev.title} ({_day(prev.date)}) and {s.title} ({_day(d)}); "
                 f"put an easy day between them, or make one of them easy", prev, s)
    word = {"running": "run", "cycling": "ride"}
    for k in sorted(legs, key=lambda k: (by_key[k].date, order[k])):
        g = by_key[k]
        nxt = next((by_key[h] for h in sorted(hard, key=lambda h: order[h])
                    if by_key[h].date == g.date + timedelta(days=1)), None)
        same = next((by_key[h] for h in sorted(hard, key=lambda h: order[h])
                     if by_key[h].date == g.date and order[h] > order[k]), None)
        if nxt:
            item("legs-before", f"leg day before {nxt.date.strftime('%a')}'s hard {word.get(nxt.sport, nxt.sport)}",
                 f"full leg day the day before a hard {nxt.sport} session: {g.title} ({_day(g.date)}) then {nxt.title} "
                 f"({_day(nxt.date)}); do the leg work after the hard session (same day, a few hours later) or move it", g, nxt)
        if same:
            item("legs-first", f"gym before {g.date.strftime('%a')}'s hard {word.get(same.sport, same.sport)}",
                 f"full leg day before a hard {same.sport} session on the same day ({_day(g.date)}): {g.title} comes first "
                 f"in the plan; do {same.title} first and the gym a few hours later", g, same)
        if plan.goal and timedelta(0) < plan.goal.date - g.date <= timedelta(days=LEGS_BEFORE_GOAL_DAYS):
            item("legs-goal", "leg day before the goal",
                 f"full leg day {(plan.goal.date - g.date).days} days before the goal ({plan.goal.name}, "
                 f"{_day(plan.goal.date)}): {g.title}; keep leg work to a lift or two in the last {LEGS_BEFORE_GOAL_DAYS} days", g)
    return out


def plan_checks(plan: Plan) -> list[str]:
    """The offline checks as text (validate's warnings, so Claude reads them)."""
    return [x["long"] for x in check_items(plan)]


# ---------------------------------------------------------------------------- with the training history


def forecast_checks(plan: Plan, series: dict[str, Any]) -> list[str]:
    """Warnings from fitness.fitness_series(...) for the days ahead."""
    days = {d["date"]: d for d in series["days"]}
    today = series["today"]
    ahead = [d for d in series["days"] if d["date"] > today]
    out = []
    # fatigue far ahead of fitness: once per week it happens
    warned_weeks = set()
    for d in ahead:
        if d["fitness"] > 0 and d["fatigue"] / d["fitness"] > FATIGUE_RATIO:
            dt = date.fromisoformat(d["date"])
            week = dt - timedelta(days=dt.weekday())
            if week not in warned_weeks:
                warned_weeks.add(week)
                out.append(f"week of {_day(week)}: fatigue reaches {d['fatigue'] / d['fitness']:.1f}x fitness on {_day(dt)} "
                           f"(above {FATIGUE_RATIO:g}x injury and illness risk climb); spread that week's hard work out or trim it")
    # fitness rising too fast, week on week
    mondays = [d for d in ahead if date.fromisoformat(d["date"]).weekday() == 0]
    for a, b in zip(mondays, mondays[1:]):
        if a["fitness"] > 0 and (b["fitness"] - a["fitness"]) / a["fitness"] > FITNESS_RAMP:
            out.append(f"fitness rises {round((b['fitness'] - a['fitness']) / a['fitness'] * 100)}% in the week of "
                       f"{_day(date.fromisoformat(a['date']))} (more than {round(FITNESS_RAMP * 100)}% a week is a steep ramp)")
    # the goal day
    if plan.goal is not None:
        g = days.get(plan.goal.date.isoformat())
        if g and g["date"] > today and g["fitness"] > 0:
            if g["form"] < 0:
                out.append(f"goal day ({plan.goal.name}, {_day(plan.goal.date)}): form {g['form']}, so you'd start it tired; "
                           f"lighten the last 7-10 days")
            elif g["form"] / g["fitness"] > FRESH_MAX:
                out.append(f"goal day ({plan.goal.name}, {_day(plan.goal.date)}): form +{g['form']} is very fresh; the taper is "
                           f"long enough to start costing fitness")
    if series.get("left_out"):
        out.append("not counted ahead (too little history to estimate): " + ", ".join(series["left_out"]))
    return out


def goal_summary(plan: Plan, series: dict[str, Any]) -> str | None:
    if plan.goal is None:
        return None
    g = next((d for d in series["days"] if d["date"] == plan.goal.date.isoformat()), None)
    if g is None:
        return f"Goal: {plan.goal.name}, {_day(plan.goal.date)} (outside the forecast)"
    return (f"Goal: {plan.goal.name}, {_day(plan.goal.date)}: fitness {g['fitness']}, fatigue {g['fatigue']}, "
            f"form {'+' if g['form'] > 0 else ''}{g['form']}")


# ---------------------------------------------------------------------------- the easy / hard split (80/20)

EASY_TARGET, EASY_OK = 0.80, 0.70  # aim for about 80% easy; only below EASY_OK is it worth a warning


def intensity_note(plan: Plan, garmin_thresholds: dict | None = None) -> tuple[str | None, str | None]:
    """(summary, warning or None) of the plan's easy / hard time split (fitness.intensity_split), against the
    user's thresholds (the plan's, else Garmin's). The 80/20 target is a guide, not a rule: close is fine."""
    from .fitness import EASY_BELOW, intensity_split, reference

    sp = intensity_split(plan, reference(plan, garmin_thresholds))
    known = sp["easy"] + sp["hard"]
    if known < 0.5 * (known + sp["unknown"]) or known == 0:
        return None, None  # too little of the plan can be placed (no thresholds for its targets)
    easy = sp["easy"] / known
    summary = (f"Intensity split (endurance time, gym left out): {round(easy * 100)}% easy / {round((1 - easy) * 100)}% "
               f"at or above {round(EASY_BELOW * 100)}% of threshold; the guide is about "
               f"{round(EASY_TARGET * 100)}/{round((1 - EASY_TARGET) * 100)}, and close to it is fine")
    if sp["unknown"]:
        summary += f" ({round(sp['unknown'] / 60)} min with targets that couldn't be placed left out)"
    warning = None
    if easy < EASY_OK:
        warning = (f"only {round(easy * 100)}% of the endurance time is easy (the guide is about {round(EASY_TARGET * 100)}%): "
                   f"make some sessions easier or longer and easy, rather than adding more hard work")
    return summary, warning
