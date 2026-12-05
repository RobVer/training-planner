"""RPE (effort 1-10) on strength exercises: stored in the plan, shown on the watch with the exercise."""

import pytest
from conftest import BASE_PLAN

from garmin_planner.mapping import build_workout
from garmin_planner.plan import PlanError, parse_plan_text
from garmin_planner.plan_edit import edit_session_text, session_fields

GYM = "2026-11-30-strength"
BENCH = "      - {type: exercise, exercise: Barbell Bench Press, sets: 4, reps: 5, rest: 3min, weight_kg: 80}"


def bench_step(plan):
    w = build_workout(plan, plan.sessions[0], with_marker=False)
    return w["workoutSegments"][0]["workoutSteps"][1]


def test_rpe_goes_to_the_watch_with_the_note():
    text = BASE_PLAN.replace(BENCH, BENCH[:-1] + ', rpe: "7-8", note: "pause on the chest"}')
    plan = parse_plan_text(text)
    assert plan.sessions[0].steps[1].rpe_text == "RPE 7-8"
    assert bench_step(plan)["workoutSteps"][0]["description"] == "RPE 7-8 · pause on the chest"


@pytest.mark.parametrize("bad", ["11", "0", "8-7", "hard", "6-7-8"])
def test_rpe_must_be_1_to_10(bad):
    with pytest.raises(PlanError):
        parse_plan_text(BASE_PLAN.replace(BENCH, BENCH[:-1] + f', rpe: "{bad}"}}'))


def test_set_change_and_clear_rpe_in_the_editor():
    plan = parse_plan_text(BASE_PLAN)
    paths = [x["path"] for row in session_fields(plan, GYM)["steps"] for x in row["fields"]]
    assert ["steps", 1, "rpe"] in paths
    new, plan, _ = edit_session_text(BASE_PLAN, GYM, [{"path": ["steps", 1, "rpe"], "value": "8"}])
    assert BENCH[:-1] + ", rpe: 8}" in new and plan.sessions[0].steps[1].rpe == 8
    new, plan, _ = edit_session_text(new, GYM, [{"path": ["steps", 1, "rpe"], "value": "7-8"}])
    assert "rpe: 7-8}" in new and plan.sessions[0].steps[1].rpe == "7-8"  # keeps the unquoted style
    new, plan, _ = edit_session_text(new, GYM, [{"path": ["steps", 1, "rpe"], "value": ""}])
    assert new == BASE_PLAN and plan.sessions[0].steps[1].rpe is None
    with pytest.raises(PlanError):
        edit_session_text(BASE_PLAN, GYM, [{"path": ["steps", 1, "rpe"], "value": "12"}])


def test_switch_load_between_kg_and_rpe():
    new, plan, _ = edit_session_text(BASE_PLAN, GYM, [{"path": ["steps", 1, "weight_kg"], "value": ""},
                                                     {"path": ["steps", 1, "rpe"], "value": "8"}])
    step = plan.sessions[0].steps[1]
    assert (step.weight_kg, step.rpe) == (None, 8)
    assert "      - {type: exercise, exercise: Barbell Bench Press, sets: 4, reps: 5, rest: 3min, rpe: 8}" in new
    back, plan, _ = edit_session_text(new, GYM, [{"path": ["steps", 1, "rpe"], "value": ""},
                                                {"path": ["steps", 1, "weight_kg"], "value": "82.5"}])
    step = plan.sessions[0].steps[1]
    assert (step.weight_kg, step.rpe) == (82.5, None) and "weight_kg: 82.5}" in back
    # an exercise without any load can get one
    plank = session_fields(parse_plan_text(BASE_PLAN), GYM)["steps"][1]["fields"]
    assert {x["kind"] for x in plank} >= {"weight_kg", "rpe"}
