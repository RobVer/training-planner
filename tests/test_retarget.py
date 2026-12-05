from datetime import date

import pytest
from conftest import BASE_PLAN

from garmin_planner.garmin_client import normalize_thresholds
from garmin_planner.plan import PlanError, parse_plan_text
from garmin_planner.retarget import retarget_text, scale_pace


def changed_lines(a, b):
    return [(x, y) for x, y in zip(a.splitlines(), b.splitlines()) if x != y]


def test_scale_pace_keeps_order_and_rounds():
    assert scale_pace("5:30-6:00", 1236 / 1200) == "5:40-6:11"
    assert scale_pace("3:56-4:02", 1.0) == "3:56-4:02"


def test_ftp_changes_only_the_athlete_value():
    new, r = retarget_text(BASE_PLAN, today=date(2026, 11, 30), ftp_w=285)
    assert changed_lines(BASE_PLAN, new) == [("  ftp_w: 295", "  ftp_w: 285")]
    s = r.summary()
    assert {g["old"] for g in s} == {"50-60% FTP: 148-177 W", "65-75% FTP: 192-221 W"}
    assert all(g["kind"] == "power" for g in s)


def test_paces_scale_from_today_and_remember_the_5k():
    new, r = retarget_text(BASE_PLAN, today=date(2026, 12, 3), pace_from="20:00", pace_to="20:36")
    plan = parse_plan_text(new)
    assert plan.athlete.run_5k == "20:36"
    old = parse_plan_text(BASE_PLAN)
    # 2 Dec is in the past: untouched. 9 Dec: its one pace target is scaled 3 %.
    assert plan.sessions[1].steps[0].target.pace == old.sessions[1].steps[0].target.pace == "5:30-5:50"
    assert plan.sessions[3].steps[1].target.pace == "4:23-4:28"
    assert plan.sessions[3].steps[0].target.hr == "130-150"  # heart rate untouched
    assert [(g["old"], g["new"]) for g in r.summary()] == [("4:15-4:20", "4:23-4:28")]
    assert "  run_5k: \"20:36\"" in new


def test_plan_without_athlete_section_gets_one():
    text = BASE_PLAN.replace("athlete:\n  ftp_w: 295\n  blocked_weekdays: [tuesday]\n", "")
    text = text.replace("power_pct_ftp", "power").replace('"50-60"', '"150-170"').replace('"65-75"', '"190-210"')
    new, _ = retarget_text(text, today=date(2026, 11, 30), ftp_w=285)
    assert parse_plan_text(new).athlete.ftp_w == 285


def test_nothing_to_change_and_bad_values():
    with pytest.raises(PlanError, match="nothing to change"):
        retarget_text(BASE_PLAN, today=date(2026, 11, 30), ftp_w=295)
    with pytest.raises(PlanError, match="between 10:00 and 60:00"):
        retarget_text(BASE_PLAN, today=date(2026, 11, 30), pace_from="20:00", pace_to="5:00")
    with pytest.raises(PlanError, match="which 5k time"):
        retarget_text(BASE_PLAN, today=date(2026, 11, 30), pace_to="20:36")


def test_normalize_garmin_thresholds():
    raw = {
        "get_cycling_ftp": {"functionalThresholdPower": 285, "calendarDate": "2025-05-10T22:17:35",
                            "isStale": True, "biometricSourceType": "MANUAL"},
        "get_lactate_threshold": {"speed_and_heart_rate": {"speed": 0.38055449, "heartRate": 175,
                                                           "calendarDate": "2026-10-20T09:36:53"}},
        "get_race_predictions": {"time5K": 1236, "calendarDate": "2026-11-27"},
        "get_heart_rate_zones": [{"sport": "DEFAULT", "maxHeartRateUsed": 194, "restingHeartRateUsed": 64,
                                  "trainingMethod": "HR_MAX"}],
        "get_user_profile": {"userData": {"vo2MaxRunning": 54.0}},
    }
    t = normalize_thresholds(raw)
    assert t["ftp_w"] == 285 and t["ftp_stale"] and t["ftp_date"] == "2025-05-10"
    assert t["lt_pace_s"] == 263 and t["lt_hr"] == 175 and t["race_5k_s"] == 1236
    assert (t["max_hr"], t["resting_hr"], t["vo2max_run"]) == (194, 64, 54)
    assert "hr_zones" not in t and "power_zones" not in t  # no zone floors in this response
    assert normalize_thresholds({}) == {}


def test_garmin_zone_ranges():
    raw = {
        "get_heart_rate_zones": [{"sport": "DEFAULT", "maxHeartRateUsed": 194, "zone1Floor": 105, "zone2Floor": 125,
                                  "zone3Floor": 166, "zone4Floor": 176, "zone5Floor": 190}],
        "get_power_zones": [
            {"sport": "RUNNING", "zone1Floor": 286.0, "zone2Floor": 352.0},
            {"sport": "CYCLING", "functionalThresholdPower": 285.0, "zone1Floor": 0.0, "zone2Floor": 157.0,
             "zone3Floor": 214.0, "zone4Floor": 257.0, "zone5Floor": 299.0, "zone6Floor": 342.0, "zone7Floor": 428.0}],
    }
    t = normalize_thresholds(raw)
    assert t["hr_zones"] == [[105, 124], [125, 165], [166, 175], [176, 189], [190, 194]]
    assert t["power_zones"] == [[0, 156], [157, 213], [214, 256], [257, 298], [299, 341], [342, 427], [428, None]]
