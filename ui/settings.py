"""Settings: choose what appears in the quick-log grid, add foods, and check
which foods are missing tags or nutrient values.

Everything that is not logging lives here, so the logging screen stays a
single thumb-reachable surface.
"""

import streamlit as st

from db.nutrients import COLUMN, KEYS
from services import cache
from services.picks import pick_food, pick_recipe, unpick
from ui.add_food import render_add_food
from ui.nutrition_preview import pretty, unit_label
from ui.quick_log import refresh, refresh_button


def render_settings():
    section = st.segmented_control(
        "Settings section",
        ["Quick-log grid", "Add food", "Food check"],
        default="Quick-log grid",
        label_visibility="collapsed",
        key="settings_section",
    )

    if section == "Add food":
        render_add_food()
    elif section == "Food check":
        render_food_check()
    else:
        render_grid_picker()

    st.divider()
    st.caption(
        "Reads are cached for a few minutes. If you changed something in "
        "Supabase directly, pull it in now."
    )
    refresh_button(key="settings_refresh")


def render_grid_picker():
    st.caption(
        "Pick what shows on your logging screen. Order is handled for you — "
        "whatever you log most floats to the top."
    )

    try:
        picks = cache.picks()
        foods = cache.foods()
        recipes = cache.recipes()
    except Exception as e:
        if "quick_picks" in str(e):
            st.info(
                "Run **db/migrations/005_quick_picks.sql** in Supabase first — "
                "it creates the table that stores your picks."
            )
        else:
            st.error(f"Couldn't load your picks: {e}")
        return

    picked_foods = {p["target_id"]: p for p in picks if p["kind"] == "food"}
    picked_recipes = {p["target_id"]: p for p in picks if p["kind"] == "recipe"}

    st.markdown(f"**On my grid** ({len(picks)})")
    if not picks:
        st.caption("Nothing picked yet — choose some below.")
    else:
        for p in picks:
            tag = " · meal" if p["kind"] == "recipe" else ""
            if st.button(
                f"✓  {pretty(p['label'])}{tag}",
                key=f"unpick_{p['pick_id']}",
                use_container_width=True,
                help="Remove from grid",
            ):
                _toggle(lambda: unpick(p["pick_id"]),
                        f"Removed {pretty(p['label'])}")

    st.divider()

    if recipes:
        st.markdown("**Meals**")
        for recipe in recipes:
            if recipe["id"] in picked_recipes:
                continue
            if st.button(
                f"＋  {pretty(recipe['name'])} · meal",
                key=f"pick_recipe_{recipe['id']}",
                use_container_width=True,
            ):
                _toggle(lambda rid=recipe["id"]: pick_recipe(rid),
                        f"Added {pretty(recipe['name'])}")

    st.markdown("**Foods**")
    search = st.text_input(
        "Search foods", placeholder="Type to filter…", label_visibility="collapsed"
    )

    available = [f for f in foods if f["id"] not in picked_foods]
    if search.strip():
        needle = search.strip().lower().replace(" ", "_")
        available = [f for f in available if needle in f["name"].lower()]

    if not available:
        st.caption("Nothing left to add." if not search.strip() else "No match.")
        return

    for food in available[:40]:
        unit = (
            f" · 1 {unit_label(food.get('unit_name'))} = {food['grams_per_unit']:g} g"
            if food.get("grams_per_unit") else ""
        )
        if st.button(
            f"＋  {pretty(food['name'])}{unit}",
            key=f"pick_food_{food['id']}",
            use_container_width=True,
        ):
            _toggle(lambda fid=food["id"]: pick_food(fid),
                    f"Added {pretty(food['name'])}")

    if len(available) > 40:
        st.caption(f"{len(available) - 40} more — use search to narrow it down.")


def _toggle(action, message):
    try:
        action()
    except Exception as e:
        st.error(str(e))
        return
    refresh()
    st.toast(message, icon="✅")
    st.rerun()


# The nutrients every food should have; missing any of these skews the main card.
BASICS = ("calories", "protein", "carbs", "fat", "fiber", "sugar", "added_sugar")


def render_food_check():
    """Foods that are not tagged for the gut score / absorption, or that are
    missing nutrient values -- so a gap is visible instead of silently
    counting as zero. Fix one by re-importing it in Add food (same name
    updates it in place)."""
    try:
        foods = cache.foods()
    except Exception as e:
        st.error(f"Couldn't load foods: {e}")
        return

    rows = []
    for food in foods:
        basics = [k for k in BASICS if food.get(COLUMN[k]) is None]
        others = sum(1 for k in KEYS if k not in BASICS and food.get(COLUMN[k]) is None)
        tagged = bool(food.get("tags"))
        if basics or others or not tagged:
            rows.append({
                "Food": pretty(food["name"]),
                "Tagged": "yes" if tagged else "NO",
                "Missing basics": ", ".join(basics) or "-",
                "Other nutrients missing": f"{others} of {len(KEYS) - len(BASICS)}",
                "_sort": (tagged, -len(basics), -others),
            })

    untagged = sum(r["Tagged"] == "NO" for r in rows)
    st.caption(
        f"{len(foods)} foods · {untagged} not tagged · "
        f"{sum(r['Missing basics'] != '-' for r in rows)} missing a basic nutrient. "
        "To fix one, paste its corrected JSON in Add food (same name updates it)."
    )
    if not rows:
        st.success("Every food is tagged and has all its nutrient values.")
        return
    rows.sort(key=lambda r: r.pop("_sort"))
    st.dataframe(rows, hide_index=True, use_container_width=True)
