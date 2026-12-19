"""Tests for the logging day: rolls at 4 am, in your timezone.

Offline: every case passes an explicit `now`.
"""

import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from services import clock

IST = ZoneInfo("Asia/Kolkata")


def ist(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=IST)


class TheDayRollsAtFour(unittest.TestCase):
    def test_just_after_midnight_is_still_yesterday(self):
        self.assertEqual(clock.current_day(ist("2026-12-20 00:06")).isoformat(), "2026-12-19")

    def test_a_two_am_snack_belongs_to_the_night_before(self):
        self.assertEqual(clock.current_day(ist("2026-12-20 02:00")).isoformat(), "2026-12-19")

    def test_one_minute_before_the_cutoff(self):
        self.assertEqual(clock.current_day(ist("2026-12-20 03:59")).isoformat(), "2026-12-19")

    def test_the_cutoff_itself_starts_the_new_day(self):
        self.assertEqual(clock.current_day(ist("2026-12-20 04:00")).isoformat(), "2026-12-20")

    def test_the_rest_of_the_day_is_itself(self):
        for when in ("2026-12-20 04:01", "2026-12-20 12:00", "2026-12-20 23:59"):
            self.assertEqual(clock.current_day(ist(when)).isoformat(), "2026-12-20", when)

    def test_it_never_skips_or_repeats_a_day(self):
        """Walk an hour at a time through two days: the logging day only ever
        stays the same or moves on by one."""
        now = ist("2026-12-19 00:00")
        seen = [clock.current_day(now)]
        for _ in range(48):
            now += timedelta(hours=1)
            day = clock.current_day(now)
            self.assertIn((day - seen[-1]).days, (0, 1))
            seen.append(day)
        self.assertEqual(len(set(seen)), 3)


class TheTimezoneIsYours(unittest.TestCase):
    """Deployed, the server is on UTC; the day must still be the Indian one."""

    def test_a_utc_timestamp_is_converted_first(self):
        # 22:00 UTC on the 19th is 03:30 IST on the 20th -- before the
        # cutoff, so it is still the 19th's log.
        utc = datetime(2026, 12, 19, 22, 0, tzinfo=timezone.utc)
        self.assertEqual(clock.current_day(utc).isoformat(), "2026-12-19")

    def test_the_same_instant_in_any_zone_gives_one_answer(self):
        moment = ist("2026-12-20 10:00")
        self.assertEqual(clock.current_day(moment),
                         clock.current_day(moment.astimezone(timezone.utc)))

    def test_midnight_utc_is_already_morning_here(self):
        # 00:00 UTC = 05:30 IST, past the cutoff: the new day has started.
        utc = datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(clock.current_day(utc).isoformat(), "2026-12-20")


class ItComesFromConfig(unittest.TestCase):
    def tearDown(self):
        clock.day_settings.cache_clear()

    def test_the_settings_are_read_from_the_profile(self):
        zone, hour = clock.day_settings()
        self.assertEqual(str(zone), "Asia/Kolkata")
        self.assertEqual(hour, 4)

    def test_changing_the_hour_moves_the_rollover(self):
        import json
        import tempfile
        from pathlib import Path
        original = clock.PROFILE_PATH
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profile.json"
            path.write_text(json.dumps({"timezone": "Asia/Kolkata", "day_starts_at": 6}))
            clock.PROFILE_PATH = path
            clock.day_settings.cache_clear()
            try:
                self.assertEqual(clock.current_day(ist("2026-12-20 05:00")).isoformat(), "2026-12-19")
                self.assertEqual(clock.current_day(ist("2026-12-20 06:00")).isoformat(), "2026-12-20")
            finally:
                clock.PROFILE_PATH = original
                clock.day_settings.cache_clear()

    def test_an_absurd_hour_is_refused(self):
        import json
        import tempfile
        from pathlib import Path
        original = clock.PROFILE_PATH
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profile.json"
            path.write_text(json.dumps({"day_starts_at": 20}))
            clock.PROFILE_PATH = path
            clock.day_settings.cache_clear()
            try:
                with self.assertRaises(ValueError):
                    clock.day_settings()
            finally:
                clock.PROFILE_PATH = original
                clock.day_settings.cache_clear()


class NobodyAsksTheCalendarDirectly(unittest.TestCase):
    def test_no_screen_still_calls_date_today(self):
        """date.today() is the SERVER's day and rolls at midnight: both wrong."""
        from pathlib import Path
        offenders = []
        for path in list(Path("ui").glob("*.py")) + list(Path("services").glob("*.py")):
            if path.name == "clock.py":
                continue
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if "date.today()" in line.split("#")[0]:
                    offenders.append(f"{path}:{n}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
