"""Tests for the macro line chart and its three ticks.

Offline: nothing here touches Supabase.
"""

import json
import unittest
from datetime import date, timedelta

import pandas as pd

from ui.weekly_chart import (MACRO_LINES, _macro_range, _order_and_labels, _prepare,
                             macro_color, readable_fill, tick_dot_css)


def frame(days=30, protein=150, carbs=235, fat=71):
    """A daily-totals frame shaped like analytics.totals returns."""
    start = date(2026, 11, 20)
    return pd.DataFrame([
        {
            "date": start + timedelta(days=i),
            "calories": 2000,
            "protein": protein,
            "carbs": carbs,
            "fat": fat,
            "fiber": 30,
        }
        for i in range(days)
    ])


def spec_of(chart):
    return json.loads(chart.to_json())


STATUS_HUES = {"#059669", "#d97706", "#e11d48"}


def luminance(hex_color):
    """Relative luminance, for contrast checks."""
    channels = []
    for i in (1, 3, 5):
        c = int(hex_color[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = channels
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)))
    return (lb + 0.05) / (la + 0.05)


class Ticks(unittest.TestCase):
    def test_three_macros_each_with_a_light_and_dark_colour(self):
        self.assertEqual(len(MACRO_LINES), 3)
        for key, label, light, dark in MACRO_LINES:
            self.assertTrue(key and label)
            self.assertTrue(light.startswith("#") and len(light) == 7)
            self.assertTrue(dark.startswith("#") and len(dark) == 7)

    def test_the_chosen_palette_is_used(self):
        self.assertEqual(macro_color("protein", "light"), "#4f46e5")
        self.assertEqual(macro_color("carbs", "light"), "#0891b2")
        self.assertEqual(macro_color("fat", "light"), "#1e40af")

    def test_no_macro_borrows_a_status_colour(self):
        """Green, amber and red mean on target, close and off target."""
        for _key, _label, light, dark in MACRO_LINES:
            self.assertNotIn(light, STATUS_HUES)
            self.assertNotIn(dark, STATUS_HUES)

    def test_every_macro_has_its_own_colour(self):
        for index in (2, 3):
            colors = [spec[index] for spec in MACRO_LINES]
            self.assertEqual(len(colors), len(set(colors)))

    def test_each_colour_is_readable_on_its_own_background(self):
        """#1e40af on a near-black page is invisible; the dark variants fix it."""
        for _key, _label, light, dark in MACRO_LINES:
            self.assertGreater(contrast(light, "#ffffff"), 3.0)
            self.assertGreater(contrast(dark, "#0e1117"), 3.0)

    def test_an_unknown_macro_is_refused(self):
        with self.assertRaises(KeyError):
            macro_color("vitamin_q", "light")


def varying(lo, hi, days=30):
    """A frame where one macro really moves, to test the range hugs it."""
    import pandas as pd
    from datetime import date, timedelta
    start = date(2026, 11, 20)
    span = [lo + (hi - lo) * (i % 5) / 4 for i in range(days)]
    return pd.DataFrame([
        {"date": start + timedelta(days=i), "calories": 2000,
         "protein": span[i], "carbs": 235, "fat": 71, "fiber": 30}
        for i in range(days)
    ])


