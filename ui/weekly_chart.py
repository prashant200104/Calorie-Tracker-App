"""The history charts: one bar a day, per nutrient.

A day is a thing you ate, not a point on a curve -- a line between Tuesday and
Wednesday says you were at 2,300 kcal somewhere in between, which never
happened. So each day is a bar, and its COLOUR says what the day was worth
against the goal in force that day. That is the question the screen exists to
answer, and colour answers it without reading an axis.

Each nutrient gets its own chart rather than sharing one: 2,200 kcal and 180 g
on a single scale flattens every macro onto the floor.
"""

import math
from datetime import date

import altair as alt
import pandas as pd
import streamlit as st

from analytics.targets import day_status, load_daily_targets, load_floors

INK = {"light": "#475569", "dark": "#cbd5e1"}
MUTED = {"light": "#94a3b8", "dark": "#64748b"}
GRID = {"light": "#e2e8f0", "dark": "#2a3340"}


def _mode():
    """Follow the browser/app theme; assume light if Streamlit can't say."""
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


def _axes(chart, mode):
    return chart.configure_view(stroke=None).configure_axis(
        domain=False,
        tickColor=GRID[mode],
        gridColor=GRID[mode],
        gridOpacity=0.7,
        labelColor=MUTED[mode],
        titleColor=MUTED[mode],
        labelFontSize=11,
        titleFontSize=11,
    ).configure_legend(
        labelColor=INK[mode],
        titleColor=MUTED[mode],
        labelFontSize=11,
        orient="top",
        direction="horizontal",
        title=None,
        offset=4,
    ).configure_title(
        color=INK[mode], fontSize=12, anchor="start", dy=-4,
    )


def _day_axis(order, label_values=None):
    """Days as an ordinal band: only logged days appear, evenly spaced.

    Labels are the day of the month alone -- seven "Mon 17"s collide at phone
    width, and the title carries the range while the tooltip carries the date.
    Over a month even bare numbers collide, so `label_values` thins them.
    """
    return alt.X(
        "day:O",
        title=None,
        sort=order,
        axis=alt.Axis(
            labelAngle=0, tickSize=0, labelPadding=6,
            # Undefined, not None: Altair rejects a null `values`.
            values=label_values if label_values else alt.Undefined,
        ),
    )


PICK = "pick"


def _picked(key, field):
    """The bar last tapped on chart `key`, from its saved selection, or None."""
    try:
        points = st.session_state[key]["selection"][PICK]
        return points[0][field] if points else None
    except (KeyError, IndexError, TypeError):
        return None


# Calories get the one real chart: a bar a day, coloured by what the day was
# worth. Protein, carbs and fat share a line chart below, because they share a
# unit and what you want from them is the shape, not a verdict per day.
CALORIE_CHART = ("calories", "Calories", "kcal", 100, 170)
# key, heading, line colour on a light page, line colour on a dark one.
#
# Deliberately clear of green, amber and red: those three mean on target,
# close and off target on the calorie bars, and a macro line is an identity,
# not a verdict. The dark variants are the same hues lightened -- #1e40af on
# a near-black page is about 1.9:1 contrast, which is invisible.
MACRO_LINES = (
    ("protein", "Protein", "#4f46e5", "#818cf8"),
    ("carbs", "Carbs", "#0891b2", "#22d3ee"),
    ("fat", "Fat", "#1e40af", "#60a5fa"),
)


def macro_color(key, mode=None):
    """The line colour for a macro on the page we are actually on."""
    mode = _mode() if mode is None else mode
    for name, _label, light, dark in MACRO_LINES:
        if name == key:
            return light if mode == "light" else dark
    raise KeyError(key)
CHART_KEYS = ("calories", "macros")

# Status colours, differing in lightness as well as hue so the three stay
# apart for colour-blind readers.
STATUS_COLORS = {"ok": "#059669", "warn": "#d97706", "miss": "#e11d48", "info": "#64748b"}
STATUS_ORDER = ["ok", "warn", "miss", "info"]

# The eight-week trend. Half again as tall as the day charts, because its
# scale is pinned to 0-10 and a good run sits in a narrow band near the top:
# at 170px a point of difference was barely a few pixels.
WEEKLY_HEIGHT = 255
# Vega-Lite draws a bar at 90% of its slot by default (paddingInner 0.1).
# 0.9 x 0.7 = 0.63 leaves each bar 30% narrower, with the space going
# between them, so eight weeks read as eight marks rather than a block.
WEEKLY_BAR_PADDING = 0.37


