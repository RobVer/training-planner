"""Small, safe edits to plan files that keep the author's formatting and comments.

Moving a session changes only the characters of its ``date`` value: the YAML
(or JSON) is parsed into nodes with source positions, the date scalar is
replaced in place, and the result is parsed again and compared with the
original so that nothing except that one date changed. The file is only
written (atomically) when that check and normal plan validation pass.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from .plan import PACE_ZONES, SWIM_INTENSITY, WEEKDAYS, Plan, PlanError, parse_plan_text, validate


@dataclass
class MoveResult:
    title: str
    sport: str
    old_date: date
    new_date: date
    old_key: str
    new_key: str


def _date_value_node(text: str, index: int) -> yaml.ScalarNode:
    root = yaml.compose(text)
    if not isinstance(root, yaml.MappingNode):
        raise PlanError(["plan must be a mapping at top level"])
    sessions = next((v for k, v in root.value if getattr(k, "value", None) == "sessions"), None)
    if not isinstance(sessions, yaml.SequenceNode) or index >= len(sessions.value):
        raise PlanError(["could not find the session in the plan file"])
    item = sessions.value[index]
    node = next((v for k, v in item.value if getattr(k, "value", None) == "date"), None)
    if not isinstance(node, yaml.ScalarNode):
        raise PlanError(["could not find the session's date in the plan file"])
    return node


def _format_like(node: yaml.ScalarNode, new: str) -> str:
    if node.style == '"':
        return f'"{new}"'
    if node.style == "'":
        return f"'{new}'"
    return new


def move_session_text(text: str, key: str, new_date: date) -> tuple[str, Plan, MoveResult]:
    """Return (new text, new plan, result) for moving session `key` to `new_date`. Does not write."""
    plan = parse_plan_text(text)
    index = next((i for i, s in enumerate(plan.sessions) if s.key == key), None)
    if index is None:
        raise PlanError([f"no session with key '{key}' in this plan"])
    session = plan.sessions[index]
    if session.date == new_date:
        raise PlanError([f"'{session.title}' is already on {new_date}"])

    weekday = WEEKDAYS[new_date.weekday()]
    if weekday in plan.athlete.blocked_weekdays:
        label = plan.athlete.blocked_labels.get(weekday)
        raise PlanError([f"{weekday.capitalize()}s are kept free in this plan{f' ({label})' if label else ''}; "
                         "pick another day"])
    if new_date < plan.start_date:
        raise PlanError([f"{new_date} is before the plan starts ({plan.start_date})"])
    new_key = session.id or f"{new_date.isoformat()}-{session.sport}"
    clash = next((s for s in plan.sessions if s is not session and s.key == new_key), None)
    if clash is not None:
        raise PlanError([f"there is already a {session.sport} session on {new_date} ('{clash.title}'); "
                         "move or rename that one first"])

    node = _date_value_node(text, index)
    start, end = node.start_mark.index, node.end_mark.index
    new_text = text[:start] + _format_like(node, new_date.isoformat()) + text[end:]

    # Check that exactly this one date changed, and that the plan is still valid.
    new_plan = parse_plan_text(new_text)
    before = plan.model_dump()
    after = new_plan.model_dump()
    before["sessions"][index]["date"] = new_date
    if before != after:
        raise PlanError(["the edit would change more than this session's date; nothing was saved"])
    report = validate(new_plan)
    if not report.ok:
        raise PlanError(report.errors)
    return new_text, new_plan, MoveResult(session.title, session.sport, session.date, new_date,
                                          session.key, new_plan.sessions[index].key)


def write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def move_session(path: Path, key: str, new_date: date) -> MoveResult:
    """Move one session in a plan file to another date (keeps comments and layout)."""
    text = path.read_bytes().decode("utf-8")  # keep the file's own line endings
    new_text, _, result = move_session_text(text, key, new_date)
    write_atomic(path, new_text)
    return result


# --------------------------------------------------------------------------- editing a session's values
# The web app edits existing values in place (title, notes, durations, distances, targets, repeat counts,
# sets/reps/weights) and can add or remove the session-level 'notes' and 'skipped' keys. Every other
# character of the file stays as it was; the result is parsed again and must equal the original plan
# with exactly the requested values changed.

INT_FIELDS = {"count", "sets", "reps", "hr_zone", "power_zone", "pace_zone", "css_offset"}
FLOAT_FIELDS = {"weight_kg"}
OPTIONAL_KEYS = ("notes", "skipped", "completed")  # session keys that may be added or removed
STEP_LABEL = {"warmup": "Warm-up", "interval": "Interval", "recovery": "Recovery", "rest": "Rest",
              "cooldown": "Cool-down"}
HINTS = {"duration": "e.g. 10min, 90s, 1h15min", "distance": "e.g. 5km, 400m", "pace": "min/km, e.g. 5:30-6:00",
         "hr": "bpm, e.g. 130-150", "power": "watts, e.g. 200-220", "power_pct_ftp": "% of FTP, e.g. 88-94",
         "hr_zone": "1-5", "power_zone": "1-7", "swim_intensity": "e.g. easy, moderate, hard",
         "css_offset": "s per 100 m vs CSS", "rest": "e.g. 2min", "weight_kg": "kg",
         "rpe": "how hard it should feel, 1-10 (e.g. 8, or 7-8)"}
TARGET_NAME = {"pace": "pace", "hr": "heart rate", "hr_zone": "HR zone", "power": "power",
               "power_pct_ftp": "% FTP", "power_zone": "power zone", "swim_intensity": "effort",
               "css_offset": "vs CSS"}


@dataclass
class EditResult:
    title: str
    key: str
    changed: list[str]


def session_fields(plan: Plan, key: str) -> dict:
    """Editable values of one session, for the web app's edit form."""
    from .plan import ExerciseStep, RepeatStep, TimedStep

    s = next((x for x in plan.sessions if x.key == key), None)
    if s is None:
        raise PlanError([f"no session with key '{key}' in this plan"])
    steps: list[dict] = []

    def field(path, kind, value, label):
        return {"path": path, "kind": kind, "value": "" if value is None else str(value), "label": label,
                "hint": HINTS.get(kind, ""), "number": kind in INT_FIELDS or kind in FLOAT_FIELDS}

    def walk(items, prefix, num_prefix, depth):
        for i, st in enumerate(items):
            path, num = [*prefix, i], f"{num_prefix}{i + 1}"
            row = {"num": num, "depth": depth, "fields": []}
            if isinstance(st, RepeatStep):
                row["label"] = "Repeat"
                row["fields"].append(field([*path, "count"], "count", st.count, "times"))
                steps.append(row)
                walk(st.steps, [*path, "steps"], f"{num}.", depth + 1)
                continue
            if isinstance(st, ExerciseStep):
                row["label"] = st.exercise
                row["fields"].append(field([*path, "sets"], "sets", st.sets, "sets"))
                if st.reps is not None:
                    row["fields"].append(field([*path, "reps"], "reps", st.reps, "reps"))
                else:
                    row["fields"].append(field([*path, "duration"], "duration", st.duration, "time"))
                # Load: a weight in kg or an RPE (the editor offers one or the other); empty removes a value
                row["fields"].append(field([*path, "weight_kg"], "weight_kg", st.weight_kg, "kg"))
                row["fields"].append(field([*path, "rest"], "rest", st.rest, "rest"))
                row["fields"].append(field([*path, "rpe"], "rpe", st.rpe, "RPE"))
            elif isinstance(st, TimedStep):
                row["label"] = STEP_LABEL.get(st.type, st.type)
                # A step ends on time or on distance; "alt" is the other one, so the editor can switch between them.
                if st.duration is not None:
                    row["fields"].append({**field([*path, "duration"], "duration", st.duration, "time"),
                                          "alt": [*path, "distance"]})
                elif st.distance is not None:
                    row["fields"].append({**field([*path, "distance"], "distance", st.distance, "distance"),
                                          "alt": [*path, "duration"]})
                # The whole target is one value ({kind: value}), so the editor can switch how it is set
                # (pace, % of threshold, zone, ...). "options" are the kinds this sport allows.
                options = target_options(s.sport)
                if options and (st.target is not None or st.type != "rest"):
                    cur = {}
                    if st.target is not None:
                        k = st.target.chosen()[0]
                        cur = {k: getattr(st.target, k)}
                    row["fields"].append({"path": [*path, "target"], "kind": "target", "value": cur, "label": "target",
                                          "hint": "", "number": False, "options": options})
            steps.append(row)

    walk(s.steps, ["steps"], "", 0)
    a = plan.athlete
    return {"key": s.key, "date": s.date.isoformat(), "sport": s.sport, "title": s.title, "notes": s.notes or "",
            "skipped": s.skipped or "", "completed": bool(s.completed), "steps": steps,
            "athlete": {"ftp_w": a.ftp_w, "threshold_pace_s": a.threshold_pace_s, "threshold_hr": a.threshold_hr},
            "target_needs": NEEDS, "target_labels": TARGET_LABEL,
            "pace_zones": {z: {"name": n, "lo": lo, "hi": hi} for z, (n, lo, hi) in PACE_ZONES.items()},
            "swim_intensities": [k.replace("_", " ") for k in SWIM_INTENSITY]}


