import pytest

from garmin_planner.plan import parse_distance, parse_duration, parse_pace, validate


def errors_for(text: str) -> list[str]:
    report = validate(text)
    return report.errors


def test_valid_plan(plan):
    assert plan.id == "test-plan"
    assert len(plan.sessions) == 4
    assert plan.end_date.isoformat() == "2026-12-09"


@pytest.mark.parametrize("text,expected", [
    ("15min", 900), ("90s", 90), ("1h", 3600), ("1h30min", 5400), ("4:30", 270), (45, 45), ("2.5min", 150),
])
def test_parse_duration(text, expected):
    assert parse_duration(text) == expected


def test_parse_distance_and_pace():
    assert parse_distance("1km") == 1000
    assert parse_distance("400m") == 400
    assert parse_distance("1.5km") == 1500
    assert parse_pace("4:05") == 245
    with pytest.raises(ValueError):
        parse_pace("4.05")


def test_tuesday_is_blocked(plan_text):
    bad = plan_text.replace("date: 2026-12-02", "date: 2026-12-01")  # a Tuesday
    errs = errors_for(bad)
    assert any("tuesday is blocked" in e for e in errs)


def test_running_step_without_target_rejected(plan_text):
    bad = plan_text.replace('- {type: warmup, duration: 15min, target: {pace: "5:30-5:50"}}',
                            "- {type: warmup, duration: 15min}")
    errs = errors_for(bad)
    assert any("needs an exact target" in e for e in errs)


def test_running_power_target_rejected(plan_text):
    bad = plan_text.replace('target: {pace: "4:15-4:20"}', 'target: {power: "250-260"}')
    assert any("running targets must be pace or heart rate" in e for e in errors_for(bad))


def test_cycling_needs_target(plan_text):
    bad = plan_text.replace('- {type: interval, duration: 90min, target: {power_pct_ftp: "65-75"}}',
                            "- {type: interval, duration: 90min}")
    assert any("cycling interval needs a target" in e for e in errors_for(bad))


def test_unknown_exercise_suggests(plan_text):
    bad = plan_text.replace("Barbell Bench Press", "Bench Pres")
    errs = errors_for(bad)
    assert any("unknown Garmin exercise" in e and "did you mean" in e for e in errs)


def test_bad_pace_string(plan_text):
    bad = plan_text.replace('"3:56-4:02"', '"fast"')
    assert any("bad pace range" in e or "bad pace" in e for e in errors_for(bad))


def test_two_targets_rejected(plan_text):
    bad = plan_text.replace('target: {pace: "4:15-4:20"}', 'target: {pace: "4:15-4:20", hr: "160-170"}')
    assert any("exactly one" in e for e in errors_for(bad))


def test_duplicate_session_key(plan_text):
    dup = plan_text + """
  - date: 2026-12-09
    sport: running
    title: Strides
    steps:
      - {type: interval, duration: 5min, target: {hr: "130-150"}}
"""
    assert any("duplicate session key" in e for e in errors_for(dup))


def test_unknown_field_rejected(plan_text):
    bad = plan_text.replace("title: Tempo", "title: Tempo\n    intensity: easy")
    assert errors_for(bad)


def test_bad_plan_id():
    errs = errors_for("version: 1\nid: Bad ID\nname: x\nstart_date: 2026-11-30\nsessions: []\n")
    assert any("id" in e for e in errs)


def test_end_condition_exclusive(plan_text):
    bad = plan_text.replace("{type: interval, distance: 1km,", "{type: interval, distance: 1km, duration: 4min,")
    assert any("exactly one of duration, distance or lap_button" in e for e in errors_for(bad))
