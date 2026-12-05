# garmin-planner

Design structured training plans (running, cycling, strength) as version-controlled YAML files and
schedule them as workouts on your Garmin Connect calendar, so they sync to your watch. Driven in
natural language from **Claude Code** or **Claude Desktop** through an MCP server.

> Uses the unofficial [python-garminconnect](https://github.com/cyberjunky/python-garminconnect)
> library (pinned to 0.3.20). Garmin's official Training API is business-only. All Garmin access
> goes through `src/garmin_planner/garmin_client.py`, so if the library breaks, only that file changes.

## How it works

1. You (or Claude) write a plan file in `plans/`.
2. `validate_plan` checks it offline and prints every date → session → step with exact targets.
3. `apply_plan` does a **dry run** against your Garmin calendar and returns the exact changes plus a
   `confirmation_code`. Nothing is written until it is called again with `confirm=true` and that code.
4. **Rolling 7-day window:** only sessions from today through the next 6 days are put on Garmin, so
   the watch never fills up. Run `apply_plan` again (daily or every few days) to roll the window forward.

**Safety rules built into the tools**

- Every workout this tool creates is named `[plan:<plan-id>] <title>` and carries a hidden marker
  in its description. Only those workouts are ever changed or deleted; your own workouts are listed
  but never touched.
- Re-running a plan is idempotent: identical sessions are kept, edited or moved sessions are
  replaced, and sessions deleted from the plan are removed. Nothing is ever duplicated.
- Dates before today are never changed by `apply_plan`.
- Deletes (`delete_scheduled_workout`, `clear_plan`) are also dry run first, then confirm + code.
- If Garmin rejects a schedule (e.g. a calendar/watch limit), the half-created workout is rolled
  back and the error says so.

## Install as a Claude Desktop extension (one click)

1. Download `training-planner-<version>.mcpb` from the
   [latest release](https://github.com/RobVer/training-planner/releases/latest). In Claude Desktop open
   **Settings > Desktop app > Extensions > Advanced settings > Install Extension...** and choose the file (dragging it onto
   the Extensions page works too). Double-clicking the file only works if your system links `.mcpb` files to
   Claude; on Windows it usually asks which program to use. Claude Desktop shows
   **Training Planner (for Garmin Connect)**.
2. Choose a folder for your plans (default: Documents/Training plans) and how many days ahead go to Garmin
   (default 7), then Install. No Python, uv or terminal needed: Claude Desktop's uv runtime downloads Python
   and the locked dependencies into the extension's own environment on first start.
3. Ask Claude for a training program. Claude first checks your Garmin connection; if you're not signed in it
   opens the planner on the Connect Garmin form (two-factor codes work there; you can also use
   **Settings > Garmin > Connect Garmin** any time). It then asks the start date and how you want the program
   set up before it writes the plan. The session is kept in your system's credential store (a file in the
   config folder on systems without one).

**Updates:** installed extensions don't update themselves. Once a day the planner asks GitHub for the newest
release (nothing about you or your training is sent) and shows a notice when there is one; Claude mentions it
too. Download the new `.mcpb`, click **Stop the planner to update** in that notice (or close the planner tabs),
and install it the same way, over the old one: your settings, plans and Garmin sign-in are kept. Switch the
check off in the extension's settings ("Tell me when a new version is out").

If installing fails with **EPERM / operation not permitted**, the planner is still running from the extension's
folder and Windows won't replace files in use. It stops by itself a few minutes after Claude Desktop is closed and
no planner tab is open; or restart the computer, or end the Training Planner `python.exe` in Task Manager. (Up to
0.2.0 the planner kept running for two hours; from 0.2.1 on it stops after a few minutes.)

Build the package yourself: `uv run python extension/build.py` writes `manifest.json` (tools and version from
the code), validates it and packs `dist/training-planner-<version>.mcpb` (needs Node.js for `npx`).
If you also registered the server by hand (below), remove that entry so the tools don't appear twice.

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.13 (uv installs it if needed).

In the commands below, `<repo>` is the absolute path to your clone of this repository
(e.g. `C:/Users/<you>/Documents/Projects/garmin-planner` or `/Users/<you>/code/garmin-planner`).

```powershell
cd <repo>
uv sync
uv run garmin-planner config --plans-dir "<repo>/plans"
uv run garmin-planner login      # email, password (hidden), MFA code if asked; or use the planner page
uv run garmin-planner status     # checks the session and counts this week's scheduled workouts
```

### Configuration and files

Everything is resolved from the config directory, never from the current directory:
`%USERPROFILE%\.config\garmin-planner\` (macOS/Linux: `~/.config/garmin-planner/`), or
`GARMIN_PLANNER_HOME` if set.

| File | Purpose |
|---|---|
| `config.toml` | `plans_dir`, `horizon_days` (default 7, max 14), `token_backend` (`keyring` or `file`) |
| `logs/garmin-planner.log` | Log file (the server never writes logs to stdout) |
| `tokens.json` | Only with `token_backend = "file"` |

### Authentication

- You enter credentials in one of two places, never in a chat with Claude: the planner page
  (Settings > Garmin > **Connect Garmin**: email, password, then the MFA code if Garmin asks), or
  `garmin-planner login` in a terminal. Both use the same code (`signin.py`). The password goes straight
  to Garmin and is never stored or logged; only the resulting Garmin session is saved, in the OS keychain
  (Windows Credential Manager / macOS Keychain, service name `garmin-planner`) or `tokens.json`.
- The planner page's sign-in only answers requests from its own page on 127.0.0.1 (Host and Origin are
  checked), and stops after 5 failed attempts in 15 minutes, since Garmin locks accounts that keep failing.
- The MCP server never prompts. If the session is missing or expired, every Garmin tool says to connect
  Garmin in the planner or run `garmin-planner login`. The library refreshes tokens automatically and the
  refreshed session is saved back.
- If Garmin returns **429 / rate limited**, wait at least an hour. Repeated login attempts can lock the
  account for longer.
- `garmin-planner logout`, or **Sign out of Garmin** in the planner's Settings, deletes the stored session.

## Register the MCP server

The server speaks MCP over stdio and is started by one absolute-path command:

```
uv run --directory <repo> python -m garmin_planner.server
```

### Claude Code

```powershell
claude mcp add --scope user garmin-planner -- uv run --directory <repo> python -m garmin_planner.server
```

Check with `claude mcp list` or `/mcp` inside Claude Code.

### Claude Desktop

Edit `claude_desktop_config.json` (Settings → Developer → Edit Config):

- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`
- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "garmin-planner": {
      "command": "C:\\Users\\<you>\\.local\\bin\\uv.exe",
      "args": [
        "run",
        "--directory",
        "<repo>",
        "python",
        "-m",
        "garmin_planner.server"
      ],
      "env": {
        "GARMIN_PLANNER_HOME": "C:\\Users\\<you>\\.config\\garmin-planner"
      }
    }
  }
}
```

Claude Desktop does not inherit your shell's PATH or environment, so use the absolute path to `uv`
(`where uv` on Windows, `which uv` on macOS, e.g. `/Users/<you>/.local/bin/uv`). Restart Claude
Desktop after editing.

## Visual planner

A local web app shows the plan as a week-by-day calendar: every session with its steps, targets and
an intensity profile, and the rolling Garmin window highlighted.

- **New programs open automatically:** when you ask Claude for a program, it saves the plan with
  `save_plan`, which shows it in the planner straight away. If a planner tab is already open, that tab
  switches to the new plan instead of a new tab opening.
- **From Claude:** ask "show me the plan" / "open the planner". Claude calls `open_planner_app`, which
  starts the app inside the MCP server and opens your browser. This works the same in Claude Code and
  Claude Desktop. The app stays up while the MCP server runs.
- **From a terminal:** `uv run garmin-planner ui [plan.yaml]`; stop it with `uv run garmin-planner ui --stop`.
- URL: `http://127.0.0.1:8765/` (the next free port if 8765 is taken; override with `GARMIN_PLANNER_PORT`).
  It only listens on 127.0.0.1.