# Ways to set a target, per resolved kind the sport allows, in the order the editor lists them.
TARGET_FAMILY = {"pace": ("pace", "pace_pct_threshold", "pace_zone"), "power": ("power_pct_ftp", "power_zone", "power"),
                 "power_zone": (), "hr": ("hr", "hr_zone", "hr_pct_threshold"), "hr_zone": (),
                 "swim_intensity": ("swim_intensity",), "css_offset": ("css_offset",)}
TARGET_LABEL = {"pace": "Pace", "pace_pct_threshold": "% of threshold pace", "pace_zone": "Pace zone",
                "hr": "Heart rate", "hr_zone": "Heart rate zone", "hr_pct_threshold": "% of threshold HR",
                "power": "Power (watts)", "power_pct_ftp": "% of FTP", "power_zone": "Power zone",
                "swim_intensity": "Effort", "css_offset": "Pace vs CSS"}
NEEDS = {"pace_pct_threshold": "threshold_pace_s", "pace_zone": "threshold_pace_s", "hr_pct_threshold": "threshold_hr",
         "power_pct_ftp": "ftp_w"}  # which athlete threshold a relative target needs


def target_options(sport: str) -> list[str]:
    from .sports import SPORTS

    allowed = SPORTS[sport].targets
    order = ("pace", "power", "hr", "swim_intensity", "css_offset")
    return [k for fam in order if fam in allowed for k in TARGET_FAMILY[fam]]


