from datetime import date

import pytest
from fakes import FakeGarmin

from garmin_planner import service
from garmin_planner.plan import validate

TODAY = date(2026, 11, 30)


def apply(plan, g, today=TODAY, horizon=7):
    dry = service.apply_plan(plan, g, horizon_days=horizon, today=today)
    if "nothing to change" in dry:
        return dry
    code = dry.split('confirmation_code="')[1].split('"')[0]
    return service.apply_plan(plan, g, horizon_days=horizon, today=today, confirm=True, confirmation_code=code)


def test_dry_run_writes_nothing(plan):
    g = FakeGarmin()
    out = service.apply_plan(plan, g, horizon_days=7, today=TODAY)
    assert out.startswith("DRY RUN")
    assert "create 3" in out  # 30 Nov, 2 Dec, 6 Dec; 9 Dec is outside the window
    assert "5x1km" in out and "Repeat 5x" in out
    assert g.workouts == {} and "create" not in g.calls


def test_confirm_requires_matching_code(plan):
    g = FakeGarmin()
    with pytest.raises(service.ConfirmationError):
        service.apply_plan(plan, g, horizon_days=7, today=TODAY, confirm=True, confirmation_code="nope")
    assert g.workouts == {}


def test_apply_only_schedules_rolling_window(plan):
    g = FakeGarmin()
    out = apply(plan, g)
    assert out.startswith("APPLIED")
    dates = sorted(d for _, d in g.schedule.values())
    assert dates == ["2026-11-30", "2026-12-02", "2026-12-06"]


def test_rerun_is_idempotent(plan):
    g = FakeGarmin()
    apply(plan, g)
    before = (dict(g.workouts), dict(g.schedule))
    out = service.apply_plan(plan, g, horizon_days=7, today=TODAY)
    assert "nothing to change" in out
    assert (g.workouts, g.schedule) == before


def test_window_rolls_forward(plan):
    g = FakeGarmin()
    apply(plan, g)
    apply(plan, g, today=date(2026, 12, 4))  # window 4..10 Dec now includes 9 Dec
    assert g.names_on("2026-12-09") == ["[plan:test-plan] Tempo"]
    # Past workouts are left alone.
    assert g.names_on("2026-11-30") == ["[plan:test-plan] Bench day"]


def test_changed_session_is_replaced_not_duplicated(plan_text):
    g = FakeGarmin()
    p1 = validate(plan_text).plan
    apply(p1, g)
    p2 = validate(plan_text.replace("count: 5", "count: 6")).plan
    dry = service.apply_plan(p2, g, horizon_days=7, today=TODAY)
    assert "session content changed" in dry and "create 1, remove 1" in dry
    apply(p2, g)
    assert g.names_on("2026-12-02") == ["[plan:test-plan] 5x1km"]
    wid = next(w for w, d in g.schedule.values() if d == "2026-12-02")
    assert g.workouts[wid]["workoutSegments"][0]["workoutSteps"][1]["numberOfIterations"] == 6


def test_several_changes_in_a_week_spanning_two_months(plan_text):
    # Garmin lists 1-6 Dec in both the November and December answers; each changed workout must be
    # removed once, and every new version created.
    g = FakeGarmin()
    p1 = validate(plan_text).plan
    apply(p1, g)
    g.month_grid = True
    p2 = validate(plan_text.replace("count: 5", "count: 6").replace("title: Z2 ride", "title: Z2 ride v2")).plan
    out = apply(p2, g)
    assert "ERRORS" not in out, out
    assert g.calls.count("unschedule") == 2
    assert g.names_on("2026-12-02") == ["[plan:test-plan] 5x1km"]
    assert g.names_on("2026-12-06") == ["[plan:test-plan] Z2 ride v2"]
    assert "nothing to change" in service.apply_plan(p2, g, horizon_days=7, today=TODAY)


def test_moved_and_removed_sessions(plan_text):
    g = FakeGarmin()
    apply(validate(plan_text).plan, g)
    moved = plan_text.replace("date: 2026-12-02", "date: 2026-12-03")  # moves 5x1km (key changes too)
    dry = service.apply_plan(validate(moved).plan, g, horizon_days=7, today=TODAY)
    assert "no longer in the plan" in dry
    apply(validate(moved).plan, g)
    assert g.names_on("2026-12-02") == []
    assert g.names_on("2026-12-03") == ["[plan:test-plan] 5x1km"]


def test_manual_workouts_are_never_touched(plan):
    g = FakeGarmin()
    sid = g.add_manual("My own long run", "2026-12-02")
    g.add_manual("[plan:other-plan] Something", "2026-12-03")
    out = service.apply_plan(plan, g, horizon_days=7, today=TODAY)
    assert "My own long run" in out and "never touched" in out
    apply(plan, g)
    assert sid in g.schedule
    assert "[plan:other-plan] Something" in g.names_on("2026-12-03")


def test_schedule_failure_rolls_back_and_reports(plan):
    g = FakeGarmin(max_scheduled=1)
    out = apply(plan, g)
    assert "ERRORS" in out and "calendar or watch is full" in out
    assert len(g.schedule) == 1
    assert len(g.workouts) == 1  # the failed template was deleted again


def test_clear_plan_dry_run_then_confirm(plan):
    g = FakeGarmin()
    g.add_manual("My own long run", "2026-12-02")
    apply(plan, g)
    dry = service.clear_plan("test-plan", g, today=TODAY)
    assert dry.startswith("DRY RUN") and "5x1km" in dry and "My own long run" not in dry
    assert len(g.schedule) == 4
    code = dry.split('confirmation_code="')[1].split('"')[0]
    service.clear_plan("test-plan", g, today=TODAY, confirm=True, confirmation_code=code)
    assert [g.workouts[w]["workoutName"] for w, _ in g.schedule.values()] == ["My own long run"]


def test_delete_scheduled_refuses_manual(plan):
    g = FakeGarmin()
    sid = g.add_manual("My own long run", "2026-12-02")
    out = service.delete_scheduled(sid, g, around=TODAY, confirm=True, confirmation_code="x")
    assert "Only workouts tagged" in out and sid in g.schedule
