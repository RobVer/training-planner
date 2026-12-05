"""How a plan's workouts fit together (loadcheck.py), the plan's goal, and the forecast Claude gets (server)."""

from datetime import date, timedelta

import pytest
from fakes import FakeGarmin

from garmin_planner import loadcheck as lc
from garmin_planner.plan import validate

HEAD = """version: 1
id: checks
name: Checks
start_date: 2026-12-07
athlete: {ftp_w: 280}
sessions:
"""
EASY = """  - date: {d}
    sport: running
    title: Easy {d}
    steps:
      - {{type: interval, duration: 50min, target: {{pace: "5:40-6:00"}}}}
"""
HARD = """  - date: {d}
    sport: running
    title: Intervals {d}
    steps:
      - {{type: warmup, duration: 15min, target: {{pace: "5:40-6:00"}}}}
      - type: repeat
        count: 6
        steps:
          - {{type: interval, duration: 3min, target: {{pace: "3:50-3:55"}}}}
          - {{type: recovery, duration: 2min, target: {{pace: "6:00-6:30"}}}}
      - {{type: cooldown, duration: 10min, target: {{pace: "5:40-6:00"}}}}
"""
SQUAT = """  - date: {d}
    sport: strength
    title: Squat {d}
    steps:
      - {{type: exercise, exercise: Barbell Back Squat, sets: 4, reps: 5, rest: 3min, weight_kg: 120}}
      - {{type: exercise, exercise: Romanian Deadlift, sets: 3, reps: 8, rest: 2min, weight_kg: 100}}
"""
ONE_LIFT = """  - date: {d}
    sport: strength
    title: One lift {d}
    steps:
      - {{type: exercise, exercise: Barbell Back Squat, sets: 3, reps: 5, rest: 3min, weight_kg: 125}}
      - {{type: exercise, exercise: Barbell Bench Press, sets: 4, reps: 5, rest: 3min, weight_kg: 90}}
"""
ACCESSORIES = """  - date: {d}
    sport: strength
    title: Upper + leg press {d}
    steps:
      - {{type: exercise, exercise: Leg Press, sets: 3, reps: 10, rest: 2min, weight_kg: 185}}
      - {{type: exercise, exercise: Leg Extensions, sets: 2, reps: 12, rest: 1min, weight_kg: 110}}
      - {{type: exercise, exercise: Standing Calf Raise, sets: 3, reps: 15, rest: 1min, weight_kg: 100}}
"""
UPPER = """  - date: {d}
    sport: strength
    title: Upper {d}
    steps:
      - {{type: exercise, exercise: Barbell Bench Press, sets: 5, reps: 5, rest: 3min, weight_kg: 90}}
      - {{type: exercise, exercise: Standing Calf Raise, sets: 2, reps: 15, rest: 1min}}
"""


def plan_of(*blocks, goal=None):
    text = HEAD.replace("sessions:\n", "") + (f"goal: {{date: {goal}, name: 5k time trial}}\n" if goal else "") + "sessions:\n" + "".join(blocks)
    r = validate(text)
    assert r.ok, r.errors
    return r


def test_hard_sessions_follow_the_weekly_load_rule():
    r = plan_of(EASY.format(d="2026-12-07"), HARD.format(d="2026-12-08"), EASY.format(d="2026-12-10"))
    assert lc.hard_sessions(r.plan) == {"2026-12-08-running"}


def test_hard_days_back_to_back():
    r = plan_of(EASY.format(d="2026-12-07"), HARD.format(d="2026-12-08"), HARD.format(d="2026-12-09"), EASY.format(d="2026-12-11"))
    assert any(w.startswith("hard days back to back: Intervals 2026-12-08") for w in r.warnings), r.warnings