def _allowed_paths(plan: Plan, key: str) -> set[tuple]:
    f = session_fields(plan, key)
    paths = {("title",), *((k,) for k in OPTIONAL_KEYS)}
    for row in f["steps"]:
        paths |= {tuple(x["path"]) for x in row["fields"]}
        paths |= {tuple(x["alt"]) for x in row["fields"] if x.get("alt")}
        # the current target's own value can also be changed directly (…/target/pace)
        paths |= {(*x["path"], k) for x in row["fields"] if x["kind"] == "target" for k in x["value"]}
    return paths


END_KEYS = ("duration", "distance")  # a timed step's end; switching sets one and removes the other


def _convert(path: tuple, value) -> object:
    last = path[-1]
    raw = "" if value is None else str(value).strip()
    if last == "completed":  # a flag: set (true) or removed
        return True if value is True or raw.lower() in ("true", "1", "yes") else None
    if last in OPTIONAL_KEYS:
        return raw or None
    if last in END_KEYS and not raw and len(path) > 2 and "target" not in path:  # step end switched to the other kind
        return None
    if last == "weight_kg" and not raw:  # an exercise's load switched to RPE (or none)
        return None
    if last == "rpe":  # optional effort on an exercise: "" removes it; "8" -> 8, "7.5" -> 7.5, "7-8" stays text
        raw = raw.replace(" ", "").replace(",", ".")
        if not raw:
            return None
        try:
            v = float(raw)
            return int(v) if v == int(v) else v
        except ValueError:
            return raw
    if last == "target":  # a whole target, {kind: value}; {} removes it (only where a sport allows no target)
        if value in (None, "", {}):
            return None
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise PlanError(["target: not a valid target"]) from None
        if not isinstance(value, dict) or len(value) != 1:
            raise PlanError(["target: choose one way to set it"])
        (k, v), = value.items()
        if k not in TARGET_LABEL:
            raise PlanError([f"target: unknown kind '{k}'"])
        if v in (None, ""):
            raise PlanError([f"{TARGET_LABEL[k]}: a value is required"])
        if k in INT_FIELDS:
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise PlanError([f"{TARGET_LABEL[k]}: '{v}' is not a number"]) from None
        return {k: v if isinstance(v, int) else str(v).strip()}
    if not raw:
        raise PlanError([f"{'/'.join(map(str, path))}: a value is required"])
    try:
        if last in INT_FIELDS:
            return int(raw)
        if last in FLOAT_FIELDS:
            v = float(raw.replace(",", "."))
            return int(v) if v == int(v) else v
    except ValueError:
        raise PlanError([f"{'/'.join(map(str, path))}: '{raw}' is not a number"]) from None
    return raw


def _child(node, key):
    if isinstance(node, yaml.MappingNode):
        return next(((k, v) for k, v in node.value if getattr(k, "value", None) == key), (None, None))
    if isinstance(node, yaml.SequenceNode) and isinstance(key, int) and key < len(node.value):
        return None, node.value[key]
    return None, None


def _plain_ok(s: str) -> bool:
    if not s or s != s.strip() or any(c in s for c in "#,[]{}\n\"'") or s[0] in "&*!|>%@`-?:":
        return False
    try:
        return yaml.safe_load(f"k: {s}") == {"k": s}
    except yaml.YAMLError:
        return False


