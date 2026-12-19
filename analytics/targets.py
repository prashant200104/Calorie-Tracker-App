"""Load personal targets and compare them with a day's logged food."""

import json
import math
from datetime import date as date_type, timedelta
from functools import lru_cache
from pathlib import Path

from db.nutrients import COLUMN

TARGETS_PATH = Path(__file__).resolve().parents[1] / "config" / "daily_targets.json"
ABSORPTION_PATH = Path(__file__).resolve().parents[1] / "config" / "absorption.json"
# "info" shows the amount with no target: for numbers worth seeing but not
# worth judging (cholesterol, total sugar).
VALID_MODES = {"goal", "limit", "zero", "average_limit", "info"}

# Targets that are the sum of several columns, because the guideline is set
# on the sum: EPA and DHA are advised together, and eggs give DHA, not EPA.
COMBINED = {"omega3_epa_dha": ("omega3_epa", "omega3_dha")}

# Water is logged as a food, so it is stored in GRAMS like everything else
# (1 ml ~ 1 g). What it is shown in is whatever unit the target declares, so
# switching between litres and millilitres is a config change, not a code one.
WATER_PER_UNIT = {
    "ml": 1.0, "millilitre": 1.0, "milliliter": 1.0,
    "l": 1000.0, "litre": 1000.0, "liter": 1000.0,
    "litres": 1000.0, "liters": 1000.0,
}


def water_grams_per_unit(target):
    return WATER_PER_UNIT.get(str(target.get("unit", "ml")).strip().lower(), 1.0)


@lru_cache(maxsize=1)
def _current_targets():
    data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
    targets_by_key = {target["key"]: target for target in data["targets"]}
    display_groups = data["display_groups"]
    ordered_keys = [key for group in display_groups for key in group["keys"]]
    if len(ordered_keys) != len(set(ordered_keys)):
        raise ValueError("Each target must appear in only one display group")
    if set(ordered_keys) != set(targets_by_key):
        raise ValueError("Display groups must include every target exactly once")

    targets = []
    for group in display_groups:
        for key in group["keys"]:
            target = {**targets_by_key[key], "group": group["label"]}
            targets.append(target)

    for target in targets:
        key = target["key"]
        if target["mode"] not in VALID_MODES:
            raise ValueError(f"Unsupported target mode: {target['mode']}")
        if key not in {"glycemic_index", "water"} and key not in COLUMN and key not in COMBINED:
            raise ValueError(f"Unknown nutrient target: {key}")
    return targets


# ------------------------------------------------------------- goal history
# Goals change: a cut, a bulk, a new floor. A day logged under the old goal
# must still be judged against the OLD goal, or every past week is re-scored
# the moment you change your mind.
#
# "targets" above are the goals in force NOW. "schedule" lists the periods
# BEFORE now, each closing with the day its goals stopped applying. A period
# names only what was different, so one changed number is a one-line entry.
KNOWN_TARGET_KEYS = set(COLUMN) | set(COMBINED) | {"glycemic_index", "water"}


@lru_cache(maxsize=1)
def load_schedule():
    """Past goal periods, oldest first, each as
    {"from": date, "until": date, "targets": {key: value}, "floors": {...}}.

    `until` may be left out of any period but the last: it then runs to the
    day before the next period starts. The last period must close explicitly,
    because what follows it is the current "targets" block.
    """
    data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
    periods = []

    for entry in data.get("schedule", []):
        if not entry.get("from"):
            raise ValueError('Each schedule period needs a "from" date')
        values = {key: float(value) for key, value in (entry.get("targets") or {}).items()}
        # A period that declares "floors" REPLACES them, so "floors": {} says
        # this period had none (which is true of everything before they were
        # introduced). Leaving the key out inherits today's floors.
        floors = (
            {key: float(value) for key, value in entry["floors"].items()}
            if isinstance(entry.get("floors"), dict) else None
        )
        unknown = sorted(
            (set(values) | set(floors or {})) - KNOWN_TARGET_KEYS - set(_current_floors())
        )
        if unknown:
            raise ValueError(f"Unknown key(s) in schedule period {entry['from']}: {', '.join(unknown)}")
        periods.append({
            "from": date_type.fromisoformat(entry["from"]),
            "until": date_type.fromisoformat(entry["until"]) if entry.get("until") else None,
            "targets": values,
            "floors": floors,
            "note": entry.get("note", ""),
        })

    periods.sort(key=lambda period: period["from"])

    for index, period in enumerate(periods):
        following = periods[index + 1] if index + 1 < len(periods) else None
        if period["until"] is None:
            if following is None:
                raise ValueError(
                    f'The last schedule period ({period["from"]}) needs "until": '
                    "the days after it use the current targets."
                )
            period["until"] = following["from"] - timedelta(days=1)
        if period["until"] < period["from"]:
            raise ValueError(f'Schedule period {period["from"]} ends before it starts')
        if following and period["until"] >= following["from"]:
            raise ValueError(
                f'Schedule periods overlap: {period["from"]} runs into {following["from"]}'
            )

    return tuple(periods)