def test_heavy_legs_the_day_before_or_first_on_the_same_day():
    before = plan_of(EASY.format(d="2026-12-07"), SQUAT.format(d="2026-12-08"), HARD.format(d="2026-12-09"), EASY.format(d="2026-12-11"))
    assert any("full leg day the day before a hard running session: Squat 2026-12-08" in w for w in before.warnings)
    first = plan_of(EASY.format(d="2026-12-07"), SQUAT.format(d="2026-12-09"), HARD.format(d="2026-12-09"), EASY.format(d="2026-12-11"))
    assert any("full leg day before a hard running session on the same day" in w for w in first.warnings)
    after = plan_of(EASY.format(d="2026-12-07"), HARD.format(d="2026-12-09"), SQUAT.format(d="2026-12-09"), EASY.format(d="2026-12-11"))
    assert not [w for w in after.warnings if "leg day" in w]  # hard session first, gym later: the way to do it


def test_upper_body_work_is_not_heavy_legs():
    r = plan_of(EASY.format(d="2026-12-07"), UPPER.format(d="2026-12-08"), HARD.format(d="2026-12-09"), EASY.format(d="2026-12-11"))
    assert lc.heavy_leg_sessions(r.plan) == set() and not [w for w in r.warnings if "leg day" in w]


def test_goal_checks():
    r = plan_of(EASY.format(d="2026-12-07"), SQUAT.format(d="2026-12-10"), EASY.format(d="2026-12-12"), goal="2026-12-13")
    assert r.plan.goal.name == "5k time trial"
    assert any("full leg day 3 days before the goal (5k time trial, Sun 13 Dec)" in w for w in r.warnings), r.warnings
    bad = validate(HEAD.replace("sessions:\n", "") + "goal: {date: 2026-12-01, name: Race}\nsessions:\n" + EASY.format(d="2026-12-07"))
    assert not bad.ok and "before the plan starts" in bad.errors[0]
    far = validate(HEAD.replace("sessions:\n", "") + "goal: {date: 2027-03-01, name: Race}\nsessions:\n" + EASY.format(d="2026-12-07"))
    assert far.ok and any("more than two weeks after the last workout" in w for w in far.warnings)


def series(days, today="2026-12-07"):
    return {"today": today, "days": days, "left_out": []}


def day(d, fitness, fatigue, form):
    return {"date": d, "fitness": fitness, "fatigue": fatigue, "form": form, "done": 0, "planned": 0}


def test_forecast_checks():
    r = plan_of(EASY.format(d="2026-12-07"), EASY.format(d="2026-12-20"), goal="2026-12-20")
    p = r.plan
    days = [day("2026-12-07", 400, 400, 0), day("2026-12-09", 410, 650, -240),  # fatigue 1.6x fitness
            day("2026-12-14", 410, 450, -40), day("2026-12-21", 460, 450, 10),  # +12% in a week
            day("2026-12-20", 455, 480, -25)]  # tired on the goal day
    out = lc.forecast_checks(p, series(sorted(days, key=lambda x: x["date"])))
    assert any(w.startswith("week of Mon 7 Dec: fatigue reaches 1.6x fitness") for w in out), out
    assert any(w.startswith("fitness rises 12% in the week of Mon 14 Dec") for w in out), out
    assert any("goal day (5k time trial, Sun 20 Dec): form -25" in w for w in out), out
    fresh = lc.forecast_checks(p, series([day("2026-12-07", 400, 400, 0), day("2026-12-20", 400, 200, 200)]))
    assert any("very fresh" in w for w in fresh)
    ok = lc.forecast_checks(p, series([day("2026-12-07", 400, 400, 0), day("2026-12-20", 450, 400, 50)]))
    assert ok == []
    assert lc.goal_summary(p, series([day("2026-12-20", 450, 400, 50)])) == \
        "Goal: 5k time trial, Sun 20 Dec: fitness 450, fatigue 400, form +50"


# ---------------------------------------------------------------------------- what Claude gets