def _scalar(value, node: yaml.ScalarNode | None, *, plain: bool = False, json_file: bool = False) -> str:
    """Text for a value. Plain (unquoted) only where the old value was plain, or `plain` for new block keys."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return f"{value:g}" if isinstance(value, float) else str(value)
    if isinstance(value, dict):  # a new small mapping, written inline
        keys = (json.dumps(k) if json_file else k for k in value)
        return "{" + ", ".join(f"{k}: {_scalar(v, None, json_file=json_file)}" for k, v in zip(keys, value.values())) + "}"
    if not json_file and (plain or (node is not None and node.style is None)) and _plain_ok(value):
        return value
    return json.dumps(value, ensure_ascii=False)


def _line_end(text: str, i: int) -> int:
    """Index where the line containing i ends (before its newline), or len(text)."""
    j = text.find("\n", i)
    if j == -1:
        return len(text)
    return j - 1 if j > 0 and text[j - 1] == "\r" else j


def _content_end(node) -> int:
    """End of a node's last real character (block collections' own end marks can run past comments)."""
    if isinstance(node, yaml.ScalarNode) or getattr(node, "flow_style", False):
        return node.end_mark.index
    last = node.value[-1] if node.value else None
    if last is None:
        return node.end_mark.index
    return _content_end(last[1] if isinstance(node, yaml.MappingNode) else last)


def _set_in(data, path, value):
    for p in path[:-1]:
        data = data[p]
    if value is None:
        data.pop(path[-1], None)
    else:
        data[path[-1]] = value


def _get_in(data, path):
    for p in path:
        if isinstance(data, dict):
            data = data.get(p)
        elif isinstance(data, list) and isinstance(p, int) and p < len(data):
            data = data[p]
        else:
            return None
    return data


ANCHORS = ("title", "start_date", "timezone")  # new keys go after the first of these that exists, else at the end


def edit_paths_text(text: str, wanted: list[tuple[tuple, object]]) -> tuple[str, Plan]:
    """Change values anywhere in a plan file, in place. `wanted` = [(path from the top, new value or None)].

    Existing values are replaced; a missing key is added to its (existing) parent mapping; None removes a key.
    The result must parse to exactly the original plan with these values changed, or nothing is returned."""
    plan = parse_plan_text(text)
    root = yaml.compose(text)
    json_file = text.lstrip().startswith("{")
    nl = "\r\n" if "\r\n" in text else "\n"
    edits: list[tuple[int, int, str]] = []  # (start, end, replacement) on the original text
    inserts: dict[int, list[str]] = {}  # several new keys after the same anchor keep their order
    for path, value in wanted:
        parent, node, k = root, root, None
        for p in path:
            parent = node
            k, node = _child(node, p)
            if node is None:
                break
        name = "/".join(map(str, path))
        if node is not None and value is not None:  # replace an existing value
            if isinstance(value, dict) and isinstance(node, yaml.MappingNode) and node.flow_style:
                # a small inline mapping such as a target, {pace: "4:00-4:10"}, replaced as a whole
                edits.append((node.start_mark.index, node.end_mark.index, _scalar(value, None, json_file=json_file)))
                continue
            if not isinstance(node, yaml.ScalarNode):
                raise PlanError([f"'{name}' is not a simple value in the file; edit the plan file"])
            edits.append((node.start_mark.index, node.end_mark.index, _scalar(value, node, json_file=json_file)))
        elif node is None and value is not None:  # add a key to its parent mapping
            if _get_in_node(root, path[:-1]) is not parent or not isinstance(parent, yaml.MappingNode):
                raise PlanError([f"can't add '{name}' automatically; edit the plan file"])
            anchor = next((_child(parent, a) for a in ANCHORS if _child(parent, a)[1] is not None), None)
            ak, av = anchor or parent.value[-1]
            key = json.dumps(path[-1]) if json_file else path[-1]
            if parent.flow_style:
                at = _content_end(av)
                text_in = f", {key}: {_scalar(value, None, json_file=json_file)}"
            else:
                at = _line_end(text, _content_end(av))
                first_key = parent.value[0][0]
                text_in = f"{nl}{' ' * first_key.start_mark.column}{key}: {_scalar(value, None, plain=True)}"
            inserts.setdefault(at, []).append(text_in)
        elif node is not None and value is None:  # remove a key
            if parent.flow_style:
                m = re.compile(r"\s*,\s*").match(text, node.end_mark.index)
                if m:
                    edits.append((k.start_mark.index, m.end(), ""))
                else:
                    before = text.rfind(",", 0, k.start_mark.index)
                    edits.append((before, node.end_mark.index, ""))
            else:
                line_start = text.rfind("\n", 0, k.start_mark.index) + 1
                if text[line_start:k.start_mark.index].strip():
                    raise PlanError([f"can't remove '{name}' automatically here; edit the plan file"])
                end = node.end_mark.index if node.style in ("|", ">") else _line_end(text, node.end_mark.index)
                end = end + len(nl) if text.startswith(nl, end) else end
                edits.append((line_start, end, ""))
    edits += [(at, at, "".join(parts)) for at, parts in inserts.items()]
    edits.sort(key=lambda e: (e[0], e[1]), reverse=True)
    for later, earlier in zip(edits, edits[1:]):
        if earlier[1] > later[0]:
            raise PlanError(["overlapping edits; nothing was saved"])
    new_text = text
    for s, e, rep in edits:
        new_text = new_text[:s] + rep + new_text[e:]

    try:
        new_plan = parse_plan_text(new_text)
    except PlanError:
        raise PlanError(["the change could not be written cleanly; nothing was saved"]) from None
    expected = plan.model_dump()
    for path, value in wanted:
        _set_in(expected, path, value)
    try:
        expected_plan = type(plan).model_validate(expected)
    except Exception as e:  # noqa: BLE001 - a value the plan format rejects
        raise PlanError([str(e).splitlines()[-1] if str(e) else "invalid value"]) from None
    if new_plan.model_dump() != expected_plan.model_dump():
        raise PlanError(["the edit would change more than the chosen values; nothing was saved"])
    report = validate(new_plan)
    if not report.ok:
        raise PlanError(report.errors)
    return new_text, new_plan


def _get_in_node(root, path):
    node = root
    for p in path:
        _, node = _child(node, p)
        if node is None:
            return None
    return node


def edit_session_text(text: str, key: str, changes: list[dict]) -> tuple[str, Plan, EditResult]:
    """Return (new text, new plan, result) for changing values of session `key`. Does not write.

    changes: [{"path": ["steps", 0, "duration"], "value": "12min"}, {"path": ["notes"], "value": ""}, ...]"""
    plan = parse_plan_text(text)
    index = next((i for i, s in enumerate(plan.sessions) if s.key == key), None)
    if index is None:
        raise PlanError([f"no session with key '{key}' in this plan"])
    allowed = _allowed_paths(plan, key)
    current = plan.model_dump()["sessions"][index]

    wanted: list[tuple[tuple, object]] = []
    for c in changes:
        path = tuple(c.get("path") or ())
        if path not in allowed:
            raise PlanError([f"'{'/'.join(map(str, path))}' can't be changed here"])
        value = _convert(path, c.get("value"))
        old = _get_in(current, path)
        if path[-1] == "target" and isinstance(old, dict):  # the dump lists every kind; compare the one that is set
            old = {k: v for k, v in old.items() if v is not None} or None
        if value != old and not (old is not None and str(old) == str(value)):
            wanted.append((path, value))
    if not wanted:
        raise PlanError(["nothing changed"])
    new_text, new_plan = edit_paths_text(text, [(("sessions", index, *p), v) for p, v in wanted])
    s = new_plan.sessions[index]
    return new_text, new_plan, EditResult(s.title, s.key, ["/".join(map(str, p)) for p, _ in wanted])


def edit_session(path: Path, key: str, changes: list[dict]) -> tuple[EditResult, str, str]:
    """Edit one session in a plan file. Returns (result, text before, text after) for undo."""
    text = path.read_bytes().decode("utf-8")
    new_text, _, result = edit_session_text(text, key, changes)
    write_atomic(path, new_text)
    return result, text, new_text


# --------------------------------------------------------------------------- adding and removing steps

# Preset steps offered by the workout builder. Targets are filled in by preset_step().
PRESET_DURATION = {"warmup": "10min", "interval": "5min", "recovery": "2min", "cooldown": "10min", "rest": "1min"}
# Fallback targets when neither this workout nor the plan has a step of that kind to copy one from.
DEFAULT_ZONE = {"warmup": 2, "interval": 4, "recovery": 1, "cooldown": 1}
PRESETS = ("warmup", "interval", "recovery", "cooldown", "rest", "repeat")


def _timed_steps(steps):
    from .plan import RepeatStep, TimedStep

    for st in steps:
        if isinstance(st, RepeatStep):
            yield from _timed_steps(st.steps)
        elif isinstance(st, TimedStep):
            yield st


def _target_for(plan: Plan, session, kind: str) -> dict | None:
    """A sensible target for a new step: copied from a step of the same kind in this workout, else in another
    workout of the same sport, else a heart-rate / power zone. None where the sport needs no target."""
    if kind == "rest":
        return None
    for pool in (session.steps, [st for s in plan.sessions if s.sport == session.sport for st in s.steps]):
        for st in _timed_steps(pool):
            if st.type == kind and st.target is not None:
                k = st.target.chosen()[0]
                return {k: getattr(st.target, k)}
    if session.sport == "running":
        return {"hr_zone": DEFAULT_ZONE[kind]}
    if session.sport == "cycling":
        return {"power_zone": DEFAULT_ZONE[kind]}
    return None


def preset_step(plan: Plan, key: str, kind: str) -> dict:
    """The new step for a preset name (warmup, interval, recovery, cooldown, rest, repeat)."""
    s = next((x for x in plan.sessions if x.key == key), None)
    if s is None:
        raise PlanError([f"no session with key '{key}' in this plan"])
    if kind not in PRESETS:
        raise PlanError([f"unknown step type '{kind}'"])
    if kind == "repeat":
        return {"type": "repeat", "count": 4, "steps": [
            {**preset_step(plan, key, "interval"), "duration": "3min"},
            {**preset_step(plan, key, "recovery"), "duration": "2min"}]}
    step = {"type": kind, "duration": PRESET_DURATION[kind]}
    target = _target_for(plan, s, kind)
    if target is not None:
        step["target"] = target
    return step


_FLOW_PLAIN = re.compile(r"^[A-Za-z0-9_.+ -]*[A-Za-z0-9_.+-]$")


def _flow(value) -> str:
    """A value written in YAML flow style, e.g. {type: interval, duration: 5min, target: {pace: "4:00-4:10"}}."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {_flow(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_flow(v) for v in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    s = str(value)
    if _FLOW_PLAIN.match(s) and yaml.safe_load(f"k: {s}") == {"k": s}:
        return s
    return json.dumps(s, ensure_ascii=False)


