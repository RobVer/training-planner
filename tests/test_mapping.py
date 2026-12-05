from garmin_planner.mapping import build_workout, content_hash, parse_marker, plan_preview


def session(plan, date_str):
    return next(s for s in plan.sessions if s.date.isoformat() == date_str)


def all_steps(steps):
    for st in steps:
        yield st
        yield from all_steps(st.get("workoutSteps", []))


def test_running_workout_structure(plan):
    w = build_workout(plan, session(plan, "2026-12-02"))
    assert w["workoutName"] == "[plan:test-plan] 5x1km"
    assert w["sportType"]["sportTypeKey"] == "running"
    steps = w["workoutSegments"][0]["workoutSteps"]
    assert [s["stepType"]["stepTypeKey"] for s in steps] == ["warmup", "repeat", "cooldown"]

    repeat = steps[1]
    assert repeat["type"] == "RepeatGroupDTO"
    assert repeat["numberOfIterations"] == 5
    assert repeat["endCondition"]["conditionTypeKey"] == "iterations"

    interval, recovery = repeat["workoutSteps"]
    assert interval["endCondition"]["conditionTypeKey"] == "distance"
    assert interval["endConditionValue"] == 1000.0
    # Pace: m/s, slower pace is targetValueOne.
    assert interval["targetType"]["workoutTargetTypeKey"] == "pace.zone"
    assert abs(interval["targetValueOne"] - 1000 / 242) < 1e-3  # 4:02/km
    assert abs(interval["targetValueTwo"] - 1000 / 236) < 1e-3  # 3:56/km
    assert interval["targetValueOne"] < interval["targetValueTwo"]
    # HR range in bpm.
    assert recovery["targetType"]["workoutTargetTypeKey"] == "heart.rate.zone"
    assert (recovery["targetValueOne"], recovery["targetValueTwo"]) == (120, 150)
    assert "zoneNumber" not in recovery


def test_step_order_unique_and_sequential(plan):
    for s in plan.sessions:
        w = build_workout(plan, s)
        orders = [st["stepOrder"] for st in all_steps(w["workoutSegments"][0]["workoutSteps"])]
        assert orders == list(range(1, len(orders) + 1))


def test_power_pct_ftp_converted_to_watts(plan):
    w = build_workout(plan, session(plan, "2026-12-06"))
    warm, main, cool = w["workoutSegments"][0]["workoutSteps"]
    assert main["targetType"]["workoutTargetTypeKey"] == "power.zone"
    assert (main["targetValueOne"], main["targetValueTwo"]) == (round(295 * 0.65), round(295 * 0.75))
    assert (cool["targetValueOne"], cool["targetValueTwo"]) == (120, 150)
    assert w["estimatedDurationInSecs"] == (10 + 90 + 5) * 60


def test_strength_set_mapping(plan):
    w = build_workout(plan, session(plan, "2026-11-30"))
    assert w["sportType"]["sportTypeKey"] == "strength_training"
    warm, block = w["workoutSegments"][0]["workoutSteps"]
    assert warm["targetType"]["workoutTargetTypeKey"] == "no.target"
    assert block["numberOfIterations"] == 4
    ex, rest = block["workoutSteps"]
    assert (ex["category"], ex["exerciseName"]) == ("BENCH_PRESS", "BARBELL_BENCH_PRESS")
    assert ex["endCondition"]["conditionTypeKey"] == "reps" and ex["endConditionValue"] == 5.0
    assert ex["weightValue"] == 80000.0 and ex["weightUnit"]["unitKey"] == "kilogram"
    assert rest["stepType"]["stepTypeKey"] == "rest" and rest["endConditionValue"] == 180.0


def test_marker_roundtrip_and_hash_stability(plan):
    s = session(plan, "2026-12-09")
    w = build_workout(plan, s)
    meta = parse_marker(w["description"])
    assert meta == {"plan": "test-plan", "session": "2026-12-09-running", "hash": content_hash(plan, s)}
    assert content_hash(plan, s) == content_hash(plan, s)


def test_hash_changes_when_content_changes(plan):
    s = session(plan, "2026-12-09")
    before = content_hash(plan, s)
    s.steps[1].duration = "25min"
    assert content_hash(plan, s) != before


def test_preview_lists_every_session_and_target(plan):
    text = plan_preview(plan)
    for s in plan.sessions:
        assert str(s.date) in text
    assert "Repeat 5x" in text
    assert "3:56-4:02 /km" in text
    assert "192-221 W (65-75% FTP)" in text
    assert "Barbell Bench Press: 4 x 5 reps @ 80 kg, rest 3:00" in text
