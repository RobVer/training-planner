"""Adding a new workout from the calendar's +: a starter workout in date order, in the file's own layout."""

import json
from datetime import date

import pytest
from conftest import BASE_PLAN

from garmin_planner.plan import PlanError, parse_plan_text, validate
from garmin_planner.plan_edit import add_session_text

COMMENTED = BASE_PLAN.replace("  - date: 2026-12-06\n", "  # long ride\n  - date: 2026-12-06\n")


def test_run_goes_in_date_order_with_targets_from_the_plan():
    new, plan, key = add_session_text(COMMENTED, date(2026, 12, 4), "running", "Easy run")
    assert key == "2026-12-04-running"
    assert [s.date.isoformat() for s in plan.sessions] == ["2026-11-30", "2026-12-02", "2026-12-04", "2026-12-06", "2026-12-09"]
    s = plan.sessions[2]
    assert [st.type for st in s.steps] == ["warmup", "interval", "cooldown"]
    assert s.steps[0].target.pace == "5:30-5:50"  # copied from the plan's runs
    assert validate(plan).ok
    # added as its own block, just above the comment that belongs to the next workout
    assert "    title: Easy run\n    steps:\n      - {type: warmup" in new
    assert new.index("title: Easy run") < new.index("# long ride") < new.index("date: 2026-12-06")


def test_gym_and_last_and_second_same_day():
    new, plan, key = add_session_text(BASE_PLAN, date(2026, 12, 20), "strength", "Legs: squats")
    assert plan.sessions[-1].title == "Legs: squats" and [st.type for st in plan.sessions[-1].steps] == ["warmup"]
    assert 'title: "Legs: squats"' in new  # quoted where YAML needs it
    new, plan, key = add_session_text(BASE_PLAN, date(2026, 12, 2), "running", "Strides")
    assert key == "2026-12-02-running-2" and validate(plan).ok


def test_rules():
    with pytest.raises(PlanError, match="title"):
        add_session_text(BASE_PLAN, date(2026, 12, 4), "running", "  ")
    with pytest.raises(PlanError):  # Tuesday is kept free in the test plan
        add_session_text(BASE_PLAN, date(2026, 12, 1), "running", "Run")
    with pytest.raises(PlanError, match="unknown sport"):
        add_session_text(BASE_PLAN, date(2026, 12, 4), "curling", "Stones")


def test_reorder_workouts_within_a_day():
    from garmin_planner.export import plan_data
    from garmin_planner.plan_edit import reorder_session_text

    text, _, gym = add_session_text(COMMENTED, date(2026, 12, 6), "strength", "Core")  # ride first, then gym
    order = lambda t: [s["title"] for s in plan_data(parse_plan_text(t))["sessions"] if s["date"] == "2026-12-06"]  # noqa: E731
    assert order(text) == ["Z2 ride", "Core"]
    new, plan = reorder_session_text(text, gym, "2026-12-06-cycling")  # gym before the ride
    assert order(new) == ["Core", "Z2 ride"]
    assert new.index("title: Core") < new.index("# long ride") < new.index("title: Z2 ride")  # the comment stays with the ride
    back, _ = reorder_session_text(new, gym, None)  # last of the day again
    assert order(back) == ["Z2 ride", "Core"]
    with pytest.raises(PlanError, match="same day"):
        reorder_session_text(text, gym, "2026-12-02-running")


def test_json_plan():
    text = json.dumps(parse_plan_text(BASE_PLAN).model_dump(mode="json", exclude_none=True), indent=2)
    new, plan, key = add_session_text(text, date(2026, 12, 4), "cycling", "Spin")
    assert [s["title"] for s in json.loads(new)["sessions"]][2] == "Spin"
