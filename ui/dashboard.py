import inspect
import math
from collections import defaultdict
from datetime import date, timedelta

import streamlit as st

from analytics.gut import GROUPS, food_tags, gut_plan, gut_report, gut_score, load_gut_config
from analytics.testosterone import load_testosterone_config, testosterone_report, testosterone_score
from analytics.totals import get_weekly_totals, totals_for_rows
from analytics.targets import (compare_daily_targets, day_status, load_almost_share,
                               load_daily_targets, load_floors, load_summary_groups)
from services import cache
from services.clock import current_day
from ui.date_bar import get_active_date, render_date_bar
from ui.entries import build_entries, render_entries
from ui.log_food import render_log_food
from ui.quick_log import render_quick_log
from ui.settings import render_settings
from db.nutrients import COLUMN
from ui.theme import day_hero, focus_card, gut_card, inject, report_panel
from ui.weekly_chart import CHART_KEYS, render_charts, render_sugar_chart, render_weekly_scores
from ui.weekly_report import render_copy_buttons

NAV_KEY = "nav_section"
SHOW_FULL_FORM = "show_full_form"
HISTORY_KEY = "history_window"
# One window. A month answers everything a week did and shows the trend too,
# so the second button was a choice with no question behind it.
# One window, named once: the history buttons, the sugar chart and the
# targets table's average all mean the same month.
HISTORY_DAYS = 30
WINDOWS = (HISTORY_DAYS,)
# The targets table is six columns over fifty rows, which is a wall on a
# phone, and the question is almost always "how far along am I?". These three
# start hidden -- the table's own column menu (the eye in its toolbar) brings
# any of them back, and they are all still in its download.
HIDDEN_TARGET_COLUMNS = ("Today", "Target", "Eaten (before absorption)",
                         "30-day avg", "30-day %RDA")
# Vitamins A, D, E and K are stored in the liver and fat, so a month's average
# says far more about them than any one day. That is what this window is for.
TARGET_WINDOW_DAYS = HISTORY_DAYS
# Below this share of logged food carrying a value, the window average is
# marked * -- it is a floor, not a measurement.
COVERAGE_ENOUGH = 0.99

def render_dashboard():
    inject()
    tab = st.session_state.get(NAV_KEY, "Log")
    if tab not in ("Log", "Settings"):
        tab = "Log"

    with st.container(key="ctheader"):
        date_column, nav_column = st.columns([0.95, 1.05], vertical_alignment="center")
        with date_column:
            render_date_bar()
        with nav_column:
            log_column, settings_column = st.columns(2, gap="small")
            if log_column.button(
                "Log",
                type="primary" if tab == "Log" else "secondary",
                key="nav_log",
                width="stretch",
            ):
                st.session_state[NAV_KEY] = "Log"
                st.rerun()
            if settings_column.button(
                "Settings",
                type="primary" if tab == "Settings" else "secondary",
                key="nav_settings",
                width="stretch",
            ):
                st.session_state[NAV_KEY] = "Settings"
                st.rerun()

    if tab == "Settings":
        render_settings()
        return

    render_log_section(get_active_date())

def render_log_section(selected_date):
    if st.session_state.get(SHOW_FULL_FORM):
        if st.button("← Back", width="stretch"):
            st.session_state[SHOW_FULL_FORM] = False
            st.rerun()
        render_log_food(selected_date)
        return

    # One fetch for the whole screen: the hero, the entry list and the target
    # table are three views of the same day's rows.
    try:
        rows = cache.logs_for_date(selected_date)
    except Exception as e:
        st.warning(f"Couldn't load the day: {e}")
        rows = []

    totals = totals_for_rows(rows)
    gut = load_gut(selected_date)
    if totals:
        day_hero(totals)

    with st.container(key="ctgrid"):
        render_quick_log(selected_date)

    if st.button("Log something else", width="stretch"):
        st.session_state[SHOW_FULL_FORM] = True
        st.rerun()

    render_day(selected_date, rows, gut)

def load_gut(selected_date):
    """Gut score for the window ending on the selected day, or None.

    Same cached range read as the history charts, so the 7-day window costs
    no extra query when "Last 7 days" is open too.
    """
    try:
        return gut_score(_days_before(selected_date, load_gut_config()["window_days"]))
    except Exception as e:
        st.warning(f"Couldn't work out the gut score: {e}")
        return None

def render_day(selected_date, rows, gut=None):
    try:
        recipes_by_id = {r["id"]: r for r in cache.recipes_with_items()}
    except Exception as e:
        st.warning(f"Couldn't load meals: {e}")
        return

    render_entry_list(selected_date, rows, recipes_by_id)
    render_target_comparison(rows, selected_date)
    render_focused_group(gut, selected_date, rows)
    render_history_section(selected_date)

