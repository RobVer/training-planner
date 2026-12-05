import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

BASE_PLAN = """
version: 1
id: test-plan
name: Test plan
start_date: 2026-11-30
athlete:
  ftp_w: 295
  blocked_weekdays: [tuesday]
sessions:
  - date: 2026-11-30
    sport: strength
    title: Bench day
    steps:
      - {type: warmup, duration: 8min}
      - {type: exercise, exercise: Barbell Bench Press, sets: 4, reps: 5, rest: 3min, weight_kg: 80}
  - date: 2026-12-02
    sport: running
    title: 5x1km
    steps:
      - {type: warmup, duration: 15min, target: {pace: "5:30-5:50"}}
      - type: repeat
        count: 5
        steps:
          - {type: interval, distance: 1km, target: {pace: "3:56-4:02"}}
          - {type: recovery, duration: 2min, target: {hr: "120-150"}}
      - {type: cooldown, duration: 10min, target: {pace: "5:30-6:00"}}
  - date: 2026-12-06
    sport: cycling
    title: Z2 ride
    steps:
      - {type: warmup, duration: 10min, target: {power_pct_ftp: "50-60"}}
      - {type: interval, duration: 90min, target: {power_pct_ftp: "65-75"}}
      - {type: cooldown, duration: 5min, target: {power: "120-150"}}
  - date: 2026-12-09
    sport: running
    title: Tempo
    steps:
      - {type: warmup, duration: 15min, target: {hr: "130-150"}}
      - {type: interval, duration: 20min, target: {pace: "4:15-4:20"}}
      - {type: cooldown, duration: 10min, target: {hr: "120-145"}}
"""


@pytest.fixture
def plan_text() -> str:
    return BASE_PLAN


@pytest.fixture
def plan(plan_text):
    from garmin_planner.plan import validate

    report = validate(plan_text)
    assert report.ok, report.errors
    return report.plan


@pytest.fixture(autouse=True)
def no_update_check(monkeypatch):
    """Tests never ask GitHub for releases (tests of the check itself switch it back on)."""
    monkeypatch.setenv("GARMIN_PLANNER_UPDATE_CHECK", "false")