def _session_index(plan: Plan, key: str) -> int:
    index = next((i for i, s in enumerate(plan.sessions) if s.key == key), None)
    if index is None:
        raise PlanError([f"no session with key '{key}' in this plan"])
    return index


def _check_step_path(path: list) -> tuple:
    """A step path within a session: ["steps", i] or ["steps", i, "steps", j]."""
    p = tuple(path)
    ok = len(p) >= 2 and len(p) % 2 == 0 and all(
        (x == "steps") if n % 2 == 0 else (isinstance(x, int) and x >= 0) for n, x in enumerate(p))
    if not ok:
        raise PlanError([f"not a step: {'/'.join(map(str, p))}"])
    return p


def _finish(text: str, new_text: str, plan: Plan, expected: dict) -> tuple[str, Plan]:
    """Parse the edited text and make sure it is exactly the expected plan (and still valid)."""
    try:
        new_plan = parse_plan_text(new_text)
    except PlanError:
        raise PlanError(["the change could not be written cleanly; nothing was saved"]) from None
    try:
        expected_plan = type(plan).model_validate(expected)
    except Exception as e:  # noqa: BLE001 - a step the plan format rejects
        raise PlanError([str(e).splitlines()[-1] if str(e) else "invalid step"]) from None
    if new_plan.model_dump() != expected_plan.model_dump():
        raise PlanError(["the change would touch more than this step; nothing was saved"])
    report = validate(new_plan)
    if not report.ok:
        raise PlanError(report.errors)
    return new_text, new_plan