@st.fragment
def render_entry_list(selected_date, rows, recipes_by_id):
    """Its own fragment: opening an entry or editing it reruns this list
    alone, not the whole page."""
    entries = build_entries(rows, recipes_by_id)
    with st.expander(f"What I ate ({len(entries)})"):
        render_entries(selected_date, entries)

@st.fragment
def render_history_section(selected_date):
    """Charts and the copy text are the most expensive things on the screen,
    so nothing is built until a window is picked -- an expander body runs even
    while it is collapsed, which is why this is buttons and not an expander.

    Tapping the open window closes it, so the screen can be quiet again.
    """
    open_days = st.session_state.get(HISTORY_KEY)
    columns = st.columns(len(WINDOWS), gap="small")

    for column, days in zip(columns, WINDOWS):
        if column.button(
            f"Last {days} days",
            type="primary" if open_days == days else "secondary",
            width="stretch",
            key=f"history_{days}",
        ):
            st.session_state[HISTORY_KEY] = None if open_days == days else days
            # App scope on purpose: the buttons above have already drawn with
            # the old selection, so something must redraw them, and a
            # fragment-scoped rerun is only legal during a fragment rerun.
            # Every read is cached, so this costs no queries.
            st.rerun()

    if not open_days:
        return

    try:
        daily_df = get_weekly_totals(selected_date, days=open_days)
    except Exception as e:
        st.warning(f"Couldn't load the last {open_days} days: {e}")
        return

    if daily_df.empty:
        st.caption(f"No data in the last {open_days} days.")
    else:
        chart_keys = [f"history_{name}" for name in CHART_KEYS]
        picks = render_charts(daily_df, [_chart_key(key) for key in chart_keys])
        window = cache.logs_between(selected_date - timedelta(days=open_days - 1), selected_date)
        # Any of the charts selects a day, and they all open the same card.
        for key, picked in zip(chart_keys, picks):
            _popup_on_new_tap(key, picked, "Day details",
                              lambda picked=picked: _day_report(picked, window))

    render_copy_buttons(open_days)

def _format_target_amount(value):
    return f"{value:,.2f}".rstrip("0").rstrip(".")

def _target_label(target):
    amount = _format_target_amount(target["value"])
    if target["mode"] == "info":
        return "Info only"
    if target["mode"] == "goal":
        return f"{amount} {target['unit']} goal"
    if target["mode"] == "zero":
        return f"0 {target['unit']} target"
    if target["mode"] == "average_limit":
        return f"Average < {amount} {target['unit']}"
    return f"Under {amount} {target['unit']}"

def _target_percentage(result):
    intake = result["intake"]
    target_value = result["value"]
    if intake is None:
        return "No data"
    if result["mode"] == "info":
        return "—"
    if target_value == 0:
        return "0%" if intake == 0 else "N/A"

    percentage = intake / target_value * 100
    marker = "*" if result["coverage"] < 1.0 else ""
    return f"{percentage:.0f}%{marker}"

def _window_percentages(selected_date, days=TARGET_WINDOW_DAYS):
    """Per nutrient over the last `days` COMPLETE days: the average amount
    eaten, that as a share of the goal, and whether the data was complete.

    Averaged over LOGGED days only, so a day you forgot does not read as a day
    you ate nothing, and each day is measured against the goal it had.
    """
    # A day still being logged is not a low day, it is an unfinished one. At
    # 11 am today holds one meal, and counting it would drag every average
    # down until evening -- so the window stops at the last COMPLETE day.
    # The gut and testosterone scores already do this (see _days_before).
    end = selected_date - timedelta(days=1) if selected_date == current_day() else selected_date
    try:
        rows = cache.logs_between(end - timedelta(days=days - 1), end)
    except Exception:
        return {}

    by_day = defaultdict(list)
    for row in rows:
        if row.get("foods") and row.get("date"):
            by_day[str(row["date"])].append(row)

    amounts, shares, coverage = defaultdict(list), defaultdict(list), defaultdict(list)
    for day, day_rows in by_day.items():
        for result in compare_daily_targets(day_rows, on=date.fromisoformat(day)):
            if result["intake"] is None:
                continue
            amounts[result["key"]].append(result["intake"])
            coverage[result["key"]].append(result["coverage"])
            if result["value"]:
                shares[result["key"]].append(result["intake"] / result["value"] * 100)
    # The star marks a real data gap, not a rounding wobble: over 30 days
    # almost every nutrient has one slightly short day, so the AVERAGE
    # coverage decides, not the worst day.
    return {
        key: (
            sum(shares[key]) / len(shares[key]) if shares.get(key) else None,
            sum(values) / len(values),
            sum(coverage[key]) / len(coverage[key]) >= COVERAGE_ENOUGH,
        )
        for key, values in amounts.items() if values
    }

