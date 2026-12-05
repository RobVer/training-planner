"""Build the Claude Desktop extension: write manifest.json (tools and version taken from the code), check it, and
pack the project into dist/training-planner-<version>.mcpb.

    uv run python extension/build.py           # manifest + pack (needs Node: npx @anthropic-ai/mcpb)
    uv run python extension/build.py --check   # only rewrite and validate the manifest

The extension runs this project with Claude Desktop's uv runtime: Claude Desktop provides uv, uv downloads a
suitable Python and installs the locked dependencies (uv.lock) into the extension's own environment, so a new user
needs no Python, uv or terminal. Garmin sign-in then happens in the planner web app (Settings > Garmin).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_REPO = "https://github.com/RobVer/training-planner"  # the public repo with the releases

DESCRIPTION = "Plan running, cycling and strength training with Claude and put the workouts on your Garmin watch."
LONG_DESCRIPTION = """\
Ask Claude for a training plan (a 5k block, a cycling build, strength alongside endurance) and it writes it as
structured workouts with exact paces, power or heart-rate targets, set from your own Garmin thresholds and training
history. The plan opens in a visual planner in your browser, where you can move, edit, skip or mark workouts done.

- Load checks on your own fitness: hard days back to back, a full leg day before a key session, fatigue vs fitness,
  form on race day, and the easy/hard (80/20) split.
- Today view with Garmin's training readiness, and an option to make a tough workout lighter on a low day.
- Sends the next 7 days of workouts to Garmin Connect (and from there to your watch), only after you confirm.

Sign in to Garmin from the planner (Settings > Garmin > Connect Garmin). Your Garmin session is stored in your
system's credential store on this computer. Uses the unofficial Garmin Connect API (python-garminconnect); not
affiliated with or endorsed by Garmin."""


def tools() -> list[dict[str, str]]:
    """The MCP tools with the first sentence of their description, straight from the server."""
    sys.path.insert(0, str(ROOT / "src"))
    from garmin_planner import server

    out = []
    for t in server.mcp._tool_manager.list_tools():
        first = " ".join((t.description or "").split()).split(". ")[0].rstrip(".") + "."
        out.append({"name": t.name, "description": first})
    return out


def manifest() -> dict:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return {
        "manifest_version": "0.4",
        "name": "training-planner",
        "display_name": "Training Planner (for Garmin Connect)",
        "version": project["version"],
        "description": DESCRIPTION,
        "long_description": LONG_DESCRIPTION,
        "author": {"name": "RobVer", "url": "https://github.com/RobVer"},
        "repository": {"type": "git", "url": f"{PUBLIC_REPO}.git"},
        "homepage": PUBLIC_REPO,
        "support": f"{PUBLIC_REPO}/issues",
        "icon": "icon.png",
        "server": {
            "type": "uv",
            "entry_point": "mcp_server.py",
            "mcp_config": {
                "command": "uv",
                "args": ["run", "--directory", "${__dirname}", "--no-dev", "mcp_server.py"],
                "env": {
                    "GARMIN_PLANNER_PLANS_DIR": "${user_config.plans_dir}",
                    "GARMIN_PLANNER_HORIZON_DAYS": "${user_config.horizon_days}",
                    "GARMIN_PLANNER_UPDATE_CHECK": "${user_config.update_check}",
                },
            },
        },
        "tools": tools(),
        "user_config": {
            "plans_dir": {
                "type": "directory",
                "title": "Folder for your training plans",
                "description": "Where plan files are saved. Pick a folder you back up if you want to keep them.",
                "default": "${DOCUMENTS}/Training plans",
                "required": False,
            },
            "horizon_days": {
                "type": "number",
                "title": "Days ahead to put on Garmin",
                "description": "Only workouts this many days ahead are sent to Garmin Connect at a time (watches hold "
                               "a limited number). Send again later to roll the window forward.",
                "default": 7,
                "min": 1,
                "max": 14,
                "required": False,
            },
            "update_check": {
                "type": "boolean",
                "title": "Tell me when a new version is out",
                "description": "Once a day, ask GitHub for the newest release of this extension (nothing about you or "
                               "your training is sent) and show a notice in the planner when there is one.",
                "default": True,
                "required": False,
            },
        },
        "compatibility": {
            "platforms": ["win32", "darwin", "linux"],
            "runtimes": {"python": project["requires-python"]},
        },
        "keywords": ["training", "running", "cycling", "strength", "garmin", "workouts", "plan"],
    }


def main() -> int:
    m = manifest()
    path = ROOT / "manifest.json"
    path.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path.name}: version {m['version']}, {len(m['tools'])} tools")
    npx = shutil.which("npx")
    if not npx:
        print("npx not found: install Node.js to validate and pack", file=sys.stderr)
        return 1
    run = lambda *a: subprocess.run([npx, "--yes", "@anthropic-ai/mcpb", *a], cwd=ROOT, check=True)  # noqa: E731
    run("validate", "manifest.json")
    if "--check" in sys.argv:
        return 0
    out = ROOT / "dist" / f"training-planner-{m['version']}.mcpb"
    out.parent.mkdir(exist_ok=True)
    run("pack", ".", str(out))
    print(f"packed {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
