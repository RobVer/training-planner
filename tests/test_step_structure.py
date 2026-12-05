"""Adding and removing whole steps in a plan file (the workout builder's "Add step" and "Remove")."""

import json

import pytest
from conftest import BASE_PLAN

from garmin_planner.plan import PlanError, parse_plan_text
from garmin_planner.plan_edit import delete_step_text, insert_step_text, preset_step

COMMENTED = BASE_PLAN.replace("  - date: 2026-12-02\n", "  # interval day\n  - date: 2026-12-02   # Wednesday\n")
RUN = "2026-12-02-running"


def added_lines(a, b):
    old = a.splitlines()
    return [x for x in b.splitlines() if x not in old]


def test_presets_copy_targets_from_the_workout_or_plan():
    plan = parse_plan_text(BASE_PLAN)
    assert preset_step(plan, RUN, "warmup") == {"type": "warmup", "duration": "10min", "target": {"pace": "5:30-5:50"}}
    assert preset_step(plan, RUN, "recovery")["target"] == {"hr": "120-150"}  # found inside the repeat block
    assert preset_step(plan, RUN, "rest") == {"type": "rest", "duration": "1min"}
    assert preset_step(plan, "2026-12-06-cycling", "recovery")["target"] == {"power_zone": 1}  # nothing to copy
    assert "target" not in preset_step(plan, "2026-11-30-strength", "cooldown")  # gym steps need none
    rep = preset_step(plan, RUN, "repeat")
    assert rep["count"] == 4 and [s["type"] for s in rep["steps"]] == ["interval", "recovery"]


def test_insert_after_a_step_keeps_everything_else():
    plan = parse_plan_text(COMMENTED)
    step = preset_step(plan, RUN, "interval")
    new, plan, path = insert_step_text(COMMENTED, RUN, ["steps", 0], step)
    assert path == ["steps", 1]
    assert added_lines(COMMENTED, new) == ['      - {type: interval, duration: 5min, target: {pace: "3:56-4:02"}}']
    assert "# interval day" in new and "# Wednesday" in new
    assert [s.type for s in plan.sessions[1].steps] == ["warmup", "interval", "repeat", "cooldown"]


def test_insert_inside_a_repeat_and_at_the_end():
    plan = parse_plan_text(BASE_PLAN)
    new, plan, path = insert_step_text(BASE_PLAN, RUN, ["steps", 1, "steps", 1], preset_step(plan, RUN, "rest"))
    assert path == ["steps", 1, "steps", 2]
    assert added_lines(BASE_PLAN, new) == ["          - {type: rest, duration: 1min}"]
    new2, plan2, path2 = insert_step_text(new, RUN, None, preset_step(plan, RUN, "cooldown"))
    assert path2 == ["steps", 3] and plan2.sessions[1].steps[-1].type == "cooldown"


def test_a_new_repeat_inside_a_repeat_goes_after_the_block():
    plan = parse_plan_text(BASE_PLAN)
    new, plan, path = insert_step_text(BASE_PLAN, RUN, ["steps", 1, "steps", 0], preset_step(plan, RUN, "repeat"))
    assert path == ["steps", 2] and plan.sessions[1].steps[2].type == "repeat"


def test_delete_steps_and_blocks():
    new, plan = delete_step_text(COMMENTED, RUN, ["steps", 1, "steps", 1])
    assert "recovery" not in new.split("# interval day")[1].split("2026-12-06")[0]
    assert len(plan.sessions[1].steps[1].steps) == 1
    new, plan = delete_step_text(COMMENTED, RUN, ["steps", 1])  # the whole repeat block
    assert [s.type for s in plan.sessions[1].steps] == ["warmup", "cooldown"]
    assert "count: 5" not in new and "# interval day" in new


@pytest.mark.parametrize("path, msg", [
    (["steps", 1, "steps", 0], None),
    (["steps", 9], "not in the plan file"),
    (["steps", "x"], "not a step"),
])
def test_delete_rules(path, msg):
    if msg is None:  # a block with one step left can't lose it
        one, _ = delete_step_text(BASE_PLAN, RUN, ["steps", 1, "steps", 1])
        with pytest.raises(PlanError, match="only step"):
            delete_step_text(one, RUN, path)
    else:
        with pytest.raises(PlanError, match=msg):
            delete_step_text(BASE_PLAN, RUN, path)


