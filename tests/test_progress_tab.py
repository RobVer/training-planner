"""The Progress tab: fitness / fatigue / form (fitness.py) and strength per lift (strength.py), plus their endpoints."""

from datetime import date, timedelta

import pytest
from conftest import BASE_PLAN
from fakes import FakeGarmin
from test_webapp import req

from garmin_planner import fitness as fz
from garmin_planner.config import Settings
from garmin_planner.plan import validate
from garmin_planner.strength import lifts, logged_points, main_lifts, planned_points
from garmin_planner.webapp import PlannerApp

TODAY = date(2026, 12, 3)
THRESH = {"ftp_w": 295, "lt_pace_s": 240, "lt_hr": 175}


def plan_of(text=BASE_PLAN):
    r = validate(text)
    assert r.ok, r.errors
    return r.plan


def run(day: date, minutes: float, pace_s: float, load: float, **extra) -> dict:
    return {"date": f"{day.isoformat()} 07:00", "sport": "running", "duration_s": minutes * 60,
            "pace_s_per_km": pace_s, "training_load": load, **extra}


def ride(day: date, minutes: float, watts: float, load: float) -> dict:
    return {"date": f"{day.isoformat()} 18:00", "sport": "cycling", "duration_s": minutes * 60,
            "norm_power_w": watts, "training_load": load}


def history(days=180, load_per_hour=150.0):
    """A run every other day and a ride every fourth, loads following the same formula with a known scale."""
    out = []
    ref = fz.Ref(ftp_w=295, threshold_speed=1000 / 240, threshold_hr=175)
    for i in range(1, days):
        d = TODAY - timedelta(days=i)
        if i % 2 == 0:
            a = run(d, 50, 300, 0)
            a["training_load"] = 2.5 * fz._raw(a["duration_s"], fz.activity_intensity(a, ref)[0])
            out.append(a)
        if i % 4 == 1:
            a = ride(d, 60, 200, 0)
            a["training_load"] = 1.5 * fz._raw(a["duration_s"], fz.activity_intensity(a, ref)[0])
            out.append(a)
    return out


# ---------------------------------------------------------------------------- fitness


def test_calibration_recovers_the_scale_per_sport():
    ref = fz.reference(plan_of(), THRESH)
    scale = fz.calibrate(history(), ref)
    assert scale[("running", "pace")][0] == pytest.approx(2.5) and scale[("cycling", "power")][0] == pytest.approx(1.5)
    assert scale[("running", "any")][1] >= 80


def test_calibration_needs_enough_activities_and_skips_short_ones():
    ref = fz.reference(plan_of(), THRESH)
    few = [run(TODAY - timedelta(days=i), 40, 300, 80) for i in range(1, fz.MIN_CALIBRATION)]
    assert fz.calibrate(few, ref) == {}
    short = [run(TODAY - timedelta(days=i), 5, 300, 80) for i in range(1, 10)]
    assert fz.calibrate(short, ref) == {}


def test_plan_thresholds_win_over_garmins():
    p = plan_of(BASE_PLAN.replace("  ftp_w: 295", "  ftp_w: 300\n  threshold_pace: \"4:10\"\n  threshold_hr: 170"))
    ref = fz.reference(p, THRESH)
    assert (ref.ftp_w, round(1000 / ref.threshold_speed), ref.threshold_hr) == (300, 250, 170)
    assert fz.reference(plan_of(), THRESH).threshold_hr == 175  # not in the plan: Garmin's


def test_planned_load_follows_intensity_and_repeats():
    p = plan_of()
    ref = fz.reference(p, THRESH)
    scale = {("running", "pace"): (2.0, 10), ("running", "any"): (2.0, 10), ("running", "hr"): (2.0, 10),
             ("cycling", "power"): (1.0, 10), ("cycling", "any"): (1.0, 10)}
    by = {s.title: s for s in p.sessions}
    intervals = fz.planned_load(p, by["5x1km"], ref, scale)
    tempo = fz.planned_load(p, by["Tempo"], ref, scale)
    ride_ = fz.planned_load(p, by["Z2 ride"], ref, scale)
    assert intervals > tempo > 0 and ride_ > 0
    # 90 min at 70% FTP alone: 1.5 h x 100 x 0.7^3, x the cycling scale of 1
    assert ride_ > 1.5 * 100 * 0.7 ** 3
    # one more repeat adds exactly one interval + recovery
    more = plan_of(BASE_PLAN.replace("count: 5", "count: 6"))
    extra = fz.planned_load(more, {s.title: s for s in more.sessions}["5x1km"], ref, scale) - intervals
    one = (2.0 * fz._raw(1000 / ((1000 / 236 + 1000 / 242) / 2), (1000 / 239) / (1000 / 240) * 1.0)
           + 2.0 * fz._raw(120, 135 / 175))
    assert extra == pytest.approx(one, rel=0.02)
    # a sport without history is left out, not guessed
    assert fz.planned_load(p, by["Bench day"], ref, scale) is None


