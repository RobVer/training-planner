"""Targets relative to the athlete's thresholds: % of threshold pace, pace zones, % of threshold heart rate."""

import pytest
from conftest import BASE_PLAN

from garmin_planner.plan import Athlete, PlanError, Target, parse_plan_text, validate
from garmin_planner.plan_edit import edit_session_text, session_fields

ATHLETE = Athlete(ftp_w=295, threshold_pace="4:10", threshold_hr=170)
WITH_THRESHOLDS = BASE_PLAN.replace("  ftp_w: 295\n", "  ftp_w: 295\n  threshold_pace: \"4:10\"\n  threshold_hr: 170\n")
RUN = "2026-12-02-running"


def pace_s(mps):
    return round(1000 / mps)


def test_pct_of_threshold_pace():
    t = Target(pace_pct_threshold="100-105").resolve(ATHLETE)
    assert t.kind == "pace"
    assert (pace_s(t.high), pace_s(t.low)) == (238, 250)  # 105% speed = 3:58 /km, 100% = 4:10 /km
    assert "3:58-4:10 /km (100-105% threshold)" == t.label


def test_pace_zone_and_hr_pct():
    z4 = Target(pace_zone=4).resolve(ATHLETE)  # Threshold zone: 95-101 % of threshold speed
    assert (pace_s(z4.high), pace_s(z4.low)) == (248, 263) and "zone 4 Threshold" in z4.label
    hr = Target(hr_pct_threshold="90-95").resolve(ATHLETE)
    assert (hr.kind, hr.low, hr.high) == ("hr", 153, 162)


def test_relative_targets_need_their_threshold():
    with pytest.raises(ValueError, match="threshold_pace"):
        Target(pace_zone=2).resolve(Athlete())
    with pytest.raises(ValueError, match="threshold_hr"):
        Target(hr_pct_threshold="90-95").resolve(Athlete(ftp_w=250))
    plan = parse_plan_text(BASE_PLAN.replace('target: {pace: "3:56-4:02"}', "target: {pace_zone: 5}"))
    assert any("threshold_pace" in e for e in validate(plan).errors)


def test_still_accepts_plain_ftp():
    assert Target(power_pct_ftp="90-100").resolve(300).low == 270


def test_pace_targets_are_not_for_rides():
    plan = parse_plan_text(WITH_THRESHOLDS.replace('target: {power_pct_ftp: "65-75"}', "target: {pace_zone: 2}"))
    assert any("cycling targets must be" in e for e in validate(plan).errors)


def test_switch_how_a_target_is_set():
    plan = parse_plan_text(WITH_THRESHOLDS)
    f = session_fields(plan, RUN)
    assert f["athlete"] == {"ftp_w": 295, "threshold_pace_s": 250, "threshold_hr": 170}
    new, plan, _ = edit_session_text(WITH_THRESHOLDS, RUN, [
        {"path": ["steps", 1, "steps", 0, "target"], "value": {"pace_pct_threshold": "104-106"}}])
    assert 'target: {pace_pct_threshold: "104-106"}' in new
    assert plan.sessions[1].steps[1].steps[0].target.pace is None
    new, plan, _ = edit_session_text(new, RUN, [
        {"path": ["steps", 1, "steps", 0, "target"], "value": '{"pace_zone": "5"}'}])  # JSON text and a string number
    assert "target: {pace_zone: 5}" in new and plan.sessions[1].steps[1].steps[0].target.pace_zone == 5


def test_switch_rejects_what_the_sport_cannot_use():
    with pytest.raises(PlanError):
        edit_session_text(WITH_THRESHOLDS, "2026-12-06-cycling", [
            {"path": ["steps", 1, "target"], "value": {"pace_zone": 2}}])
    with pytest.raises(PlanError, match="one way"):
        edit_session_text(WITH_THRESHOLDS, RUN, [
            {"path": ["steps", 0, "target"], "value": {"pace": "5:00-5:30", "hr_zone": 2}}])


def test_profile_has_the_easy_and_hard_end_of_each_target():
    from garmin_planner.export import plan_data

    run = next(s for s in plan_data(parse_plan_text(WITH_THRESHOLDS))["sessions"] if s["key"] == RUN)
    warm, work = run["profile"][0], run["profile"][1]
    assert warm["lo"] < warm["hi"] and work["lo"] < work["hi"]          # pace ranges
    assert warm["lo"] <= warm["lvl"] <= warm["hi"]
    assert work["hi"] > warm["hi"]                                       # intervals are harder than the warm-up


def test_garmin_gets_absolute_numbers():
    from garmin_planner.mapping import build_workout

    text = WITH_THRESHOLDS.replace('target: {pace: "3:56-4:02"}', 'target: {pace_pct_threshold: "100-105"}')
    plan = parse_plan_text(text)
    w = build_workout(plan, plan.sessions[1], with_marker=False)
    steps = w["workoutSegments"][0]["workoutSteps"][1]["workoutSteps"]
    work = steps[0]
    assert work["targetType"]["workoutTargetTypeKey"] == "pace.zone"
    assert round(work["targetValueOne"], 2) == round(1000 / 250, 2) and round(work["targetValueTwo"], 2) == round(1000 / 238.095, 2)
