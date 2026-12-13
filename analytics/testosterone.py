"""Testosterone score: are eating and habits protecting natural testosterone?

Food cannot raise testosterone above a person's natural level, but several
habits lower it. Each factor in config/testosterone.json is measured over the
last logged days (or read from config/profile.json), mapped to a 0-1 share by
its curve, and weighted by how strong the evidence is.

Nutrient amounts come from compare_daily_targets, so zinc is the ABSORBED
amount, exactly as the targets table shows it.
"""

import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from analytics.gut import _curve
from analytics.targets import compare_daily_targets, load_daily_targets

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
PROFILE_MEASURES = {"sleep_hours", "alcohol_drinks_per_week", "body_fat_percent"}
LOG_MEASURES = {
    "deficit_share", "fat_kcal_share", "protein_g_per_kg", "carbs_g_per_kg",
    "zinc_vs_need", "vitamin_d_vs_need", "magnesium_vs_need", "omega3_vs_need",
    "added_sugar_vs_limit", "trans_fat_g",
}
# Daily amounts the log measures are built from (target keys).
DAILY_KEYS = ("calories", "fat", "protein", "carbs", "zinc", "vitamin_d",
              "magnesium", "omega3_epa_dha", "added_sugar", "trans_fat")


@lru_cache(maxsize=1)
def load_profile():
    return json.loads((CONFIG_DIR / "profile.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_testosterone_config():
    config = json.loads((CONFIG_DIR / "testosterone.json").read_text(encoding="utf-8"))
    for factor in config["factors"]:
        if factor["measure"] not in PROFILE_MEASURES | LOG_MEASURES:
            raise ValueError(f"Unknown testosterone measure: {factor['measure']}")
        xs = [x for x, _ in factor["curve"]]
        if xs != sorted(xs):
            raise ValueError(f"Curve for {factor['key']} must rise left to right")
    return config


def maintenance_kcal(profile=None):
    """Calories that hold weight: the profile's own number, else Mifflin-St Jeor
    resting energy x activity factor."""
    profile = load_profile() if profile is None else profile
    if profile.get("maintenance_kcal"):
        return float(profile["maintenance_kcal"])
    resting = (10 * profile["weight_kg"] + 6.25 * profile["height_cm"]
               - 5 * profile["age"] + (5 if profile.get("sex") == "male" else -161))
    return resting * float(profile.get("activity_factor", 1.55))


def _daily_averages(rows, min_day_calorie_share):
    by_day = defaultdict(list)
    for row in rows or []:
        if row.get("foods") and row.get("date"):
            by_day[row["date"]].append(row)

    calorie_goal = next(t["value"] for t in load_daily_targets() if t["key"] == "calories")
    kept = []
    for day_rows in by_day.values():
        day = {r["key"]: r["intake"] or 0.0 for r in compare_daily_targets(day_rows)}
        if day.get("calories", 0) >= min_day_calorie_share * calorie_goal:
            kept.append(day)
    if not kept:
        return None, 0
    return {key: sum(day.get(key, 0.0) for day in kept) / len(kept) for key in DAILY_KEYS}, len(kept)


def _measure(name, avg, profile, targets, maintenance):
    """(value, what it means in words) for one measure."""
    weight = float(profile["weight_kg"])
    if name in PROFILE_MEASURES:
        value = float(profile.get(name) or 0)
        unit = {"sleep_hours": " h a night", "alcohol_drinks_per_week": " drinks a week",
                "body_fat_percent": "% body fat"}[name]
        return value, f"{value:g}{unit}"
    if name == "deficit_share":
        value = (maintenance - avg["calories"]) / maintenance
        side = "below" if value >= 0 else "above"
        return value, (f"{avg['calories']:,.0f} kcal a day vs ~{maintenance:,.0f} maintenance "
                       f"({abs(value):.0%} {side})")
    if name == "fat_kcal_share":
        value = avg["fat"] * 9 / avg["calories"] if avg["calories"] else 0.0
        return value, f"{value:.0%} of calories ({avg['fat']:.0f} g a day)"
    if name == "protein_g_per_kg":
        value = avg["protein"] / weight
        return value, f"{value:.1f} g/kg ({avg['protein']:.0f} g a day)"
    if name == "carbs_g_per_kg":
        value = avg["carbs"] / weight
        return value, f"{value:.1f} g/kg ({avg['carbs']:.0f} g a day)"
    if name == "trans_fat_g":
        return avg["trans_fat"], f"{avg['trans_fat']:.1f} g a day"
    key = {"zinc_vs_need": "zinc", "vitamin_d_vs_need": "vitamin_d",
           "magnesium_vs_need": "magnesium", "omega3_vs_need": "omega3_epa_dha",
           "added_sugar_vs_limit": "added_sugar"}[name]
    target = targets[key]
    value = avg[key] / float(target["value"]) if target["value"] else 0.0
    word = "limit" if name == "added_sugar_vs_limit" else "need"
    label = " absorbed" if key == "zinc" else ""
    return value, (f"{avg[key]:.1f} {target['unit']}{label} a day "
                   f"({word} {float(target['value']):g})")


def testosterone_score(rows, config=None, profile=None):
    """Score the rows of one window (the caller picks the days).

    Returns None when no day has enough logged to judge, otherwise the score,
    every factor with its share and points, and the weakest few.
    """
    config = load_testosterone_config() if config is None else config
    profile = load_profile() if profile is None else profile
    avg, days = _daily_averages(rows, config["min_day_calorie_share"])
    if avg is None:
        return None

    targets = {target["key"]: target for target in load_daily_targets()}
    maintenance = maintenance_kcal(profile)
    factors = []
    for factor in config["factors"]:
        value, you = _measure(factor["measure"], avg, profile, targets, maintenance)
        share = max(0.0, min(1.0, _curve(value, factor["curve"])))
        factors.append({
            **{k: factor[k] for k in ("key", "label", "weight", "evidence", "effect", "advice")},
            "share": share,
            "points": share * factor["weight"],
            "you": you,
        })

    total = sum(f["weight"] for f in factors)
    score = 10 * sum(f["points"] for f in factors) / total if total else 0.0
    # What costs the most: big-evidence factors that are far from full.
    weakest = sorted(
        (f for f in factors if f["share"] < 0.95),
        key=lambda f: -(f["weight"] * (1 - f["share"])),
    )[:3]
    return {
        "score": score,
        "days": days,
        "factors": factors,
        "weakest": [f["key"] for f in weakest],
        "maintenance_kcal": maintenance,
    }


def testosterone_report(result, config=None):
    """Rows for the weekly report card: every factor not fully met, as
    'miss' (under half its points) or 'warn', with what you did and what was
    needed -- most costly first -- and the names of the factors met."""
    config = load_testosterone_config() if config is None else config
    need = {factor["key"]: factor.get("need", "") for factor in config["factors"]}
    issues = sorted(
        (f for f in result["factors"] if f["share"] < 0.95),
        key=lambda f: -(f["weight"] - f["points"]),
    )
    rows = [{"label": f["label"], "kind": "miss" if f["share"] < 0.5 else "warn",
             "did": f["you"].split(" (")[0], "need": need[f["key"]]} for f in issues]
    met = [f["label"] for f in result["factors"] if f["share"] >= 0.95]
    return rows, met