def insert_step_text(text: str, key: str, after: list | None, step: dict) -> tuple[str, Plan, list]:
    """Insert `step` right after the step at path `after` (same block), or at the end of the workout when
    `after` is None. Returns (new text, new plan, path of the new step). Does not write."""
    plan = parse_plan_text(text)
    index = _session_index(plan, key)
    if after is None:
        after = ["steps", len(plan.sessions[index].steps) - 1]
    after = _check_step_path(after)
    if step.get("type") == "repeat" and len(after) > 2:  # no repeat inside a repeat: put it after the block
        after = after[:2]
    root = yaml.compose(text)
    seq = _get_in_node(root, ("sessions", index, *after[:-1]))
    if not isinstance(seq, yaml.SequenceNode) or after[-1] >= len(seq.value):
        raise PlanError(["that step is not in the plan file"])
    item = seq.value[after[-1]]
    nl = "\r\n" if "\r\n" in text else "\n"
    body = _flow(step) if not text.lstrip().startswith("{") else json.dumps(step, ensure_ascii=False)
    if seq.flow_style:
        at, piece = _content_end(item), f", {body}"
    else:
        dash = text.rfind("-", 0, item.start_mark.index)
        line_start = text.rfind("\n", 0, dash) + 1
        if dash < 0 or text[line_start:dash].strip():
            raise PlanError(["can't add a step here automatically; edit the plan file"])
        at, piece = _line_end(text, _content_end(item)), f"{nl}{text[line_start:dash]}- {body}"
    new_text = text[:at] + piece + text[at:]

    expected = plan.model_dump(exclude_unset=False)
    lst = _get_in(expected, ("sessions", index, *after[:-1]))
    lst.insert(after[-1] + 1, step)
    new_text, new_plan = _finish(text, new_text, plan, expected)
    return new_text, new_plan, [*after[:-1], after[-1] + 1]


def delete_step_text(text: str, key: str, path: list) -> tuple[str, Plan]:
    """Remove the step at `path` (a repeat block goes with its steps). Does not write."""
    plan = parse_plan_text(text)
    index = _session_index(plan, key)
    path = _check_step_path(path)
    root = yaml.compose(text)
    seq = _get_in_node(root, ("sessions", index, *path[:-1]))
    if not isinstance(seq, yaml.SequenceNode) or path[-1] >= len(seq.value):
        raise PlanError(["that step is not in the plan file"])
    if len(seq.value) == 1:
        raise PlanError(["this is the only step " + ("in its repeat block; remove the block instead"
                                                     if len(path) > 2 else "of the workout, so it can't be removed")])
    item = seq.value[path[-1]]
    nl = "\r\n" if "\r\n" in text else "\n"
    if seq.flow_style:
        if path[-1] + 1 < len(seq.value):
            start, end = item.start_mark.index, seq.value[path[-1] + 1].start_mark.index
        else:
            start, end = _content_end(seq.value[path[-1] - 1]), _content_end(item)
    else:
        dash = text.rfind("-", 0, item.start_mark.index)
        start = text.rfind("\n", 0, dash) + 1
        if text[start:dash].strip():
            raise PlanError(["can't remove this step automatically; edit the plan file"])
        end = _line_end(text, _content_end(item))
        end = end + len(nl) if text.startswith(nl, end) else end
    new_text = text[:start] + text[end:]

    expected = plan.model_dump()
    del _get_in(expected, ("sessions", index, *path[:-1]))[path[-1]]
    return _finish(text, new_text, plan, expected)


def move_step_text(text: str, key: str, path: list, to: int) -> tuple[str, Plan, list]:
    """Move the step at `path` to position `to` within the same list (the workout's steps, or one repeat
    block's steps). The step's own text moves as it is, comments included. Returns (text, plan, new path)."""
    plan = parse_plan_text(text)
    index = _session_index(plan, key)
    path = _check_step_path(path)
    root = yaml.compose(text)
    seq = _get_in_node(root, ("sessions", index, *path[:-1]))
    n = len(seq.value) if isinstance(seq, yaml.SequenceNode) else 0
    if path[-1] >= n:
        raise PlanError(["that step is not in the plan file"])
    if not isinstance(to, int) or not 0 <= to < n:
        raise PlanError([f"can't move a step to position {to}"])
    if to == path[-1]:
        raise PlanError(["nothing changed"])
    new_text = _reordered_seq_text(text, seq, path[-1], to)
    expected = plan.model_dump()
    lst = _get_in(expected, ("sessions", index, *path[:-1]))
    lst.insert(to, lst.pop(path[-1]))
    new_text, new_plan = _finish(text, new_text, plan, expected)
    return new_text, new_plan, [*path[:-1], to]