def _window_percentage(entry, mode):
    if mode == "info":
        return "—"
    if not entry or entry[0] is None:
        return "No data"
    share, _amount, complete = entry
    return f"{share:.0f}%{'' if complete else '*'}"

def _window_average(entry, unit):
    """The plain amount a day over the window -- no goal, no judgement, which
    is what you want for a nutrient whose target is still being worked out."""
    if not entry:
        return "No data"
    _share, amount, complete = entry
    return f"{_format_target_amount(amount)} {unit}{'' if complete else '*'}"

def summarise_goals(results, window, almost_share, groups):
    """(covered, almost, deficit, [worst-first labels]) over the window.

    One function so the count and the list can never disagree: the names
    below the summary ARE its deficit number, spelled out.

    Measured over 30 days, not today. Vitamins A, D, E and K are stored, so
    one low Tuesday means nothing and a month's average means a lot.

    Goals only, in the configured groups. A LIMIT at 100% is the ceiling
    reached, the opposite of covered. A goal with no data in the whole window
    counts as deficit and is named as such: nothing shows you met it.
    """
    covered = almost = 0
    short = []
    for result in results:
        if result["mode"] != "goal" or result.get("group") not in groups:
            continue
        entry = window.get(result["key"])
        share = entry[0] if entry else None
        if share is None:
            short.append((-1, f"{result['label']}: no data"))
        elif share >= 100:
            covered += 1
        elif share >= almost_share * 100:
            almost += 1
        else:
            complete = entry[2]
            short.append((share, f"{result['label']}: {share:.0f}%{'' if complete else '*'}"))
    return covered, almost, len(short), [text for _s, text in sorted(short)]


def render_target_comparison(log_rows, selected_date):
    results = compare_daily_targets(log_rows)
    window = _window_percentages(selected_date)
    covered, almost, deficit, short = summarise_goals(
        results, window, load_almost_share(), load_summary_groups()
    )

    if not log_rows:
        st.caption("Daily targets: log food to compare your intake.")
    else:
        st.caption(
            f"Over 30 days — Total targets: {covered + almost + deficit} | "
            f"Covered: {covered} | Almost: {almost} | Deficit: {deficit}"
        )

    with st.expander("Macro / Micro Daily Targets"):
        if short:
            st.caption(" | ".join(short))
        rows = []
        for result in results:
            intake = result["intake"]
            rows.append({
                "Group": result["group"],
                "Nutrient": result["label"],
                "Today": (
                    f"{_format_target_amount(intake)} {result['unit']}"
                    if intake is not None else "No data"
                ),
                "Target": _target_label(result),
                "% RDA": _target_percentage(result),
                "30-day avg": _window_average(window.get(result["key"]), result["unit"]),
                "30-day %RDA": _window_percentage(window.get(result["key"]), result["mode"]),
                "Eaten (before absorption)": (
                    f"{_format_target_amount(result['eaten'])} {result['unit']}"
                    if result.get("eaten") is not None else "No data"
                ),
            })
        st.dataframe(
            rows, hide_index=True, width="stretch",
            column_config={name: {"hidden": True} for name in HIDDEN_TARGET_COLUMNS},
        )

# Which day-share part reads which food tag.
GUT_TAG = {"legumes": "legume", "whole_grains": "whole_grain", "polyphenols": "polyphenol"}

def _round_up_5(grams):
    return max(5, math.ceil(grams / 5) * 5)

def _gut_value(part, gut):
    """The part's measure in words, e.g. '1 of 7 days'."""
    key, value = part["key"], part["value"]
    if key in ("fiber", "added_sugar"):
        word = "goal" if key == "fiber" else "limit"
        return f"{value:.0f} g a day ({word} {part['target']:g} g)"
    if key == "plants":
        return f"{value:.0f} different plants"
    if key == "fermented":
        return f"{value:.1f} servings a day"
    credit = gut["measures"][f"day_credit:{GUT_TAG[key]}"]
    if abs(credit - round(credit)) < 0.05:
        return f"{round(credit)} of {gut['days']} days"
    return f"{credit:.1f} of {gut['days']} days (by portion)"

