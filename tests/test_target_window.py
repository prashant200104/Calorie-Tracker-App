"""Tests for the hidden 30-day %RDA column.

Offline: the cached window read is stubbed.
"""

import unittest
from datetime import date, timedelta

from db.nutrients import COLUMN
from ui import dashboard

CAL, VIT_A = COLUMN["calories"], COLUMN["vitamin_a"]
TODAY = date(2026, 12, 19)


def row(day, grams=1000, kcal=100, vit_a=None):
    food = {"name": "test", CAL: kcal}
    if vit_a is not None:
        food[VIT_A] = vit_a
    return {"id": 1, "date": day.isoformat(), "grams": grams,
            "food_id": 1, "foods": food}


class StubWindow:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        self.original = dashboard.cache.logs_between
        dashboard.cache.logs_between = lambda start, end: [
            r for r in self.rows if start.isoformat() <= r["date"] <= end.isoformat()
        ]
        return self

    def __exit__(self, *exc):
        dashboard.cache.logs_between = self.original
        return False


class WindowAverage(unittest.TestCase):
    def test_it_averages_over_logged_days_only(self):
        # Two days at exactly the 2,000 goal; the 28 unlogged days must not
        # drag the average down.
        rows = [row(TODAY, kcal=200), row(TODAY - timedelta(days=1), kcal=200)]
        with StubWindow(rows):
            window = dashboard._window_percentages(TODAY)
        self.assertAlmostEqual(window["calories"][0], 100.0, places=1)

    def test_a_quiet_day_does_not_count_as_zero(self):
        rows = [row(TODAY, kcal=200), row(TODAY - timedelta(days=1), kcal=200)]
        with StubWindow(rows):
            two_days = dashboard._window_percentages(TODAY)["calories"][0]
        with StubWindow([row(TODAY, kcal=200)]):
            one_day = dashboard._window_percentages(TODAY)["calories"][0]
        self.assertAlmostEqual(two_days, one_day, places=1)

    def test_it_averages_the_days_it_has(self):
        # 1,000 kcal is 50% of the 2,000 goal; 2,000 kcal is 100%.
        rows = [row(TODAY, kcal=100), row(TODAY - timedelta(days=1), kcal=200)]
        with StubWindow(rows):
            share = dashboard._window_percentages(TODAY)["calories"][0]
        self.assertAlmostEqual(share, 75.0, places=1)

    def test_each_day_is_measured_against_its_own_goal(self):
        """9 Dec sat under the old 2,200 goal, 19 Dec under 2,000. The same
        1,000 kcal is therefore 45% on one day and 50% on the other."""
        rows = [row(TODAY, kcal=100), row(date(2026, 12, 9), kcal=100)]
        with StubWindow(rows):
            share = dashboard._window_percentages(TODAY)["calories"][0]
        self.assertAlmostEqual(share, (1000 / 2000 + 1000 / 2200) / 2 * 100, places=1)

    def test_a_real_data_gap_is_flagged(self):
        """Half the food carries no vitamin A: the average is a floor."""
        rows = [row(TODAY, vit_a=100), row(TODAY, grams=1000)]
        rows[1]["id"] = 2
        with StubWindow(rows):
            _share, _amount, complete = dashboard._window_percentages(TODAY)["vitamin_a"]
        self.assertFalse(complete)

    def test_complete_data_is_not_flagged(self):
        rows = [row(TODAY, vit_a=100), row(TODAY - timedelta(days=1), vit_a=100)]
        rows[1]["id"] = 2
        with StubWindow(rows):
            _share, _amount, complete = dashboard._window_percentages(TODAY)["vitamin_a"]
        self.assertTrue(complete)

    def test_a_failed_read_gives_no_column_rather_than_a_crash(self):
        original = dashboard.cache.logs_between
        def boom(start, end):
            raise RuntimeError("connection lost")
        dashboard.cache.logs_between = boom
        try:
            self.assertEqual(dashboard._window_percentages(TODAY), {})
        finally:
            dashboard.cache.logs_between = original


class Formatting(unittest.TestCase):
    def test_a_known_share_is_a_percentage(self):
        self.assertEqual(dashboard._window_percentage((68.4, 680.0, True), "goal"), "68%")

    def test_incomplete_data_gets_a_star(self):
        self.assertEqual(dashboard._window_percentage((45.0, 45.0, False), "goal"), "45%*")

    def test_info_rows_are_not_judged(self):
        self.assertEqual(dashboard._window_percentage((50.0, 10.0, True), "info"), "—")

    def test_nothing_known_says_so(self):
        self.assertEqual(dashboard._window_percentage(None, "goal"), "No data")


class PlainAverage(unittest.TestCase):
    """The simple amount a day, with no goal attached."""

    def test_it_shows_the_amount_and_its_unit(self):
        self.assertEqual(dashboard._window_average((68.0, 680.0, True), "mcg"), "680 mcg")

    def test_it_keeps_the_decimals_that_matter(self):
        self.assertEqual(dashboard._window_average((50.0, 1.25, True), "mg"), "1.25 mg")

    def test_incomplete_data_gets_a_star(self):
        self.assertEqual(dashboard._window_average((45.0, 12.0, False), "mcg"), "12 mcg*")

    def test_nothing_known_says_so(self):
        self.assertEqual(dashboard._window_average(None, "mg"), "No data")

    def test_an_info_row_still_gets_its_average(self):
        """Cholesterol has no goal, so %RDA is blank -- the amount is the
        whole point of this column."""
        self.assertEqual(dashboard._window_average((None, 210.0, True), "mg"), "210 mg")

    def test_a_nutrient_with_no_goal_still_averages(self):
        rows = [row(TODAY, kcal=200)]
        with StubWindow(rows):
            window = dashboard._window_percentages(TODAY)
        share, amount, _complete = window["calories"]
        self.assertIsNotNone(amount)
        self.assertIsNotNone(share)


class Column(unittest.TestCase):
    def test_it_is_hidden_by_default(self):
        self.assertIn("30-day %RDA", dashboard.HIDDEN_TARGET_COLUMNS)

    def test_the_window_is_thirty_days(self):
        self.assertEqual(dashboard.TARGET_WINDOW_DAYS, 30)

    def test_no_seven_day_column_was_added(self):
        self.assertNotIn("7-day %RDA", dashboard.HIDDEN_TARGET_COLUMNS)


if __name__ == "__main__":
    unittest.main()
