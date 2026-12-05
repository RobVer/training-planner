from garmin_planner.intervals import compare, merge_laps
from garmin_planner.plan import parse_plan_text

from conftest import BASE_PLAN


def lap(step, kind, dur, dist, hr=None, power=None):
    return {"wktStepIndex": step, "intensityType": kind, "duration": dur, "distance": dist, "averageHR": hr, "averagePower": power}


def five_by_1k():
    plan = parse_plan_text(BASE_PLAN)
    return plan, next(s for s in plan.sessions if s.title == "5x1km")


def test_merge_joins_auto_laps_of_one_step():
    g = merge_laps([lap(0, "WARMUP", 300, 1000, 130), lap(0, "WARMUP", 300, 900, 140), lap(1, "INTERVAL", 240, 1000, 170)])
    assert [x["intensity"] for x in g] == ["WARMUP", "INTERVAL"]
    assert g[0]["duration_s"] == 600 and g[0]["distance_m"] == 1900 and g[0]["hr"] == 135


def test_compare_pace_intervals():
    plan, s = five_by_1k()
    laps = [lap(0, "WARMUP", 900, 2700)]
    for secs in (238, 241, 245, 252, 230):  # 3:58 on, 4:01 on, 4:05 on (within 2 %), 4:12 slow, 3:50 fast
        laps += [lap(1, "INTERVAL", secs, 1000, 172), lap(2, "RECOVERY", 120, 300, 140)]
    laps.append(lap(3, "COOLDOWN", 600, 1700))
    r = compare(s, plan.athlete.ftp_w, laps)
    assert r["note"] is None
    assert [x["verdict"] for x in r["reps"]] == ["on", "on", "on", "slow", "fast"]
    assert r["reps"][0]["actual"] == "3:58 /km" and r["reps"][0]["target"].startswith("3:56-4:02")


def test_compare_unstructured_and_count_mismatch():
    plan, s = five_by_1k()
    assert "no workout steps" in compare(s, None, [lap(None, "ACTIVE", 3000, 10000)])["note"] or \
        compare(s, None, [lap(None, "ACTIVE", 3000, 10000)])["reps"]
    r = compare(s, None, [lap(1, "INTERVAL", 240, 1000), lap(2, "RECOVERY", 120, 300), lap(1, "INTERVAL", 240, 1000)])
    assert len(r["reps"]) == 2 and "5 intervals" in r["note"]
