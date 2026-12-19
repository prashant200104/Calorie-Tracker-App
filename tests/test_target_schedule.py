"""Tests for dated goals: the targets and floors in force on a given day.

Offline: nothing here touches Supabase. Run with
    PYTHONPATH=. ./venv/bin/python -m unittest discover -s tests -v
"""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from analytics import targets as targets_module
from analytics.targets import (
    compare_daily_targets,
    load_daily_targets,
    load_floors,
    load_schedule,
    period_on,
)
from db.nutrients import COLUMN

CUT_DAY = date(2026, 12, 13)      # the day the 2,000 kcal goal started
LAST_OLD_DAY = date(2026, 12, 12)  # the last day of the 2,200 kcal goal


def value_of(key, on=None):
    return next(t["value"] for t in load_daily_targets(on) if t["key"] == key)


def clear_caches():
    targets_module._current_targets.cache_clear()
    targets_module._current_floors.cache_clear()
    targets_module.load_schedule.cache_clear()


class TemporaryConfig:
    """Point the module at a config of our own, then put it back."""

    def __init__(self, data):
        self.data = data

    def __enter__(self):
        self.directory = tempfile.TemporaryDirectory()
        path = Path(self.directory.name) / "daily_targets.json"
        path.write_text(json.dumps(self.data), encoding="utf-8")
        self.original = targets_module.TARGETS_PATH
        targets_module.TARGETS_PATH = path
        clear_caches()
        return self

    def __exit__(self, *exc):
        targets_module.TARGETS_PATH = self.original
        self.directory.cleanup()
        clear_caches()
        return False


class CurrentBehaviourUnchanged(unittest.TestCase):
    """Nothing that worked before may behave differently."""

    def test_no_date_gives_the_current_targets(self):
        self.assertEqual(load_daily_targets(), load_daily_targets(None))
        self.assertEqual(value_of("calories"), 2000)
        self.assertEqual(value_of("protein"), 125)

    def test_no_date_gives_the_current_floors(self):
        self.assertEqual(load_floors()["calories"], 1875)
        self.assertEqual(load_floors(), load_floors(None))

    def test_shape_is_identical_for_a_dated_call(self):
        current = load_daily_targets()
        old = load_daily_targets(LAST_OLD_DAY)
        self.assertEqual([t["key"] for t in current], [t["key"] for t in old])
        self.assertEqual([t["group"] for t in current], [t["group"] for t in old])
        self.assertEqual([t["mode"] for t in current], [t["mode"] for t in old])
        self.assertEqual([t["unit"] for t in current], [t["unit"] for t in old])

    def test_a_dated_call_does_not_corrupt_the_cached_current_list(self):
        load_daily_targets(LAST_OLD_DAY)
        self.assertEqual(value_of("calories"), 2000)


class GoalsOnADay(unittest.TestCase):
    def test_before_the_cut_uses_the_old_goal(self):
        self.assertEqual(value_of("calories", date(2026, 12, 1)), 2200)
        self.assertEqual(value_of("protein", date(2026, 12, 1)), 180)
        self.assertEqual(value_of("carbs", date(2026, 12, 1)), 225)

    def test_the_day_before_the_cut_is_still_the_old_goal(self):
        self.assertEqual(value_of("calories", LAST_OLD_DAY), 2200)

    def test_the_day_of_the_cut_is_the_new_goal(self):
        self.assertEqual(value_of("calories", CUT_DAY), 2000)

    def test_after_the_cut_is_the_new_goal(self):
        self.assertEqual(value_of("calories", date(2027, 6, 1)), 2000)

    def test_keys_the_period_does_not_name_keep_their_current_value(self):
        self.assertEqual(value_of("fiber", date(2026, 12, 1)), value_of("fiber"))
        self.assertEqual(value_of("sodium", date(2026, 12, 1)), value_of("sodium"))

    def test_a_day_before_any_period_falls_back_to_current(self):
        # Nothing is recorded for early 2026, so there is nothing to apply.
        self.assertEqual(value_of("calories", date(2026, 1, 15)), 2000)
        self.assertIsNone(period_on(date(2026, 1, 15)))

    def test_period_on_returns_none_without_a_date(self):
        self.assertIsNone(period_on(None))

    def test_the_recorded_period_covers_what_it_claims(self):
        period = period_on(date(2026, 12, 1))
        self.assertIsNotNone(period)
        self.assertEqual(period["from"], date(2026, 10, 18))
        self.assertEqual(period["until"], LAST_OLD_DAY)


class FloorsOnADay(unittest.TestCase):
    def test_the_old_period_had_no_floors(self):
        self.assertEqual(load_floors(date(2026, 12, 1)), {})

    def test_floors_apply_from_the_cut(self):
        self.assertEqual(load_floors(CUT_DAY)["calories"], 1875)
        self.assertEqual(load_floors(CUT_DAY)["fiber"], 25)

    def test_floors_returned_are_a_copy(self):
        floors = load_floors(CUT_DAY)
        floors["calories"] = 1
        self.assertEqual(load_floors(CUT_DAY)["calories"], 1875)


