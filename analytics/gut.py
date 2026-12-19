"""Gut score: how gut-friendly the last 7 logged days were, out of 10.

Scored over a window, not one day: gut bacteria shift over days to weeks, and
the research behind each part was measured that way ("30 plants a week").
Days with nothing logged are left out rather than counted as empty.

Rules and per-food tags live in config/gut_score.json. Fiber and added sugar
are read against config/daily_targets.json, so moving those targets moves
this score too. This module only does arithmetic over rows the caller fetched.
"""

import json
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from analytics.targets import load_daily_targets
from db.nutrients import COLUMN

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "gut_score.json"
MEASURES = {"avg_fiber_g", "distinct_plants", "avg_fermented_servings", "avg_added_sugar_g"}
TAGS = {"legume", "whole_grain", "polyphenol"}
# The plant groups a food can belong to. One list, used by the import form's
# prompt and validation, and by the "eat a new plant" advice.
GROUPS = ("legumes", "vegetables", "fruits", "nuts_seeds", "grains")


@lru_cache(maxsize=1)
def load_gut_config():
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    for rule in config["parts"] + [config["penalty"]]:
        measure = rule["measure"]
        kind, _, tag = measure.partition(":")
        if measure not in MEASURES and not (kind == "avg_day_credit" and tag in TAGS):
            raise ValueError(f"Unknown gut measure: {measure}")
        xs = [x for x, _ in rule["curve"]]
        if xs != sorted(xs):
            raise ValueError(f"Gut curve for {rule['key']} must rise left to right")
    return config


def food_tags(food):
    """A food's tags from the database (foods.tags), or None when it has not
    been tagged yet. `reviewed` alone still counts as tagged: it means someone
    checked and nothing applies (milk, oil, water)."""
    tags = (food or {}).get("tags")
    return tags if tags else None