def _reordered_seq_text(text: str, seq, frm: int, to: int, *, lead_comments: bool = False) -> str:
    """The text with item `frm` of a YAML/JSON list moved to position `to`; each item's own text moves as it is.
    lead_comments: comment lines right above an item travel with it (for workouts, where a comment describes
    the workout below it)."""
    n = len(seq.value)
    nl = "\r\n" if "\r\n" in text else "\n"
    order = list(range(n))
    order.insert(to, order.pop(frm))
    if seq.flow_style:  # [a, b, c] (and all JSON): the items move, the separators between them stay put
        spans = [(it.start_mark.index, _content_end(it)) for it in seq.value]
        pieces = [text[a:b] for a, b in spans]
        seps = [text[spans[i][1]:spans[i + 1][0]] for i in range(n - 1)]  # ", " or ",\n    " (layout kept)
        body = "".join(pieces[i] + (seps[k] if k < n - 1 else "") for k, i in enumerate(order))
        return text[:spans[0][0]] + body + text[spans[-1][1]:]
    starts = []  # block list: each item is its lines, from its dash (or its comments) to the next item
    for k, it in enumerate(seq.value):
        dash = text.rfind("-", 0, it.start_mark.index)
        ls = text.rfind("\n", 0, dash) + 1
        if dash < 0 or text[ls:dash].strip():
            raise PlanError(["can't reorder these automatically; edit the plan file"])
        if lead_comments and k > 0:
            floor = _line_end(text, _content_end(seq.value[k - 1]))
            while ls > 0:
                prev = text.rfind("\n", 0, ls - 1) + 1
                if prev <= floor or not text[prev:ls].strip().startswith("#"):
                    break
                ls = prev
        starts.append(ls)
    end = _line_end(text, _content_end(seq.value[-1]))
    end = end + len(nl) if text.startswith(nl, end) else end
    pieces = [text[starts[i]:(starts[i + 1] if i + 1 < n else end)] for i in range(n)]
    pieces = [p if p.endswith(("\n", "\r")) else p + nl for p in pieces]  # the last line may lack a newline
    joined = "".join(pieces[i] for i in order)
    if not text[starts[0]:end].endswith(("\n", "\r")):
        joined = joined[: -len(nl)]
    return text[:starts[0]] + joined + text[end:]


def reorder_session_text(text: str, key: str, before: str | None) -> tuple[str, Plan]:
    """Put workout `key` right before workout `before` on the same day (or last of its day when before is None).
    The order of a day's workouts in the file is the order they're done in. Does not write."""
    plan = parse_plan_text(text)
    frm = _session_index(plan, key)
    day = plan.sessions[frm].date
    same = [i for i, s in enumerate(plan.sessions) if s.date == day]
    if before is not None:
        j = _session_index(plan, before)
        if plan.sessions[j].date != day:
            raise PlanError(["both workouts must be on the same day"])
        if j == frm:
            raise PlanError(["nothing changed"])
        to = j if j < frm else j - 1  # position after taking `key` out of the list
    else:
        last = max(same)
        if last == frm:
            raise PlanError(["nothing changed"])
        to = last
    root = yaml.compose(text)
    _, seq = _child(root, "sessions")
    new_text = _reordered_seq_text(text, seq, frm, to, lead_comments=True)
    expected = plan.model_dump()
    expected["sessions"].insert(to, expected["sessions"].pop(frm))
    return _finish(text, new_text, plan, expected)


# --------------------------------------------------------------------------- easing a workout (low readiness)

EASE = 0.05  # targets about 5 % easier


def _ease_range(text: str, fn) -> str:
    parts = [p.strip() for p in str(text).split("-")]
    return "-".join(fn(p) for p in parts)


def ease_session_text(text: str, key: str) -> tuple[str, Plan, list[str]]:
    """A lighter version of one workout, for a day when readiness is low. Efforts (interval steps) get ~5 %
    easier targets, repeat blocks of 3+ lose one rep, and gym exercises lose a set (from 3 up) and ~10 %
    weight or 1 RPE. Returns (new text, new plan, the changes in words). Does not write."""
    from .plan import ExerciseStep, RepeatStep, TimedStep, fmt_pace, parse_pace

    plan = parse_plan_text(text)
    index = _session_index(plan, key)
    s = plan.sessions[index]
    wanted: list[tuple[tuple, object]] = []
    said: list[str] = []
    pts = round(EASE * 100)

    def pct_down(p):  # percentage points
        return f"{float(p) - pts:g}"

    def target_ease(t):
        k = t.chosen()[0]
        v = getattr(t, k)
        if k == "pace":
            return k, _ease_range(v, lambda p: fmt_pace(round(parse_pace(p) * (1 + EASE)))), "/km"
        if k in ("pace_pct_threshold", "hr_pct_threshold", "power_pct_ftp"):
            return k, _ease_range(v, pct_down), "%"
        if k in ("hr", "power"):
            return k, _ease_range(v, lambda p: str(round(float(p) * (1 - EASE)))), " bpm" if k == "hr" else " W"
        if k in ("pace_zone", "hr_zone", "power_zone"):
            return (k, max(1, v - 1), "") if v > 1 else None
        if k == "css_offset":
            return k, min(60, v + 3), " s/100m"
        return None  # swim effort words stay as they are

    def walk(steps, prefix, num_prefix):
        for i, st in enumerate(steps):
            path, num = (*prefix, i), f"{num_prefix}{i + 1}"
            if isinstance(st, RepeatStep):
                if st.count >= 3:
                    wanted.append(((*path, "count"), st.count - 1))
                    said.append(f"Step {num}: {st.count}× → {st.count - 1}×")
                walk(st.steps, (*path, "steps"), f"{num}.")
            elif isinstance(st, TimedStep):
                if st.type == "interval" and st.target is not None:
                    r = target_ease(st.target)
                    if r:
                        k, new, unit = r
                        old = getattr(st.target, k)
                        wanted.append(((*path, "target", k), new))
                        said.append(f"Step {num} interval: zone {old} → zone {new}" if k.endswith("_zone")
                                    else f"Step {num} interval: {old}{unit} → {new}{unit}")
            elif isinstance(st, ExerciseStep):
                bits = []
                if st.sets >= 3:
                    wanted.append(((*path, "sets"), st.sets - 1))
                    bits.append(f"{st.sets} → {st.sets - 1} sets")
                if st.weight_kg:
                    w = round(st.weight_kg * 0.9 / 2.5) * 2.5
                    w = int(w) if w == int(w) else w
                    if w < st.weight_kg:
                        wanted.append(((*path, "weight_kg"), w))
                        bits.append(f"{st.weight_kg:g} → {w:g} kg")
                elif st.rpe is not None:
                    try:
                        new = _ease_range(st.rpe, lambda p: f"{max(1.0, float(p) - 1):g}")
                        new = int(new) if new.isdigit() else new
                        wanted.append(((*path, "rpe"), new))
                        bits.append(f"RPE {st.rpe} → {new}")
                    except ValueError:
                        pass
                if bits:
                    said.append(f"Step {num} {st.exercise}: " + ", ".join(bits))

    walk(s.steps, ("steps",), "")
    if not wanted:
        raise PlanError(["this workout has nothing to make easier (no interval targets, repeats or gym loads)"])
    new_text, new_plan = edit_paths_text(text, [(("sessions", index, *p), v) for p, v in wanted])
    return new_text, new_plan, said


