"""The workout editor's target maths (web/live/editor-values.js), run in Node without a page."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from garmin_planner import web

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

FORM = {  # what /api/session returns for the editor, trimmed to what the maths uses
    "athlete": {"ftp_w": 295, "threshold_pace_s": 240, "threshold_hr": 175},
    "target_labels": {}, "target_needs": {"pace_pct_threshold": "threshold_pace_s", "pace_zone": "threshold_pace_s",
                                          "hr_pct_threshold": "threshold_hr", "power_pct_ftp": "ftp_w"},
    "pace_zones": {"1": {"name": "Easy", "lo": 70, "hi": 80}, "4": {"name": "Threshold", "lo": 97, "hi": 103}},
    "swim_intensities": ["easy", "moderate"],
}


def run(calls: list[str], form: dict = FORM, garmin: dict | None = None) -> list:
    src = (Path(web.__file__).parent / "live" / "editor-values.js").read_text(encoding="utf-8")
    script = (f"{src}\nconst V = makeEditorValues({json.dumps(form)}, {json.dumps(garmin)});\n"
              f"console.log(JSON.stringify([{', '.join(calls)}]));")
    r = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_switching_target_kind_keeps_the_effort():
    assert run([
        'V.convert("pace", "4:00-4:10", "pace_pct_threshold", "interval")',
        'V.convert("pace_pct_threshold", "96-100", "pace", "interval")',
        'V.convert("power_pct_ftp", "90-95", "power", "interval")',
        'V.convert("hr", "158-166", "hr_pct_threshold", "interval")',
        'V.convert("pace", "4:00-4:05", "pace_zone", "interval")',
    ]) == ["96-100", "4:00-4:10", "266-280", "90-95", 4]


def test_percentages_round_outward_to_cover_the_original_range():
    lo, hi = run(['V.convert("pace", "4:07-4:13", "pace_pct_threshold", "interval")'])[0].split("-")
    assert 240 / (int(lo) / 100) >= 253 and 240 / (int(hi) / 100) <= 247


def test_defaults_when_the_effort_cannot_carry_over():
    no_thresholds = {**FORM, "athlete": {}}
    assert run([
        'V.convert("hr", "150-160", "pace", "warmup")',             # other family: default % of threshold
        'V.convert("pace", "", "hr_zone", "recovery")',
        'V.convert("pace", "", "swim_intensity", "interval")',
    ]) == ["4:53-5:20", 1, "easy"]
    assert run(['V.convert("hr", "150-160", "pace", "warmup")', 'V.missing("power_pct_ftp")'], no_thresholds) == ["", "ftp_w"]


def test_what_the_watch_gets():
    out = run(['V.equiv("pace_pct_threshold", "100-105")', 'V.equiv("power_pct_ftp", "90-95")',
               'V.equiv("hr_zone", 4)', 'V.zoneLabel("pace_zone", 4)'], garmin={"hr_zones": [[0, 1], [2, 3], [4, 5], [158, 166]]})
    assert out == ["Your watch gets 3:49–4:00 /km (threshold 4:00 /km)", "Your watch gets 266–280 W (FTP 295 W)",
                   "Your watch uses your Garmin heart-rate zone 4: 158–166 bpm", "Z4 Threshold · 3:53–4:07 /km"]


def test_garmin_zones_arrive_later():
    assert run(['V.hasGarminZones()', '(V.setGarminZones({power_zones: [[0, 150], [150, null]]}), V.zoneLabel("power_zone", 2))',
                'V.hasGarminZones()']) == [False, "Z2 Endurance · 150+ W", True]


def test_time_and_distance_text():
    assert run(['V.toSec("1h15min")', 'V.toSec("2:30")', 'V.toSec("90s")', 'V.toSec("abc")',
                'V.toMeters("1.5km")', 'V.toMeters("400m")', 'V.fmtEnd("7.5", "min")', 'V.fmtEnd(1.25, "km")',
                'V.fmtEnd("", "m")']) == [4500, 150, 90, None, 1500, 400, "450s", "1.25km", ""]
