"""'Make it easier' for a low-readiness day: lighter targets, one rep fewer, lighter gym loads."""

import pytest
from conftest import BASE_PLAN

from garmin_planner.plan import PlanError, parse_plan_text
from garmin_planner.plan_edit import ease_session_text

RUN = "2026-12-02-running"   # warm-up, 5x(1 km @ 3:56-4:02, recovery @ hr), cool-down
RIDE = "2026-12-06-cycling"  # 90 min @ 65-75 % FTP
GYM = "2026-11-30-strength"  # bench 4x5 @ 80 kg


def test_intervals_get_slower_and_one_rep_fewer():
    new, plan, said = ease_session_text(BASE_PLAN, RUN)
    rep = plan.sessions[1].steps[1]
    assert rep.count == 4 and rep.steps[0].target.pace == "4:08-4:14"      # 5 % slower
    assert rep.steps[1].target.hr == "120-150"                            # recoveries stay as they are
    assert plan.sessions[1].steps[0].target.pace == "5:30-5:50"           # warm-up too
    assert said == ["Step 2: 5× → 4×", "Step 2.1 interval: 3:56-4:02/km → 4:08-4:14/km"]
    assert sum(a != b for a, b in zip(BASE_PLAN.splitlines(), new.splitlines())) == 2  # only those two lines


def test_percentages_drop_five_points_and_gym_gets_lighter():
    _, plan, _ = ease_session_text(BASE_PLAN, RIDE)
    assert plan.sessions[2].steps[1].target.power_pct_ftp == "60-70"
    _, plan, said = ease_session_text(BASE_PLAN, GYM)
    bench = plan.sessions[0].steps[1]
    assert (bench.sets, bench.weight_kg) == (3, 72.5) and said == ["Step 2 Barbell Bench Press: 4 → 3 sets, 80 → 72.5 kg"]


def test_rpe_and_zones():
    text = BASE_PLAN.replace("rest: 3min, weight_kg: 80}", 'rest: 3min, rpe: "7-8"}').replace(
        'target: {pace: "3:56-4:02"}', "target: {hr_zone: 4}")
    _, plan, _ = ease_session_text(text, GYM)
    assert plan.sessions[0].steps[1].rpe == "6-7"
    _, plan, _ = ease_session_text(text, RUN)
    assert plan.sessions[1].steps[1].steps[0].target.hr_zone == 3


def test_nothing_to_ease():
    text = BASE_PLAN.replace("count: 5", "count: 2").replace('target: {pace: "3:56-4:02"}', "target: {hr_zone: 1}")
    with pytest.raises(PlanError, match="nothing to make easier"):
        ease_session_text(text, RUN)