def _gut_action(part, gut, foods_by_name):
    """What to eat, and how much, to fill this part. Amounts come from the
    gap itself, so the advice shrinks as you close it."""
    config = load_gut_config()
    advice = config["advice"]
    rule = next(r for r in config["parts"] + [config["penalty"]] if r["key"] == part["key"])
    key, value = part["key"], part["value"]

    if key == "fiber":
        gap = part["target"] - value
        if gap < 1:
            return "On target. Keep your usual fiber foods."
        options = []
        for name, label in advice["fiber_foods"]:
            per_100g = (foods_by_name.get(name) or {}).get("fiber_per_100g")
            if per_100g:
                options.append(f"{label} {_round_up_5(gap / float(per_100g) * 100)} g")
        return f"About {gap:.0f} g more fiber a day: " + ", or ".join(options[:3]) + "."

    if key == "plants":
        steps = [x for x, _ in rule["curve"] if x > value]
        if not steps:
            # The full mark comes from the curve, not from a number typed here.
            return f"{rule['curve'][-1][0]:.0f}+ plants this week. Keep rotating."
        # One new plant from each group, so the ideas are a spread, not five seeds.
        eaten = set(gut["measures"]["plants"])
        ideas = []
        tagged = [food_tags(f) for f in foods_by_name.values()]
        for group in GROUPS:
            fresh = [p for t in tagged if t and t.get("group") == group
                     for p in t.get("plants", []) if p not in eaten and p not in ideas]
            ideas += fresh[:1]
        return (f"{steps[0] - value:.0f} more different plants this week, "
                f"{advice['plants']}. Not eaten this week: {', '.join(ideas)}.")

    if key == "fermented":
        full = rule["curve"][-1][0]
        if value >= full - 0.05:
            return f"Full. Keep {full:g} servings a day."
        grams = _round_up_5((full - value) * advice["fermented"]["grams_per_serving"])
        return f"{grams} g more {advice['fermented']['food']} a day, or {advice['fermented']['or']}."

    if key in GUT_TAG:
        credit = gut["measures"][f"day_credit:{GUT_TAG[key]}"]
        need = math.ceil(rule["curve"][-1][0] * gut["days"] - credit - 1e-9)
        if need <= 0:
            return "Full. Keep it up."
        servings = "serving" if need == 1 else "servings"
        return (f"{need} more full {servings} this week (one a day), each one of: "
                + "; ".join(advice[key]) + ".")

    over = value - part["target"]
    if over <= 0:
        return "Under the limit, no deduction."
    return (f"{over:.0f} g over: about {math.ceil(over):.0f} g less sugar a day "
            f"(tea sugar, jam, sweet drinks).")

def _days_before(selected_date, days):
    """The `days` days BEFORE the selected one. The gut and testosterone
    scores use this so a day still being logged never pulls them down."""
    return cache.logs_between(
        selected_date - timedelta(days=days), selected_date - timedelta(days=1)
    )

def _wrapped_list(rows):
    """Rows of a table as a wrapped list: the first column in bold, the rest
    after it. The tables in Focused group are canvas-drawn, so on a phone
    their right-hand columns were cut off; text wraps at any width."""
    lines = []
    for row in rows:
        first, *rest = [str(v) for v in row.values()]
        lines.append(f"- **{first}** — " + " · ".join(v for v in rest if v))
    st.markdown("\n".join(lines))

# Bar colours for the weekly trends, matching each section's card.
GUT_COLOR, TESTO_COLOR = "#db2777", "#7c3aed"
# Scores print to one decimal, so anything under half a step is rounding.
ROUNDING_STEP = 0.05

def _weekly_scores(score_fn, selected_date, weeks=8, min_days=3):
    """[{label, score, result}] for the `weeks` 7-day blocks ending the day
    before the selected one, oldest first -- so the last bar is the score the
    card shows. Blocks with fewer than `min_days` logged days are skipped."""
    end = selected_date - timedelta(days=1)
    rows = cache.logs_between(end - timedelta(days=7 * weeks - 1), end)
    out = []
    for back in range(weeks - 1, -1, -1):
        w_end = end - timedelta(days=7 * back)
        w_start = w_end - timedelta(days=6)
        lo, hi = w_start.isoformat(), w_end.isoformat()
        block = [r for r in rows if lo <= str(r.get("date")) <= hi]
        if len({r["date"] for r in block}) < min_days:
            continue
        result = score_fn(block)
        if result:
            out.append({"label": f"{w_start:%-d %b}", "score": round(result["score"], 1),
                        "result": result, "start": w_start, "end": w_end})
    return out

