from conftest import BASE_PLAN

from garmin_planner.mapping import build_workout, plan_preview
from garmin_planner.plan import validate

SWIM = BASE_PLAN.replace("  blocked_weekdays: [tuesday]", '  blocked_weekdays: [tuesday]\n  swim_css: "1:40"') + """
  - date: 2026-12-05
    sport: swimming
    title: Swim CSS
    pool_length_m: 50
    steps:
      - {type: warmup, distance: 300m, stroke: free, target: {swim_intensity: easy}}
      - type: repeat
        count: 4
        steps:
          - {type: interval, distance: 100m, stroke: free, equipment: pull_buoy, target: {css_offset: -3}}
          - {type: rest, duration: 20s}
      - {type: cooldown, distance: 100m, stroke: any}
  - date: 2026-12-04
    sport: yoga
    title: Yoga flow
    steps:
      - {type: interval, duration: 30min}
  - date: 2026-12-03
    sport: hiit
    title: Circuit
    steps:
      - {type: exercise, exercise: Burpee, sets: 3, duration: 40s, rest: 20s}
"""


def plan_and_session(text, date_str, sport):
    r = validate(text)
    assert r.ok, r.errors
    return r.plan, next(s for s in r.plan.sessions if s.date.isoformat() == date_str and s.sport == sport)


def test_swim_workout_matches_garmin_format():
    plan, s = plan_and_session(SWIM, "2026-12-05", "swimming")
    w = build_workout(plan, s)
    assert w["sportType"] == {"sportTypeId": 4, "sportTypeKey": "swimming", "displayOrder": 4}
    assert w["poolLength"] == 50 and w["poolLengthUnit"]["unitKey"] == "meter"
    assert w["estimatedDistanceInMeters"] == 300 + 4 * 100 + 100
    warm, rep, cool = w["workoutSegments"][0]["workoutSteps"]
    # Swim intensity is a secondary target, like Garmin's own editor stores it.
    assert warm["targetType"]["workoutTargetTypeKey"] == "no.target"
    assert warm["secondaryTargetType"]["workoutTargetTypeKey"] == "swim.instruction"
    assert warm["secondaryTargetValueOne"] == 3.0  # easy
    assert warm["strokeType"]["strokeTypeKey"] == "free" and warm["equipmentType"]["equipmentTypeId"] == 0
    interval, rest = rep["workoutSteps"]
    assert interval["secondaryTargetType"]["workoutTargetTypeKey"] == "swim.css.offset"
    assert (interval["secondaryTargetValueOne"], interval["secondaryTargetValueTwo"]) == (-3.0, 0.0)
    assert interval["equipmentType"]["equipmentTypeKey"] == "pull_buoy"
    assert rest["endCondition"]["conditionTypeKey"] == "fixed.rest" and rest["endConditionValue"] == 20.0
    assert cool["strokeType"]["strokeTypeKey"] == "any_stroke"
    # Duration estimate uses the athlete's CSS (1:40/100m): 4 x 100m at 1:37 = 388 s, plus rests.
    assert 900 < w["estimatedDurationInSecs"] < 1300


def test_other_sports_map_to_garmin_types():
    plan, yoga = plan_and_session(SWIM, "2026-12-04", "yoga")
    assert build_workout(plan, yoga)["sportType"]["sportTypeKey"] == "yoga"
    plan, hiit = plan_and_session(SWIM, "2026-12-03", "hiit")
    w = build_workout(plan, hiit)
    assert w["sportType"]["sportTypeKey"] == "hiit"
    ex = w["workoutSegments"][0]["workoutSteps"][0]["workoutSteps"][0]
    assert ex["endCondition"]["conditionTypeKey"] == "time" and ex["category"]


def test_swim_rules():
    bad_target = SWIM.replace("target: {css_offset: -3}", 'target: {hr: "130-150"}')
    assert any("swimming targets must be swim_intensity or css_offset" in e for e in validate(bad_target).errors)
    bad_stroke = SWIM.replace("stroke: free, equipment", "stroke: doggy, equipment")
    assert any("stroke must be one of" in e for e in validate(bad_stroke).errors)
    run_stroke = SWIM.replace('{type: interval, duration: 20min, target: {pace: "4:15-4:20"}}',
                              '{type: interval, duration: 20min, stroke: free, target: {pace: "4:15-4:20"}}')
    assert any("only for swimming" in e for e in validate(run_stroke).errors)
    odd = validate(SWIM.replace("distance: 300m, stroke: free", "distance: 275m, stroke: free"))
    assert odd.ok and any("not a whole number of 50 m lengths" in w for w in odd.warnings)
    yoga_ex = SWIM.replace("- {type: interval, duration: 30min}", "- {type: exercise, exercise: Plank, sets: 1, duration: 30s}")
    assert any("'exercise' steps are only allowed in" in e for e in validate(yoga_ex).errors)


def test_preview_shows_swim_details():
    text = plan_preview(validate(SWIM).plan)
    assert "Pool 50 m, total 800m" in text
    assert "Interval 100m free, pull buoy @ CSS -3 s/100m" in text
    assert "Warmup 300m free @ easy" in text


def test_activity_summary_for_activities_tab():
    from garmin_planner.garmin_client import summarize_activity

    run = summarize_activity({"startTimeLocal": "2026-11-27 07:02:00", "activityType": {"typeKey": "trail_running"},
                              "activityName": "Trail", "distance": 10000.0, "duration": 3000.0, "averageHR": 150.0})
    assert run["sport"] == "running" and run["pace_s_per_km"] == 300.0 and run["avg_pace_per_km"] == "5:00"
    assert run["type_label"] == "Trail running" and run["distance_m"] == 10000 and run["duration_s"] == 3000
    swim = summarize_activity({"activityType": {"typeKey": "lap_swimming"}, "distance": 1500.0, "duration": 1800.0})
    assert swim["sport"] == "swimming" and swim["pace_s_per_100m"] == 120.0 and "pace_s_per_km" not in swim
    ride = summarize_activity({"activityType": {"typeKey": "virtual_ride"}, "distance": 30000.0, "duration": 3600.0, "avgPower": 210.4})
    assert ride["sport"] == "cycling" and ride["speed_kmh"] == 30.0 and ride["avg_power_w"] == 210.4
    walk = summarize_activity({"activityType": {"typeKey": "walking"}, "duration": 600.0})
    assert walk["sport"] == "other" and "distance_km" not in walk