def test_series_shape_and_steady_state():
    p = plan_of()
    acts = history()
    r = fz.fitness_series(p, acts, TODAY, THRESH)
    days = r["days"]
    assert days[0]["date"] == (TODAY - timedelta(days=fz.SHOW_PAST_DAYS)).isoformat()
    assert days[-1]["date"] == max(p.end_date, TODAY + timedelta(days=fz.SHOW_AHEAD_DAYS)).isoformat()
    assert r["left_out"] == []  # the only gym session is in the past
    assert {s["key"] for s in r["sessions"]} == {"2026-12-06-cycling", "2026-12-09-running"}
    later = fz.fitness_series(plan_of(BASE_PLAN.replace("- date: 2026-11-30", "- date: 2026-12-07")), acts, TODAY, THRESH)
    assert later["left_out"] == ["strength"]  # no gym load in the history to scale it by
    t = next(d for d in days if d["date"] == TODAY.isoformat())
    # steady training: fitness ~ fatigue ~ the weekly load, so form ~ 0 (the last 7 days may be a bit uneven)
    week = sum(a["training_load"] for a in acts if a["date"][:10] >= (TODAY - timedelta(days=28)).isoformat()) / 4
    assert t["fitness"] == pytest.approx(week, rel=0.1) and abs(t["form"]) < 0.25 * week
    # after the last planned workout, fatigue falls faster than fitness: form rises
    assert days[-1]["form"] > min(d["form"] for d in days if d["date"] > TODAY.isoformat())


def test_series_counts_a_done_workout_today_once():
    p = plan_of(BASE_PLAN.replace("date: 2026-12-02\n    sport: running", "date: 2026-12-03\n    sport: running"))
    acts = history() + [run(TODAY, 45, 250, 120)]
    r = fz.fitness_series(p, acts, TODAY, THRESH)
    t = next(d for d in r["days"] if d["date"] == TODAY.isoformat())
    assert t["done"] == 120 and t["planned"] == 0
    assert "2026-12-03-running" not in {s["key"] for s in r["sessions"]}


# ---------------------------------------------------------------------------- strength


def test_planned_points_count_sets_and_estimate_one_rep_max():
    p = plan_of()
    pts = planned_points(p, "test.yaml")
    assert len(pts) == 1
    b = pts[0]
    assert (b["lift"], b["date"], b["source"], len(b["sets"]), b["top_kg"], b["top_reps"]) == (
        "Barbell Bench Press", "2026-11-30", "planned", 4, 80, 5)
    assert b["e1rm"] == pytest.approx(80 * (1 + 5 / 30), abs=0.05)
    assert planned_points(p, "x", before=date(2026, 11, 30)) == []


def test_logged_sets_replace_planned_ones_that_day():
    p = plan_of()
    sets = [
        {"setType": "ACTIVE", "repetitionCount": 5, "weight": 82500.0,
         "exercises": [{"category": "BENCH_PRESS", "name": "BARBELL_BENCH_PRESS", "probability": 97.0}]},
        {"setType": "REST", "repetitionCount": None, "weight": None, "exercises": []},
        {"setType": "ACTIVE", "repetitionCount": 8, "weight": None,
         "exercises": [{"category": "PULL_UP", "name": "PULL_UP", "probability": 90.0}]},
        {"setType": "ACTIVE", "repetitionCount": 10, "weight": 20000.0,
         "exercises": [{"category": "UNKNOWN_THING", "name": None, "probability": 50.0}]},
    ]
    logged = logged_points({"id": 7, "date": "2026-11-30 18:00", "name": "Gym"}, sets)
    by = {x["lift"]: x for x in logged}
    assert by["Barbell Bench Press"]["top_kg"] == 82.5 and by["Pull-up"]["top_kg"] is None
    assert "Unknown thing" in by
    out = {x["lift"]: x for x in lifts(planned_points(p, "test.yaml"), logged)}
    bench = out["Barbell Bench Press"]
    assert [pt["source"] for pt in bench["points"]] == ["logged"] and bench["unit"] == "kg" and bench["logged"] == 1
    assert out["Pull-up"]["unit"] == "reps"