def period_on(day):
    """The schedule period covering `day`, or None when the current goals apply."""
    if day is None:
        return None
    for period in load_schedule():
        if period["from"] <= day <= period["until"]:
            return period
    return None


def load_daily_targets(on=None):
    """The targets in force on `on` (a date), or the current ones when None.

    Same shape either way, so every caller keeps working untouched.
    """
    current = _current_targets()
    period = period_on(on)
    if period is None or not period["targets"]:
        return current
    return [
        {**target, "value": period["targets"].get(target["key"], target["value"])}
        for target in current
    ]


@lru_cache(maxsize=1)
def load_absorption():
    """{nutrient key: {"default": share, "groups": {group: share}}}.

    Only nutrients whose absorption depends on the food are listed; their
    targets are absorbed requirements, so intake is compared like for like.
    Which group a food is in lives on the food itself (foods.tags
    "absorption_group"), so a food added from the app needs no code change.
    """
    data = json.loads(ABSORPTION_PATH.read_text(encoding="utf-8"))
    rules = {}
    for key, rule in data["nutrients"].items():
        if key not in COLUMN:
            raise ValueError(f"Unknown nutrient in absorption.json: {key}")
        shares = {group: float(share) for group, share in rule.get("groups", {}).items()}
        for share in [float(rule["default"])] + list(shares.values()):
            if not 0 < share <= 1:
                raise ValueError(f"Absorption for {key} must be between 0 and 1")
        rules[key] = {"default": float(rule["default"]), "groups": shares}
    return rules


@lru_cache(maxsize=1)
def load_summary_groups():
    """The display groups the summary line counts, checked against the
    groups that actually exist so a rename cannot silently empty it."""
    data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
    groups = tuple(data.get("summary_groups", ()))
    known = {group["label"] for group in data["display_groups"]}
    unknown = sorted(set(groups) - known)
    if unknown:
        raise ValueError(f"summary_groups names no such display group: {', '.join(unknown)}")
    return groups


@lru_cache(maxsize=1)
def load_almost_share():
    """Where "almost there" starts, as a share of the target."""
    data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
    share = float(data.get("almost_share", 0.9))
    if not 0 < share <= 1:
        raise ValueError("almost_share must be between 0 and 1")
    return share


def absorption_groups():
    """Every absorption group named in absorption.json (for validating tags)."""
    return sorted({g for rule in load_absorption().values() for g in rule["groups"]})


@lru_cache(maxsize=1)
def _current_floors():
    """{bar key: busy-week floor} from daily_targets.json "floors" -- the
    tick drawn on each main-card bar. Bars not listed get no tick."""
    data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
    floors = {k: float(v) for k, v in data.get("floors", {}).items() if not k.startswith("_")}
    for key, value in floors.items():
        if value <= 0:
            raise ValueError(f"Floor for {key} must be above zero")
    return floors


def load_floors(on=None):
    """The floors in force on `on` (a date), or today's when None.

    A period that declares "floors" replaces them outright, so a period from
    before floors existed returns {} and nothing is marked "too low" then.
    """
    period = period_on(on)
    if period is None or period["floors"] is None:
        # A copy: the cached dict must not be mutable through the caller.
        return dict(_current_floors())
    return dict(period["floors"])


def absorbed_share(key, food, absorption=None):
    """Share of `key` absorbed from this food row; 1.0 when absorption is not
    modelled. The food's group comes from its tags; untagged foods get the
    nutrient's default."""
    rules = load_absorption() if absorption is None else absorption
    rule = rules.get(key)
    if rule is None:
        return 1.0
    group = ((food or {}).get("tags") or {}).get("absorption_group")
    return rule["groups"].get(group, rule["default"])


# Calories are a BAND, not a target to beat: at or under the goal, but not
# under the busy-week floor. Every other nutrient is reach-the-goal.
BAND_KEYS = {"calories"}
# How far over a band's goal still counts as "close" rather than "off".
OVER_BAND_TOLERANCE = 1.1