def _scale_top(values, goals, step):
    """The top of a chart's scale: clear of the biggest day AND the biggest
    goal in the window, rounded up to a round number. Nothing is a fixed
    ceiling, so raising a goal moves the line instead of running off the top."""
    peak = max(list(values) + list(goals) + [step])
    return math.ceil(peak * 1.15 / step) * step


def _spaced(goals, top):
    """Drop goal lines too close to draw apart -- carbs went 225 to 229, which
    is two grid lines in the same pixel. The later goal keeps the line."""
    kept = []
    for goal in goals:
        if kept and goal - kept[-1] < top * 0.03:
            kept[-1] = goal
        else:
            kept.append(goal)
    return kept


def _day_bars(df, spec, mode, picked, order, label_values):
    """One nutrient as a bar a day, coloured by what that day was worth.

    One plain layer on purpose: Streamlit only reports taps on single-layer
    charts, so the goal is an axis grid line -- the axis steps THROUGH the
    goals in force -- rather than a drawn rule. Colour carries the judgement,
    which is the part you read at a glance.
    """
    key, label, unit, step, height = spec
    data = df[["iso", "day", "date", key, f"goal_{key}", f"status_{key}"]].rename(
        columns={key: "value", f"goal_{key}": "goal", f"status_{key}": "status"}
    )
    data["sel"] = (data["iso"] == picked) if picked else True

    goals = sorted({float(g) for g in data["goal"] if g})
    top = _scale_top(data["value"], goals, step)
    ticks = sorted({0, *_spaced(goals, top), top})
    average = data["value"].mean()

    chart = alt.Chart(data).mark_bar(
        cornerRadiusTopLeft=2, cornerRadiusTopRight=2,
    ).encode(
        x=_day_axis(order, label_values),
        y=alt.Y("value:Q", title=None,
                scale=alt.Scale(domain=[0, top], nice=False),
                axis=alt.Axis(values=ticks)),
        color=alt.Color("status:N", legend=None, scale=alt.Scale(
            domain=STATUS_ORDER, range=[STATUS_COLORS[s] for s in STATUS_ORDER])),
        opacity=alt.condition("datum.sel", alt.value(1), alt.value(0.35)),
        tooltip=[
            alt.Tooltip("date:T", title="Day", format="%a %d %b"),
            alt.Tooltip("value:Q", title=f"{label} ({unit})", format=",.1f"),
            alt.Tooltip("goal:Q", title="Goal that day", format=",.0f"),
        ],
    ).add_params(
        alt.selection_point(name=PICK, fields=["iso"], on="click")
    ).properties(
        height=height,
        title=f"{label} ({unit}) \u00b7 Avg: {average:,.0f} \u00b7 tap a day",
    )
    return _axes(chart, mode)


def _with_goals(df, key=CALORIE_CHART[0]):
    """Add each day's goal for `key`, and what that day was worth against it.

    Worked out per day, so a day logged under the old goal keeps being judged
    against the old goal (config/daily_targets.json "schedule").
    """
    goals, statuses = [], []
    for iso, amount in zip(df["iso"], df[key]):
        day = date.fromisoformat(iso)
        day_goals = {t["key"]: t["value"] for t in load_daily_targets(day)}
        goals.append(day_goals.get(key))
        statuses.append(day_status(key, amount, day_goals, load_floors(day)))
    df[f"goal_{key}"] = goals
    df[f"status_{key}"] = statuses
    return df


def _prepare(daily_df):
    df = daily_df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date")
    df["day"] = df["date"].dt.strftime("%-d")
    df["iso"] = df["date"].dt.strftime("%Y-%m-%d")
    return _with_goals(df)


def _order_and_labels(df):
    order = list(df["day"])
    label_values = (
        sorted(set(order[::5] + order[-1:]), key=order.index) if len(order) > 14 else None
    )
    return order, label_values


def render_calorie_chart(df, widget_key):
    """The calorie bars. Returns the ISO day tapped, or None."""
    order, label_values = _order_and_labels(df)
    days = set(df["iso"])
    picked = _picked(widget_key, "iso")
    picked = picked if picked in days else None
    st.altair_chart(
        _day_bars(df, CALORIE_CHART, _mode(), picked, order, label_values),
        width="stretch", key=widget_key, on_select="rerun",
    )
    return picked