- **Runs on its own and updates itself:** the planner is a small background program, separate from
  Claude. Claude Code, Claude Desktop and the CLI start it when needed. When its code changes it checks the
  new code loads, restarts itself on the same address within a few seconds, and open tabs reload. No
  need to restart Claude. It exits after two hours without use. Its address and process id are in
  `webapp.json` in the config directory.

Live controls (when signed in to Garmin): **Check against Garmin** (dry run, marks each session
*On Garmin* / *To create* / *To update*), **Write to Garmin** (two clicks: the second confirms exactly
the previewed changes, using the same confirmation code as the MCP tools), **Remove plan from
Garmin** (dry run list, then confirm), and **Recent activities**. The page reloads by itself when
the plan file changes, so edits made through Claude show up immediately.

Editing in the page writes to the plan file, never straight to Garmin: drag a workout to another day,
or select it and use **Edit workout** (title, notes, durations, distances, targets, repeat counts,
sets/reps/weights) or **Skip…** (adds `skipped: <reason>` to the session). Only the changed values are
rewritten, so comments and layout stay as they are; every edit has an Undo. A skipped session stays in
the plan but is not sent to Garmin (an already-sent copy is removed on the next send) and is left out
of the totals, the weekly load and the done/missed count.

**Settings → Training thresholds** reads FTP, running lactate threshold, max/resting heart rate, the 5k
race prediction and VO2 max from Garmin Connect (read-only; Garmin stays the source of truth, edit them
there and press Refresh). The plan can follow them, each with a preview and Undo: **Use … W in this
plan** sets `athlete.ftp_w` (targets in % FTP follow), and **Fit paces to …** scales every pace target
from today on by new 5k time / old 5k time and records the new time as `athlete.run_5k`. Past workouts
and heart-rate targets are never changed.


