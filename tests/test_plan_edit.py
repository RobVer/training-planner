import json
from datetime import date

import pytest
from conftest import BASE_PLAN

from garmin_planner.plan import PlanError, parse_plan_text
from garmin_planner.plan_edit import move_session, move_session_text

COMMENTED = BASE_PLAN.replace("sessions:\n", "sessions:   # all workouts\n").replace(
    "  - date: 2026-12-09\n", "  # tempo week\n  - date: 2026-12-09   # Wednesday\n")


def test_move_changes_only_the_date_and_keeps_comments():
    new, plan, r = move_session_text(COMMENTED, "2026-12-09-running", date(2026, 12, 10))
    assert (r.old_date, r.new_date, r.new_key) == (date(2026, 12, 9), date(2026, 12, 10), "2026-12-10-running")
    old_lines, new_lines = COMMENTED.splitlines(), new.splitlines()
    changed = [(a, b) for a, b in zip(old_lines, new_lines) if a != b]
    assert changed == [("  - date: 2026-12-09   # Wednesday", "  - date: 2026-12-10   # Wednesday")]
    assert "# tempo week" in new and "# all workouts" in new
    assert parse_plan_text(new).sessions[3].date == date(2026, 12, 10)


def test_session_with_id_keeps_its_key():
    text = BASE_PLAN.replace("    title: Tempo\n", "    title: Tempo\n    id: tempo-1\n")
    _, _, r = move_session_text(text, "tempo-1", date(2026, 12, 11))
    assert r.new_key == r.old_key == "tempo-1"


@pytest.mark.parametrize("key,to,msg", [
    ("2026-12-09-running", date(2026, 12, 8), "kept free"),          # a Tuesday
    ("2026-12-09-running", date(2026, 11, 29), "before the plan starts"),
    ("2026-12-09-running", date(2026, 12, 2), "already a running session"),
    ("2026-12-09-running", date(2026, 12, 9), "already on"),
    ("nope", date(2026, 12, 10), "no session with key"),
])
def test_rules(key, to, msg):
    with pytest.raises(PlanError) as e:
        move_session_text(BASE_PLAN, key, to)
    assert msg in " ".join(e.value.errors)


def test_json_plan_and_file_write_keep_line_endings(tmp_path):
    data = parse_plan_text(BASE_PLAN).model_dump(mode="json", exclude_none=True)
    jpath = tmp_path / "p.json"
    jpath.write_text(json.dumps(data, indent=2), encoding="utf-8")
    move_session(jpath, "2026-12-09-running", date(2026, 12, 12))
    assert json.loads(jpath.read_text(encoding="utf-8"))["sessions"][3]["date"] == "2026-12-12"

    ypath = tmp_path / "p.yaml"
    ypath.write_bytes(BASE_PLAN.replace("\n", "\r\n").encode())
    move_session(ypath, "2026-12-06-cycling", date(2026, 12, 7))
    raw = ypath.read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    assert b"date: 2026-12-07" in raw
