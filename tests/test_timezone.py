"""'Today' follows the plan's timezone when it sets one, otherwise this computer's clock (never a fixed city)."""

from datetime import datetime

import pytest
from conftest import BASE_PLAN

from garmin_planner import service
from garmin_planner.plan import PlanError, parse_plan_text


def test_no_timezone_means_this_computer():
    plan = parse_plan_text(BASE_PLAN)  # the test plan sets none
    assert plan.timezone is None
    assert service.today_in(plan.timezone) == datetime.now().astimezone().date()


def test_a_plan_can_set_its_timezone():
    plan = parse_plan_text(BASE_PLAN.replace("start_date: 2026-11-30\n", "start_date: 2026-11-30\ntimezone: America/New_York\n"))
    assert plan.timezone == "America/New_York"
    assert service.today_in(plan.timezone) is not None


def test_unknown_timezone_is_refused():
    with pytest.raises(PlanError, match="unknown timezone"):
        parse_plan_text(BASE_PLAN.replace("start_date: 2026-11-30\n", "start_date: 2026-11-30\ntimezone: Mars/Olympus\n"))


def test_mcp_tools_no_longer_assume_amsterdam():
    import inspect

    from garmin_planner import server

    assert "Europe/Amsterdam\")" not in inspect.getsource(server)
