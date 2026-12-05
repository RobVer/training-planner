"""Command-line entry point: login/logout/status/config/preview/apply.

Authentication only ever happens here (interactive, in a terminal). The MCP
server reads the stored session and never prompts.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from . import service
from .config import load_settings, setup_logging, write_settings
from .garmin_client import GarminError, RealGarminClient
from .mapping import plan_preview
from .plan import load_plan_file, validate
from .tokens import TokenStore


def cmd_login(args) -> int:
    from .signin import SignIn

    settings = load_settings()
    repo_dir = Path(__file__).resolve().parents[2].as_posix()
    no_tty = ("\nLogin needs an interactive terminal for the password and MFA prompts. Open PowerShell or "
              f"Windows Terminal and run:\n  uv run --directory {repo_dir} "
              "garmin-planner login\n(or connect Garmin in the planner: Settings, then Garmin)")
    signin = SignIn(settings)
    try:
        email = args.email or input("Garmin email: ").strip()
        password = getpass.getpass("Garmin password (not shown, not stored): ")
    except EOFError:
        print(no_tty, file=sys.stderr)
        return 2
    try:
        out = signin.start(email, password)
        password = ""  # noqa: F841 - drop the reference
        if out.get("mfa"):
            try:
                code = input("MFA code from Garmin (email/app): ").strip()
            except EOFError:
                print(no_tty, file=sys.stderr)
                return 2
            out = signin.finish(out["pending"], code)
    except GarminError as e:
        print(f"Login failed: {e}", file=sys.stderr)
        return 1
    where = "OS keychain" if settings.token_backend == "keyring" else str(settings.token_file)
    print(f"Signed in as {out.get('name') or email}. Session stored in {where}.")
    return 0


def cmd_logout(args) -> int:
    TokenStore(load_settings()).clear()
    print("Stored Garmin session removed.")
    return 0


def cmd_status(args) -> int:
    settings = load_settings()
    print(f"Config dir : {settings.home}")
    print(f"Plans dir  : {settings.plans_dir}")
    print(f"Horizon    : {settings.horizon_days} days")
    print(f"Tokens     : {settings.token_backend}")
    print(f"Log file   : {settings.log_file}")
    if TokenStore(settings).load() is None:
        print("Garmin     : not signed in (run `garmin-planner login`)")
        return 1
    try:
        from datetime import date, timedelta

        n = len(RealGarminClient(settings).list_scheduled(date.today(), date.today() + timedelta(days=6)))
        print(f"Garmin     : signed in; {n} workout(s) scheduled in the next 7 days")
    except GarminError as e:
        print(f"Garmin     : {e}")
        return 1
    return 0


def cmd_config(args) -> int:
    updates = {}
    if args.plans_dir:
        updates["plans_dir"] = str(Path(args.plans_dir).expanduser().resolve())
    if args.horizon_days:
        updates["horizon_days"] = args.horizon_days
    if args.token_backend:
        updates["token_backend"] = args.token_backend
    path = write_settings(**updates)
    print(f"Wrote {path}")
    return cmd_status_offline()


def cmd_status_offline() -> int:
    s = load_settings()
    print(f"plans_dir={s.plans_dir} horizon_days={s.horizon_days} token_backend={s.token_backend}")
    return 0


def _plan_path(arg: str) -> Path:
    p = Path(arg).expanduser()
    return p if p.exists() else load_settings().plans_dir / arg


def cmd_preview(args) -> int:
    report = validate(load_plan_file(_plan_path(args.plan)))
    if not report.ok:
        print("INVALID:\n" + "\n".join(f"- {e}" for e in report.errors))
        return 1
    for w in report.warnings:
        print(f"warning: {w}")
    print(plan_preview(report.plan))
    return 0


def cmd_apply(args) -> int:
    settings = load_settings()
    report = validate(load_plan_file(_plan_path(args.plan)))
    if not report.ok:
        print("INVALID:\n" + "\n".join(f"- {e}" for e in report.errors))
        return 1
    client = RealGarminClient(settings)
    horizon = args.horizon_days or settings.horizon_days
    try:
        cs = service.compute_changes(report.plan, client, horizon_days=horizon)
        print(cs.render())
        if not cs.has_changes:
            return 0
        if input("Write exactly these changes to Garmin? Type 'yes': ").strip().lower() != "yes":
            print("Aborted; nothing written.")
            return 1
        print(service.apply_plan(report.plan, client, horizon_days=horizon, confirm=True,
                                 confirmation_code=cs.confirmation_code))
    except (GarminError, service.ConfirmationError) as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


def cmd_ui(args) -> int:
    from . import launcher

    settings = load_settings()
    if args.stop:
        print("Planner app stopped." if launcher.stop(settings) else "The planner app was not running.")
        return 0
    if args.port:
        os.environ["GARMIN_PLANNER_PORT"] = str(args.port)
    try:
        print(launcher.show(settings, args.plan, browser=not args.no_browser))
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    print("It runs in the background and updates itself; stop it with: garmin-planner ui --stop")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="garmin-planner", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("login", help="Sign in to Garmin Connect (interactive, handles MFA)")
    p.add_argument("--email")
    p.set_defaults(fn=cmd_login)
    sub.add_parser("logout", help="Remove the stored Garmin session").set_defaults(fn=cmd_logout)
    sub.add_parser("status", help="Show config and check the Garmin session").set_defaults(fn=cmd_status)
    p = sub.add_parser("config", help="Set plans_dir / horizon_days / token_backend")
    p.add_argument("--plans-dir")
    p.add_argument("--horizon-days", type=int)
    p.add_argument("--token-backend", choices=["keyring", "file"])
    p.set_defaults(fn=cmd_config)
    p = sub.add_parser("preview", help="Validate a plan and print the full preview (offline)")
    p.add_argument("plan")
    p.set_defaults(fn=cmd_preview)
    p = sub.add_parser("apply", help="Dry-run a plan against Garmin, then write after typing 'yes'")
    p.add_argument("plan")
    p.add_argument("--horizon-days", type=int)
    p.set_defaults(fn=cmd_apply)
    p = sub.add_parser("ui", help="Run the visual planner locally and open it in the browser")
    p.add_argument("plan", nargs="?", help="plan file name (default: most recently edited)")
    p.add_argument("--port", type=int, help="port to start on if not running (default 8765)")
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--stop", action="store_true", help="stop the background planner app")
    p.set_defaults(fn=cmd_ui)
    args = parser.parse_args(argv)
    setup_logging(load_settings(), to_stderr=False)
    return args.fn(args)