def _dropped_day(selected_date, window_days):
    """The day that falls out of the window when it rolls on to `selected_date`.

    Both reads are the cached ones the cards already use, so this costs no
    query.
    """
    try:
        before = {str(r["date"]) for r in _days_before(selected_date, window_days)
                  if r.get("foods")}
        after = {str(r["date"]) for r in _window_rows(selected_date, window_days)
                 if r.get("foods")}
    except Exception:
        return None
    gone = sorted(before - after)
    return date.fromisoformat(gone[0]) if gone else None


def _including_line(week_score, score_fn, window_days, selected_date):
    """'This week 8.1/10 · with today 8.2/10' under a score card: the card's
    week (the days before the selected one), then the same window ending ON
    the selected day -- which is what tomorrow's card will show.

    With nothing logged that day the second number is still real, but it is
    NOT today's doing: an empty day does not join the window, it pushes the
    oldest day OUT of it. So the line says which day left instead of
    crediting food that was never eaten.
    """
    try:
        eaten = any(row.get("foods") for row in cache.logs_for_date(selected_date))
    except Exception:
        eaten = False
    try:
        now = score_fn(_window_rows(selected_date, window_days))
    except Exception:
        now = None

    line = f"This week {week_score:.1f}/10"
    if now:
        when = "today" if selected_date == current_day() else f"{selected_date:%-d %b}"
        if eaten:
            line += f" · with {when} {now['score']:.1f}/10"
        else:
            dropped = _dropped_day(selected_date, window_days)
            leaving = f"{dropped:%-d %b} drops out" if dropped else "the window rolls on"
            # Below half a displayed step the two scores differ only in how
            # they round. Printing "8.1 · 8.2" would turn 0.03 of a point
            # into something that looks like a move.
            if abs(now["score"] - week_score) < ROUNDING_STEP:
                line += f" · about the same once {leaving}"
            else:
                line += f" · {now['score']:.1f}/10 once {leaving}"
            line += f" — nothing logged {when} yet"
    st.caption(line)


def _chart_key(key):
    """The chart's widget key. Closing a pop-up bumps the version, which
    redraws the chart fresh with nothing selected -- otherwise tapping the
    same bar again would not register as a new tap."""
    return f"{key}_{st.session_state.get(key + '_v', 0)}"

def _popup_on_new_tap(key, picked, title, draw):
    """Show a tapped bar's report as a pop-up card -- only when the tap is
    new, so it never reappears by itself when the page refreshes (after
    logging food, say). Its X (or a tap outside it) closes it and clears the
    chart's selection, so the same bar can be tapped again."""
    seen = f"{key}_shown"
    if not picked:
        st.session_state.pop(seen, None)
        return
    if st.session_state.get(seen) == picked:
        return
    st.session_state[seen] = picked

    def _closed():
        st.session_state[key + "_v"] = st.session_state.get(key + "_v", 0) + 1
        st.session_state.pop(seen, None)

    @st.dialog(title, on_dismiss=_closed)
    def _card():
        draw()

    _card()

def _fat_share_corners():
    """(too low, enough) as a share of calories, read from the dietary_fat
    curve in config/testosterone.json rather than typed in here -- the card
    and the testosterone score must not disagree about what enough fat is."""
    for factor in load_testosterone_config()["factors"]:
        if factor["measure"] == "fat_kcal_share":
            corners = [x for x, _share in factor["curve"]]
            return min(corners), max(corners)
    raise ValueError("config/testosterone.json has no fat_kcal_share factor")

def _calorie_sources(day_rows, limit=3):
    """The biggest calorie sources of a day, as [(label, kcal)].

    A meal counts as ONE source under its own name -- "Omelette", not its eggs,
    oil, onion and garlic, which you never chose separately. The name alone is
    the label: nothing marks it as a meal, because it reads as a food either way.
    """
    totals = {}
    for row in day_rows:
        food = row.get("foods") or {}
        if not food:
            continue
        label = (row.get("recipes") or {}).get("name") or food.get("name", "?")
        try:
            grams = float(row.get("grams") or 0)
        except (TypeError, ValueError):
            continue
        totals[label] = totals.get(label, 0.0) + (
            float(food.get(COLUMN["calories"]) or 0) * grams / 100
        )
    return sorted(totals.items(), key=lambda kv: -kv[1])[:limit]

