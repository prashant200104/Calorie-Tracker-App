"""Tests for the summary line above the targets table.

Offline: bucket_goals works on rows the caller supplies.
"""

import unittest

from analytics.targets import load_almost_share, load_summary_groups
from ui.dashboard import bucket_goals

GROUPS = ("Vitamins", "Minerals", "Amino acids", "Good fats")


def goal(share, value=100, mode="goal", group="Vitamins"):
    """A result row at `share` of its target (None = no data)."""
    return {"mode": mode, "value": value, "group": group,
            "intake": None if share is None else share * value}


def buckets(rows, almost=0.9, groups=GROUPS):
    return bucket_goals(rows, almost, groups)


class ThreeBuckets(unittest.TestCase):
    def setUp(self):
        self.almost = load_almost_share()

    def test_at_or_over_the_target_is_covered(self):
        self.assertEqual(buckets([goal(1.0), goal(1.5)]), (2, 0, 0))

    def test_just_under_is_almost(self):
        self.assertEqual(buckets([goal(0.9), goal(0.99)]), (0, 2, 0))

    def test_well_under_is_a_deficit(self):
        self.assertEqual(buckets([goal(0.5), goal(0.0)]), (0, 0, 2))

    def test_the_boundary_belongs_to_almost(self):
        self.assertEqual(buckets([goal(0.9)]), (0, 1, 0))

    def test_a_hair_below_the_boundary_is_a_deficit(self):
        self.assertEqual(buckets([goal(0.8999)]), (0, 0, 1))

    def test_a_hair_below_the_target_is_almost_not_covered(self):
        self.assertEqual(buckets([goal(0.9999)]), (0, 1, 0))

    def test_the_threshold_comes_from_config(self):
        rows = [goal(0.87)]
        self.assertEqual(buckets(rows, almost=0.85), (0, 1, 0))
        self.assertEqual(buckets(rows, almost=0.9), (0, 0, 1))

    def test_the_configured_threshold_is_sane(self):
        self.assertGreater(self.almost, 0.5)
        self.assertLessEqual(self.almost, 1.0)


class OnlyMicronutrients(unittest.TestCase):
    """Vitamins, minerals and amino acids. Nothing else."""

    def test_every_configured_group_is_counted(self):
        rows = [goal(1.0, group=g) for g in GROUPS]
        self.assertEqual(buckets(rows), (len(GROUPS), 0, 0))

    def test_good_fats_are_counted(self):
        self.assertEqual(buckets([goal(1.0, group="Good fats")]), (1, 0, 0))

    def test_fiber_is_left_out(self):
        """The hero card and the gut score already report fiber."""
        self.assertEqual(buckets([goal(0.5, group="Fiber")]), (0, 0, 0))

    def test_macros_are_left_out(self):
        self.assertEqual(buckets([goal(1.0, group="Macros")]), (0, 0, 0))

    def test_the_rest_are_left_out(self):
        for group in ("Bad fats", "Fiber", "Sugar", "Total fat", "Other", "Other limits"):
            self.assertEqual(buckets([goal(1.0, group=group)]), (0, 0, 0), group)

    def test_the_groups_come_from_config(self):
        self.assertEqual(set(load_summary_groups()), set(GROUPS))

    def test_every_configured_group_really_exists(self):
        import json
        from pathlib import Path
        data = json.loads(Path("config/daily_targets.json").read_text())
        known = {g["label"] for g in data["display_groups"]}
        self.assertTrue(set(load_summary_groups()) <= known)


class WhatCountsAsAGoal(unittest.TestCase):
    def test_limits_are_left_out(self):
        """A limit at 100% is the ceiling reached, not a goal covered."""
        self.assertEqual(buckets([goal(1.2, mode="limit")]), (0, 0, 0))

    def test_info_rows_are_left_out(self):
        self.assertEqual(buckets([goal(1.2, mode="info")]), (0, 0, 0))

    def test_zero_targets_are_left_out(self):
        self.assertEqual(buckets([goal(0, mode="zero")]), (0, 0, 0))


class EverythingAddsUp(unittest.TestCase):
    def test_the_three_always_sum_to_the_number_of_goals(self):
        rows = [goal(1.4), goal(1.0, group="Minerals"), goal(0.95, group="Amino acids"),
                goal(0.9), goal(0.3), goal(None),
                goal(1.0, mode="limit"), goal(0.5, mode="info"),
                goal(1.0, group="Macros")]
        covered, almost, deficit = buckets(rows)
        self.assertEqual(covered + almost + deficit,
                         sum(1 for r in rows
                             if r["mode"] == "goal" and r["group"] in GROUPS))

    def test_a_goal_with_no_data_counts_as_a_deficit(self):
        self.assertEqual(buckets([goal(None)]), (0, 0, 1))

    def test_a_goal_with_a_zero_target_counts_as_a_deficit(self):
        self.assertEqual(buckets([goal(1.0, value=0)]), (0, 0, 1))

    def test_nothing_logged_gives_nothing(self):
        self.assertEqual(buckets([]), (0, 0, 0))


class TheOldLineIsGone(unittest.TestCase):
    def test_incomplete_data_is_no_longer_counted_in_the_caption(self):
        from pathlib import Path
        body = (Path("ui/dashboard.py").read_text()
                .split("def render_target_comparison(")[1].split("\ndef ")[0])
        self.assertNotIn("incomplete food data", body)
        self.assertNotIn("goals covered", body)
        self.assertIn("Total targets:", body)


if __name__ == "__main__":
    unittest.main()
