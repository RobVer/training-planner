"""Random sequences of edits on plan files with awkward formatting.

Every edit already checks that the file parses to exactly the intended plan (plan_edit refuses otherwise),
so these tests look for what that check can't see: crashes other than PlanError, comments that get lost,
moves that don't undo cleanly, and mixed line endings. Seeded, so a failure is reproducible: the message
names the variant and seed.
"""

import json
import random
from collections import Counter
from datetime import timedelta

import pytest
import yaml

from garmin_planner import plan_edit as pe
from garmin_planner.plan import PlanError, parse_plan_text, validate

# Comments in every spot a person might put them; flow and block steps; nested repeats; gym exercises;
# quoted and plain strings; two workouts on one day; a last line without a newline.
PLAN = """\
# Stress-test plan
version: 1
id: stress
name: "Stress: plan"   # quoted name
start_date: 2026-11-30
timezone: Europe/Amsterdam
athlete: {ftp_w: 295, threshold_pace: "4:00", threshold_hr: 175}
sessions:
  # ===== Week 1 =====
  - date: 2026-11-30
    sport: strength
    title: Bench day
    notes: Keep it light.
    steps:
      - {type: warmup, duration: 8min}
      # main lifts
      - {type: exercise, exercise: Barbell Bench Press, sets: 4, reps: 5, rest: 3min, weight_kg: 80}
      - {type: exercise, exercise: Pull-up, sets: 3, reps: 8, rpe: 8}
  - date: 2026-11-30
    sport: running
    title: Shakeout
    steps:
      - {type: interval, duration: 20min, target: {pace: "5:30-6:00"}}   # easy
  - date: 2026-12-02
    sport: running
    title: '5x1km # not a comment'
    steps:
      - type: warmup
        duration: 15min
        target: {pace: "5:30-5:50"}
      # the main set
      - type: repeat
        count: 5
        skip_last_rest: true
        steps:
          - {type: interval, distance: 1km, target: {pace_pct_threshold: "100-104"}}
          - {type: recovery, duration: 2min, target: {pace: "5:45-6:30"}}   # jog
      - {type: cooldown, duration: 10min, target: {pace: "5:40-6:10"}}
  # ===== Week 2 =====
  - date: 2026-12-03
    sport: cycling
    title: Sweet spot
    steps:
      - {type: warmup, duration: 10min, target: {power_pct_ftp: "50-65"}}
      - type: repeat
        count: 3
        steps:
          - {type: interval, duration: 12min, target: {power_pct_ftp: "88-94"}}
          - {type: recovery, duration: 4min, target: {power_zone: 1}}
      - {type: cooldown, duration: 10min, target: {power_pct_ftp: "45-60"}}
  # tempo, with a comment block
  # of two lines
  - date: 2026-12-09
    sport: running
    title: Tempo
    steps: [{type: warmup, duration: 10min, target: {hr: "130-145"}}, {type: interval, duration: 20min, target: {hr_zone: 4}}, {type: cooldown, duration: 10min, target: {hr: "125-140"}}]
  - date: 2026-12-11
    sport: running
    title: Long run
    steps:
      - {type: interval, distance: 16km, target: {pace: "5:20-5:50"}}
# end of plan"""

VARIANTS = {
    "yaml": PLAN,
    "yaml-crlf": PLAN.replace("\n", "\r\n"),
    "yaml-trailing-newline": PLAN + "\n",
    "json": json.dumps(yaml.safe_load(PLAN), default=str, indent=2),
}
SEEDS = range(15)
STEPS_PER_SEED = 6


def comments(text: str) -> Counter:
    return Counter(line.strip() for line in text.splitlines() if line.strip().startswith("#"))


def step_paths(steps, prefix=("steps",)) -> list[list]:
    out = []
    for i, st in enumerate(steps):
        out.append([*prefix, i])
        if getattr(st, "steps", None):
            out += step_paths(st.steps, (*prefix, i, "steps"))
    return out


def siblings_of(session, path):
    node = session
    for k in path[:-1]:
        node = node[k] if isinstance(k, int) else getattr(node, k)
    return node


