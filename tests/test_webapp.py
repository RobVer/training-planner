import json
import urllib.error
import urllib.request

import pytest
from conftest import BASE_PLAN
from fakes import FakeGarmin

from garmin_planner.config import Settings
from garmin_planner.webapp import PlannerApp


@pytest.fixture
def app(tmp_path):
    plans = tmp_path / "plans"
    plans.mkdir()
    (plans / "test.yaml").write_text(BASE_PLAN, encoding="utf-8")
    settings = Settings(home=tmp_path, plans_dir=plans, horizon_days=7, token_backend="file")
    fake = FakeGarmin()
    a = PlannerApp(settings, lambda: fake)
    a.ensure_running(port=0)
    a.fake = fake
    yield a
    a.shutdown()


def req(app, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    r = urllib.request.Request(app.base_url.rstrip("/") + path, data=data, headers=h)
    with urllib.request.urlopen(r, timeout=10) as resp:
        raw = resp.read().decode()
        return json.loads(raw) if resp.headers.get_content_type() == "application/json" else raw


def test_page_embeds_plan_and_live_config(app):
    html = req(app, "/?plan=test.yaml")
    assert "window.GP_LIVE = {" in html and '"plan": "test.yaml"' in html
    assert '"name": "Test plan"' in html or '"name":"Test plan"' in html
    assert "/static/live.js" in html
    assert "function" in req(app, "/static/live.js")


def test_plans_and_status(app):
    plans = req(app, "/api/plans")
    assert plans[0]["file"] == "test.yaml" and plans[0]["id"] == "test-plan"
    assert req(app, "/api/status")["signed_in"] is False


def test_preview_then_apply_with_code(app):
    p = req(app, "/api/preview", {"plan": "test.yaml"})
    assert p["has_changes"] and app.fake.workouts == {}
    assert set(p["statuses"].values()) <= {"will_create", "will_update"}
    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/apply", {"plan": "test.yaml", "code": "wrong"})
    assert e.value.code == 400 and app.fake.workouts == {}
    r = req(app, "/api/apply", {"plan": "test.yaml", "code": p["code"]})
    assert r["ok"] and app.fake.workouts
    again = req(app, "/api/preview", {"plan": "test.yaml"})
    assert not again["has_changes"] and set(again["statuses"].values()) == {"on_garmin"}


def test_clear_requires_confirmation(app):
    p = req(app, "/api/preview", {"plan": "test.yaml"})
    req(app, "/api/apply", {"plan": "test.yaml", "code": p["code"]})
    n = len(app.fake.schedule)
    dry = req(app, "/api/clear", {"plan": "test.yaml"})
    assert dry["code"] and len(app.fake.schedule) == n


def test_rejects_foreign_origin_and_host(app):
    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/apply", {"plan": "test.yaml", "code": "x"}, {"Origin": "https://evil.example"})
    assert e.value.code == 403
    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/status", headers={"Host": "evil.example"})
    assert e.value.code == 403


def test_post_must_be_json(app):
    r = urllib.request.Request(app.base_url + "api/preview", data=b"plan=test.yaml",
                               headers={"Content-Type": "application/x-www-form-urlencoded"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(r, timeout=10)
    assert e.value.code == 415


def test_show_reuses_open_tab_and_switches_plan(app, monkeypatch):
    opened = []
    monkeypatch.setattr("garmin_planner.webapp.app.open_browser", lambda url: opened.append(url) or True)
    monkeypatch.delenv("GARMIN_PLANNER_NO_BROWSER", raising=False)
    (app.settings.plans_dir / "other.yaml").write_text(BASE_PLAN.replace("id: test-plan", "id: other"), encoding="utf-8")

    # No tab open yet: opens the browser.
    assert "Opened" in app.show("test.yaml") and len(opened) == 1

    # A tab viewing test.yaml polls; showing the same plan reuses it.
    assert req(app, "/api/poll?viewing=test.yaml")["navigate"] is None
    assert "reloads by itself" in app.show("test.yaml") and len(opened) == 1

    # Showing another plan tells the open tab to switch, without a new tab.
    assert "Switched" in app.show("other.yaml") and len(opened) == 1
    assert req(app, "/api/poll?viewing=test.yaml")["navigate"] == "other.yaml"
    assert req(app, "/api/poll?viewing=other.yaml")["navigate"] is None


def test_default_plan_skips_invalid_and_error_page_lists_others(app):
    import os
    import time

    bad = app.settings.plans_dir / "broken.yaml"
    bad.write_text(BASE_PLAN.replace("version: 1", "version: 1\nbogus: 1"), encoding="utf-8")
    later = time.time() + 5
    os.utime(bad, (later, later))  # newest file, but invalid
    assert app.resolve(None).name == "test.yaml"
    html = req(app, "/?plan=broken.yaml")
    assert "broken.yaml has errors" in html and "?plan=test.yaml" in html
    assert "code_updated" in req(app, "/api/status")


def test_health_show_and_version(app, monkeypatch):
    monkeypatch.setenv("GARMIN_PLANNER_NO_BROWSER", "1")
    h = req(app, "/api/health")
    assert h["app"] == "garmin-planner" and h["version"] and h["port"] == app.port
    assert req(app, "/api/poll?viewing=test.yaml")["version"] == h["version"]
    assert "127.0.0.1" in req(app, "/api/show", {"plan": "test.yaml", "browser": False})["message"]
    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/show", {"plan": "../secret.yaml"})
    assert e.value.code == 400


def test_progress_endpoint(app, monkeypatch):
    from datetime import date

    monkeypatch.setattr("garmin_planner.service.today_in", lambda tz: date(2026, 12, 7))
    app.fake.activities = [{"activityId": 42, "startTimeLocal": "2026-12-02 07:00:00",
                            "activityType": {"typeKey": "running"}, "activityName": "Intervals",
                            "distance": 11000.0, "duration": 3600.0}]
    r = req(app, "/api/progress", {"plan": "test.yaml"})
    assert r["sessions"]["2026-12-02-running"]["status"] == "done"
    assert r["sessions"]["2026-12-02-running"]["activity"]["id"] == 42
    assert r["sessions"]["2026-12-06-cycling"]["status"] == "missed"
    assert "2026-12-09-running" not in r["sessions"] and r["linked"] == {"42": "2026-12-02-running"}


def test_edit_skip_and_undo_endpoints(app):
    f = req(app, "/api/session", {"plan": "test.yaml", "key": "2026-12-09-running"})
    assert f["title"] == "Tempo" and f["steps"][1]["fields"][0]["path"] == ["steps", 1, "duration"]
    path = app.settings.plans_dir / "test.yaml"
    original = path.read_text(encoding="utf-8")

    r = req(app, "/api/edit", {"plan": "test.yaml", "key": "2026-12-09-running",
                               "changes": [{"path": ["steps", 1, "duration"], "value": "25min"},
                                           {"path": ["skipped"], "value": "travel"}]})
    assert r["key"] == "2026-12-09-running" and r["undo"]
    text = path.read_text(encoding="utf-8")
    assert "duration: 25min" in text and "skipped: travel" in text
    html = req(app, "/?plan=test.yaml")
    assert '"skipped": "travel"' in html or '"skipped":"travel"' in html

    with pytest.raises(urllib.error.HTTPError) as e:  # not an editable field
        req(app, "/api/edit", {"plan": "test.yaml", "key": "2026-12-09-running",
                               "changes": [{"path": ["sport"], "value": "cycling"}]})
    assert e.value.code == 422

    assert req(app, "/api/undo", {"plan": "test.yaml", "token": r["undo"]})["ok"]
    assert path.read_text(encoding="utf-8") == original
    with pytest.raises(urllib.error.HTTPError) as e:  # only once
        req(app, "/api/undo", {"plan": "test.yaml", "token": r["undo"]})
    assert e.value.code == 400


def test_edit_preview_does_not_write(app):
    path = app.settings.plans_dir / "test.yaml"
    original = path.read_text(encoding="utf-8")
    key = "2026-12-09-running"
    before = req(app, "/api/edit", {"plan": "test.yaml", "key": key, "changes": [], "preview": True})["session"]
    after = req(app, "/api/edit", {"plan": "test.yaml", "key": key, "preview": True,
                                   "changes": [{"path": ["steps", 1, "duration"], "value": "40min"}]})["session"]
    assert after["est"] > before["est"] and after["lines"][1]["end"] == {"t": "time", "v": 2400}
    assert path.read_text(encoding="utf-8") == original  # nothing saved

    with pytest.raises(urllib.error.HTTPError) as e:  # a bad value fails like a real save would
        req(app, "/api/edit", {"plan": "test.yaml", "key": key, "preview": True,
                               "changes": [{"path": ["steps", 1, "duration"], "value": "soon"}]})
    assert e.value.code == 422


def test_add_and_remove_steps_endpoint(app):
    path = app.settings.plans_dir / "test.yaml"
    original = path.read_text(encoding="utf-8")
    key = "2026-12-09-running"
    # a typed (unsaved) value change goes in the same write as the new step
    r = req(app, "/api/steps", {"plan": "test.yaml", "key": key, "op": "add", "preset": "recovery", "after": ["steps", 1],
                                "changes": [{"path": ["steps", 1, "duration"], "value": "30min"}]})
    assert r["path"] == ["steps", 2] and r["undo"]
    s = req(app, "/api/session", {"plan": "test.yaml", "key": key})
    assert [row["label"] for row in s["steps"]] == ["Warm-up", "Interval", "Recovery", "Cool-down"]
    assert "duration: 30min" in path.read_text(encoding="utf-8")

    d = req(app, "/api/steps", {"plan": "test.yaml", "key": key, "op": "delete", "path": ["steps", 2]})
    assert d["path"] is None
    assert [row["label"] for row in req(app, "/api/session", {"plan": "test.yaml", "key": key})["steps"]] == \
        ["Warm-up", "Interval", "Cool-down"]
    assert req(app, "/api/undo", {"plan": "test.yaml", "token": d["undo"]})["ok"]
    assert req(app, "/api/undo", {"plan": "test.yaml", "token": r["undo"]})["ok"]
    assert path.read_text(encoding="utf-8") == original

    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/steps", {"plan": "test.yaml", "key": key, "op": "add", "preset": "sprint"})
    assert e.value.code == 422

    m = req(app, "/api/steps", {"plan": "test.yaml", "key": key, "op": "move", "path": ["steps", 2], "to": 0})
    assert m["path"] == ["steps", 0]
    assert [row["label"] for row in req(app, "/api/session", {"plan": "test.yaml", "key": key})["steps"]] == \
        ["Cool-down", "Warm-up", "Interval"]
    assert req(app, "/api/undo", {"plan": "test.yaml", "token": m["undo"]})["ok"]
    assert path.read_text(encoding="utf-8") == original


def test_add_a_workout(app):
    path = app.settings.plans_dir / "test.yaml"
    original = path.read_text(encoding="utf-8")
    r = req(app, "/api/add_session", {"plan": "test.yaml", "date": "2026-12-10", "sport": "running", "title": "Easy"})
    assert r["key"] == "2026-12-10-running"
    assert req(app, "/api/session", {"plan": "test.yaml", "key": r["key"]})["title"] == "Easy"
    assert req(app, "/api/undo", {"plan": "test.yaml", "token": r["undo"]})["ok"]
    assert path.read_text(encoding="utf-8") == original
    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/add_session", {"plan": "test.yaml", "date": "soon", "sport": "running", "title": "x"})
    assert e.value.code in (400, 422)


def test_make_a_workout_easier(app):
    path = app.settings.plans_dir / "test.yaml"
    original = path.read_text(encoding="utf-8")
    body = {"plan": "test.yaml", "key": "2026-12-09-running"}
    dry = req(app, "/api/ease", body)
    assert dry["changes"] == ["Step 2 interval: 4:15-4:20/km → 4:28-4:33/km"] and "undo" not in dry
    assert path.read_text(encoding="utf-8") == original
    r = req(app, "/api/ease", {**body, "confirm": True})
    assert 'pace: "4:28-4:33"' in path.read_text(encoding="utf-8")
    assert req(app, "/api/undo", {"plan": "test.yaml", "token": r["undo"]})["ok"]
    assert path.read_text(encoding="utf-8") == original


def test_set_thresholds_in_plan(app):
    path = app.settings.plans_dir / "test.yaml"
    original = path.read_text(encoding="utf-8")
    body = {"plan": "test.yaml", "threshold_pace_s": 245, "threshold_hr": 171}
    dry = req(app, "/api/set_thresholds", body)
    assert dry["new"] == {"threshold_pace": "4:05", "threshold_hr": 171} and "undo" not in dry
    assert path.read_text(encoding="utf-8") == original  # a dry run writes nothing
    r = req(app, "/api/set_thresholds", {**body, "confirm": True})
    text = path.read_text(encoding="utf-8")
    assert 'threshold_pace: "4:05"' in text and "threshold_hr: 171" in text
    with pytest.raises(urllib.error.HTTPError) as e:  # same values again: nothing to do
        req(app, "/api/set_thresholds", body)
    assert e.value.code == 422
    assert req(app, "/api/undo", {"plan": "test.yaml", "token": r["undo"]})["ok"]
    assert path.read_text(encoding="utf-8") == original


def test_thresholds_and_retarget(app, monkeypatch):
    from datetime import date

    monkeypatch.setattr("garmin_planner.service.today_in", lambda tz: date(2026, 12, 3))
    t = req(app, "/api/thresholds", {"plan": "test.yaml"})
    assert t["garmin"]["ftp_w"] == 285 and t["garmin"]["race_5k_s"] == 1236
    assert t["plan"] == {"ftp_w": 295, "run_5k": None, "threshold_pace_s": None, "threshold_hr": None,
                         "pct_ftp_steps": 2, "pace_steps": 1}

    path = app.settings.plans_dir / "test.yaml"
    before = path.read_text(encoding="utf-8")
    prev = req(app, "/api/retarget", {"plan": "test.yaml", "ftp_w": 285})
    assert prev["sessions"] == 1 and "undo" not in prev and path.read_text(encoding="utf-8") == before

    done = req(app, "/api/retarget", {"plan": "test.yaml", "pace_from": "20:00", "pace_to": "20:36", "confirm": True})
    text = path.read_text(encoding="utf-8")
    assert done["undo"] and 'pace: "4:23-4:28"' in text and 'run_5k: "20:36"' in text
    assert req(app, "/api/thresholds", {"plan": "test.yaml"})["plan"]["run_5k"] == "20:36"
    req(app, "/api/undo", {"plan": "test.yaml", "token": done["undo"]})
    assert path.read_text(encoding="utf-8") == before


def test_move_endpoint(app):
    r = req(app, "/api/move", {"plan": "test.yaml", "key": "2026-12-09-running", "to": "2026-12-10"})
    assert r["key"] == "2026-12-10-running" and r["from"] == "2026-12-09" and r["title"] == "Tempo"
    assert "date: 2026-12-10" in (app.settings.plans_dir / "test.yaml").read_text(encoding="utf-8")
    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/move", {"plan": "test.yaml", "key": "2026-12-10-running", "to": "2026-12-08"})
    assert e.value.code == 422 and "kept free" in json.loads(e.value.read())["error"]


def test_overview(app, monkeypatch):
    from datetime import date

    monkeypatch.setattr("garmin_planner.service.today_in", lambda tz: date(2026, 12, 3))
    o = req(app, "/api/overview", {"plan": "test.yaml"})
    assert o["wellness"]["training_status"] == "PRODUCTIVE" and o["wellness"]["readiness"]["score"] == 68
    assert o["today"] == "2026-12-03" and o["from"] == "2026-10-02" and isinstance(o["activities"], list)
    assert req(app, "/api/overview", {"plan": "test.yaml"})["read_at"] == o["read_at"]  # cached


def test_normalize_wellness():
    from garmin_planner.garmin_client import normalize_wellness

    dev = "3482847057"
    raw = {
        "get_training_status": {
            "mostRecentVO2Max": {"generic": {"vo2MaxPreciseValue": 54.0}, "cycling": {"vo2MaxPreciseValue": 56.9}},
            "mostRecentTrainingLoadBalance": {"metricsTrainingLoadBalanceDTOMap": {dev: {
                "monthlyLoadAerobicLow": 1397.078, "monthlyLoadAerobicLowTargetMin": 544, "monthlyLoadAerobicLowTargetMax": 1196,
                "monthlyLoadAerobicHigh": 942.96, "monthlyLoadAerobicHighTargetMin": 652, "monthlyLoadAerobicHighTargetMax": 1305,
                "monthlyLoadAnaerobic": 113.7, "monthlyLoadAnaerobicTargetMin": 217, "monthlyLoadAnaerobicTargetMax": 652,
                "trainingBalanceFeedbackPhrase": "ANAEROBIC_SHORTAGE", "primaryTrainingDevice": True}}},
            "mostRecentTrainingStatus": {"latestTrainingStatusData": {dev: {
                "calendarDate": "2026-11-28", "trainingStatusFeedbackPhrase": "PRODUCTIVE_2", "primaryTrainingDevice": True,
                "acuteTrainingLoadDTO": {"acwrStatus": "OPTIMAL", "dailyTrainingLoadAcute": 809, "maxTrainingLoadChronic": 898.5,
                                         "minTrainingLoadChronic": 479.2, "dailyTrainingLoadChronic": 599,
                                         "dailyAcuteChronicWorkloadRatio": 1.3}}}},
        },
        "get_training_readiness": [
            {"score": 1, "level": "POOR", "feedbackShort": "TIME_TO_SLOW_DOWN", "timestampLocal": "2026-11-28T14:23:08.0",
             "inputContext": "AFTER_POST_EXERCISE_RESET"},
            {"score": 68, "level": "MODERATE", "timestampLocal": "2026-11-28T07:49:54.0", "inputContext": "AFTER_WAKEUP_RESET"},
        ],
        "get_hrv_data": {"hrvSummary": {"weeklyAvg": 54, "lastNightAvg": 56, "status": "UNBALANCED",
                                        "baseline": {"balancedLow": 56, "balancedUpper": 76}}},
        "get_sleep_data": {"dailySleepDTO": {"sleepTimeSeconds": 24240, "sleepScores": {"overall": {"value": 75, "qualifierKey": "FAIR"}}}},
        "get_body_battery": [{"charged": 52, "drained": 60, "bodyBatteryValuesArray": [[1, 23], [2, 61], [3, 15]]}],
    }
    w = normalize_wellness(raw)
    assert w["training_status"] == "PRODUCTIVE" and w["load_status"] == "OPTIMAL"
    assert (w["acute_load"], w["chronic_load"], w["load_min"], w["load_max"], w["load_ratio"]) == (809, 599, 479, 898, 1.3)
    assert w["load_balance"]["anaerobic"] == {"value": 114, "min": 217, "max": 652}
    assert w["load_balance_phrase"] == "ANAEROBIC_SHORTAGE"
    assert (w["vo2max_run"], w["vo2max_bike"]) == (54.0, 56.9)
    assert w["readiness"] == {"score": 1, "level": "POOR", "feedback": "TIME_TO_SLOW_DOWN", "time": "14:23",
                              "after_workout": True, "morning_score": 68}
    assert w["hrv"] == {"last_night": 56, "weekly": 54, "status": "UNBALANCED", "low": 56, "high": 76}
    assert w["sleep"] == {"seconds": 24240, "score": 75, "quality": "FAIR"}
    assert w["body_battery"] == {"now": 15, "charged": 52, "drained": 60}
    assert normalize_wellness({}) == {}


def test_intervals_endpoint(app):
    fake = app.client_factory()
    fake.laps = {42: [{"wktStepIndex": 1, "intensityType": "INTERVAL", "duration": 240, "distance": 1000, "averageHR": 170}]}
    r = req(app, "/api/intervals", {"plan": "test.yaml", "key": "2026-12-02-running", "activity_id": 42})
    assert r["reps"][0]["verdict"] == "on" and "5 intervals" in r["note"]