@pytest.fixture
def srv(tmp_path, monkeypatch):
    from garmin_planner import server
    from garmin_planner.config import Settings

    plans = tmp_path / "plans"
    plans.mkdir()
    monkeypatch.setattr(server, "_settings", Settings(home=tmp_path, plans_dir=plans, horizon_days=7, token_backend="file"))
    monkeypatch.setattr(server, "_history", None)
    monkeypatch.setattr("garmin_planner.service.today_in", lambda tz: date(2026, 12, 7))
    fake = FakeGarmin()
    fake.threshold_values = dict(fake.threshold_values, lt_pace_s=240)
    for i in range(1, 120, 2):
        d = date(2026, 12, 7) - timedelta(days=i)
        fake.activities.append({"activityId": i, "startTimeLocal": f"{d.isoformat()} 07:00:00", "activityType": {"typeKey": "running"},
                                "duration": 3000.0, "distance": 10000.0, "activityTrainingLoad": 120.0})
    server.set_client(fake)
    yield server
    server.set_client(None)


def test_forecast_tool_and_save_plan_report_the_load(srv):
    text = HEAD.replace("sessions:\n", "") + "goal: {date: 2026-12-20, name: 5k time trial}\nsessions:\n" + "".join(
        HARD.format(d=(date(2026, 12, 7) + timedelta(days=i)).isoformat()) for i in range(0, 13))
    saved = srv.save_plan("checks.yaml", text, show_in_app=False)
    assert "hard days back to back" in saved and "Load forecast:" in saved and "Goal: 5k time trial, Sun 20 Dec" in saved
    assert "fatigue reaches" in saved  # 13 interval days in a row on top of a steady history
    out = srv.get_fitness_forecast("checks.yaml")
    assert "2026-12-07 (today): fitness" in out and "Goal: 5k time trial" in out and "Scaled from: 60 running" in out


def test_save_plan_without_garmin_still_saves_and_says_why(srv):
    from garmin_planner.garmin_client import AuthRequired

    def no(*a, **k):
        raise AuthRequired("Not signed in to Garmin.")
    srv.client().activities_between = no
    saved = srv.save_plan("easy.yaml", HEAD + EASY.format(d="2026-12-08"), show_in_app=False)
    assert saved.startswith("Saved") and "Load forecast skipped (Not signed in to Garmin.)" in saved


def test_check_items_for_the_planner_page():
    """The page gets each check with the workouts involved (to outline them) and their days (to place it in a week)."""
    r = plan_of(EASY.format(d="2026-12-07"), SQUAT.format(d="2026-12-08"), HARD.format(d="2026-12-09"), HARD.format(d="2026-12-10"))
    items = lc.check_items(r.plan)
    assert [x["long"] for x in items] == lc.plan_checks(r.plan)
    hd = next(x for x in items if x["kind"] == "hard-days")
    assert hd["keys"] == ["2026-12-09-running", "2026-12-10-running"] and hd["dates"] == ["2026-12-09", "2026-12-10"]
    assert hd["short"] == "hard days back to back, Wed-Thu"
    legs = next(x for x in items if x["kind"] == "legs-before")
    assert legs["keys"] == ["2026-12-08-strength", "2026-12-09-running"] and legs["short"] == "leg day before Wed's hard run"


def test_plan_page_data_carries_the_checks():
    from garmin_planner.export import plan_data

    r = plan_of(EASY.format(d="2026-12-07"), HARD.format(d="2026-12-08"), HARD.format(d="2026-12-09"))
    assert [x["kind"] for x in plan_data(r.plan)["checks"]] == ["hard-days"]


# ---------------------------------------------------------------------------- judged on the athlete's own fitness


def personal_series(fitness, fatigue_after, sessions):
    """A forecast: the same fitness every day, the given fatigue at the end of each day, and the sessions' loads."""
    days = [day(f"2026-12-{d:02d}", fitness, fatigue_after.get(d, fitness), 0) for d in range(7, 14)]
    return {**series(days), "sessions": [{"key": k, "date": k[:10], "load": load, "intense_s": s} for k, load, s in sessions]}