def _day_report(picked, rows):
    """Pop-up card for a tapped day on the history charts: calories, protein,
    carbs, fat and fiber against your goals and busy-week floors, plus the
    three foods that gave the most calories."""
    day_rows = [r for r in rows if str(r.get("date")) == picked and r.get("foods")]
    totals = totals_for_rows(day_rows) or {}
    # The goals of THAT day, not today's: a day logged under the old goal is
    # judged against the old goal (config/daily_targets.json "schedule").
    day = date.fromisoformat(picked)
    goals = {t["key"]: t["value"] for t in load_daily_targets(day)}
    floors = load_floors(day)
    kcal = totals.get("calories", 0.0)

    # The same rule the history bars colour themselves with, so the card and
    # the chart can never disagree about what a day was worth.
    def status(key, amount):
        return day_status(key, amount, goals, floors)

    rows_out = [{"label": "Calories", "kind": status("calories", kcal),
                 "value": f"{kcal:,.0f} kcal (goal {goals['calories']:,.0f})"}]
    for key, label in (("protein", "Protein"), ("carbs", "Carbs"), ("fiber", "Fiber")):
        amount = totals.get(key, 0.0)
        rows_out.append({"label": label, "kind": status(key, amount),
                         "value": f"{amount:.0f} g (goal {goals[key]:g})"})
    fat = totals.get("fat", 0.0)
    share = fat * 9 / kcal if kcal else 0.0
    low, enough = _fat_share_corners()
    rows_out.append({"label": "Fat", "kind": "ok" if share >= enough else ("warn" if share >= low else "miss"),
                     "value": f"{fat:.0f} g ({share:.0%} of calories)"})

    for name, k in _calorie_sources(day_rows):
        rows_out.append({"label": name.replace("_", " ").capitalize(), "kind": "info",
                         "value": f"{k:,.0f} kcal"})

    diff = kcal - goals["calories"]
    report_panel(
        f"{date.fromisoformat(picked):%a %-d %b}", f"{kcal:,.0f} kcal", "#d97706",
        f"{abs(diff):,.0f} kcal {'over' if diff > 0 else 'under'} goal", status("calories", kcal) == "ok",
        rows_out, titles={"info": "Top sources of calories"},
    )

def _sugar_day_report(picked, month, per_day, limit):
    """Pop-up card for a tapped day on the sugar chart: that day's total
    against the limit, and its top three sources."""
    sources = {}
    for r in month:
        if str(r.get("date")) == picked and r.get("foods"):
            g = float(r["foods"].get(COLUMN["added_sugar"]) or 0) * float(r["grams"]) / 100
            if g > 0:
                name = r["foods"]["name"].replace("_", " ")
                sources[name] = sources.get(name, 0.0) + g
    total = per_day.get(picked, 0.0)
    over = total - limit
    kind = "miss" if over > 0 else "ok"
    report_panel(
        f"{date.fromisoformat(picked):%-d %b}", f"{total:.0f} g",
        "#e11d48" if over > 0 else "#059669",
        f"limit {limit:g} g · {over:.0f} g over" if over > 0 else f"within the {limit:g} g limit",
        over <= 0,
        [{"label": name.capitalize(), "kind": kind, "value": f"{g:.0f} g · {g / total:.0%}"}
         for name, g in sorted(sources.items(), key=lambda kv: -kv[1])[:3]],
        titles={kind: "Where it came from"},
    )

def _render_weekly_trend(score_fn, selected_date, color, title, key, report, dropdown_key):
    """The 8-week chart; tapping a bar pops up that week's report card.
    `report(title, week, previous week or None)` draws the card."""
    with dropdown("Weekly trend · last 8 weeks", dropdown_key):
        try:
            weeks = _weekly_scores(score_fn, selected_date)
            picked = render_weekly_scores(
                [(w["label"], w["score"]) for w in weeks], color, title, _chart_key(key)
            )
            i = next((i for i, w in enumerate(weeks) if w["label"] == picked), None)
            _popup_on_new_tap(
                key, picked, title,
                lambda: report(title, weeks[i], weeks[i - 1] if i else None),
            )
        except Exception as e:
            st.caption(f"Couldn't build the weekly trend: {e}")

def _date_range(start, end):
    """'8–14 Nov', or '29 Nov – 5 Dec' when the week spans two months."""
    if start.month == end.month:
        return f"{start.day}\u2013{end:%-d %b}"
    return f"{start:%-d %b} \u2013 {end:%-d %b}"

def _vs_week_before(week, previous):
    if not previous:
        return "", True
    change = round(week["score"] - previous["score"], 1)
    arrow = "\u25b2" if change >= 0 else "\u25bc"
    return f"{arrow} {abs(change)} vs week before", change >= 0

def _gut_week_report(title, week, previous):
    sub, good = _vs_week_before(week, previous)
    rows = [{"label": r["label"], "kind": r["kind"], "value": r["did"]}
            for r in gut_report(week["result"])]
    report_panel(_date_range(week["start"], week["end"]), f"{week['score']}/10",
                 GUT_COLOR, sub, good, rows)

