from datetime import date

from garmin_planner.mapping import estimated_seconds
from garmin_planner.progress import match_sessions, progress_report


def act(i, day, sport, minutes, time="07:00"):
    return {"id": i, "date": f"{day} {time}", "sport": sport, "duration_s": minutes * 60, "name": f"act {i}"}


def planned_min(plan, key):
    s = next(s for s in plan.sessions if s.key == key)
    return estimated_seconds(plan, s) / 60


def test_done_partial_missed_and_future(plan):
    run = planned_min(plan, "2026-12-02-running")
    acts = [
        act(1, "2026-11-30", "strength", 20),  # gym counts by session: any length is done
        act(2, "2026-12-02", "running", run * 0.5),  # half the planned time
    ]
    m = match_sessions(plan, acts, today=date(2026, 12, 7))
    assert m["2026-11-30-strength"].status == "done"
    assert m["2026-12-02-running"].status == "partial"
    assert m["2026-12-06-cycling"].status == "missed"
    assert "2026-12-09-running" not in m  # in the future


def test_today_without_activity_has_no_status(plan):
    m = match_sessions(plan, [], today=date(2026, 12, 6))
    assert "2026-12-06-cycling" not in m and m["2026-12-02-running"].status == "missed"


def test_only_same_day_activities_count(plan):
    ride = planned_min(plan, "2026-12-06-cycling")
    # A ride the day after (or before) does not complete the planned ride: the day's workout must be done that day.
    acts = [act(5, "2026-12-07", "cycling", ride), act(4, "2026-12-05", "cycling", ride), act(6, "2026-12-02", "running", 5)]
    m = match_sessions(plan, acts, today=date(2026, 12, 8))
    assert m["2026-12-06-cycling"].status == "missed"
    # Wrong sport never matches.
    assert m["2026-11-30-strength"].status == "missed"


def test_closest_duration_wins_and_report_links_ids(plan):
    run = planned_min(plan, "2026-12-02-running")
    acts = [act(7, "2026-12-02", "running", 10, "07:00"), act(8, "2026-12-02", "running", run, "18:00")]
    r = progress_report(plan, acts, today=date(2026, 12, 3))
    assert r["sessions"]["2026-12-02-running"]["activity"]["id"] == 8
    assert r["sessions"]["2026-12-02-running"]["status"] == "done"
    assert r["linked"] == {"8": "2026-12-02-running"}


def test_report_lists_all_recorded_activities(plan):
    acts = [act(1, "2026-12-02", "running", 50), act(2, "2026-12-03", "cycling", 30)]  # the ride is unplanned
    r = progress_report(plan, acts, today=date(2026, 12, 4))
    assert [a["sport"] for a in r["activities"]] == ["running", "cycling"]
    assert r["activities"][1] == {"date": "2026-12-03", "sport": "cycling", "duration_s": 1800, "distance_m": 0}


def test_plan_data_estimates_running_distance(plan):
    from garmin_planner.export import plan_data

    s = {x["key"]: x for x in plan_data(plan)["sessions"]}
    # 5 x 1 km plus the time-based steps at their target paces: roughly 10-12 km.
    assert 9000 < s["2026-12-02-running"]["plan_m"] < 13000
    assert "plan_m" not in s["2026-12-06-cycling"]


def test_marked_done_counts_without_an_activity(plan_text):
    from garmin_planner.plan_edit import edit_session_text

    text, p, _ = edit_session_text(plan_text, "2026-11-30-strength", [{"path": ["completed"], "value": "true"}])
    assert "completed: true" in text
    m = match_sessions(p, [], today=date(2026, 12, 7))
    assert m["2026-11-30-strength"].status == "done" and m["2026-11-30-strength"].as_dict()["manual"] is True
    assert m["2026-12-02-running"].status == "missed"
    # unmarking removes the key again
    text2, p2, _ = edit_session_text(text, "2026-11-30-strength", [{"path": ["completed"], "value": ""}])
    assert text2 == plan_text
    assert match_sessions(p2, [], today=date(2026, 12, 7))["2026-11-30-strength"].status == "missed"


def test_marked_done_keeps_a_short_activity_done(plan_text):
    from garmin_planner.plan_edit import edit_session_text

    _, p, _ = edit_session_text(plan_text, "2026-12-02-running", [{"path": ["completed"], "value": "true"}])
    m = match_sessions(p, [act(1, "2026-12-02", "running", 5)], today=date(2026, 12, 7))
    assert m["2026-12-02-running"].status == "done" and m["2026-12-02-running"].activity is not None