def test_personal_hard_needs_real_intensity_and_a_big_load_for_your_fitness():
    s = lambda fit: personal_series(fit, {}, [("2026-12-08-running", 150, 1200),   # intervals
                                              ("2026-12-09-running", 200, 0),      # long and easy
                                              ("2026-12-10-cycling", 100, 1800)])  # sweet spot
    assert lc.personal_hard(s(420)) == {"2026-12-08-running": True, "2026-12-09-running": False, "2026-12-10-cycling": True}
    # fitter: the same sweet spot ride (100 < 1.25 x 700/7) is routine; the intervals (150) still hard
    assert lc.personal_hard(s(700)) == {"2026-12-08-running": True, "2026-12-09-running": False, "2026-12-10-cycling": False}


def test_back_to_back_warns_only_when_form_drops_too_far_for_your_fitness():
    r = plan_of(EASY.format(d="2026-12-07"), HARD.format(d="2026-12-08"), HARD.format(d="2026-12-09"), EASY.format(d="2026-12-11"))
    sess = [("2026-12-07-running", 60, 0), ("2026-12-08-running", 200, 1080), ("2026-12-09-running", 200, 1080), ("2026-12-11-running", 60, 0)]
    fine = lc.check_items(r.plan, personal_series(450, {9: 540}, sess))  # form -90 = -20% of fitness
    assert not [x for x in fine if x["kind"] == "hard-days"]
    deep = lc.check_items(r.plan, personal_series(450, {9: 630}, sess))  # form -180 = -40%
    hd = [x for x in deep if x["kind"] == "hard-days"]
    assert len(hd) == 1 and hd[0]["basis"] == "you" and "take your form to -180 the morning after, -40% of your fitness (450)" in hd[0]["long"]
    assert lc.check_items(r.plan)[0]["basis"] == "general"  # without the history: the general rule, which always warns


def test_workouts_without_an_estimate_fall_back_to_the_general_rule():
    r = plan_of(HARD.format(d="2026-12-08"), HARD.format(d="2026-12-09"))
    only_second = personal_series(450, {9: 540}, [("2026-12-09-running", 200, 1080)])  # the 8th is done already
    hd = [x for x in lc.check_items(r.plan, only_second) if x["kind"] == "hard-days"]
    assert len(hd) == 1 and hd[0]["basis"] == "general" and "take your form" not in hd[0]["long"]


def test_save_plan_gives_claude_the_personal_checks(srv):
    text = HEAD + "".join(HARD.format(d=(date(2026, 12, 7) + timedelta(days=i)).isoformat()) for i in range(0, 13))
    saved = srv.save_plan("checks.yaml", text, show_in_app=False)
    assert "[on your fitness]" in saved and "take your form to" in saved
    assert "; put an easy day between them, or make one of them easy\n" not in saved + "\n"  # the general wording is replaced
    assert "How the workouts fit together:" in srv.get_fitness_forecast("checks.yaml")


def test_demanding_workouts_for_low_readiness():
    s = personal_series(420, {}, [("2026-12-08-running", 150, 1200),   # intervals: intense
                                  ("2026-12-09-running", 160, 0),      # 14 km easy: long (>= 2 x 60)
                                  ("2026-12-10-running", 70, 0),       # 5 km easy: neither
                                  ("2026-12-11-strength", None, 0)])   # no estimate: left to the page's own rule
    assert lc.demanding(s) == {"2026-12-08-running": "intense", "2026-12-09-running": "long", "2026-12-10-running": None}


# ---------------------------------------------------------------------------- 80/20 and progress


