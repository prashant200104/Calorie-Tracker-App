"""Load personal targets and compare them with a day's logged food."""

import json
import math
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
def load_daily_targets():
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


def absorption_groups():
    """Every absorption group named in absorption.json (for validating tags)."""
    return sorted({g for rule in load_absorption().values() for g in rule["groups"]})


@lru_cache(maxsize=1)
def load_floors():
    """{bar key: busy-week floor} from daily_targets.json "floors" -- the
    tick drawn on each main-card bar. Bars not listed get no tick."""
    data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
    floors = {k: float(v) for k, v in data.get("floors", {}).items() if not k.startswith("_")}
    for key, value in floors.items():
        if value <= 0:
            raise ValueError(f"Floor for {key} must be above zero")
    return floors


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


def compare_daily_targets(log_rows, targets=None):
    """Return target, consumed amount, data coverage, and status for each target.

    Coverage is weighted by logged food grams. Glycemic index is averaged by
    consumed carbohydrate grams and requires both GI and carbohydrate data.
    Water is counted from a food row named "water"; logged grams are read as
    millilitres (1 g/ml) and then converted into the unit its target declares.
    For nutrients in config/absorption.json, `intake` is the amount absorbed
    (each food's share) and `eaten` the label amount before absorption.
    """
    targets = load_daily_targets() if targets is None else targets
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