def _testosterone_week_report(title, week, previous):
    sub, good = _vs_week_before(week, previous)
    issues, met = testosterone_report(week["result"])
    rows = [{"label": r["label"], "kind": r["kind"], "value": f"{r['did']} · need {r['need']}"}
            for r in issues]
    report_panel(
        _date_range(week["start"], week["end"]), f"{week['score']}/10", TESTO_COLOR, sub, good, rows,
        titles={"ok": f"{len(met)} factors met"},
        notes={"ok": ", ".join(name.lower() for name in met)} if met else None,
    )

def _window_rows(selected_date, days):
    """The cached range read the history charts use, so no extra query."""
    return cache.logs_between(selected_date - timedelta(days=days - 1), selected_date)

# Streamlit 1.55+ can track a dropdown's open state; 1.68 can also set it.
# Where it can, closing a dropdown closes every dropdown inside it, so the
# next time it opens it starts tidy. Older versions get plain dropdowns.
_TRACKED_DROPDOWNS = "on_change" in inspect.signature(st.expander).parameters
DROPDOWN_CHILDREN = {
    "fg": ("fg_gut", "fg_testo", "fg_sugar"),
    "fg_gut": ("fg_gut_detail", "fg_gut_trend"),
    "fg_testo": ("fg_testo_card", "fg_testo_trend"),
}

def _close_inner(key):
    """on_change for a dropdown: when it closes, close everything inside."""
    if st.session_state.get(key):
        return
    stack = list(DROPDOWN_CHILDREN.get(key, ()))
    while stack:
        child = stack.pop()
        st.session_state[child] = False
        stack.extend(DROPDOWN_CHILDREN.get(child, ()))

def dropdown(label, key):
    if not _TRACKED_DROPDOWNS:
        return st.expander(label)
    return st.expander(label, key=key, on_change=_close_inner, args=(key,))

@st.fragment
def render_focused_group(gut, selected_date, rows):
    """One dropdown holding the areas you are focusing on, each in its own
    inner dropdown."""
    with dropdown("Focused group", "fg"):
        if gut:
            with dropdown(f"Gut score · {gut['score']:.1f}/10", "fg_gut"):
                render_gut_section(gut, selected_date)
        else:
            st.caption("Gut score: log food to get one.")

        try:
            testo = testosterone_score(
                _days_before(selected_date, load_testosterone_config()["window_days"])
            )
        except Exception as e:
            st.warning(f"Couldn't work out testosterone score: {e}")
            testo = None
        if testo:
            with dropdown(f"Testosterone · {testo['score']:.1f}/10", "fg_testo"):
                render_testosterone_section(testo, selected_date)
        else:
            st.caption("Testosterone: log a few full days to get a score.")

        today_sugar = sum(
            float(r["foods"].get(COLUMN["added_sugar"]) or 0) * float(r["grams"]) / 100
            for r in rows if r.get("foods")
        )
        when = "today" if selected_date == current_day() else f"on {selected_date:%-d %b}"
        with dropdown(f"Added sugar · {today_sugar:.1f} g {when}", "fg_sugar"):
            render_sugar_section(today_sugar, selected_date)

def render_testosterone_section(testo, selected_date):
    labels = {f["key"]: f["label"].lower() for f in testo["factors"]}
    focus_card(
        "Testosterone", f"{testo['score']:.1f}/10",
        f"previous {testo['days']} days · weakest: "
        + (", ".join(labels[k] for k in testo["weakest"]) or "none"),
        testo["score"] / 10, "testosterone",
        tick=(load_testosterone_config().get("tick") or 0) / 10 or None,
    )
    _including_line(testo["score"], testosterone_score,
                    load_testosterone_config()["window_days"], selected_date)
    with dropdown("Scorecard", "fg_testo_card"):
        _wrapped_list([
            {
                "Factor": f["label"],
                "You": f["you"],
                "Points": f"{f['points']:.1f} / {f['weight']:g}",
                "Evidence": f["evidence"],
                "What it does": f["effect"],
            }
            for f in testo["factors"]
        ])

    _render_weekly_trend(testosterone_score, selected_date, TESTO_COLOR, "Testosterone",
                         "trend_testosterone", _testosterone_week_report, "fg_testo_trend")