def test_switch_a_step_between_time_and_distance():
    from garmin_planner.plan_edit import edit_session_text, session_fields

    plan = parse_plan_text(BASE_PLAN)
    warm = session_fields(plan, RUN)["steps"][0]["fields"][0]
    assert warm["path"] == ["steps", 0, "duration"] and warm["alt"] == ["steps", 0, "distance"]
    new, plan, _ = edit_session_text(BASE_PLAN, RUN, [{"path": ["steps", 0, "duration"], "value": ""},
                                                      {"path": ["steps", 0, "distance"], "value": "3km"}])
    w = plan.sessions[1].steps[0]
    assert (w.duration, w.distance) == (None, "3km")
    assert added_lines(BASE_PLAN, new) == ['      - {type: warmup, target: {pace: "5:30-5:50"}, distance: "3km"}']
    back, plan, _ = edit_session_text(new, RUN, [{"path": ["steps", 0, "distance"], "value": ""},
                                                 {"path": ["steps", 0, "duration"], "value": "15min"}])
    assert plan.sessions[1].steps[0].duration == "15min" and plan.sessions[1].steps[0].distance is None
    with pytest.raises(PlanError, match="exactly one"):  # clearing both is refused
        edit_session_text(BASE_PLAN, RUN, [{"path": ["steps", 0, "duration"], "value": ""}])


def test_move_steps_keeps_their_text():
    from garmin_planner.plan_edit import move_step_text

    text = COMMENTED.replace("      - {type: cooldown, duration: 10min, target: {pace: \"5:30-6:00\"}}",
                             "      - {type: cooldown, duration: 10min, target: {pace: \"5:30-6:00\"}}   # easy")
    new, plan, path = move_step_text(text, RUN, ["steps", 2], 0)  # cool-down to the front
    assert path == ["steps", 0]
    assert [s.type for s in plan.sessions[1].steps] == ["cooldown", "warmup", "repeat"]
    assert sorted(new.splitlines()) == sorted(text.splitlines())  # same lines, new order
    assert "# easy" in new
    new, plan, path = move_step_text(text, RUN, ["steps", 1], 2)  # the whole repeat block after the cool-down
    assert [s.type for s in plan.sessions[1].steps] == ["warmup", "cooldown", "repeat"]
    assert "        count: 5" in new and sorted(new.splitlines()) == sorted(text.splitlines())
    new, plan, path = move_step_text(text, RUN, ["steps", 1, "steps", 1], 0)  # inside the block
    assert [s.type for s in plan.sessions[1].steps[1].steps] == ["recovery", "interval"] and path == ["steps", 1, "steps", 0]
    with pytest.raises(PlanError, match="position"):
        move_step_text(text, RUN, ["steps", 0], 7)


def test_move_in_flow_lists_and_json():
    from garmin_planner.plan_edit import move_step_text

    flow = BASE_PLAN.replace(
        "    steps:\n      - {type: warmup, duration: 15min, target: {hr: \"130-150\"}}\n"
        "      - {type: interval, duration: 20min, target: {pace: \"4:15-4:20\"}}\n"
        "      - {type: cooldown, duration: 10min, target: {hr: \"120-145\"}}\n",
        "    steps: [{type: warmup, duration: 15min, target: {hr: \"130-150\"}}, {type: interval, duration: 20min, "
        "target: {pace: \"4:15-4:20\"}}, {type: cooldown, duration: 10min, target: {hr: \"120-145\"}}]\n")
    new, plan, _ = move_step_text(flow, "2026-12-09-running", ["steps", 0], 2)
    assert [s.type for s in plan.sessions[3].steps] == ["interval", "cooldown", "warmup"]
    data = json.dumps(parse_plan_text(BASE_PLAN).model_dump(mode="json", exclude_none=True), indent=2)
    new, plan, _ = move_step_text(data, RUN, ["steps", 2], 1)
    assert [s["type"] for s in json.loads(new)["sessions"][1]["steps"]] == ["warmup", "cooldown", "repeat"]


def test_json_plans_get_json_steps():
    data = parse_plan_text(BASE_PLAN).model_dump(mode="json", exclude_none=True)
    text = json.dumps(data, indent=2)
    plan = parse_plan_text(text)
    new, plan, _ = insert_step_text(text, RUN, ["steps", 0], preset_step(plan, RUN, "rest"))
    assert json.loads(new)["sessions"][1]["steps"][1] == {"type": "rest", "duration": "1min"}
