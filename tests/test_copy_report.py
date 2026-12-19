"""Tests for the copy-to-chat report: today alone, and a whole window.

Offline: the cached reads are stubbed, so nothing touches Supabase.
"""

import unittest
from datetime import date, timedelta

from db.nutrients import COLUMN
from services.clock import current_day
from ui import weekly_report

CALORIES = COLUMN["calories"]
PROTEIN = COLUMN["protein"]


def food_row(day, name, grams, kcal, protein=0, meal=None, log_id=1, food_id=None):
    # Shaped like a real row from get_logs_between: id, date, grams, food_id,
    # recipe_id, the joined food and (for a meal) the recipe name.
    row = {
        "id": log_id,
        "date": day.isoformat(),
        "grams": grams,
        "food_id": food_id if food_id is not None else log_id,
        "foods": {"name": name, CALORIES: kcal, PROTEIN: protein},
    }
    if meal:
        row["recipe_id"] = 1
        row["recipes"] = {"name": meal}
    return row


class StubbedLogs:
    """Hand build_report a fixed set of rows instead of the database."""

    def __init__(self, rows, recipes=()):
        self.rows = rows
        self.recipes = recipes

    def __enter__(self):
        self.original_logs = weekly_report.cache.logs_between
        self.original_recipes = weekly_report.cache.recipes_with_items
        weekly_report.cache.logs_between = lambda start, end: [
            r for r in self.rows if start.isoformat() <= r["date"] <= end.isoformat()
        ]
        weekly_report.cache.recipes_with_items = lambda: list(self.recipes)
        return self

    def __exit__(self, *exc):
        weekly_report.cache.logs_between = self.original_logs
        weekly_report.cache.recipes_with_items = self.original_recipes
        return False


# The app's day, not the calendar's: it rolls at 4 am, so between midnight
# and 4 am "today" is still the day before.
TODAY = current_day()
YESTERDAY = TODAY - timedelta(days=1)


class TodayOnly(unittest.TestCase):
    def test_one_day_uses_the_same_format_as_any_window(self):
        """The format is fixed: the LLM prompt depends on it, so one day gets
        the same header, the same field order and the same summary block."""
        with StubbedLogs([food_row(TODAY, "rice", 100, 130)]):
            report = weekly_report.build_report(1)
        self.assertIn(
            f"# Food log — {TODAY.isoformat()} to {TODAY.isoformat()} (last 1 days)", report)
        self.assertIn("Item line: name | amount | kcal | protein_g", report)
        self.assertIn("## summary", report)
        self.assertIn("days with food logged: 1 of 1", report)
        self.assertIn("DAILY AVERAGE", report)
        self.assertIn("DAY TOTAL", report)

    def test_one_days_average_equals_its_day_total(self):
        with StubbedLogs([food_row(TODAY, "rice", 100, 130)]):
            report = weekly_report.build_report(1)
        day_total = next(l for l in report.splitlines() if l.startswith("DAY TOTAL"))
        average = next(l for l in report.splitlines() if l.startswith("DAILY AVERAGE"))
        self.assertEqual(day_total.split("|", 2)[2], average.split("|", 2)[2])

    def test_one_day_ignores_earlier_days(self):
        with StubbedLogs([
            food_row(TODAY, "rice", 100, 130),
            food_row(YESTERDAY, "ghee", 100, 900, log_id=2),
        ]):
            report = weekly_report.build_report(1)
        self.assertIn("Rice", report)
        self.assertNotIn("Ghee", report)

    def test_nothing_logged_today_gives_none(self):
        with StubbedLogs([food_row(YESTERDAY, "rice", 100, 130)]):
            self.assertIsNone(weekly_report.build_report(1))


class WholeWindow(unittest.TestCase):
    def test_thirty_days_keeps_its_heading_and_average(self):
        with StubbedLogs([
            food_row(TODAY, "rice", 100, 130),
            food_row(YESTERDAY, "ghee", 100, 900, log_id=2),
        ]):
            report = weekly_report.build_report(30)
        self.assertIn("(last 30 days)", report)
        self.assertIn("## summary", report)
        self.assertIn("DAILY AVERAGE", report)
        self.assertIn("days with food logged: 2 of 30", report)

    def test_a_day_with_nothing_says_so(self):
        with StubbedLogs([food_row(TODAY, "rice", 100, 130)]):
            report = weekly_report.build_report(3)
        self.assertIn("no food logged", report)

    def test_the_targets_line_is_present(self):
        with StubbedLogs([food_row(TODAY, "rice", 100, 130)]):
            report = weekly_report.build_report(1)
        self.assertIn("Daily targets:", report)
        self.assertIn("kcal 2000 (goal)", report)

    def test_a_meal_is_one_line_marked_as_a_meal(self):
        recipe = {"id": 1, "name": "omelette", "recipe_items": []}
        with StubbedLogs([food_row(TODAY, "egg", 165, 143, meal="omelette")], recipes=[recipe]):
            report = weekly_report.build_report(1)
        self.assertIn("[meal]", report)
        self.assertIn("Omelette", report)


if __name__ == "__main__":
    unittest.main()
