"""Configuration and filesystem locations.

Everything is resolved from an explicit config directory, never from the
current working directory, so the server behaves the same when launched by
Claude Code, Claude Desktop, or a terminal.

Config directory: ``$GARMIN_PLANNER_HOME`` if set, else ``~/.config/garmin-planner``.
Optional ``config.toml`` in that directory:

    plans_dir = "C:/path/to/repo/plans"   # where plan files live (default: <config>/plans)
    horizon_days = 7                      # rolling scheduling window
    token_backend = "keyring"             # or "file"
"""

from __future__ import annotations

import logging
import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

ENV_HOME = "GARMIN_PLANNER_HOME"
ENV_PLANS_DIR = "GARMIN_PLANNER_PLANS_DIR"
ENV_HORIZON = "GARMIN_PLANNER_HORIZON_DAYS"
DEFAULT_HORIZON_DAYS = 7


def config_dir() -> Path:
    raw = os.environ.get(ENV_HOME)
    path = Path(raw).expanduser() if raw else Path.home() / ".config" / "garmin-planner"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass(frozen=True)
class Settings:
    home: Path
    plans_dir: Path
    horizon_days: int
    token_backend: str  # "keyring" | "file"

    @property
    def log_file(self) -> Path:
        return self.home / "logs" / "garmin-planner.log"

    @property
    def token_file(self) -> Path:
        return self.home / "tokens.json"


def _env(name: str) -> str | None:
    """An environment setting, or None when unset, empty, or an unfilled placeholder (a Claude Desktop extension
    passes "${user_config.x}" through as-is when the user left the field empty)."""
    v = (os.environ.get(name) or "").strip()
    return v if v and not v.startswith("${") else None


def load_settings() -> Settings:
    """config.toml, with $GARMIN_PLANNER_PLANS_DIR and $GARMIN_PLANNER_HORIZON_DAYS on top (the Claude Desktop
    extension sets those from its settings)."""
    home = config_dir()
    data: dict = {}
    cfg = home / "config.toml"
    if cfg.exists():
        data = tomllib.loads(cfg.read_text(encoding="utf-8"))
    plans_dir = Path(_env(ENV_PLANS_DIR) or data.get("plans_dir") or home / "plans").expanduser()
    horizon = int(float(_env(ENV_HORIZON) or data.get("horizon_days", DEFAULT_HORIZON_DAYS)))
    if not 1 <= horizon <= 14:
        raise ValueError(f"horizon_days must be between 1 and 14, got {horizon}")
    backend = data.get("token_backend", "keyring")
    if backend not in ("keyring", "file"):
        raise ValueError(f"token_backend must be 'keyring' or 'file', got {backend!r}")
    return Settings(home=home, plans_dir=plans_dir, horizon_days=horizon, token_backend=backend)


def write_settings(**updates: object) -> Path:
    """Merge ``updates`` into config.toml (flat string/int keys only)."""
    home = config_dir()
    cfg = home / "config.toml"
    data: dict = tomllib.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}
    data.update({k: v for k, v in updates.items() if v is not None})
    lines = []
    for key, value in data.items():
        if isinstance(value, str):
            escaped = value.replace("\\", "/").replace('"', '\\"')
            lines.append(f'{key} = "{escaped}"')
        else:
            lines.append(f"{key} = {value}")
    cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cfg


def setup_logging(settings: Settings, *, to_stderr: bool = True) -> None:
    """Log to a file (and stderr). Never to stdout: stdout carries MCP messages."""
    settings.log_file.parent.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.FileHandler(settings.log_file, encoding="utf-8")]
    if to_stderr:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    # The Garmin library can log request details at DEBUG; keep it quiet.
    logging.getLogger("garminconnect").setLevel(logging.WARNING)
