"""Tests for the history window and the day's biggest calorie sources.

Offline: nothing here touches Supabase.
"""

import unittest

from db.nutrients import COLUMN
from ui.dashboard import WINDOWS, _calorie_sources

CALORIES = COLUMN["calories"]


def food_row(name, grams, per_100g, meal=None):
    row = {"grams": grams, "foods": {"name": name, CALORIES: per_100g}}
    if meal:
        row["recipe_id"] = 1
        row["recipes"] = {"name": meal}
    return row


class HistoryWindow(unittest.TestCase):
    def test_only_the_month_is_offered(self):
        self.assertEqual(WINDOWS, (30,))

    def test_the_week_button_is_gone(self):
        self.assertNotIn(7, WINDOWS)


class CalorieSources(unittest.TestCase):
    def test_biggest_first(self):
        rows = [
            food_row("rice", 100, 130),
            food_row("ghee", 100, 900),
            food_row("apple", 100, 52),
        ]
        self.assertEqual([name for name, _ in _calorie_sources(rows)],
                         ["ghee", "rice", "apple"])

    def test_a_meal_counts_as_one_source(self):
        rows = [
            food_row("noice_high_protein_egg", 165, 143, meal="omelette"),
            food_row("cold_pressed_mustard_oil", 14, 884, meal="omelette"),
            food_row("onion", 40, 40, meal="omelette"),
            food_row("health_factory_bread", 54, 245, meal=None),
        ]
        sources = _calorie_sources(rows)
        self.assertEqual(len(sources), 2)
        labels = [name for name, _ in sources]
        self.assertIn("omelette", labels)
        self.assertIn("health_factory_bread", labels)

    def test_a_meal_is_labelled_by_its_name_alone(self):
        rows = [food_row("egg", 100, 100, meal="omelette")]
        self.assertEqual(_calorie_sources(rows), [("omelette", 100.0)])

    def test_a_meal_sums_its_ingredients(self):
        rows = [
            food_row("egg", 100, 100, meal="omelette"),
            food_row("oil", 100, 200, meal="omelette"),
        ]
        self.assertEqual(_calorie_sources(rows), [("omelette", 300.0)])

    def test_the_same_food_logged_twice_is_added_up(self):
        rows = [food_row("rice", 100, 130), food_row("rice", 100, 130)]
        self.assertEqual(_calorie_sources(rows), [("rice", 260.0)])

    def test_two_different_meals_stay_apart(self):
        rows = [
            food_row("egg", 100, 100, meal="omelette"),
            food_row("bread", 100, 100, meal="butter_garlic_bread"),
        ]
        self.assertEqual(len(_calorie_sources(rows)), 2)

    def test_at_most_three(self):
        rows = [food_row(f"food{i}", 100, 100 * i) for i in range(1, 7)]
        self.assertEqual(len(_calorie_sources(rows)), 3)

    def test_limit_is_adjustable(self):
        rows = [food_row(f"food{i}", 100, 100 * i) for i in range(1, 7)]
        self.assertEqual(len(_calorie_sources(rows, limit=5)), 5)

    def test_rows_without_a_food_are_skipped(self):
        rows = [{"grams": 100, "foods": None}, food_row("rice", 100, 130)]
        self.assertEqual(_calorie_sources(rows), [("rice", 130.0)])

    def test_unknown_calories_count_as_zero_not_a_crash(self):
        rows = [{"grams": 100, "foods": {"name": "mystery"}}]
        self.assertEqual(_calorie_sources(rows), [("mystery", 0.0)])

    def test_a_broken_grams_value_is_skipped(self):
        rows = [food_row("rice", "lots", 130), food_row("dal", 100, 100)]
        self.assertEqual(_calorie_sources(rows), [("dal", 100.0)])

    def test_nothing_logged_gives_nothing(self):
        self.assertEqual(_calorie_sources([]), [])


if __name__ == "__main__":
    unittest.main()


class TargetsTableColumns(unittest.TestCase):
    """Three columns show; the rest are hidden, not dropped, so the table's
    own column menu can bring them back."""

    def test_the_hidden_columns_are_the_amounts_and_the_window(self):
        from ui.dashboard import HIDDEN_TARGET_COLUMNS
        self.assertEqual(HIDDEN_TARGET_COLUMNS,
                         ("Today", "Target", "Eaten (before absorption)",
                          "30-day avg", "30-day %RDA"))

    def test_group_nutrient_and_percent_stay_visible(self):
        from ui.dashboard import HIDDEN_TARGET_COLUMNS
        for name in ("Group", "Nutrient", "% RDA"):
            self.assertNotIn(name, HIDDEN_TARGET_COLUMNS)

    def test_every_column_is_still_built_into_the_rows(self):
        from pathlib import Path
        body = Path("ui/dashboard.py").read_text().split("def render_target_comparison(")[1]
        for name in ("Group", "Nutrient", "% RDA", "Today", "Target",
                     "Eaten (before absorption)", "30-day avg", "30-day %RDA"):
            self.assertIn(f'"{name}"', body)