# --------------------------------------------------------------------------- adding a workout (the calendar's +)

def new_session_steps(plan: Plan, sport: str) -> list[dict]:
    """A simple starting workout for a sport, to build on in the workout builder: warm-up, main part and
    cool-down with targets copied from the plan's other workouts of that sport (a warm-up only for gym)."""
    from types import SimpleNamespace

    from .sports import SPORTS

    if sport not in SPORTS:
        raise PlanError([f"unknown sport '{sport}'"])
    if SPORTS[sport].exercises and sport == "strength":
        return [{"type": "warmup", "duration": "8min"}]
    probe = SimpleNamespace(sport=sport, steps=[])
    out = []
    for kind, dur in (("warmup", "10min"), ("interval", "20min"), ("cooldown", "10min")):
        step = {"type": kind, "duration": dur}
        target = _target_for(plan, probe, kind)
        if target is not None:
            step["target"] = target
        out.append(step)
    return out


def add_session_text(text: str, day: date, sport: str, title: str) -> tuple[str, Plan, str]:
    """Add a new workout on `day` (kept in date order, in the file's own layout). Returns (text, plan, key)."""
    plan = parse_plan_text(text)
    title = (title or "").strip()
    if not title:
        raise PlanError(["give the workout a title"])
    steps = new_session_steps(plan, sport)
    session: dict = {"date": day.isoformat(), "sport": sport, "title": title}
    keys = {s.key for s in plan.sessions}
    if f"{day.isoformat()}-{sport}" in keys:  # a second workout of this sport that day needs its own id
        n = 2
        while f"{day.isoformat()}-{sport}-{n}" in keys:
            n += 1
        session["id"] = f"{day.isoformat()}-{sport}-{n}"
    session["steps"] = steps
    at = sum(1 for s in plan.sessions if s.date <= day)  # after the workouts on or before that day

    root = yaml.compose(text)
    _, seq = _child(root, "sessions")
    if not isinstance(seq, yaml.SequenceNode) or not seq.value:
        raise PlanError(["can't add a workout automatically here; edit the plan file"])
    nl = "\r\n" if "\r\n" in text else "\n"
    json_file = text.lstrip().startswith("{")
    if seq.flow_style or json_file:
        body = json.dumps(session, ensure_ascii=False)
        if at < len(seq.value):
            pos, piece = seq.value[at].start_mark.index, f"{body}, "
        else:
            pos, piece = _content_end(seq.value[-1]), f", {body}"
    else:
        first = seq.value[0]
        dash = text.rfind("-", 0, first.start_mark.index)
        line_start = text.rfind("\n", 0, dash) + 1
        if dash < 0 or text[line_start:dash].strip():
            raise PlanError(["can't add a workout automatically here; edit the plan file"])
        indent, inner = text[line_start:dash], " " * first.start_mark.column
        lines = [f"{indent}- date: {session['date']}", f"{inner}sport: {sport}",
                 f"{inner}title: {_scalar(title, None, plain=True)}"]
        if "id" in session:
            lines.append(f"{inner}id: {session['id']}")
        lines.append(f"{inner}steps:")
        lines += [f"{inner}  - {_flow(st)}" for st in steps]
        block = nl.join(lines) + nl
        if at < len(seq.value):  # before the next workout's dash line (comments above it stay with it)
            nxt = seq.value[at]
            d = text.rfind("-", 0, nxt.start_mark.index)
            pos = text.rfind("\n", 0, d) + 1
            # keep a comment block that sits right above the next workout attached to it
            while True:
                prev_end = pos - len(nl)
                prev_start = text.rfind("\n", 0, max(prev_end, 0)) + 1
                if pos > 0 and text[prev_start:prev_end].strip().startswith("#"):
                    pos = prev_start
                else:
                    break
            piece = block
        else:
            end = _line_end(text, _content_end(seq.value[-1]))
            pos, piece = end, nl + block.rstrip("\r\n")
    new_text = text[:pos] + piece + text[pos:]

    expected = plan.model_dump()
    expected["sessions"].insert(at, session)
    new_text, new_plan = _finish(text, new_text, plan, expected)
    key = session.get("id") or f"{day.isoformat()}-{sport}"
    return new_text, new_plan, key
