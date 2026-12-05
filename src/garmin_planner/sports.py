"""Sport registry: one place that defines every supported sport.

Ids and keys come from Garmin's own catalog (GET /workout-service/workout/types),
read from a real account on 2026-11-27. Validation, the Garmin mapping and the
web view all read from here, so adding a sport is one entry.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Sport:
    key: str  # name used in plan files
    label: str  # short UI label
    garmin_id: int
    garmin_key: str
    display_order: int
    targets: frozenset[str]  # allowed resolved target kinds
    target_required: bool  # every non-rest step must have a target
    exercises: bool  # may use 'exercise' steps (Garmin exercise catalog)
    color: str  # CSS colour token used by the web view
    volume: str  # how the web view totals it: "time" or "count"
    icon: str  # icon name drawn by the web view (see ICONS in web/plan_view.html)


_HR = frozenset({"hr", "hr_zone"})

SPORTS: dict[str, Sport] = {s.key: s for s in [
    Sport("running", "Run", 1, "running", 1, frozenset({"pace"}) | _HR, True, False, "run", "time", "run"),
    Sport("cycling", "Ride", 2, "cycling", 2, frozenset({"power", "power_zone"}) | _HR, True, False, "ride", "time", "bike"),
    Sport("swimming", "Swim", 4, "swimming", 4, frozenset({"swim_intensity", "css_offset"}), False, False, "swim", "time", "swim"),
    Sport("strength", "Gym", 5, "strength_training", 5, frozenset(), False, True, "lift", "count", "dumbbell"),
    Sport("hiit", "HIIT", 9, "hiit", 7, _HR, False, True, "hiit", "count", "bolt"),
    Sport("cardio", "Cardio", 6, "cardio_training", 6, _HR, False, True, "cardio", "time", "heart"),
    Sport("yoga", "Yoga", 7, "yoga", 8, _HR, False, False, "flex", "count", "flex"),
    Sport("pilates", "Pilates", 8, "pilates", 9, _HR, False, False, "flex", "count", "flex"),
    Sport("mobility", "Mobility", 11, "mobility", 10, _HR, False, False, "flex", "count", "flex"),
    Sport("other", "Other", 3, "other", 13, _HR, False, False, "other", "time", "stopwatch"),
]}

SPORT_KEYS = tuple(SPORTS)

# Swimming (ids from Garmin's catalog).
SWIM_STROKES = {
    "any": (1, "any_stroke"), "backstroke": (2, "backstroke"), "breaststroke": (3, "breaststroke"),
    "drill": (4, "drill"), "fly": (5, "fly"), "free": (6, "free"), "im": (7, "individual_medley"),
    "mixed": (8, "mixed"), "im_by_round": (9, "individual_medley_by_round"),
    "reverse_im_by_round": (10, "reverse_individual_medley_by_round"),
}
SWIM_EQUIPMENT = {"fins": 1, "kickboard": 2, "paddles": 3, "pull_buoy": 4, "snorkel": 5}
SWIM_INTENSITY = {
    "recovery": 1, "very_easy": 2, "easy": 3, "moderate": 4, "hard": 5, "very_hard": 6,
    "all_out": 7, "fast": 8, "ascend": 9, "descend": 10,
}
POOL_METERS = {"unitId": 1, "unitKey": "meter", "factor": 100.0}
DEFAULT_POOL_M = 25.0
DEFAULT_SWIM_S_PER_100M = 120  # duration estimate when the plan has no swim CSS


def get(key: str) -> Sport:
    return SPORTS[key]


def activity_sport(type_key: str) -> str:
    """Map a recorded Garmin activity type (e.g. 'trail_running', 'virtual_ride') to a plan sport."""
    k = (type_key or "").lower()
    rules = [
        ("swim", "swimming"), ("run", "running"),
        ("cycl", "cycling"), ("bik", "cycling"), ("ride", "cycling"),
        ("strength", "strength"), ("hiit", "hiit"), ("yoga", "yoga"), ("pilates", "pilates"),
        ("mobility", "mobility"), ("stretch", "mobility"), ("breathwork", "mobility"),
        ("cardio", "cardio"), ("elliptical", "cardio"), ("rowing", "cardio"), ("stair", "cardio"),
    ]
    return next((sport for needle, sport in rules if needle in k), "other")
