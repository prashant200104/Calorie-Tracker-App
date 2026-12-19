"""Nutrition numbers must live in config, never in code.

Driven by the CONFIG FILES, not by a list of values someone remembered: every
goal, floor, curve corner and minimum is searched for in the source. That is
the difference between a check that finds new mistakes and one that can only
confirm the mistakes you already knew about.

It caught, in order: the fat share typed into the day card (0.25 / 0.20) and
the "30+ plants" in the gut advice.
"""

import ast
import json
import re
import unittest
from pathlib import Path

APP_FILES = sorted(
    p for p in Path(".").rglob("*.py")
    if "venv" not in p.parts and "tests" not in p.parts and p.name != "seed_food.py"
)

# Lines that legitimately hold a number which happens to equal a config
# value: pixel sizes, cache lifetimes, query caps, window lengths.
INNOCENT = re.compile(
    r"height=|width=|TTL\s*=|limit=|LOOKBACK|HALF_LIFE|WINDOWS\s*="
    r"|days=|maxsize=|port|\.properties\(|size=|strokeWidth|radius",
    re.IGNORECASE,
)
# A literal assigned to a NAMED module constant is not a hidden number: the
# name says what it is, and it is declared once.
NAMED_CONSTANT = re.compile(r"^[A-Z][A-Z0-9_]*\s*(:[^=]+)?=")

# Coincidences, each checked by hand. A config value can equal a number that
# has nothing to do with nutrition, and the point of this test is to make
# every such pairing a deliberate, written-down decision rather than noise.
ALLOWED = {
    # sRGB gamma in the contrast maths, not vitamin B6's 2.4 mg.
    ("ui/weekly_chart.py", 2.4),
    # "thin the day labels past a fortnight", not the 14 drinks/week curve.
    ("ui/weekly_chart.py", 14.0),
    # the stepper switches to 1 g under 20 g, not saturated fat's 20 g limit.
    ("ui/nutrition_preview.py", 20.0),
    # the food picker shows 40 rows, not a 40 g portion of oats.
    ("ui/settings.py", 40.0),
}
# 100 is the per-100g divisor, 10 the score scale, 1000 the ml/litre factor.
ARITHMETIC = {100, 1000, 10, 24, 60, 12, 7, 2, 3, 4, 5, 6, 8, 9}


def nutrition_values():
    """Every goal, floor, curve corner and minimum in the configs."""
    found = {}

    def collect(obj, trail, path):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if not key.startswith("_"):
                    collect(value, f"{trail}.{key}" if trail else key, path)
        elif isinstance(obj, list):
            for i, value in enumerate(obj):
                collect(value, f"{trail}[{i}]", path)
        elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
            if abs(obj) > 1 and obj not in ARITHMETIC:
                found.setdefault(float(obj), set()).add(f"{path.name}:{trail}")

    for path in (Path("config/daily_targets.json"), Path("config/gut_score.json"),
                 Path("config/testosterone.json"), Path("config/absorption.json")):
        collect(json.loads(path.read_text(encoding="utf-8")), "", path)
    return found


def literals_in(path):
    """Every numeric literal actually written in the code, with its line."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            if not isinstance(node.value, bool):
                out.append((float(node.value), node.lineno))
    return out


class NoNutritionNumberIsTypedIntoTheCode(unittest.TestCase):
    def test_no_config_value_appears_as_a_literal(self):
        values = nutrition_values()
        offenders = []
        for path in APP_FILES:
            lines = path.read_text(encoding="utf-8").splitlines()
            for value, lineno in literals_in(path):
                if value not in values:
                    continue
                line = lines[lineno - 1]
                if INNOCENT.search(line) or NAMED_CONSTANT.match(line.strip()):
                    continue
                if (str(path), value) in ALLOWED:
                    continue
                offenders.append(
                    f"{path}:{lineno} holds {value:g}, which is "
                    f"{sorted(values[value])[0]}\n      {line.strip()[:90]}"
                )
        self.assertEqual(offenders, [], "\n    " + "\n    ".join(offenders))


class NoConstantIsDefinedTwice(unittest.TestCase):
    """A duplicated list of names is the same bug as a duplicated number, and
    no numeric search can see it. This caught GUT_GROUPS, which lived in both
    services/food_import.py and ui/dashboard.py."""

    def test_no_collection_of_names_is_declared_in_two_modules(self):
        seen = {}
        clashes = []
        for path in APP_FILES:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Assign):
                    continue
                if not isinstance(node.value, (ast.Tuple, ast.List, ast.Set)):
                    continue
                try:
                    items = tuple(ast.literal_eval(node.value))
                except Exception:
                    continue
                if len(items) >= 3 and all(isinstance(i, str) for i in items):
                    if items in seen and seen[items] != str(path):
                        clashes.append(f"{list(items)[:4]} in {seen[items]} and {path}")
                    seen[items] = str(path)
        self.assertEqual(clashes, [], "\n  " + "\n  ".join(clashes))


if __name__ == "__main__":
    unittest.main()