def render_sugar_section(today_sugar, selected_date):
    limit = next(r["value"] for r in compare_daily_targets([]) if r["key"] == "added_sugar")
    left = limit - today_sugar
    detail = (f"{_format_target_amount(left)} g left" if left >= 0
              else f"{_format_target_amount(-left)} g over limit")
    focus_card("Added sugar", f"{today_sugar:.1f}g", detail, today_sugar / limit, "added_sugar")

    # The same cached read as the history window above.
    try:
        month = _window_rows(selected_date, HISTORY_DAYS)
    except Exception as e:
        st.caption(f"Couldn't load the last 30 days: {e}")
        return
    per_day = {}
    for r in month:
        if r.get("foods") and r.get("date"):
            per_day[r["date"]] = per_day.get(r["date"], 0.0) + (
                float(r["foods"].get(COLUMN["added_sugar"]) or 0) * float(r["grams"]) / 100
            )
    picked = render_sugar_chart(sorted((str(d), g) for d, g in per_day.items()), limit,
                                _chart_key("sugar_chart"))
    _popup_on_new_tap("sugar_chart", picked, "Added sugar",
                      lambda: _sugar_day_report(picked, month, per_day, limit))

    week_start = (selected_date - timedelta(days=6)).isoformat()
    by_food, days = {}, set()
    for r in month:
        food = r.get("foods") or {}
        if not food or r["date"] < week_start:
            continue
        days.add(r["date"])
        grams = float(food.get(COLUMN["added_sugar"]) or 0) * float(r["grams"]) / 100
        if grams > 0:
            by_food[food["name"]] = by_food.get(food["name"], 0.0) + grams
    if not days:
        return
    n = len(days)
    avg = sum(by_food.values()) / n
    top = sorted(by_food.items(), key=lambda kv: -kv[1])[:3]
    st.caption(
        f"Last {n} logged days: **{avg:.0f} g a day** on average (limit {limit:g} g). "
        "Biggest sources: "
        + ", ".join(f"{name.replace('_', ' ')} {g / n:.0f} g a day" for name, g in top)
        + "."
    )

def render_gut_section(gut, selected_date):
    try:
        foods_by_name = {food["name"]: food for food in cache.foods()}
    except Exception:
        foods_by_name = {}

    gut_card(gut)
    _including_line(gut["score"], gut_score, load_gut_config()["window_days"], selected_date)

    # The plan is worked out by trying each everyday food on the same
    # cached window the score came from -- no extra query.
    try:
        window = _days_before(selected_date, load_gut_config()["window_days"])
        plan = gut_plan(window, foods_by_name)
    except Exception as e:
        st.caption(f"Couldn't build a plan: {e}")
        plan = []

    penalty = gut["penalty"]
    if plan:
        st.markdown("**Your plan: add these every day**")
        _wrapped_list([
            {
                "Add every day": step["label"] + (
                    f" · or {', '.join(step['alternatives'])}" if step["alternatives"] else ""
                ),
                "Fills": ", ".join(step["helps"]).lower() or "a little of several parts",
                "Gut score": f"{step['score_before']:.1f} → {step['score_after']:.1f}",
            }
            for step in plan
        ])
        st.caption(
            "Each line builds on the one above, tested against your own previous "
            f"{gut['days']} days. Swap within a kind freely: dal, sprouts, rajma "
            "or soy count as a legume just like chana; any new fruit or vegetable "
            "counts as a new plant."
        )
    elif penalty["points"] < 0.1:
        st.markdown("Every part is full or nearly full. Keep eating the way you are.")
    if penalty["points"] >= 0.1:
        st.markdown(f"**Also, sugar:** {_gut_action(penalty, gut, foods_by_name)}")

    rows = [
        {
            "Part": part["label"],
            "Last 7 days": _gut_value(part, gut),
            "Points": f"{part['points']:.1f} / {part['max']:g}",
            "Eat this": _gut_action(part, gut, foods_by_name),
        }
        for part in gut["parts"]
    ]
    rows.append({
        "Part": f"{penalty['label']} (deduction)",
        "Last 7 days": _gut_value(penalty, gut),
        "Points": f"-{penalty['points']:.1f}" if penalty["points"] >= 0.05 else "0.0",
        "Eat this": _gut_action(penalty, gut, foods_by_name),
    })
    with dropdown("Each part in detail", "fg_gut_detail"):
        _wrapped_list(rows)
        if gut["untagged"]:
            st.caption(
                "Not tagged for the gut score yet (counted for fiber and sugar "
                f"only): {', '.join(gut['untagged'])}. Tag them in Settings: Food check."
            )

    _render_weekly_trend(gut_score, selected_date, GUT_COLOR, "Gut score",
                         "trend_gut", _gut_week_report, "fg_gut_trend")