class Rescaling(unittest.TestCase):
    """Unticking a macro must rescale the chart to what is left."""

    def setUp(self):
        self.df = _prepare(frame(protein=150, carbs=235, fat=71))

    def test_all_three_span_the_lowest_to_the_highest(self):
        low, high = _macro_range(self.df, ["protein", "carbs", "fat"])
        self.assertLessEqual(low, 71)
        self.assertGreaterEqual(high, 235)

    def test_dropping_carbs_drops_the_top(self):
        _low, with_carbs = _macro_range(self.df, ["protein", "carbs", "fat"])
        _low2, without = _macro_range(self.df, ["protein", "fat"])
        self.assertLess(without, with_carbs)

    def test_fat_alone_brackets_fat(self):
        low, high = _macro_range(self.df, ["fat"])
        self.assertLessEqual(low, 71)
        self.assertGreaterEqual(high, 71)
        self.assertLess(high - low, 60)

    def test_the_range_hugs_the_data_instead_of_starting_at_zero(self):
        # Protein moving 120..200 must not be drawn on a 0..240 axis, which
        # is what flattened the line.
        df = _prepare(varying(120, 200))
        low, high = _macro_range(df, ["protein"])
        self.assertGreater(low, 0)
        self.assertLess(high - low, 160)

    def test_the_data_fits_inside_the_range(self):
        df = _prepare(varying(120, 200))
        low, high = _macro_range(df, ["protein"])
        self.assertLessEqual(low, df["protein"].min())
        self.assertGreaterEqual(high, df["protein"].max())

    def test_a_single_macro_makes_room_for_its_goal(self):
        low, high = _macro_range(self.df, ["protein"], goals=[180])
        self.assertGreaterEqual(high, 180)
        self.assertLessEqual(low, 150)

    def test_a_flat_macro_still_gets_a_range(self):
        low, high = _macro_range(self.df, ["protein"])
        self.assertGreater(high, low)

    def test_an_empty_frame_does_not_crash(self):
        empty = _prepare(frame(protein=0, carbs=0, fat=0))
        low, high = _macro_range(empty, ["protein", "carbs", "fat"])
        self.assertGreaterEqual(low, 0)
        self.assertGreater(high, low)

    def test_the_edges_are_round_numbers(self):
        low, high = _macro_range(self.df, ["protein", "carbs", "fat"])
        self.assertEqual(low % 10, 0)
        self.assertEqual(high % 10, 0)


class PreparedFrame(unittest.TestCase):
    def test_it_adds_the_calorie_goal_and_status(self):
        df = _prepare(frame())
        self.assertIn("goal_calories", df)
        self.assertIn("status_calories", df)
        self.assertEqual(len(df), 30)

    def test_it_does_not_add_macro_goal_columns(self):
        # The macro chart shows shape, not a verdict, so it needs no goals.
        df = _prepare(frame())
        for key in ("protein", "carbs", "fat"):
            self.assertNotIn(f"goal_{key}", df)

    def test_days_are_sorted_and_labelled(self):
        df = _prepare(frame())
        self.assertEqual(list(df["iso"]), sorted(df["iso"]))
        order, labels = _order_and_labels(df)
        self.assertEqual(len(order), 30)
        self.assertIsNotNone(labels)  # thinned past a fortnight

    def test_a_short_window_keeps_every_label(self):
        df = _prepare(frame(days=7))
        _order, labels = _order_and_labels(df)
        self.assertIsNone(labels)


if __name__ == "__main__":
    unittest.main()


ALL = ["protein", "carbs", "fat"]


class MacroTapRow(unittest.TestCase):
    """One row, three taps, no boxes. Off means the colour goes."""

    def test_each_macro_gets_a_rule_keyed_to_its_tap(self):
        """The block is CSS on .st-key-<key>, the class Streamlit generates
        for a keyed widget -- the hook theme.py already uses."""
        css = tick_dot_css("light", ALL)
        for key in ALL:
            self.assertIn(f".st-key-macro_tap_{key} button", css)

    def test_a_showing_macro_fills_its_block_with_its_colour(self):
        css = tick_dot_css("light", ALL)
        for key, _label, hexcode, _dark in MACRO_LINES:
            self.assertIn(f"background:{readable_fill(hexcode)}", css)

    def test_a_dropped_macro_goes_grey(self):
        from ui.weekly_chart import OFF_FILL
        css = tick_dot_css("light", ["protein"])
        self.assertIn(f"background:{OFF_FILL['light']}", css)
        self.assertNotIn(readable_fill(macro_color("carbs", "light")), css)
        self.assertIn(readable_fill(macro_color("protein", "light")), css)

    def test_nothing_showing_means_no_colour_at_all(self):
        css = tick_dot_css("light", [])
        for _key, _label, hexcode, _dark in MACRO_LINES:
            self.assertNotIn(f"background:{readable_fill(hexcode)}", css)

    def test_the_colours_follow_the_dark_page(self):
        css = tick_dot_css("dark", ALL)
        for _key, _label, _light, hexcode in MACRO_LINES:
            self.assertIn(f"background:{readable_fill(hexcode)}", css)

    def test_the_blocks_carry_no_border_or_shadow(self):
        css = tick_dot_css("light", ALL)
        self.assertIn("border:none", css)
        self.assertIn("box-shadow:none", css)
        self.assertIn("transform:none", css)

    def test_the_row_is_forced_into_three_columns(self):
        """Streamlit stacks columns below 640px, which is every phone."""
        css = tick_dot_css("light", ALL)
        self.assertIn("grid-template-columns:repeat(3,minmax(0,1fr))", css)
        self.assertIn("st-key-macrotaps", css)

    def test_the_label_is_readable_on_every_block(self):
        from ui.weekly_chart import _contrast
        for _key, _label, light, dark in MACRO_LINES:
            self.assertGreaterEqual(_contrast("#ffffff", readable_fill(light)), 4.5)
            self.assertGreaterEqual(_contrast("#ffffff", readable_fill(dark)), 4.5)

    def test_a_colour_that_already_reads_is_left_alone(self):
        self.assertEqual(readable_fill("#1e40af"), "#1e40af")

    def test_a_colour_too_pale_for_white_text_is_deepened(self):
        self.assertNotEqual(readable_fill("#0891b2"), "#0891b2")

    def test_it_is_a_single_style_block(self):
        css = tick_dot_css("light", ALL)
        self.assertTrue(css.startswith("<style>") and css.endswith("</style>"))
        self.assertEqual(css.count("<style>"), 1)

    def test_the_three_sit_in_one_keyed_row(self):
        from pathlib import Path
        body = Path("ui/weekly_chart.py").read_text().split("def macro_toggles(")[1]
        self.assertIn("st.columns(len(MACRO_LINES)", body)
        self.assertIn('st.container(key="macrotaps")', body)

    def test_the_dot_colour_follows_the_page(self):
        self.assertNotEqual(macro_color("fat", "light"), macro_color("fat", "dark"))