def test_intensity_split_is_a_guide_with_room():
    garmin = {"lt_pace_s": 240}  # threshold 4:00/km: 5:40-6:00 easy, 3:50-3:55 hard
    mostly_easy = plan_of(*(EASY.format(d=f"2026-12-{d:02d}") for d in (7, 8, 10, 11, 12)), HARD.format(d="2026-12-09"))
    summary, warning = lc.intensity_note(mostly_easy.plan, garmin)
    assert summary.startswith("Intensity split (endurance time, gym left out): 9") and warning is None
    hard_heavy = plan_of(HARD.format(d="2026-12-07"), HARD.format(d="2026-12-09"), HARD.format(d="2026-12-11"))  # 67% easy
    summary, warning = lc.intensity_note(hard_heavy.plan, garmin)
    assert warning and warning.startswith("only ") and "% of the endurance time is easy" in warning
    assert lc.intensity_note(mostly_easy.plan) == (None, None)  # no threshold pace anywhere: nothing to place


def test_plan_progress_for_claude(srv):
    srv.save_plan("p.yaml", HEAD.replace("2026-12-07", "2026-12-01") + EASY.format(d="2026-12-02") + EASY.format(d="2026-12-03"),
                  show_in_app=False)
    out = srv.get_plan_progress("p.yaml")
    assert '"status": "missed"' in out and '"sessions"' in out and "recorded_but_not_in_plan" in out


def test_one_leg_lift_or_some_accessories_is_not_a_leg_day():
    """3 x 5 squats (one exercise), or leg press with leg extensions and calf raises (5.5 weighted sets), the day before
    intervals: no warning. A full leg day (squats and Romanian deadlifts, 7 sets) does warn."""
    for block in (ONE_LIFT, ACCESSORIES):
        r = plan_of(EASY.format(d="2026-12-07"), block.format(d="2026-12-08"), HARD.format(d="2026-12-09"))
        assert lc.heavy_leg_sessions(r.plan) == set() and not [w for w in r.warnings if "leg day" in w], block
    r = plan_of(EASY.format(d="2026-12-07"), SQUAT.format(d="2026-12-08"), HARD.format(d="2026-12-09"))
    assert lc.heavy_leg_sessions(r.plan) == {"2026-12-08-strength"}
    assert lc.leg_weight("Leg Press") == 1 and lc.leg_weight("Leg Extensions") == 0.5 and lc.leg_weight("Barbell Bench Press") == 0


def test_check_garmin_connection(srv, monkeypatch):
    shown = []
    monkeypatch.setattr(srv, "_show_in_app", lambda plan, **kw: shown.append(kw) or "Opened the planner in the browser.")
    monkeypatch.setattr("garmin_planner.tokens.TokenStore.load", lambda self: "{}")
    assert srv.check_garmin_connection().startswith("Signed in to Garmin Connect") and not shown
    monkeypatch.setattr("garmin_planner.tokens.TokenStore.load", lambda self: None)
    assert srv.check_garmin_connection(open_signin=False) == "Not signed in to Garmin Connect."
    out = srv.check_garmin_connection()
    assert out.startswith("Not signed in") and "sign in there" in out and shown == [{"connect": True}]


def test_planner_opens_the_connect_window(tmp_path):
    from garmin_planner.config import Settings
    from garmin_planner.webapp.app import PlannerApp

    app = PlannerApp(Settings(home=tmp_path, plans_dir=tmp_path, horizon_days=7, token_backend="file"), lambda: None)
    app.open_tabs = lambda: ["a.yaml"]  # a planner tab is open: it gets the window on its next check-in
    assert "Connect Garmin" in app.show(None, connect=True)
    assert app.api_poll("a.yaml")["connect"] is True and app.api_poll("a.yaml")["connect"] is False


def test_new_user_without_plans_gets_the_welcome_page_with_sign_in(tmp_path):
    from garmin_planner.config import Settings
    from garmin_planner.webapp.app import PlannerApp
    from garmin_planner.webapp.handler import plan_page

    app = PlannerApp(Settings(home=tmp_path, plans_dir=tmp_path / "plans", horizon_days=7, token_backend="file"), lambda: None)
    page = plan_page(app, None).decode("utf-8")
    assert "Connect Garmin" in page and 'id="wl-email"' in page and "/api/signin_mfa" in page
    assert str(tmp_path / "plans") in page