def one_edit(rng: random.Random, text: str, problems: list, where: str) -> tuple[str, str]:
    """One random edit; returns (op, new text). Raises PlanError when the edit is refused."""
    plan = parse_plan_text(text)
    s = rng.choice(plan.sessions)
    paths = step_paths(s.steps)
    op = rng.choice(["move_step", "reorder", "delete", "insert", "ease", "add", "move_session", "edit"])
    if op == "move_step":
        p = rng.choice(paths)
        to = rng.randrange(len(siblings_of(s, p)))
        new, _, new_path = pe.move_step_text(text, s.key, p, to)
        back, _, _ = pe.move_step_text(new, s.key, new_path, p[-1])
        if back != text:
            problems.append(f"{where}: moving step {p} of {s.key} to {to} and back changed the file")
        return op, new
    if op == "move_session":
        day = s.date + timedelta(days=rng.choice([-2, -1, 1, 2, 3]))
        new, _, r = pe.move_session_text(text, s.key, day)
        back, _, _ = pe.move_session_text(new, r.new_key, s.date)
        if back != text:
            problems.append(f"{where}: moving {s.key} to {day} and back changed the file")
        return op, new
    if op == "reorder":
        same = [x.key for x in plan.sessions if x.date == s.date and x.key != s.key]
        return op, pe.reorder_session_text(text, s.key, rng.choice([None, *same]))[0]
    if op == "delete":
        return op, pe.delete_step_text(text, s.key, rng.choice(paths))[0]
    if op == "insert":
        kind = rng.choice(["warmup", "interval", "recovery", "cooldown", "rest", "repeat"])
        return op, pe.insert_step_text(text, s.key, rng.choice([None, *paths]), pe.preset_step(plan, s.key, kind))[0]
    if op == "ease":
        return op, pe.ease_session_text(text, s.key)[0]
    if op == "add":
        day = plan.start_date + timedelta(days=rng.randrange(21))
        title = rng.choice(["Easy run", "Hills: 6 x 1 min", "Gym # B", "'quoted'"])
        return op, pe.add_session_text(text, day, rng.choice(["running", "cycling", "strength"]), title)[0]
    # edit one value: the title or notes, or a step value set to something different
    info = pe.session_fields(plan, s.key)
    choices = [(["title"], rng.choice(["New: title #1", "plain", "it's \"quoted\""])),
               (["notes"], rng.choice(["", "two\nlines", "a # b", "Notes: with colon"]))]
    for row in info["steps"]:
        for f in row["fields"]:
            new = {"count": "7", "sets": "2", "reps": "12", "duration": "7min", "distance": "3km",
                   "weight_kg": "62.5", "rest": "90s", "rpe": "7"}.get(f["kind"])
            if new is not None and f["value"] != new:
                choices.append((f["path"], new))
    path, value = rng.choice(choices)
    return op, pe.edit_session_text(text, s.key, [{"path": path, "value": value}])[0]


@pytest.mark.parametrize("variant", list(VARIANTS))
def test_random_edit_sequences(variant):
    base = VARIANTS[variant]
    report = validate(parse_plan_text(base))
    assert report.ok, report.errors  # the starting plan itself must be valid
    problems: list[str] = []
    done = Counter()
    for seed in SEEDS:
        rng, text = random.Random(seed), base
        for n in range(STEPS_PER_SEED):
            where = f"{variant} seed={seed} edit={n}"
            try:
                op, new = one_edit(rng, text, problems, where)
            except PlanError:
                continue  # refused, nothing written: fine
            # (any other exception fails the test here, with the variant and seed in the traceback)
            lost = comments(text) - comments(new)
            if lost and op != "delete":  # deleting a step may take its own trailing comment with it
                problems.append(f"{where}: {op} lost comments {dict(lost)}")
            if "\r\n" in text and "\n" in new.replace("\r\n", ""):
                problems.append(f"{where}: {op} mixed line endings into a CRLF file")
            if new.endswith("\n") != text.endswith("\n"):
                problems.append(f"{where}: {op} changed whether the file ends with a newline")
            parse_plan_text(new)
            done[op] += 1
            text = new
    assert not problems, "\n".join(problems[:20])
    # make sure the test exercised every kind of edit, so it can't pass by refusing everything
    assert all(done[op] >= 3 for op in ["move_step", "delete", "insert", "ease", "add", "move_session", "edit"]), done


def test_reordering_in_pretty_json_keeps_its_layout():
    # Regression: inline lists (all of JSON) were rejoined with ", ", folding pretty-printed steps onto one line.
    text = VARIANTS["json"]
    new, _, _ = pe.move_step_text(text, "2026-12-09-running", ["steps", 2], 0)
    assert len(new.splitlines()) == len(text.splitlines())
    assert sorted(new.splitlines()) == sorted(text.splitlines())  # same lines, only in another order
    assert pe.move_step_text(new, "2026-12-09-running", ["steps", 0], 2)[0] == text