def _curve(x, corners):
    """Straight lines between [x, share] corners, flat beyond both ends."""
    if x <= corners[0][0]:
        return corners[0][1]
    for (x0, y0), (x1, y1) in zip(corners, corners[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return corners[-1][1]


def _per_100g(food, key):
    try:
        return float(food.get(COLUMN[key]) or 0)
    except (TypeError, ValueError):
        return 0.0


def _measures(rows):
    """Window measures from log rows, plus the foods with no gut tags."""
    days = defaultdict(lambda: {
        "fiber": 0.0, "added_sugar": 0.0, "fermented": 0.0, "tags": set(),
        "credit": defaultdict(float),
    })
    plants = set()
    untagged = set()

    for row in rows or []:
        food = row.get("foods") or {}
        day = row.get("date")
        try:
            grams = float(row.get("grams") or 0)
        except (TypeError, ValueError):
            continue
        if not food or not day or grams <= 0:
            continue

        factor = grams / 100.0
        totals = days[day]
        totals["fiber"] += _per_100g(food, "fiber") * factor
        totals["added_sugar"] += _per_100g(food, "added_sugar") * factor

        tags = food_tags(food)
        if tags is None:
            untagged.add(food.get("name"))
            continue
        totals["fermented"] += float(tags.get("fermented_servings_per_100g", 0)) * factor
        totals["tags"].update(tags.get("tags", []))
        plants.update(tags.get("plants", []))
        # A serving size makes the credit proportional to the portion;
        # without one, any amount earns the day.
        serving = tags.get("serving_g")
        for tag in tags.get("tags", []):
            totals["credit"][tag] += grams / float(serving) if serving else 1.0

    n = len(days)
    if not n:
        return None, 0, sorted(untagged)

    measures = {
        "avg_fiber_g": sum(d["fiber"] for d in days.values()) / n,
        "avg_added_sugar_g": sum(d["added_sugar"] for d in days.values()) / n,
        "avg_fermented_servings": sum(d["fermented"] for d in days.values()) / n,
        "distinct_plants": len(plants),
        "plants": sorted(plants),
    }
    for tag in TAGS:
        measures[f"days_with:{tag}"] = sum(tag in d["tags"] for d in days.values())
        # Each day's credit tops out at 1: two apples do not make up for a
        # day with none.
        credit = sum(min(1.0, d["credit"][tag]) for d in days.values())
        measures[f"day_credit:{tag}"] = credit
        measures[f"avg_day_credit:{tag}"] = credit / n
    return measures, n, sorted(untagged)


def _score_rule(rule, measures, targets):
    value = measures[rule["measure"]]
    x = value
    target = None
    if rule.get("relative_to_target"):
        target = float(targets[rule["relative_to_target"]]["value"])
        x = value / target if target else 0.0
    share = max(0.0, min(1.0, _curve(x, rule["curve"])))
    return {
        "key": rule["key"],
        "label": rule["label"],
        "max": float(rule["points"]),
        "points": share * float(rule["points"]),
        "value": value,
        "target": target,
    }


def gut_score(rows, config=None):
    """Score the rows of one window (the caller picks the 7 days).

    Returns None when nothing usable was logged, otherwise the score, each
    part with its points, the sugar deduction, the two weakest parts, and any
    logged foods that have no gut tags yet.
    """
    config = load_gut_config() if config is None else config
    measures, days, untagged = _measures(rows)
    if measures is None:
        return None

    targets = {target["key"]: target for target in load_daily_targets()}
    parts = [_score_rule(rule, measures, targets) for rule in config["parts"]]
    penalty = _score_rule(config["penalty"], measures, targets)

    score = sum(part["points"] for part in parts) - penalty["points"]
    weakest = sorted(parts, key=lambda p: (p["points"] / p["max"], -p["max"]))[:2]

    return {
        "score": max(0.0, min(10.0, score)),
        "days": days,
        "parts": parts,
        "penalty": penalty,
        "weakest": [part["key"] for part in weakest],
        "measures": measures,
        "untagged": untagged,
    }


def _logged_days(rows):
    return sorted({
        row["date"] for row in rows or []
        if row.get("foods") and row.get("date") and float(row.get("grams") or 0) > 0
    })


def gut_plan(rows, foods_by_name, config=None, max_items=4, min_gain=0.05):
    """A short 'add this every day' plan, built by trying it.

    Each everyday portion in config advice.plan_foods is added to every logged
    day of the window and the window is re-scored. The portion that raises the
    score most is kept, the rest are tried again on top of it, and so on --
    so a food that fills several weak parts at once (a legume that is also a
    new plant and fiber) comes first, and two foods that fill the same gap are
    not both suggested.

    Each step also names up to two close alternatives (at least 75% of the
    winner's gain), so the plan offers a choice, not a single food.

    Returns [{name, label, gain, score_before, score_after, helps, alternatives}],
    possibly empty when nothing would add at least `min_gain`.
    """
    config = load_gut_config() if config is None else config
    current = gut_score(rows, config)
    if current is None:
        return []

    days = _logged_days(rows)
    candidates = [
        (name, grams, label)
        for name, grams, label in config["advice"].get("plan_foods", [])
        if name in foods_by_name
    ]
    trial_rows = list(rows)
    plan = []

    while len(plan) < max_items:
        tried = []
        for name, grams, label in candidates:
            if any(step["name"] == name for step in plan):
                continue
            added = [{"date": day, "grams": grams, "foods": foods_by_name[name]} for day in days]
            scored = gut_score(trial_rows + added, config)
            tried.append({"name": name, "label": label, "rows": added, "scored": scored,
                          "gain": scored["score"] - current["score"]})
        if not tried:
            break
        tried.sort(key=lambda t: -t["gain"])
        best = tried[0]
        if best["gain"] < min_gain:
            break
        alternatives = [
            t["label"] for t in tried[1:]
            if t["gain"] >= max(min_gain, 0.75 * best["gain"])
        ][:2]

        before = {part["key"]: part["points"] for part in current["parts"]}
        helps = [
            part["label"] for part in best["scored"]["parts"]
            if part["points"] - before[part["key"]] >= 0.05
        ]
        plan.append({
            "name": best["name"],
            "label": best["label"],
            "gain": best["gain"],
            "score_before": current["score"],
            "score_after": best["scored"]["score"],
            "helps": helps,
            "alternatives": alternatives,
        })
        trial_rows += best["rows"]
        current = best["scored"]

    return plan


ORDER = {"miss": 0, "warn": 1, "ok": 2}


def _amount(x, whole):
    return f"{x:.0f}" if whole or abs(x - round(x)) < 0.05 else f"{x:.1f}"


def gut_report(result, config=None):
    """Rows for the weekly report card: each part as 'did X of Y', with a
    status -- 'miss' (below its minimum), 'warn' (above the minimum, short of
    the goal) or 'ok' (goal reached). Worst first, then by points lost.
    The sugar deduction joins as a 'miss' row when it cost anything."""
    config = load_gut_config() if config is None else config
    rules = {rule["key"]: rule for rule in config["parts"]}
    m, days = result["measures"], result["days"]
    rows = []
    for part in result["parts"]:
        rule = rules[part["key"]]
        measure = rule["measure"]
        if measure == "avg_fiber_g":
            actual, goal, unit, whole = part["value"], part["target"], "g a day", True
        elif measure == "distinct_plants":
            actual, goal, unit, whole = part["value"], rule["curve"][-1][0], "plants", True
        elif measure == "avg_fermented_servings":
            actual, goal, unit, whole = part["value"], rule["curve"][-1][0], "servings a day", False
        else:
            tag = measure.split(":", 1)[1]
            actual = m[f"day_credit:{tag}"]
            goal, unit, whole = math.ceil(rule["curve"][-1][0] * days), "days", False
        if actual >= goal - 1e-9:
            kind = "ok"
        elif actual < float(rule.get("minimum", 0)) - 1e-9:
            kind = "miss"
        else:
            kind = "warn"
        rows.append({"label": part["label"], "kind": kind, "lost": part["max"] - part["points"],
                     "did": f"{_amount(actual, whole)} of {_amount(goal, whole)} {unit}"})
    penalty = result["penalty"]
    if penalty["points"] >= 0.05:
        rows.append({"label": penalty["label"], "kind": "miss", "lost": penalty["points"],
                     "did": f"{penalty['value']:.0f} g a day (limit {penalty['target']:g} g)"})
    return sorted(rows, key=lambda r: (ORDER[r["kind"]], -r["lost"]))
