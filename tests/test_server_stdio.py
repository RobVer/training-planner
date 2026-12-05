"""Start the real server over stdio (as Claude Code / Desktop do) and talk MCP to it."""

import os
import sys
from pathlib import Path

import anyio
from conftest import BASE_PLAN
from test_launcher import free_port
from mcp import Client
from mcp.client.stdio import StdioServerParameters

EXPECTED_TOOLS = {
    "list_plans", "get_plan", "save_plan", "validate_plan", "find_exercises",
    "list_scheduled_workouts", "get_recent_activities", "apply_plan", "create_workout",
    "schedule_workout", "delete_scheduled_workout", "clear_plan", "open_planner_app", "move_session",
    "get_training_readiness", "get_thresholds", "get_fitness_forecast",
}


def test_server_lists_tools_and_validates_over_stdio(tmp_path: Path):
    # File token backend in an empty temp dir: never reads the real keychain session.
    (tmp_path / "config.toml").write_text('token_backend = "file"\n', encoding="utf-8")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "garmin_planner.server"],
        env={"GARMIN_PLANNER_HOME": str(tmp_path), "GARMIN_PLANNER_NO_BROWSER": "1",
             "GARMIN_PLANNER_PORT": str(free_port())},
        cwd=str(tmp_path),  # prove nothing depends on the working directory
    )

    async def run():
        async with Client(params, read_timeout_seconds=60) as client:
            tools = (await client.list_tools()).tools
            names = {t.name for t in tools}
            assert EXPECTED_TOOLS <= names
            for t in tools:
                assert t.description and len(t.description) > 30, t.name
            apply_schema = next(t for t in tools if t.name == "apply_plan").input_schema
            assert apply_schema["properties"]["confirm"]["default"] is False

            saved = await client.call_tool("save_plan", {"filename": "test.yaml", "content": BASE_PLAN})
            assert not saved.is_error, saved.content
            assert "http://127.0.0.1:" in saved.content[0].text  # save_plan shows it in the planner app
            result = await client.call_tool("validate_plan", {"plan": "test.yaml"})
            text = result.content[0].text
            assert text.startswith("VALID"), text
            assert "Repeat 5x" in text

            bad = await client.call_tool("validate_plan", {"plan": BASE_PLAN.replace("2026-12-02", "2026-12-01")})
            assert bad.is_error and "tuesday is blocked" in bad.content[0].text

            # Garmin tools fail cleanly with the login hint (no token in the temp config dir).
            res = await client.call_tool("list_scheduled_workouts", {"start": "2026-11-30", "end": "2026-12-06"})
            assert res.is_error and "garmin-planner login" in res.content[0].text

    try:
        anyio.run(run)
    finally:  # save_plan started the background planner app; stop it
        from garmin_planner import launcher
        from garmin_planner.config import load_settings

        os.environ['GARMIN_PLANNER_HOME'] = str(tmp_path)
        try:
            launcher.stop(load_settings())
        finally:
            del os.environ['GARMIN_PLANNER_HOME']
    assert (tmp_path / "plans" / "test.yaml").exists()
