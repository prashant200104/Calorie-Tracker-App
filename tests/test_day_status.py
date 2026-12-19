"""Tests for the colour rule behind the history bars and the day card.

Offline: nothing here touches Supabase.
"""

import unittest
from datetime import date

from analytics.targets import day_status, load_daily_targets, load_floors
from ui.weekly_chart import CHART_KEYS, MACRO_LINES, STATUS_COLORS, _scale_top, _spaced

GOALS = {"calories": 2000, "protein": 125, "carbs": 229, "fiber": 35}
FLOORS = {"calories": 1875, "protein": 92, "carbs": 160, "fiber": 25}
NO_FLOORS = {}


def status(key, amount, floors=FLOORS, goals=GOALS):
    return day_status(key, amount, goals, floors)


class CaloriesAreABand(unittest.TestCase):
    def test_inside_the_band_is_ok(self):
        self.assertEqual(status("calories", 1900), "ok")
        self.assertEqual(status("calories", 2000), "ok")
        self.assertEqual(status("calories", 1875), "ok")

    def test_under_the_floor_is_a_miss(self):
        self.assertEqual(status("calories", 1874), "miss")
        self.assertEqual(status("calories", 1200), "miss")

    def test_a_little_over_is_a_warning(self):
        self.assertEqual(status("calories", 2001), "warn")
        self.assertEqual(status("calories", 2200), "warn")

    def test_far_over_is_a_miss(self):
        self.assertEqual(status("calories", 2201), "miss")
        self.assertEqual(status("calories", 2600), "miss")

    def test_without_a_floor_nothing_is_too_low(self):
        self.assertEqual(status("calories", 1200, floors=NO_FLOORS), "ok")
        self.assertEqual(status("calories", 0, floors=NO_FLOORS), "ok")

    def test_without_a_floor_overshooting_still_counts(self):
        self.assertEqual(status("calories", 2100, floors=NO_FLOORS), "warn")
        self.assertEqual(status("calories", 2500, floors=NO_FLOORS), "miss")


class EverythingElseReachesTheGoal(unittest.TestCase):
    def test_at_or_over_the_goal_is_ok(self):
        self.assertEqual(status("protein", 125), "ok")
        self.assertEqual(status("protein", 200), "ok")

    def test_between_floor_and_goal_is_a_warning(self):
        self.assertEqual(status("protein", 124), "warn")
        self.assertEqual(status("protein", 92), "warn")

    def test_under_the_floor_is_a_miss(self):
        self.assertEqual(status("protein", 91), "miss")

    def test_more_is_never_penalised(self):
        self.assertEqual(status("fiber", 500), "ok")

    def test_without_a_floor_short_is_only_a_warning(self):
        self.assertEqual(status("protein", 10, floors=NO_FLOORS), "warn")


class UnknownNutrient(unittest.TestCase):
    def test_a_key_with_no_goal_is_info(self):
        self.assertEqual(status("vitamin_q", 5), "info")


class RealGoalsOfTheDay(unittest.TestCase):
    """The same intake, judged by the goals of two different days."""

    def judge(self, day, amount):
        on = date.fromisoformat(day)
        goals = {t["key"]: t["value"] for t in load_daily_targets(on)}
        return day_status("calories", amount, goals, load_floors(on))

    def test_2100_kcal_was_fine_before_the_cut(self):
        self.assertEqual(self.judge("2026-12-01", 2100), "ok")

    def test_the_same_2100_kcal_is_over_after_the_cut(self):
        self.assertEqual(self.judge("2026-12-15", 2100), "warn")

    def test_1800_kcal_was_fine_before_the_floor_existed(self):
        self.assertEqual(self.judge("2026-12-01", 1800), "ok")

    def test_the_same_1800_kcal_is_too_low_now(self):
        self.assertEqual(self.judge("2026-12-15", 1800), "miss")


class ChartScale(unittest.TestCase):
    def test_the_top_clears_the_biggest_day(self):
        self.assertGreater(_scale_top([2585], [2000], 100), 2585)

    def test_the_top_clears_the_biggest_goal(self):
        # A goal far above anything eaten must still fit on the chart.
        self.assertGreaterEqual(_scale_top([500], [3000], 100), 3000)

    def test_it_rounds_up_to_the_step(self):
        self.assertEqual(_scale_top([2585], [2200], 100) % 100, 0)
        self.assertEqual(_scale_top([30], [35], 5) % 5, 0)

    def test_it_survives_an_empty_day(self):
        self.assertGreater(_scale_top([0], [0], 10), 0)

    def test_every_chart_has_a_colour_for_every_status(self):
        for name in ("ok", "warn", "miss", "info"):
            self.assertIn(name, STATUS_COLORS)

    def test_there_are_two_charts_calories_and_the_macro_lines(self):
        self.assertEqual(CHART_KEYS, ("calories", "macros"))

    def test_the_three_macros_are_the_ones_asked_for(self):
        self.assertEqual(tuple(key for key, *_rest in MACRO_LINES),
                         ("protein", "carbs", "fat"))


class GoalGridLines(unittest.TestCase):
    def test_two_goals_far_apart_both_get_a_line(self):
        self.assertEqual(_spaced([2000.0, 2200.0], 3000), [2000.0, 2200.0])

    def test_two_goals_a_hair_apart_share_one_line(self):
        self.assertEqual(_spaced([225.0, 229.0], 340), [229.0])

    def test_the_later_goal_keeps_the_line(self):
        self.assertEqual(_spaced([100.0, 101.0], 1000), [101.0])

    def test_one_goal_is_left_alone(self):
        self.assertEqual(_spaced([35.0], 50), [35.0])

    def test_no_goals_gives_no_lines(self):
        self.assertEqual(_spaced([], 100), [])


if __name__ == "__main__":
    unittest.main()


class FatShareComesFromConfig(unittest.TestCase):
    """The day card must not keep its own copy of 'enough fat'."""

    def test_the_corners_match_the_testosterone_curve(self):
        from analytics.testosterone import load_testosterone_config
        from ui.dashboard import _fat_share_corners
        curve = next(f["curve"] for f in load_testosterone_config()["factors"]
                     if f["measure"] == "fat_kcal_share")
        corners = [x for x, _share in curve]
        self.assertEqual(_fat_share_corners(), (min(corners), max(corners)))

    def test_the_numbers_are_not_typed_into_the_dashboard(self):
        from pathlib import Path
        body = Path("ui/dashboard.py").read_text().split("def _day_report(")[1]
        self.assertNotIn("0.25", body)
        self.assertNotIn("0.20", body)