def test_main_lifts_list_every_variant_with_sessions_in_order_of_preference():
    def lift(name, kg):
        return {"lift": name, "unit": "kg", "logged": 0,
                "points": [{"date": "2026-12-01", "top_kg": kg, "top_reps": 5, "e1rm": kg * 7 / 6}]}
    got = main_lifts([lift("Romanian Deadlift", 100), lift("Barbell Bench Press", 80), lift("Barbell Row", 70),
                      lift("Trap-bar Deadlift", 150), lift("Barbell Front Squat", 90)])
    assert [(x["slot"], [v["lift"] for v in x["variants"]]) for x in got] == [
        ("Squat", ["Barbell Front Squat"]), ("Bench press", ["Barbell Bench Press"]),
        ("Deadlift", ["Trap-bar Deadlift", "Romanian Deadlift"])]
    assert main_lifts([])[0] == {"slot": "Squat", "variants": []}


# ---------------------------------------------------------------------------- endpoints


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr("garmin_planner.service.today_in", lambda tz: TODAY)
    plans = tmp_path / "plans"
    plans.mkdir()
    (plans / "test.yaml").write_text(BASE_PLAN, encoding="utf-8")
    # an earlier block: its gym sessions count as history; a parallel plan from the same period doesn't
    early = (BASE_PLAN.replace("id: test-plan", "id: early").replace("start_date: 2026-11-30", "start_date: 2026-10-05")
             .replace("date: 2026-11-30", "date: 2026-10-05").replace("weight_kg: 80", "weight_kg: 70"))
    (plans / "early.yaml").write_text(early, encoding="utf-8")
    (plans / "same.yaml").write_text(BASE_PLAN.replace("id: test-plan", "id: same").replace("weight_kg: 80", "weight_kg: 99"),
                                     encoding="utf-8")
    fake = FakeGarmin()
    fake.threshold_values = dict(fake.threshold_values, lt_pace_s=240)
    raw = []
    for a in history():
        raw.append({"activityId": len(raw) + 1, "startTimeLocal": a["date"] + ":00",
                    "activityType": {"typeKey": a["sport"]}, "duration": a["duration_s"],
                    "distance": a["duration_s"] / a["pace_s_per_km"] * 1000 if "pace_s_per_km" in a else 30000.0,
                    "normPower": a.get("norm_power_w"), "activityTrainingLoad": a["training_load"]})
    raw.append({"activityId": 999, "startTimeLocal": "2026-11-23 18:00:00", "activityType": {"typeKey": "strength_training"},
                "duration": 3600.0, "activityTrainingLoad": 40.0, "averageHR": 110.0})
    fake.activities = raw
    fake.sets = {999: [{"setType": "ACTIVE", "repetitionCount": 5, "weight": 77500.0,
                        "exercises": [{"category": "BENCH_PRESS", "name": "BARBELL_BENCH_PRESS", "probability": 99.0}]}]}
    a = PlannerApp(Settings(home=tmp_path, plans_dir=plans, horizon_days=7, token_backend="file"), lambda: fake)
    a.ensure_running(port=0)
    a.fake = fake
    yield a
    a.shutdown()


def test_fitness_endpoint(app):
    r = req(app, "/api/fitness", {"plan": "test.yaml"})
    assert r["today"] == "2026-12-03" and r["scale"]["running"]["activities"] > 50
    assert r["thresholds"] == {"ftp_w": 295, "threshold_pace_s": 240, "threshold_hr": 175}
    assert any(d["planned"] for d in r["days"] if d["date"] > "2026-12-03")
    calls = len(app.fake.calls)
    assert req(app, "/api/fitness", {"plan": "test.yaml"})["read_at"] == r["read_at"]  # cached
    assert len(app.fake.calls) == calls