class GoalBoundary(unittest.TestCase):
    """Each macro's goal is a dashed line in its own colour, in the same
    layer -- a second layer would cost the tap-a-day selection."""

    def setUp(self):
        from ui.weekly_chart import _goal_frame
        self.goal_frame = _goal_frame
        self.df = _prepare(frame())

    def test_a_goal_series_is_built_for_each_chosen_macro(self):
        goals = self.goal_frame(self.df, ["protein", "carbs"])
        self.assertEqual(set(goals["macro"]), {"protein", "carbs"})
        self.assertEqual(set(goals["kind"]), {"Goal"})

    def test_it_carries_one_value_per_day(self):
        goals = self.goal_frame(self.df, ["protein"])
        self.assertEqual(len(goals), len(self.df))

    def test_the_boundary_steps_when_the_goal_changed(self):
        """Protein's goal fell from 180 to 125 on 13 Dec, so a window that
        spans that date must carry both values, not one flat line."""
        import pandas as pd
        from datetime import date, timedelta
        start = date(2026, 12, 8)
        df = _prepare(pd.DataFrame([
            {"date": start + timedelta(days=i), "calories": 2000, "protein": 150,
             "carbs": 235, "fat": 71, "fiber": 30}
            for i in range(10)
        ]))
        goals = self.goal_frame(df, ["protein"])
        self.assertEqual(sorted(set(goals["grams"])), [125.0, 180.0])

    def test_nothing_chosen_gives_an_empty_frame(self):
        self.assertEqual(len(self.goal_frame(self.df, [])), 0)

    def test_the_scale_makes_room_for_the_goal(self):
        """Fat averages 71 g against a 65 g goal; protein's 180 g goal sits
        far above its own line, and the axis must still contain it."""
        goals = self.goal_frame(self.df, ["protein"])
        low, high = _macro_range(self.df, ["protein"], list(goals["grams"]))
        self.assertGreaterEqual(high, 180)


def function_body(name):
    """Just that function, not everything after it."""
    from pathlib import Path
    source = Path("ui/weekly_chart.py").read_text()
    return source.split(f"def {name}(")[1].split("\ndef ")[0]


class MacroChartIsReadOnly(unittest.TestCase):
    """The day card belongs to the calorie bars; the macro chart just shows."""

    def test_it_declares_no_selection(self):
        body = function_body("render_macro_lines")
        self.assertNotIn("selection_point", body)
        self.assertNotIn("on_select", body)

    def test_it_returns_no_day(self):
        self.assertIn("return None", function_body("render_macro_lines"))

    def test_it_carries_no_title(self):
        """The blocks above already name every line."""
        body = function_body("render_macro_lines")
        self.assertNotIn("title=", body.split(".properties(")[1])
        self.assertNotIn("tap a day", body)

    def test_the_calorie_bars_are_still_tappable(self):
        self.assertIn("selection_point", function_body("_day_bars"))