def day_status(key, amount, goals, floors):
    """'ok', 'warn' or 'miss' for one nutrient on one day.

    `goals` and `floors` are the ones in force THAT day (load_daily_targets /
    load_floors with its date). A period with no floor has no "too low": you
    cannot miss a minimum that was never set.

    One rule in one place, so the history bars and the day card can never
    disagree about what a day was worth.
    """
    goal = goals.get(key)
    if goal is None:
        return "info"
    floor = floors.get(key)

    if key in BAND_KEYS:
        if floor and amount < floor:
            return "miss"
        if amount > goal * OVER_BAND_TOLERANCE:
            return "miss"
        return "ok" if amount <= goal else "warn"

    if amount >= goal:
        return "ok"
    if floor and amount < floor:
        return "miss"
    return "warn"


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _status(target, intake, coverage, has_food):
    if not has_food:
        return "No food logged"
    if intake is None:
        return "No usable nutrition data"

    complete = coverage >= 1.0 - 1e-9
    mode = target["mode"]
    value = target["value"]

    if mode == "info":
        return "Info only"

    if mode == "goal":
        if intake >= value:
            return "Covered" if complete else "Covered so far; data incomplete"
        return "Below target" if complete else "Data incomplete"

    if mode == "zero":
        if intake <= 0:
            return "Target met" if complete else "Target met so far; data incomplete"
        return "Trans fat logged" if complete else "Trans fat logged; data incomplete"

    if intake < value:
        return "Within limit" if complete else "Data incomplete"
    if intake == value:
        return "At limit" if complete else "At limit; data incomplete"
    return "Over limit" if complete else "Over limit; data incomplete"


def compare_daily_targets(log_rows, targets=None, on=None):
    """Return target, consumed amount, data coverage, and status for each target.

    Coverage is weighted by logged food grams. Glycemic index is averaged by
    consumed carbohydrate grams and requires both GI and carbohydrate data.
    Water is counted from a food row named "water"; logged grams are read as
    millilitres (1 g/ml) and then converted into the unit its target declares.
    For nutrients in config/absorption.json, `intake` is the amount absorbed
    (each food's share) and `eaten` the label amount before absorption.
    """
    targets = load_daily_targets(on) if targets is None else targets
    absorption = load_absorption()
    totals = {target["key"]: 0.0 for target in targets}
    # Before absorption: what the labels say was eaten. Equal to totals for
    # every nutrient whose absorption is not modelled.
    eaten = {target["key"]: 0.0 for target in targets}
    known_grams = {target["key"]: 0.0 for target in targets}
    gi_weighted_sum = 0.0
    gi_carb_weight = 0.0
    total_logged_grams = 0.0

    for row in log_rows:
        food = row.get("foods") or {}
        grams = _number(row.get("grams"))
        if grams is None or grams <= 0:
            continue

        total_logged_grams += grams
        factor = grams / 100.0

        for target in targets:
            key = target["key"]
            if key == "water":
                if str(food.get("name", "")).strip().lower() == "water":
                    totals[key] += grams
                    known_grams[key] += grams
                continue
            if key == "glycemic_index":
                glycemic_index = _number(food.get("glycemic_index"))
                carbohydrates = _number(food.get(COLUMN["carbs"]))
                if glycemic_index is None or carbohydrates is None:
                    continue
                known_grams[key] += grams
                carb_grams = max(0.0, carbohydrates * factor)
                if carb_grams:
                    gi_weighted_sum += glycemic_index * carb_grams
                    gi_carb_weight += carb_grams
                continue

            if key in COMBINED:
                parts = [_number(food.get(COLUMN[part])) for part in COMBINED[key]]
                known = [part for part in parts if part is not None]
                amount_per_100g = sum(known) if known else None
            else:
                amount_per_100g = _number(food.get(COLUMN[key]))
            if amount_per_100g is None:
                continue
            amount = amount_per_100g * factor
            eaten[key] += amount
            totals[key] += amount * absorbed_share(key, food, absorption)
            known_grams[key] += grams

    results = []
    for target in targets:
        key = target["key"]
        if key == "glycemic_index":
            intake = gi_weighted_sum / gi_carb_weight if gi_carb_weight else None
        elif key == "water":
            intake = (
                totals[key] / water_grams_per_unit(target)
                if known_grams[key] else None
            )
        else:
            intake = totals[key] if known_grams[key] else None
        if key in ("glycemic_index", "water"):
            eaten_amount = intake
        else:
            eaten_amount = eaten[key] if known_grams[key] else None
        coverage_denominator = (
            known_grams[key] if key == "water" else total_logged_grams
        )
        coverage = (
            known_grams[key] / coverage_denominator
            if coverage_denominator else 0.0
        )
        results.append({
            **target,
            "intake": intake,
            "eaten": eaten_amount,
            "absorbed": key in absorption,
            "coverage": coverage,
            "status": _status(target, intake, coverage, total_logged_grams > 0),
        })

    return results
