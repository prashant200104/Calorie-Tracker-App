"""A window of days as one block of plain text, with a button that copies it.

The text is shaped for a language model to read, not for a person to admire:
a header that states the units and what each column means, then one
pipe-delimited line per item in a fixed field order, ISO dates, and the daily
targets so the model can judge the numbers instead of asking for them. It
stays legible to a human, which is all a paste into a chat needs.

The window always ends today, whatever date the rest of the screen shows, and
is as long as the caller asks -- a week to paste into a chat, a month to ask
what a stretch of eating adds up to.
"""

from datetime import date, timedelta

import streamlit as st

from analytics.targets import load_daily_targets
from services import cache
from services.clock import current_day
from ui.clipboard import copy_button, idle_button
from ui.entries import build_entries
from ui.nutrition_preview import pretty

# key, column name in the output, decimals. The order IS the field order of
# every item, total and average line, so it is declared once in the header.
MACROS = [
    ("calories", "kcal", 0),
    ("protein", "protein_g", 1),
    ("carbs", "carbs_g", 1),
    ("fat", "fat_g", 1),
    ("fiber", "fiber_g", 1),
    ("sugar", "sugar_g", 1),
    ("added_sugar", "added_sugar_g", 1),
    ("bad_fat", "satfat_g", 1),
]
FIELDS = [name for _key, name, _digits in MACROS]

def _amount(value, digits):
    formatted = f"{value:,.{digits}f}".replace(",", "")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted

def _values(nutrients):
    """The macro columns, in FIELDS order, pipe-delimited."""
    return " | ".join(
        _amount(nutrients.get(key, 0) or 0, digits)
        for key, _name, digits in MACROS
    )

def _grams(entry):
    rows = entry["rows"] if entry["kind"] == "meal" else [entry["row"]]
    return sum(float(r["grams"]) for r in rows)

def _targets_line():
    """What the numbers are supposed to look like, so a model need not ask."""
    by_key = {t["key"]: t for t in load_daily_targets()}
    parts = []
    for key, name, _digits in MACROS:
        target = by_key.get(key)
        if not target or target["mode"] == "info":
            continue
        value = _amount(float(target["value"]), 1)
        if target["mode"] == "goal":
            parts.append(f"{name} {value} (goal)")
        elif target["mode"] == "zero":
            parts.append(f"{name} 0 (avoid)")
        else:
            parts.append(f"{name} <={value} (limit)")
    return " | ".join(parts)

def _window(days):
    """The span the report covers.

    A multi-day window stops at the last COMPLETE day. Today is half written
    until bedtime, and one unfinished day among thirty drags every average
    down -- the daily average line most of all, which is the number a chat
    reads first. "Copy today" is the exception: a part-finished day is
    exactly what it is for.
    """
    end = current_day()
    if days > 1:
        end -= timedelta(days=1)
    return end - timedelta(days=days - 1), end

def build_report(days=7):
    """The text itself. Returns None when nothing was logged in the window."""
    start, end = _window(days)
    rows = cache.logs_between(start, end)
    recipes_by_id = {r["id"]: r for r in cache.recipes_with_items()}

    by_day = {}
    for row in rows:
        by_day.setdefault(str(row["date"]), []).append(row)

    totals = {key: 0.0 for key, _name, _digits in MACROS}
    days_with_food = 0

    lines = [
        f"# Food log — {start.isoformat()} to {end.isoformat()} (last {days} days)",
        "",
        "Energy in kcal, everything else in grams, per portion actually eaten.",
        "sugar_g is TOTAL sugar; added_sugar_g counts only added/free sugar — "
        "the sugar in milk, fruit and plain dairy is NOT added sugar.",
        "satfat_g is saturated fat.",
        f"Item line: name | amount | {' | '.join(FIELDS)}",
        f"Daily targets: {_targets_line()}",
        "",
    ]

    for offset in range(days - 1, -1, -1):
        day = end - timedelta(days=offset)
        entries = build_entries(by_day.get(day.isoformat(), []), recipes_by_id)

        lines.append(f"## {day.isoformat()} ({day:%a})")
        if not entries:
            lines.append("no food logged")
            lines.append("")
            continue

        day_totals = {key: 0.0 for key, _name, _digits in MACROS}
        for entry in entries:
            nutrients = entry["nutrients"]
            for key in day_totals:
                day_totals[key] += nutrients.get(key, 0) or 0

            amount = entry["amount"]
            grams = _grams(entry)
            if not amount.endswith(" g"):
                amount = f"{amount} ({_amount(grams, 0)} g)"
            kind = " [meal]" if entry["kind"] == "meal" else ""
            lines.append(
                f"{pretty(entry['label'])}{kind} | {amount} | {_values(nutrients)}"
            )

        for key in totals:
            totals[key] += day_totals[key]
        days_with_food += 1

        lines.append(f"DAY TOTAL | — | {_values(day_totals)}")
        lines.append("")

    if not days_with_food:
        return None

    average = {key: value / days_with_food for key, value in totals.items()}
    lines += [
        "## summary",
        f"days with food logged: {days_with_food} of {days}",
        f"DAILY AVERAGE | — | {_values(average)}",
    ]

    return "\n".join(lines)

def render_copy_buttons(days=30):
    """Two ways to paste this into a chat: today alone, or the whole window.

    Today is what you ask about most ("is this enough protein?"); the window
    is for "how has this month gone?" and therefore ends yesterday, so a
    part-logged today cannot skew it.

    Both stay on screen whatever has been logged. The one with nothing in it
    greys out and says so, rather than vanishing or being swapped for a line
    of text half the width of its neighbour.
    """
    wanted = [
        ("Copy today's log", 1, "Nothing logged today"),
        (f"Copy last {days} days", days, f"Nothing in the last {days} days"),
    ]
    for column, (label, span, empty) in zip(st.columns(len(wanted)), wanted):
        with column:
            try:
                report = build_report(span)
            except Exception as error:
                st.caption(f"Couldn't build that report: {error}")
                continue
            if report:
                copy_button(report, label)
            else:
                idle_button(empty)