def _macro_range(df, chosen, goals=()):
    """The y range for the macro lines: bracket the data, not zero.

    Bars must start at zero -- their length IS the value. A line is about the
    shape, and anchoring at zero squeezed 123..202 g of protein into a flat
    band in the top fifth of the chart, which is exactly the variation you
    opened the chart to see. So the range hugs what is SHOWING (and the goal,
    when a single macro shows one) with a margin around it.
    """
    lows = [float(df[key].min()) for key in chosen]
    highs = [float(df[key].max()) for key in chosen]
    marks = [float(g) for g in goals]
    low, high = min(lows + marks), max(highs + marks)
    margin = max((high - low) * 0.18, high * 0.04, 1)
    return [max(0, math.floor((low - margin) / 10) * 10),
            math.ceil((high + margin) / 10) * 10]


OFF_FILL = {"light": "#e2e8f0", "dark": "#2a3340"}
OFF_INK = {"light": "#64748b", "dark": "#94a3b8"}
MIN_CONTRAST = 4.5


def _luminance(hex_color):
    channels = []
    for i in (1, 3, 5):
        c = int(hex_color[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(a, b):
    low, high = sorted((_luminance(a), _luminance(b)))
    return (high + 0.05) / (low + 0.05)


def readable_fill(hex_color, ink="#ffffff"):
    """The block's colour, darkened only as far as `ink` needs to be legible.

    The LINE keeps the colour exactly as chosen; only a filled block has to
    carry text. #0891b2 under white is 3.7:1, which fails, so its block goes
    a shade deeper -- same hue, readable label.
    """
    fill, factor = hex_color, 1.0
    while _contrast(ink, fill) < MIN_CONTRAST and factor > 0.3:
        factor -= 0.04
        fill = "#" + "".join(
            f"{max(0, min(255, int(int(hex_color[i:i + 2], 16) * factor))):02x}"
            for i in (1, 3, 5)
        )
    return fill


def tick_dot_css(mode, chosen):
    """The stylesheet for the three macro blocks.

    `.st-key-<widget key>` is the class Streamlit generates for a keyed
    widget -- the hook theme.py already uses for the nav and the grid. Each
    block is the macro's own colour when it is showing and a flat grey when
    it is not, so the row says at a glance which lines are on the chart.

    The grid rule is there because Streamlit stacks columns into rows below
    640px, which is every phone: theme.py does the same for the quick-log
    tiles. Without it these three sit one above another.
    """
    rules = [
        '[class*="st-key-macrotaps"] [data-testid="stHorizontalBlock"]'
        "{display:grid!important;grid-template-columns:repeat(3,minmax(0,1fr))!important;"
        "gap:.4rem!important}"
        '[class*="st-key-macrotaps"] [data-testid="stColumn"]'
        "{box-sizing:border-box!important;width:auto!important;min-width:0!important;"
        "flex:none!important}"
    ]
    for key, _label, _light, _dark in MACRO_LINES:
        on = key in chosen
        fill = readable_fill(macro_color(key, mode)) if on else OFF_FILL[mode]
        ink = "#ffffff" if on else OFF_INK[mode]
        rules.append(
            f".st-key-macro_tap_{key} button{{border:none;box-shadow:none;"
            f"border-radius:10px;padding:.42rem .2rem;min-height:0;width:100%;"
            f"background:{fill}}}"
            f".st-key-macro_tap_{key} button:hover,"
            f".st-key-macro_tap_{key} button:focus{{border:none;box-shadow:none;"
            f"transform:none;background:{fill}}}"
            f".st-key-macro_tap_{key} button p{{font-size:.74rem;font-weight:700;"
            f"color:{ink};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}"
        )
    return "<style>" + "".join(rules) + "</style>"


def _flip_macro(key):
    """Runs before the rerun, so the row and the chart agree on the first tap."""
    state = f"macro_on_{key}"
    st.session_state[state] = not st.session_state.get(state, True)


def macro_toggles(df):
    """The three macros as one row of coloured blocks: name and average.

    Tapping a block drops that macro from the chart and turns the block grey.
    All three start on, and dropping one RESCALES the rest, which is the
    point: 235 g of carbs flattens fat at 71 g onto the floor, and dropping
    carbs lets the other two fill the chart.
    """
    chosen = [key for key, *_rest in MACRO_LINES
              if st.session_state.get(f"macro_on_{key}", True)]
    st.html(tick_dot_css(_mode(), chosen))

    with st.container(key="macrotaps"):
        columns = st.columns(len(MACRO_LINES), gap="small")
        for column, (key, label, _light, _dark) in zip(columns, MACRO_LINES):
            column.button(
                f"{label} | {df[key].mean():,.0f} g",
                key=f"macro_tap_{key}",
                on_click=_flip_macro,
                args=(key,),
                width="stretch",
            )
    return chosen


def _goal_frame(df, chosen):
    """Each showing macro's goal per day, as its own series.

    Per day, not one flat number, so the boundary STEPS where the goal
    changed -- protein's dropped from 180 to 125 on 13 Dec, and the line
    shows it.
    """
    frames = []
    for key in chosen:
        with_goal = _with_goals(df.copy(), key)
        goals = with_goal[f"goal_{key}"]
        if goals.isna().all():
            continue
        frames.append(pd.DataFrame({
            "date": df["date"], "day": df["day"], "iso": df["iso"],
            "macro": key, "grams": goals, "kind": "Goal",
        }))
    return pd.concat(frames) if frames else pd.DataFrame()


def render_macro_lines(df, chosen, widget_key):
    """Protein, carbs and fat as lines over the window, in grams.

    They share one axis because they share a unit, and the axis follows only
    what is showing. Read, not tapped: the day card belongs to the calorie
    bars above, so this chart carries no selection and no state.

    Each macro's goal rides along as a dashed line in the macro's own colour,
    so a boundary is never ambiguous about whose it is, and it leaves the
    chart with its macro.
    """
    if not chosen:
        st.caption("Tap a macro above to draw it.")
        return None

    mode = _mode()
    labels = {key: label for key, label, _light, _dark in MACRO_LINES}
    colors = {key: macro_color(key, mode) for key, *_rest in MACRO_LINES}
    order, label_values = _order_and_labels(df)

    eaten = df.melt(
        id_vars=["date", "day", "iso"], value_vars=list(chosen),
        var_name="macro", value_name="grams",
    )
    eaten["kind"] = "Eaten"

    # Each macro's goal as a dashed line in ITS OWN colour, so a boundary is
    # never ambiguous about whose it is. Same layer, not a second one:
    # Streamlit only reports taps on single-layer charts.
    goal_df = _goal_frame(df, chosen)
    long_df = pd.concat([eaten, goal_df]) if len(goal_df) else eaten
    long_df["label"] = long_df["macro"].map(labels)

    low, high = _macro_range(df, chosen, list(goal_df["grams"].dropna()) if len(goal_df) else ())
    ticks = alt.Undefined

    scale = alt.Scale(domain=[labels[k] for k in chosen],
                      range=[colors[k] for k in chosen])
    chart = alt.Chart(long_df).mark_line(strokeWidth=2).encode(
        x=_day_axis(order, label_values),
        y=alt.Y("grams:Q", title=None,
                scale=alt.Scale(domain=[low, high], nice=False),
                axis=alt.Axis(values=ticks, tickCount=4)),
        # No legend: the ticks above already name each macro in its colour,
        # and a legend here ate a third of the chart's height.
        color=alt.Color("label:N", scale=scale, legend=None),
        strokeDash=alt.StrokeDash(
            "kind:N", legend=None,
            scale=alt.Scale(domain=["Eaten", "Goal"], range=[[1, 0], [4, 3]]),
        ),
        tooltip=[
            alt.Tooltip("date:T", title="Day", format="%a %d %b"),
            alt.Tooltip("label:N", title="Macro"),
            alt.Tooltip("kind:N", title="Line"),
            alt.Tooltip("grams:Q", title="Grams", format=",.1f"),
        ],
    # No title: the three coloured blocks above name every line, and the
    # dashed goal explains itself next to the solid one it belongs to.
    ).properties(height=200)

    st.altair_chart(_axes(chart, mode), width="stretch", key=widget_key)
    return None


def render_charts(daily_df, widget_keys):
    """daily_df: one row per logged day, as analytics.totals returns it.

    The calorie bars, then the macro lines with their blocks. Returns the ISO
    day tapped, in CHART_KEYS order -- only the bars are tappable, so the
    macro slot is always None.
    """
    df = _prepare(daily_df)
    calorie_key, macro_key = widget_keys
    calorie_pick = render_calorie_chart(df, calorie_key)
    chosen = macro_toggles(df)
    # The macro chart is read, not tapped: it returns no day.
    render_macro_lines(df, chosen, macro_key)
    return (calorie_pick, None)


def render_sugar_chart(daily, limit, key):
    """Added sugar per logged day as bars; red = over the daily limit.

    daily: [(ISO date, grams)] for logged days, oldest first. Tapping a bar
    picks that day (the others fade); returns the picked ISO date, or None
    when nothing is picked. One plain layer on purpose:
    Streamlit only supports tapping single-layer charts, so the limit is a
    grid line (the axis steps in limit-sized jumps) rather than a drawn rule.
    """
    if not daily:
        return None
    mode = _mode()
    df = pd.DataFrame(daily, columns=["iso", "grams"])
    picked = _picked(key, "iso")
    if picked not in set(df["iso"]):
        picked = None
    df["sel"] = (df["iso"] == picked) if picked else True
    df["date"] = pd.to_datetime(df["iso"])
    df["day"] = df["date"].dt.strftime("%-d")
    df["over"] = df["grams"] > limit
    order = list(df["day"])
    label_values = sorted(set(order[::5] + order[-1:]), key=order.index) if len(order) > 14 else None
    span = f"{df['date'].iloc[0]:%-d %b} – {df['date'].iloc[-1]:%-d %b}"
    under = "#64748b" if mode == "light" else "#94a3b8"
    step = float(limit) if limit else 10.0
    top = max(float(df["grams"].max()), step)
    ticks = [round(step * i, 1) for i in range(int(top // step) + 2)]

    chart = alt.Chart(df).mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
        x=_day_axis(order, label_values),
        y=alt.Y("grams:Q", title=None, axis=alt.Axis(values=ticks)),
        color=alt.condition("datum.over", alt.value("#dc2626"), alt.value(under)),
        opacity=alt.condition("datum.sel", alt.value(1), alt.value(0.35)),
        tooltip=[
            alt.Tooltip("date:T", title="Day", format="%a %d %b"),
            alt.Tooltip("grams:Q", title="Added sugar (g)", format=",.1f"),
        ],
    ).add_params(
        alt.selection_point(name=PICK, fields=["iso"], on="click")
    ).properties(height=160, title=f"Added sugar (g) · {span} · red = over {limit:g} g · tap a day")

    st.altair_chart(_axes(chart, mode), width="stretch", key=key, on_select="rerun")
    return picked


def render_weekly_scores(weeks, color, title, key):
    """A score out of 10 per week, as bars on a fixed 0-10 scale.

    weeks: [(week start label, score)] oldest first. The scale never zooms,
    so a steady high score looks steady and high rather than jumpy. Each
    week's score sits under its date. Tapping a bar picks that week (the
    others fade); returns the picked label, or None when nothing is picked.
    One plain layer on purpose: Streamlit only supports tapping single-layer
    charts.
    """
    if not weeks:
        st.caption("Not enough logged days yet for a weekly trend.")
        return None
    mode = _mode()
    df = pd.DataFrame(weeks, columns=["week", "score"])
    picked = _picked(key, "week")
    if picked not in set(df["week"]):
        picked = None
    df["sel"] = (df["week"] == picked) if picked else True
    df["axis"] = df["week"] + "|" + df["score"].map(lambda v: f"{v:.1f}")

    chart = alt.Chart(df).mark_bar(color=color, cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
        x=alt.X("axis:O", sort=list(df["axis"]), title=None,
                scale=alt.Scale(paddingInner=WEEKLY_BAR_PADDING),
                axis=alt.Axis(labelAngle=0, tickSize=0, labelPadding=6,
                              labelExpr="split(datum.label, '|')")),
        y=alt.Y("score:Q", title=None, scale=alt.Scale(domain=[0, 10]),
                axis=alt.Axis(values=[0, 2, 4, 6, 8, 10])),
        opacity=alt.condition("datum.sel", alt.value(1), alt.value(0.35)),
        tooltip=[alt.Tooltip("week:N", title="Week starting"),
                 alt.Tooltip("score:Q", title="Score", format=".1f")],
    ).add_params(
        alt.selection_point(name=PICK, fields=["week"], on="click")
    ).properties(height=WEEKLY_HEIGHT,
                 title=f"{title} · each bar = one week · tap a week")

    st.altair_chart(_axes(chart, mode), width="stretch", key=key, on_select="rerun")
    return picked