def test_strength_endpoint_merges_plans_and_logged_sets(app):
    r = req(app, "/api/strength", {"plan": "test.yaml"})
    assert [x["slot"] for x in r["lifts"]] == ["Squat", "Bench press", "Deadlift"]
    bench = r["lifts"][1]["variants"][0]
    assert bench["lift"] == "Barbell Bench Press"
    assert [(p["date"], p["source"], p["top_kg"]) for p in bench["points"]] == [
        ("2026-10-05", "planned", 70), ("2026-11-23", "logged", 77.5), ("2026-11-30", "planned", 80)]
    assert r["garmin"] == {"ok": True, "strength_activities": 1}
    assert [x["lift"] for x in r["all"]] == ["Barbell Bench Press"]  # every lift, for choosing which to track
    # the logged sets are kept on disk: a second read doesn't ask Garmin again
    app._hist = None
    req(app, "/api/strength", {"plan": "test.yaml"})
    assert app.fake.calls.count("exercise_sets:999") == 1
    assert (app.settings.home / "cache" / "exercise-sets" / "999.json").exists()


def test_strength_without_garmin_shows_the_plan(app):
    from garmin_planner.garmin_client import AuthRequired

    def no(*a, **k):
        raise AuthRequired("Run `garmin-planner login`")
    app.fake.activities_between = no
    r = req(app, "/api/strength", {"plan": "test.yaml"})
    assert r["garmin"] == {"ok": False, "signed_in": False}
    bench = r["lifts"][1]["variants"][0]
    assert [p["source"] for p in bench["points"]] == ["planned", "planned"]


def test_estimated_max_ignores_a_light_week_but_follows_a_lasting_drop():
    def pt(day, kg, reps=5):
        return {"lift": "Barbell Back Squat", "date": day, "source": "planned", "sets": [{"reps": reps, "kg": kg}],
                "top_kg": kg, "top_reps": reps, "e1rm": round(kg * (1 + reps / 30), 1)}
    pts = [pt("2026-12-01", 120), pt("2026-12-08", 125), pt("2026-12-15", 100),  # a deload
           pt("2027-01-18", 110),  # 41 days after the 125: still in the 6-week window
           pt("2027-01-19", 110)]  # 42 days after: the old best has dropped out
    got = lifts(pts, [])[0]["points"]
    assert [p["est_max"] for p in got] == [140.0, 145.8, 145.8, 145.8, 128.3]
    assert got[2]["e1rm"] == 116.7  # the workout's own estimate is kept, for the tooltip


def test_watch_without_training_load_gets_estimates_on_one_scale():
    # an entry-level watch: pace and heart rate, but no Garmin training load at all
    acts = [run(TODAY - timedelta(days=i), 45, 300, 0) for i in range(1, 120, 2)]
    for a in acts:
        a.pop("training_load")
    r = fz.fitness_series(plan_of(), acts, TODAY, THRESH)
    t = next(d for d in r["days"] if d["date"] == TODAY.isoformat())
    assert r["load_source"] == "estimated" and r["estimated_activities"] > 50 and r["typical"] == ["running"]
    assert t["fitness"] > 0  # not an empty chart
    # past and plan on the same scale: a planned run like the past ones adds the same load as one of them
    one = fz.TYPICAL_SCALE["running"] * fz._raw(45 * 60, 240 / 300)
    assert t["fitness"] == pytest.approx(one * 3.5, rel=0.15)  # a run every other day: 3.5 a week
    assert "running" not in r["left_out"] and any(d["planned"] for d in r["days"] if d["date"] > TODAY.isoformat())


def test_single_activity_without_load_is_estimated_with_the_calibrated_scale():
    acts = history() + [run(TODAY - timedelta(days=3), 50, 300, 0)]
    acts[-1].pop("training_load")
    r = fz.fitness_series(plan_of(), acts, TODAY, THRESH)
    assert r["load_source"] == "mixed" and r["estimated_activities"] == 1 and r["typical"] == []
    day = next(d for d in r["days"] if d["date"] == (TODAY - timedelta(days=3)).isoformat())
    ref = fz.reference(plan_of(), THRESH)
    assert day["done"] == round(2.5 * fz._raw(3000, fz.activity_intensity(acts[-1], ref)[0]))