## Tools

| Tool | Writes to Garmin? | What it does |
|---|---|---|
| `open_planner_app` | no | Start the local visual planner and open it in the browser |
| `list_plans`, `get_plan` | no | Plan files in `plans_dir` |
| `save_plan` | no (local file) | Validate and save a plan (format documented in its description) |
| `validate_plan` | no | Errors/warnings + full date → session → steps preview |
| `find_exercises` | no | Search Garmin's strength-exercise catalog |
| `list_scheduled_workouts` | no | Everything on the calendar in a date range (managed vs manual) |
| `get_recent_activities` | no | Recent activities (pace, HR, power, training effect) to adapt plans |
| `apply_plan` | yes, after confirm | Rolling-window create/replace/remove for one plan |
| `create_workout`, `schedule_workout` | yes, after confirm | One session at a time (prefer `apply_plan`) |
| `delete_scheduled_workout` | yes, after confirm | One managed workout |
| `clear_plan` | yes, after confirm | All of a plan's workouts from today on (optionally past ones too) |

## Plan format

See [`plans/example.yaml`](plans/example.yaml) for every feature.

- `sport`: `running` | `cycling` | `swimming` | `strength` | `hiit` | `cardio` | `yoga` | `pilates` |
  `mobility` | `other`. Each sport's Garmin type, allowed targets and web colour are defined in
  `src/garmin_planner/sports.py`; adding a sport is one entry there.
- Swimming: `pool_length_m` per session (default `athlete.pool_length_m`, 25), `stroke` (free,
  backstroke, breaststroke, fly, im, mixed, any, drill, ...) and `equipment` (fins, kickboard, paddles,
  pull_buoy, snorkel) per step, rests at the wall as `{type: rest, duration: 15s}`. Targets:
  `swim_intensity` (easy, hard, ...) or `css_offset` (s/100 m relative to the CSS set in Garmin).
  `athlete.swim_css: "1:45"` improves duration estimates.
- Steps: `warmup`, `interval`, `recovery`, `rest`, `cooldown` ending on `duration` (`90s`, `15min`,
  `4:30`), `distance` (`400m`, `1km`) or `lap_button: true`; `repeat` with `count` and nested
  `steps` (optional `skip_last_rest`); `exercise` (strength) with `sets`, `reps` or `duration`,
  `rest`, optional `weight_kg`.
- Display-only extras: `week_labels: {4: Deload}`.
- `athlete.blocked_weekdays`: only for days with no training at all; every session on those days is
  rejected. A fixed commitment such as an evening class doesn't need it.
- Targets (exactly one): `pace: "3:56-4:02"` (min/km), `hr: "150-165"` (bpm), `hr_zone: 2`,
  `power: "250-270"` (W), `power_pct_ftp: "88-94"` (needs `athlete.ftp_w`), `power_zone: 3`.
- Relative targets follow your thresholds, so they move when your fitness changes:
  `pace_pct_threshold: "102-105"` (% of threshold speed, above 100 is faster) and `pace_zone: 4`
  (1 Recovery, 2 Endurance, 3 Tempo, 4 Threshold, 5 VO2max) need `athlete.threshold_pace: "4:10"`;
  `hr_pct_threshold: "90-95"` needs `athlete.threshold_hr: 170`. Garmin always receives the absolute
  pace or heart rate. **Settings → Training thresholds → Use these in this plan** copies your lactate
  threshold from Garmin into the plan (preview and Undo).
- In the workout editor each step's **Target** has a dropdown for how you want to set it; switching keeps
  the effort where it can, and the line underneath shows what your watch will get.
- Rules enforced: every running/cycling step except `rest` needs a target (no "easy"/"moderate");
  sessions on `athlete.blocked_weekdays` are rejected; exercise names must exist in Garmin's catalog.

## CLI

```powershell
uv run garmin-planner preview 5k-block-2026-11-30.yaml   # offline full preview
uv run garmin-planner apply 5k-block-2026-11-30.yaml     # dry run, then type 'yes' to write
```

## Tests

```powershell
uv run pytest
```

Unit tests cover plan validation, plan → Garmin step mapping, and the apply/clear logic against an
in-memory fake Garmin client. `test_server_stdio.py` starts the real server over stdio, lists its
tools and calls a few of them. No test contacts Garmin.

## Known limitations

- Unofficial API: Garmin can change or block it at any time (in March 2026 a login change broke
  older versions). Pin and upgrade `garminconnect` deliberately.
- Calendar items are read via the month calendar endpoint. Field names were taken from the library,
  so the first real `list_scheduled_workouts` call is the check that they match your account.
- Duration estimates are approximate (strength assumes ~4 s per rep).
