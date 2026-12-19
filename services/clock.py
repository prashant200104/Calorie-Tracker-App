"""What day is it, for logging?

Two things make this more than `date.today()`:

* A day rolls over at `day_starts_at` (4 am), not midnight. Something eaten
  at 2 am belongs to the night before -- that is the meal you are still
  finishing, not the start of a new day's eating.
* The timezone is the one YOU are in. `date.today()` is the SERVER's day, and
  deployed on Streamlit Cloud that is UTC: between midnight and 05:30 IST the
  app would otherwise write food to the wrong date.

Both live in config/profile.json.
"""

import json
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PROFILE_PATH = Path(__file__).resolve().parents[1] / "config" / "profile.json"
DEFAULT_ZONE = "Asia/Kolkata"
DEFAULT_START_HOUR = 4


@lru_cache(maxsize=1)
def day_settings():
    """(timezone, hour the day starts). Read here rather than imported from
    analytics, which would make services depend on it the wrong way round."""
    try:
        profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        profile = {}
    name = str(profile.get("timezone") or DEFAULT_ZONE)
    try:
        zone = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        # A machine without the tz database should not take the app down.
        zone = ZoneInfo("UTC")
    hour = float(profile.get("day_starts_at", DEFAULT_START_HOUR))
    if not 0 <= hour < 12:
        raise ValueError("day_starts_at must be between 0 and 12")
    return zone, hour


def current_day(now=None):
    """The day food is being logged to right now."""
    zone, hour = day_settings()
    now = datetime.now(zone) if now is None else now.astimezone(zone)
    return (now - timedelta(hours=hour)).date()
