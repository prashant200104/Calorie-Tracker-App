"""The Last 7 days charts.

Calories and macros do NOT share an axis: 2,200 kcal and 180 g on one scale
flattens every macro line onto the floor, which is why one combined line chart
was unreadable. Calories get bars against the daily goal; protein, carbs and
fat get their own grams chart below.

Series colours are per-mode steps, not one set dimmed for dark -- each trio is
validated for the lightness band, chroma floor, colour-vision separation and
contrast against its own surface.
"""

import altair as alt
import pandas as pd
import streamlit as st

from analytics.targets import load_daily_targets

MACRO_KEYS = ["protein", "carbs", "fat"]
MACRO_LABELS = {"protein": "Protein", "carbs": "Carbs", "fat": "Fat"}

# protein, carbs, fat -- and the calorie accent, matching the day hero.
SERIES = {
    "light": {"protein": "#059669", "carbs": "#2563eb", "fat": "#d97706",
              "calories": "#d97706"},
    "dark": {"protein": "#059669", "carbs": "#3b82f6", "fat": "#d97706",
             "calories": "#f59e0b"},
}
INK = {"light": "#475569", "dark": "#cbd5e1"}
MUTED = {"light": "#94a3b8", "dark": "#64748b"}
GRID = {"light": "#e2e8f0", "dark": "#2a3340"}


def _mode():
    """Follow the browser/app theme; assume light if Streamlit can't say."""
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


def _goal(key):
    for target in load_daily_targets():
        if target["key"] == key and target["mode"] == "goal":
            return float(target["value"])
    return None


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


def _calorie_chart(df, order, mode, span, label_values=None, point_size=60):
    """Calories per day. One plain layer so a day can be tapped (Streamlit
    only supports tapping single-layer charts): the goal is a grid line,
    named in the title, rather than a separately drawn rule."""
    colors = SERIES[mode]
    goal = _goal("calories")
    chart = alt.Chart(df).mark_line(
        strokeWidth=2,
        color=colors["calories"],
        # The overlay point needs its own colour; mark_line's does not reach it.
        point=alt.OverlayMarkDef(
            size=point_size, color=colors["calories"], fill=colors["calories"]
        ),
    ).encode(
        x=_day_axis(order, label_values),
        y=alt.Y("calories:Q", title=None, axis=alt.Axis(tickCount=4)),
        tooltip=[
            alt.Tooltip("date:T", title="Day", format="%a %d %b"),
            alt.Tooltip("calories:Q", title="Calories", format=",.0f"),
        ],
    ).add_params(
        alt.selection_point(name=PICK, fields=["iso"], on="click", nearest=True)
    ).properties(
        height=170,
        title=f"Calories (kcal) · {span}" + (f" · goal {goal:,.0f}" if goal else "") + " · tap a day",
    )
    return _axes(chart, mode)


def _macro_chart(df, order, mode, span, label_values=None, point_size=60):
    """Protein, carbs and fat per day, one plain layer (tappable); the
    legend above names the lines."""
    colors = SERIES[mode]
    long_df = df.melt(
        id_vars=["date", "day", "iso"], value_vars=MACRO_KEYS,
        var_name="macro", value_name="grams",
    )
    long_df["macro"] = long_df["macro"].map(MACRO_LABELS)

    macro_order = [MACRO_LABELS[k] for k in MACRO_KEYS]
    scale = alt.Scale(domain=macro_order, range=[colors[k] for k in MACRO_KEYS])
    chart = alt.Chart(long_df).mark_line(
        strokeWidth=2, point=alt.OverlayMarkDef(size=point_size)
    ).encode(
        x=_day_axis(order, label_values),
        y=alt.Y("grams:Q", title=None, axis=alt.Axis(tickCount=4)),
        color=alt.Color("macro:N", scale=scale, legend=alt.Legend(title=None)),
        tooltip=[
            alt.Tooltip("date:T", title="Day", format="%a %d %b"),
            alt.Tooltip("macro:N", title="Macro"),
            alt.Tooltip("grams:Q", title="Grams", format=",.1f"),
        ],
    ).add_params(
        alt.selection_point(name=PICK, fields=["iso"], on="click", nearest=True)
    ).properties(height=170, title=f"Protein · carbs · fat (g) · {span} · tap a day")
    return _axes(chart, mode)


def render_charts(daily_df, calorie_key, macro_key):
    """daily_df: one row per logged day, as analytics.totals returns it.

    Works for a week or a month: past a fortnight the labels thin out and the
    point markers shrink, so a long window stays readable at phone width.
    Returns the ISO day tapped on each chart (or None): (calories, macros).
    """
    df = daily_df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date")
    df["day"] = df["date"].dt.strftime("%-d")
    df["iso"] = df["date"].dt.strftime("%Y-%m-%d")
    order = list(df["day"])
    span = f"{df['date'].iloc[0]:%-d %b} – {df['date'].iloc[-1]:%-d %b}"
    mode = _mode()

    if len(order) > 14:
        label_values = sorted(set(order[::5] + order[-1:]), key=order.index)
        point_size = 20
    else:
        label_values, point_size = None, 60

    days = set(df["iso"])
    picks = []
    for build, key in ((_calorie_chart, calorie_key), (_macro_chart, macro_key)):
        picked = _picked(key, "iso")
        st.altair_chart(
            build(df, order, mode, span, label_values, point_size),
            use_container_width=True, key=key, on_select="rerun",
        )
        picks.append(picked if picked in days else None)
    return tuple(picks)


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

    st.altair_chart(_axes(chart, mode), use_container_width=True, key=key, on_select="rerun")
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
                axis=alt.Axis(labelAngle=0, tickSize=0, labelPadding=6,
                              labelExpr="split(datum.label, '|')")),
        y=alt.Y("score:Q", title=None, scale=alt.Scale(domain=[0, 10]),
                axis=alt.Axis(values=[0, 2, 4, 6, 8, 10])),
        opacity=alt.condition("datum.sel", alt.value(1), alt.value(0.35)),
        tooltip=[alt.Tooltip("week:N", title="Week starting"),
                 alt.Tooltip("score:Q", title="Score", format=".1f")],
    ).add_params(
        alt.selection_point(name=PICK, fields=["week"], on="click")
    ).properties(height=170, title=f"{title} · each bar = one week · tap a week")

    st.altair_chart(_axes(chart, mode), use_container_width=True, key=key, on_select="rerun")
    return picked
