"""Is the gut score driven by config and the database, or by typed-in numbers?

Every test here changes an input and asserts the score follows. Offline:
scoring takes rows the caller supplies, so nothing touches Supabase.
"""

import copy
import unittest

from analytics.gut import GROUPS, TAGS, gut_report, gut_score, load_gut_config
from analytics.targets import load_daily_targets
from db.nutrients import COLUMN

FIBER, SUGAR = COLUMN["fiber"], COLUMN["added_sugar"]


def food(name, fiber=0, added_sugar=0, tags=None):
    return {"name": name, FIBER: fiber, SUGAR: added_sugar, "tags": tags or {"reviewed": True}}


def day(date, foods_and_grams):
    return [{"date": date, "grams": grams, "foods": f} for f, grams in foods_and_grams]


def week(foods_and_grams, days=7):
    rows = []
    for i in range(days):
        rows += day(f"2026-12-{i + 1:02d}", foods_and_grams)
    return rows


def part(result, key):
    return next(p for p in result["parts"] if p["key"] == key)


class ConfigDrivesTheScore(unittest.TestCase):
    def setUp(self):
        self.config = copy.deepcopy(load_gut_config())
        self.rows = week([(food("oats", fiber=10), 350)])

    def test_the_points_on_a_part_come_from_config(self):
        base = part(gut_score(self.rows, self.config), "fiber")["max"]
        self.config["parts"][0]["points"] = base * 2
        doubled = part(gut_score(self.rows, self.config), "fiber")["max"]
        self.assertEqual(doubled, base * 2)

    def test_changing_a_curve_changes_the_points_earned(self):
        # Half the fiber goal, so there is room for the curve to matter.
        rows = week([(food("oats", fiber=10), 175)])
        before = part(gut_score(rows, self.config), "fiber")["points"]
        # Make the fiber curve reach full marks at half the intake.
        fiber_rule = next(r for r in self.config["parts"] if r["key"] == "fiber")
        fiber_rule["curve"] = [[0, 0], [0.5, 1]]
        after = part(gut_score(rows, self.config), "fiber")["points"]
        self.assertGreater(after, before)
        self.assertAlmostEqual(after, part(gut_score(rows, self.config), "fiber")["max"])

    def test_removing_a_part_removes_it_from_the_score(self):
        keys = {p["key"] for p in gut_score(self.rows, self.config)["parts"]}
        self.assertIn("plants", keys)
        self.config["parts"] = [r for r in self.config["parts"] if r["key"] != "plants"]
        keys = {p["key"] for p in gut_score(self.rows, self.config)["parts"]}
        self.assertNotIn("plants", keys)

    def test_adding_a_part_adds_it(self):
        extra = dict(self.config["parts"][0], key="fiber_again", label="Fiber again")
        self.config["parts"] = self.config["parts"] + [extra]
        keys = {p["key"] for p in gut_score(self.rows, self.config)["parts"]}
        self.assertIn("fiber_again", keys)

    def test_the_fiber_goal_comes_from_daily_targets(self):
        """relative_to_target points at the real target, not a copy."""
        goal = next(t["value"] for t in load_daily_targets() if t["key"] == "fiber")
        self.assertEqual(part(gut_score(self.rows, self.config), "fiber")["target"], goal)

    def test_the_score_cannot_leave_zero_to_ten(self):
        for rule in self.config["parts"]:
            rule["points"] = 100
        self.assertLessEqual(gut_score(self.rows, self.config)["score"], 10.0)
        self.assertGreaterEqual(gut_score(self.rows, self.config)["score"], 0.0)


