import json
from datetime import date

import pytest
from conftest import BASE_PLAN
from fakes import FakeGarmin

from garmin_planner import service
from garmin_planner.plan import PlanError, parse_plan_text
from garmin_planner.plan_edit import edit_session, edit_session_text, session_fields

COMMENTED = BASE_PLAN.replace("  - date: 2026-12-02\n", "  # interval day\n  - date: 2026-12-02   # Wednesday\n")
RUN = "2026-12-02-running"


def changed_lines(a, b):
    return [(x, y) for x, y in zip(a.splitlines(), b.splitlines()) if x != y]


def test_fields_describe_every_editable_value(plan):
    f = session_fields(plan, RUN)
    assert f["title"] == "5x1km" and f["notes"] == "" and f["skipped"] == ""
    paths = [x["path"] for row in f["steps"] for x in row["fields"]]
    assert ["steps", 1, "count"] in paths
    assert ["steps", 1, "steps", 0, "distance"] in paths
    tgt = next(x for row in f["steps"] for x in row["fields"] if x["path"] == ["steps", 1, "steps", 0, "target"])
    assert tgt["kind"] == "target" and tgt["value"] == {"pace": "3:56-4:02"}
    assert tgt["options"] == ["pace", "pace_pct_threshold", "pace_zone", "hr", "hr_zone", "hr_pct_threshold"]
    gym = session_fields(plan, "2026-11-30-strength")
    assert [x["kind"] for x in gym["steps"][1]["fields"]] == ["sets", "reps", "weight_kg", "rest", "rpe"]


def test_edit_values_in_place_keeps_comments_and_quotes():
    new, plan, r = edit_session_text(COMMENTED, RUN, [
        {"path": ["title"], "value": "6x1km"},
        {"path": ["steps", 1, "count"], "value": "6"},
        {"path": ["steps", 1, "steps", 0, "target", "pace"], "value": "3:58-4:04"},
        {"path": ["steps", 0, "duration"], "value": "20min"},
    ])
    assert changed_lines(COMMENTED, new) == [
        ("    title: 5x1km", "    title: 6x1km"),
        ('      - {type: warmup, duration: 15min, target: {pace: "5:30-5:50"}}',
         '      - {type: warmup, duration: 20min, target: {pace: "5:30-5:50"}}'),
        ("        count: 5", "        count: 6"),
        ('          - {type: interval, distance: 1km, target: {pace: "3:56-4:02"}}',
         '          - {type: interval, distance: 1km, target: {pace: "3:58-4:04"}}'),
    ]
    assert "# interval day" in new and "# Wednesday" in new
    s = plan.sessions[1]
    assert s.steps[1].count == 6 and s.key == RUN and r.title == "6x1km"


def test_add_and_remove_notes_and_skip():
    new, plan, _ = edit_session_text(COMMENTED, RUN, [{"path": ["skipped"], "value": "sick"},
                                                      {"path": ["notes"], "value": "Felt a cold coming: rest"}])
    assert plan.sessions[1].skipped == "sick" and plan.sessions[1].notes == "Felt a cold coming: rest"
    assert '    skipped: sick' in new and '    notes: "Felt a cold coming: rest"' in new
    back, plan2, _ = edit_session_text(new, RUN, [{"path": ["skipped"], "value": ""}, {"path": ["notes"], "value": ""}])
    assert back == COMMENTED and plan2.sessions[1].skipped is None


def test_crlf_and_json_files(tmp_path):
    y = tmp_path / "p.yaml"
    y.write_bytes(BASE_PLAN.replace("\n", "\r\n").encode())
    edit_session(y, RUN, [{"path": ["skipped"], "value": "travel"}])
    raw = y.read_bytes()
    assert b"skipped: travel\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")

    data = parse_plan_text(BASE_PLAN).model_dump(mode="json", exclude_none=True)
    j = tmp_path / "p.json"
    j.write_text(json.dumps(data, indent=2), encoding="utf-8")
    edit_session(j, RUN, [{"path": ["skipped"], "value": "travel"}, {"path": ["title"], "value": "Easy"}])
    s = json.loads(j.read_text(encoding="utf-8"))["sessions"][1]
    assert s["skipped"] == "travel" and s["title"] == "Easy"


@pytest.mark.parametrize("change,msg", [
    ({"path": ["date"], "value": "2026-12-03"}, "can't be changed here"),
    ({"path": ["steps", 0, "duration"], "value": "soon"}, "bad duration"),
    ({"path": ["steps", 1, "count"], "value": "many"}, "not a number"),
    ({"path": ["title"], "value": "5x1km"}, "nothing changed"),
    ({"path": ["steps", 1, "steps", 0, "target", "pace"], "value": "9:99-1"}, "pace"),
])
def test_rejects_bad_edits(change, msg):
    with pytest.raises(PlanError) as e:
        edit_session_text(BASE_PLAN, RUN, [change])
    assert msg in " ".join(e.value.errors)


def test_skipped_session_is_kept_off_garmin(plan):
    fake = FakeGarmin()
    today = date(2026, 11, 30)
    cs = service.compute_changes(plan, fake, horizon_days=7, today=today)
    service.execute(cs, fake)
    assert fake.names_on("2026-12-02") == ["[plan:test-plan] 5x1km"]

    skipped = parse_plan_text(edit_session_text(BASE_PLAN, RUN, [{"path": ["skipped"], "value": "sick"}])[0])
    cs2 = service.compute_changes(skipped, fake, horizon_days=7, today=today)
    assert [s.key for s, _ in cs2.create] == []
    assert [r.reason for r in cs2.remove] == ["skipped in the plan (sick)"]