class ComparingADayAgainstItsOwnGoal(unittest.TestCase):
    def setUp(self):
        # One food, 100 kcal per 100 g, eaten 2,000 g: exactly 2,000 kcal.
        self.rows = [{
            "date": "2026-12-01",
            "grams": 2000,
            "foods": {"name": "test_food", COLUMN["calories"]: 100},
        }]

    def result_for(self, on):
        return next(r for r in compare_daily_targets(self.rows, on=on) if r["key"] == "calories")

    def test_the_same_intake_is_judged_against_the_goal_of_the_day(self):
        self.assertEqual(self.result_for(date(2026, 12, 1))["value"], 2200)
        self.assertEqual(self.result_for(CUT_DAY)["value"], 2000)

    def test_intake_itself_does_not_change_with_the_date(self):
        self.assertEqual(self.result_for(date(2026, 12, 1))["intake"], 2000)
        self.assertEqual(self.result_for(CUT_DAY)["intake"], 2000)

    def test_status_follows_the_goal_of_the_day(self):
        self.assertEqual(self.result_for(date(2026, 12, 1))["status"], "Below target")
        self.assertEqual(self.result_for(CUT_DAY)["status"], "Covered")

    def test_explicit_targets_still_win(self):
        given = [{"key": "calories", "label": "Calories", "value": 1234,
                  "unit": "kcal", "mode": "goal", "group": "Macros"}]
        result = compare_daily_targets(self.rows, targets=given, on=date(2026, 12, 1))
        self.assertEqual(result[0]["value"], 1234)


class ScheduleRules(unittest.TestCase):
    """The config file is checked, so a mistake is loud instead of silent."""

    base = {"floors": {"calories": 1875}}

    def schedule(self, periods):
        return dict(self.base, schedule=periods)

    def test_implicit_until_runs_to_the_day_before_the_next_period(self):
        with TemporaryConfig(self.schedule([
            {"from": "2026-01-01", "targets": {"calories": 2500}},
            {"from": "2026-06-01", "until": "2026-12-31", "targets": {"calories": 2200}},
        ])):
            periods = load_schedule()
            self.assertEqual(periods[0]["until"], date(2026, 5, 31))
            self.assertEqual(periods[1]["from"], date(2026, 6, 1))

    def test_periods_are_sorted_however_they_are_written(self):
        with TemporaryConfig(self.schedule([
            {"from": "2026-06-01", "until": "2026-12-31", "targets": {"calories": 2200}},
            {"from": "2026-01-01", "targets": {"calories": 2500}},
        ])):
            self.assertEqual([p["from"].isoformat() for p in load_schedule()],
                             ["2026-01-01", "2026-06-01"])

    def test_a_missing_from_is_refused(self):
        with TemporaryConfig(self.schedule([{"until": "2026-12-31", "targets": {}}])):
            with self.assertRaisesRegex(ValueError, "needs a .from. date"):
                load_schedule()

    def test_the_last_period_must_close(self):
        with TemporaryConfig(self.schedule([{"from": "2026-01-01", "targets": {"calories": 2500}}])):
            with self.assertRaisesRegex(ValueError, "needs .until."):
                load_schedule()

    def test_overlapping_periods_are_refused(self):
        with TemporaryConfig(self.schedule([
            {"from": "2026-01-01", "until": "2026-07-01", "targets": {"calories": 2500}},
            {"from": "2026-06-01", "until": "2026-12-31", "targets": {"calories": 2200}},
        ])):
            with self.assertRaisesRegex(ValueError, "overlap"):
                load_schedule()

    def test_a_period_ending_before_it_starts_is_refused(self):
        with TemporaryConfig(self.schedule([
            {"from": "2026-06-01", "until": "2026-01-01", "targets": {"calories": 2500}},
        ])):
            with self.assertRaisesRegex(ValueError, "ends before it starts"):
                load_schedule()

    def test_an_unknown_nutrient_is_refused(self):
        with TemporaryConfig(self.schedule([
            {"from": "2026-01-01", "until": "2026-12-31", "targets": {"caloreis": 2500}},
        ])):
            with self.assertRaisesRegex(ValueError, "Unknown key"):
                load_schedule()

    def test_a_floor_only_key_is_allowed(self):
        with TemporaryConfig(dict(self.base, floors={"good_fat": 33}, schedule=[
            {"from": "2026-01-01", "until": "2026-12-31", "floors": {"good_fat": 30}},
        ])):
            self.assertEqual(load_schedule()[0]["floors"], {"good_fat": 30})

    def test_no_schedule_at_all_is_fine(self):
        with TemporaryConfig(self.base):
            self.assertEqual(load_schedule(), ())
            self.assertIsNone(period_on(date(2026, 12, 1)))

    def test_omitting_floors_inherits_todays(self):
        with TemporaryConfig(self.schedule([
            {"from": "2026-01-01", "until": "2026-12-31", "targets": {"calories": 2500}},
        ])):
            self.assertEqual(load_floors(date(2026, 6, 1)), {"calories": 1875})

    def test_declaring_empty_floors_clears_them(self):
        with TemporaryConfig(self.schedule([
            {"from": "2026-01-01", "until": "2026-12-31", "targets": {}, "floors": {}},
        ])):
            self.assertEqual(load_floors(date(2026, 6, 1)), {})


if __name__ == "__main__":
    unittest.main()