class DatabaseTagsDriveTheParts(unittest.TestCase):
    """Plants, fermented servings and the day credits all come from
    foods.tags, so tagging a food in the app changes the score."""

    def setUp(self):
        self.config = copy.deepcopy(load_gut_config())

    def test_plants_are_counted_from_the_tags(self):
        plain = gut_score(week([(food("rice"), 200)]), self.config)
        tagged = gut_score(week([
            (food("rice"), 200),
            (food("apple", tags={"plants": ["apple"], "group": "fruits"}), 150),
            (food("guava", tags={"plants": ["guava"], "group": "fruits"}), 150),
        ]), self.config)
        self.assertEqual(plain["measures"]["distinct_plants"], 0)
        self.assertEqual(tagged["measures"]["distinct_plants"], 2)

    def test_the_same_plant_twice_counts_once(self):
        result = gut_score(week([
            (food("apple", tags={"plants": ["apple"]}), 150),
            (food("apple_juice", tags={"plants": ["apple"]}), 150),
        ]), self.config)
        self.assertEqual(result["measures"]["distinct_plants"], 1)

    def test_fermented_servings_come_from_the_tag(self):
        result = gut_score(week([
            (food("curd", tags={"fermented_servings_per_100g": 1}), 200),
        ]), self.config)
        self.assertAlmostEqual(result["measures"]["avg_fermented_servings"], 2.0)

    def test_a_day_credit_tops_out_at_one(self):
        """Two servings in a day is still one day of legumes."""
        one = gut_score(week([(food("chana", tags={"tags": ["legume"]}), 30)]), self.config)
        two = gut_score(week([
            (food("chana", tags={"tags": ["legume"]}), 30),
            (food("dal", tags={"tags": ["legume"]}), 30),
        ]), self.config)
        self.assertEqual(one["measures"]["avg_day_credit:legume"],
                         two["measures"]["avg_day_credit:legume"])

    def test_a_serving_size_makes_the_credit_proportional(self):
        half = gut_score(week([
            (food("apple", tags={"tags": ["polyphenol"], "serving_g": 100}), 50),
        ]), self.config)
        self.assertAlmostEqual(half["measures"]["avg_day_credit:polyphenol"], 0.5)

    def test_untagged_foods_are_named_not_silently_dropped(self):
        result = gut_score(week([({"name": "mystery", FIBER: 5}, 100)]), self.config)
        self.assertIn("mystery", result["untagged"])

    def test_every_tag_in_the_vocabulary_is_scored(self):
        for tag in TAGS:
            result = gut_score(week([(food("x", tags={"tags": [tag]}), 100)]), self.config)
            self.assertIn(f"avg_day_credit:{tag}", result["measures"])


class SugarPenalty(unittest.TestCase):
    def setUp(self):
        self.config = copy.deepcopy(load_gut_config())
        self.limit = next(t["value"] for t in load_daily_targets() if t["key"] == "added_sugar")

    def test_under_the_limit_costs_nothing(self):
        rows = week([(food("tea", added_sugar=1), 100)])
        self.assertEqual(gut_score(rows, self.config)["penalty"]["points"], 0)

    def test_over_the_limit_costs_points(self):
        rows = week([(food("sweets", added_sugar=100), self.limit * 2)])
        self.assertGreater(gut_score(rows, self.config)["penalty"]["points"], 0)

    def test_the_limit_comes_from_daily_targets(self):
        rows = week([(food("tea", added_sugar=1), 100)])
        self.assertEqual(gut_score(rows, self.config)["penalty"]["target"], self.limit)


class NothingLogged(unittest.TestCase):
    def test_no_rows_gives_no_score(self):
        self.assertIsNone(gut_score([], load_gut_config()))

    def test_rows_with_no_food_give_no_score(self):
        self.assertIsNone(gut_score([{"date": "2026-12-01", "grams": 100}], load_gut_config()))


class ReportRows(unittest.TestCase):
    def test_every_part_reaches_the_report(self):
        config = load_gut_config()
        result = gut_score(week([(food("oats", fiber=10), 350)]), config)
        labels = {r["label"] for r in gut_report(result, config)}
        for rule in config["parts"]:
            self.assertIn(rule["label"], labels)

    def test_the_groups_are_shared_not_copied(self):
        """The import form and the advice must agree on the plant groups."""
        from services.food_import import GUT_GROUPS
        self.assertIs(GUT_GROUPS, GROUPS)


if __name__ == "__main__":
    unittest.main()
