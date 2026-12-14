"""Visual layer: one place for colour, spacing and the HTML fragments.

Streamlit's defaults are plain, so the app injects a stylesheet once per run
and renders the richer pieces (day hero, nutrient chips) as HTML.

Surfaces (cards, hairlines, muted text) are mixed from the inherited text
colour rather than chosen per mode, so they are legible on whatever background
Streamlit paints and there is no second opinion about light vs dark to get
wrong. Nutrient hues are fixed: they read on either background.

Nutrient colours stay distinct in the dashboard summary: protein is emerald,
carbs are blue, good fats are amber, bad fats are red, and fibre is teal.
"""

import html

import streamlit as st

from analytics.gut import load_gut_config
from analytics.targets import load_daily_targets, load_floors
from db.nutrients import LABEL, UNIT

MACRO_COLORS = {
    "calories": "var(--ct-cal)",
    "protein": "var(--ct-protein)",
    "carbs": "var(--ct-carbs)",
    "good_fat": "var(--ct-good-fat)",
    "bad_fat": "var(--ct-bad-fat)",
    "fiber": "var(--ct-fiber)",
    "added_sugar": "var(--ct-sugar)",
    "gut": "var(--ct-gut)",
    "testosterone": "var(--ct-testo)",
}

CSS = """
<style>
:root {
  --ct-accent:  #10b981;
  --ct-cal:     #f59e0b;
  --ct-protein: #10b981;
  --ct-carbs:   #3b82f6;
  --ct-good-fat:#d97706;
  --ct-bad-fat: #dc2626;
  --ct-fiber:   #0e7490;
  --ct-sugar:   #64748b;
  --ct-gut:     #db2777;
  --ct-testo:   #7c3aed;
  /* Fallback for a browser without color-mix; overridden just below. */
  --ct-card:    rgba(15,23,42,0.04);
  --ct-border:  rgba(15,23,42,0.14);
  --ct-muted:   rgba(15,23,42,0.58);
  --ct-shadow:  0 1px 2px rgba(15,23,42,0.06), 0 4px 12px rgba(15,23,42,0.05);
}

/* Surfaces are mixed from the INHERITED TEXT COLOUR, never from a guess at
   which mode we are in.

   This used to switch on prefers-color-scheme, i.e. on the phone's setting --
   but the page is painted by Streamlit, which picks its own theme. Whenever
   the two disagreed, dark tokens landed on a light page: borders became
   white-on-white and muted captions vanished.
   Deriving from currentColor cannot disagree with anything. Light page, dark
   text -> dark hairlines. Dark page, light text -> light hairlines. */
@supports (color: color-mix(in srgb, currentColor 50%, transparent)) {
  :root {
    --ct-card:   color-mix(in srgb, currentColor 5%, transparent);
    --ct-border: color-mix(in srgb, currentColor 16%, transparent);
    --ct-muted:  color-mix(in srgb, currentColor 62%, transparent);
  }
}

/* tighter gutters: this is used one-handed on a phone */
.block-container { padding-top: 2.2rem !important; padding-bottom: 4rem !important; }
div[class*="st-key-ctheader"] { margin-top: 1rem; }
div[class*="st-key-nav_section"] { margin-top: 0; width: 100%; }
div[class*="st-key-nav_log"] button,
div[class*="st-key-nav_settings"] button {
  white-space: nowrap;
  padding-left: .25rem !important;
  padding-right: .25rem !important;
  font-size: .82rem;
}
@media (max-width: 640px) {
  /* Phone width is scarce: every nested box used to take ~16px a side, so a
     card three dropdowns deep kept only ~60% of the screen. Slimmer page
     edges and dropdown padding, and cards that sit inside a dropdown drop
     their own box (the dropdown already is one). */
  .block-container { padding-left: .6rem !important; padding-right: .6rem !important; }
  [data-testid="stExpanderDetails"] { padding-left: .4rem !important; padding-right: .4rem !important; }
  [data-testid="stExpanderDetails"] .ct-hero {
    border: 0; box-shadow: none; background: transparent; border-radius: 0;
    padding: .25rem 0; margin: .1rem 0 .4rem;
  }
  [class*="st-key-ctheader"] [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: minmax(0, .95fr) minmax(0, 1.05fr) !important;
    align-items: center;
    gap: .5rem !important;
  }
  [class*="st-key-ctheader"] [data-testid="stColumn"] {
    box-sizing: border-box !important;
    width: auto !important;
    min-width: 0 !important;
    flex: none !important;
  }
}

/* ---------- buttons: cards, not grey slabs ---------- */
.stButton > button {
  border-radius: 14px;
  border: 1px solid var(--ct-border);
  background: var(--ct-card);
  box-shadow: var(--ct-shadow);
  font-weight: 600;
  padding: 0.6rem 0.9rem;
  transition: transform .12s ease, box-shadow .12s ease, border-color .12s ease;
}
.stButton > button:hover {
  border-color: var(--ct-accent);
  transform: translateY(-1px);
}
.stButton > button:active { transform: translateY(0); }
.stButton > button[kind="primary"] {
  background: var(--ct-accent);
  border-color: var(--ct-accent);
  color: #fff;
}

/* ---------- quick-log tiles ---------- */
[class*="st-key-ctgrid"] .stButton > button {
  min-height: 88px;
  white-space: normal;
  line-height: 1.3;
  text-align: left;
  align-items: flex-start;
  padding: 0.7rem 0.65rem;
  font-size: 0.85rem;
  hyphens: auto;
  overflow-wrap: anywhere;
}
@media (max-width: 640px) {
  [class*="st-key-ctgrid"] [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
    column-gap: .65rem !important;
    row-gap: .65rem !important;
  }
  [class*="st-key-ctgrid"] [data-testid="stColumn"] {
    box-sizing: border-box !important;
    min-width: 0 !important;
    width: auto !important;
    flex: none !important;
  }
}
@media (max-width: 400px) {
  [class*="st-key-ctgrid"] .stButton > button {
    font-size: 0.8rem;
    padding: 0.6rem 0.5rem;
    min-height: 82px;
  }
}
[class*="st-key-quick_recipe_"] .stButton > button,
[class*="st-key-quick_recipe_"] button {
  border-left: 3px solid var(--ct-accent);
}

/* ---------- entry rows ---------- */
details[data-testid="stExpander"], [data-testid="stExpander"] {
  border: 1px solid var(--ct-border) !important;
  border-radius: 14px !important;
  background: var(--ct-card) !important;
  box-shadow: var(--ct-shadow);
  margin-bottom: 0.5rem;
  overflow: hidden;
}
[data-testid="stExpander"] summary { padding: 0.7rem 0.9rem !important; font-weight: 600; }
[data-testid="stExpander"] summary:hover { color: var(--ct-accent); }

/* ---------- hero ---------- */
.ct-hero {
  border: 1px solid var(--ct-border);
  border-radius: 18px;
  background: var(--ct-card);
  box-shadow: var(--ct-shadow);
  padding: 1rem 1.1rem;
  margin: 0.25rem 0 1rem;
}
.ct-hero-top { display: flex; align-items: baseline; gap: .5rem; }
.ct-kcal { font-size: 2.3rem; font-weight: 750; line-height: 1; letter-spacing: -.02em; }
.ct-kcal-unit { font-size: .85rem; color: var(--ct-muted); font-weight: 600; }
.ct-kcal-meta { color: var(--ct-muted); font-size: .8rem; font-weight: 600; margin-top: .35rem; }
.ct-progress { grid-column: 2 / -1; height: 5px; width: 100%; overflow: hidden;
               border-radius: 999px; background: var(--ct-border); position: relative; }
/* The busy-week floor. Inside the bar's clipped box, so exactly as tall as
   the bar. Its colour is set inline: navy on light, white on dark. */
.ct-progress-tick { position: absolute; top: 0; bottom: 0; width: 3px;
                    margin-left: -1.5px; }
.ct-progress-fill { display: block; height: 100%; border-radius: inherit; }
/* Report card under a tapped trend bar: a header, then soft status boxes.
   Tints are translucent so they sit right on light and dark pages alike. */
.ct-report-head { display: flex; justify-content: space-between; align-items: baseline; }
.ct-report-head b { font-size: .95rem; }
.ct-report-score { font-size: 1.25rem; font-weight: 800; }
.ct-report-sub { text-align: right; font-size: .72rem; font-weight: 700; margin: .1rem 0 .6rem; }
.ct-report-box { border-radius: 10px; padding: .55rem .7rem .4rem; margin-top: .5rem; }
.ct-report-title { display: flex; align-items: center; gap: .45rem; font-size: .75rem;
                   font-weight: 800; margin-bottom: .3rem; }
.ct-report-icon { width: 16px; height: 16px; border-radius: 999px; color: #fff; flex: none;
                  display: inline-flex; align-items: center; justify-content: center;
                  font-size: .62rem; font-weight: 900; }
.ct-report-row { display: flex; justify-content: space-between; gap: .6rem; padding: .18rem 0 .18rem 1.6rem;
                 font-size: .8rem; }
.ct-report-row span:first-child { font-weight: 700; }
.ct-report-row span:last-child { text-align: right; color: var(--ct-muted); }
.ct-report-note { padding: 0 0 .2rem 1.6rem; font-size: .72rem; color: var(--ct-muted); }
.ct-miss { background: rgba(225, 29, 72, .10); }  .ct-miss .ct-report-title { color: #e11d48; }
.ct-warn { background: rgba(217, 119, 6, .12); }  .ct-warn .ct-report-title { color: #d97706; }
.ct-ok   { background: rgba(5, 150, 105, .12); }  .ct-ok   .ct-report-title { color: #059669; }
.ct-info { background: rgba(100, 116, 139, .10); }  .ct-info .ct-report-title { color: var(--ct-muted); }
.ct-info .ct-report-icon { background: #64748b; }
.ct-miss .ct-report-icon { background: #e11d48; }
.ct-warn .ct-report-icon { background: #d97706; }
.ct-ok   .ct-report-icon { background: #059669; }
.ct-kcal-progress { margin: .55rem 0 .75rem; }
.ct-chips { display: grid; grid-template-columns: minmax(0, 1fr); gap: .4rem; }
.ct-chip { display: grid; grid-template-columns: 8px minmax(5.5rem, max-content) max-content minmax(0, 1fr);
           align-items: center; gap: .35rem; width: 100%;
           font-size: .8rem; color: var(--ct-muted); font-weight: 600; }
.ct-dot { width: 8px; height: 8px; border-radius: 999px; flex: none; }
.ct-chip b { color: inherit; font-weight: 750; }
.ct-chip-detail { color: var(--ct-muted); font-size: .75rem; text-align: right; }
@media (max-width: 400px) {
  .ct-chip-detail { grid-column: 2 / -1; text-align: left; }
}

/* ---------- nutrient chips inside an entry ---------- */
.ct-nutrients { display: flex; flex-wrap: wrap; gap: .35rem; margin: .1rem 0 .6rem; }
.ct-nchip {
  font-size: .74rem; font-weight: 600; color: var(--ct-muted);
  border: 1px solid var(--ct-border); border-radius: 999px;
  padding: .2rem .55rem; background: var(--ct-card); white-space: nowrap;
}
.ct-nchip b { color: inherit; font-weight: 750; }

.ct-section { font-size: .78rem; font-weight: 700; letter-spacing: .04em;
              text-transform: uppercase; color: var(--ct-muted); margin: .9rem 0 .45rem; }
.ct-empty { color: var(--ct-muted); font-size: .88rem; padding: .6rem 0; }
</style>
"""


def inject():
    st.markdown(CSS, unsafe_allow_html=True)

def section(text):
    st.markdown(f'<div class="ct-section">{text}</div>', unsafe_allow_html=True)


def empty(text):
    st.markdown(f'<div class="ct-empty">{text}</div>', unsafe_allow_html=True)


def _tick_color():
  """Navy on a light page, white on a dark one -- the same theme check the
  history charts use. The rows' own text is muted grey, so currentColor
  would give a faint tick."""
  try:
    return "#ffffff" if st.context.theme.type == "dark" else "#0f172a"
  except Exception:
    return "#0f172a"


def _tick(share):
  """The floor tick at `share` (0-1) of the bar, or nothing."""
  if share is None:
    return ""
  return (f'<span class="ct-progress-tick" style="left:{min(max(share, 0), 1) * 100:.1f}%;'
          f'background:{_tick_color()}"></span>')


def focus_card(label, value, detail, share, color_key, tick=None):
  """One line in a card, styled like a line of the day hero, for the
  Focused group sections. `share` (0-1) fills the bar; `tick` (0-1), if
  given, marks the floor."""
  width = min(max(share * 100, 0), 100)
  color = MACRO_COLORS[color_key]
  st.markdown(
    '<div class="ct-hero"><div class="ct-chips">'
    f'<div class="ct-chip"><i class="ct-dot" style="background:{color}"></i>'
    f'<span>{label}</span><b>{value}</b>'
    f'<span class="ct-chip-detail">{detail}</span>'
    f'<div class="ct-progress"><span class="ct-progress-fill" '
    f'style="width:{width:.1f}%;background:{color}"></span>{_tick(tick)}</div>'
    '</div></div></div>',
    unsafe_allow_html=True,
  )


REPORT_GROUPS = (
  ("miss", "\u2715", "Missed the minimum"),
  ("warn", "!", "Above minimum, short of goal"),
  ("ok", "\u2713", "Goal reached"),
  ("info", "i", "Details"),
)


def report_panel(title, score, score_color, sub, sub_good, rows, titles=None, notes=None):
  """The report card shown under a tapped trend bar.

  rows: [{"label", "kind" ('miss'|'warn'|'ok'), "value"}], drawn in one
  soft box per kind. titles overrides a box's heading; notes adds a small
  line under a box (e.g. the names of every factor that was met).
  """
  titles, notes = titles or {}, notes or {}
  boxes = []
  for kind, glyph, heading in REPORT_GROUPS:
    group = [r for r in rows if r["kind"] == kind]
    if not group and kind not in notes:
      continue
    body = "".join(
      f'<div class="ct-report-row"><span>{html.escape(r["label"])}</span>'
      f'<span>{html.escape(r["value"])}</span></div>' for r in group
    )
    if kind in notes:
      body += f'<div class="ct-report-note">{html.escape(notes[kind])}</div>'
    boxes.append(
      f'<div class="ct-report-box ct-{kind}"><div class="ct-report-title">'
      f'<span class="ct-report-icon">{glyph}</span>{html.escape(titles.get(kind, heading))}</div>{body}</div>'
    )
  sub_color = "#059669" if sub_good else "#e11d48"
  st.markdown(
    '<div class="ct-hero"><div class="ct-report-head">'
    f'<b>{html.escape(title)}</b><span class="ct-report-score" style="color:{score_color}">{html.escape(score)}</span></div>'
    f'<div class="ct-report-sub" style="color:{sub_color}">{html.escape(sub)}</div>'
    + "".join(boxes) + '</div>',
    unsafe_allow_html=True,
  )


def gut_card(gut):
  """`gut` is analytics.gut.gut_score() for the 7 days ending on this day."""
  labels = {part["key"]: part["label"].lower() for part in gut["parts"]}
  detail = f"previous {gut['days']} days · weakest: " + ", ".join(
    labels[key] for key in gut["weakest"]
  )
  tick = load_gut_config().get("tick")
  focus_card("Gut score", f"{gut['score']:.1f}/10", detail, gut["score"] / 10, "gut",
             tick=tick / 10 if tick else None)


def day_hero(totals):
  """Show consumed amounts and remaining daily targets for key nutrients."""
  kcal = totals.get("calories", 0) or 0
  targets = {target["key"]: target for target in load_daily_targets()}
  floors = load_floors()

  def amount(value, digits=0):
    formatted = f"{value:,.{digits}f}"
    if "." in formatted:
      formatted = formatted.rstrip("0").rstrip(".")
    return formatted

  def remaining_detail(value, target, unit, label="goal"):
    difference = target - value
    if difference >= 0:
      return f"{amount(difference, 1)} {unit} left"
    return f"{amount(-difference, 1)} {unit} over {label}"

  def progress_line(value, target, color, class_name="ct-progress", floor=None):
    percentage = min(max(value / target * 100, 0), 100) if target > 0 else 0
    tick = _tick(floor / target) if floor and target > 0 else ""
    return (
      f'<div class="{class_name}"><span class="ct-progress-fill" '
      f'style="width:{percentage:.1f}%;background:{color}"></span>{tick}</div>'
    )

  energy = {
    "protein": (totals.get("protein", 0) or 0) * 4,
    "carbs": (totals.get("carbs", 0) or 0) * 4,
    "fat": (totals.get("fat", 0) or 0) * 9,
  }
  total_energy = sum(energy.values()) or 1
  calorie_target = targets["calories"]["value"]
  calorie_detail = remaining_detail(kcal, calorie_target, "kcal")
  calorie_detail += f" · {kcal / calorie_target * 100:.0f}% target"

  chips = []
  for key in ("protein", "carbs"):
    value = totals.get(key, 0) or 0
    target = targets[key]
    detail = remaining_detail(value, target["value"], target["unit"])
    share = f" · {energy[key] / total_energy * 100:.0f}% kcal"
    chips.append(
      f'<div class="ct-chip"><i class="ct-dot" style="background:'
      f'{MACRO_COLORS[key]}"></i><span>{LABEL[key]}</span>'
      f'<b>{value:.0f}{UNIT[key]}</b>'
      f'<span class="ct-chip-detail">{detail}{share}</span>'
      f'{progress_line(value, target["value"], MACRO_COLORS[key], floor=floors.get(key))}</div>'
    )

  polyunsaturated = totals.get("pufa", 0) or 0
  if not polyunsaturated:
    polyunsaturated = (
      (totals.get("omega3_ala", 0) or 0)
      + (totals.get("omega3_epa", 0) or 0) / 1000
      + (totals.get("omega3_dha", 0) or 0) / 1000
      + (totals.get("omega6_la", 0) or 0)
    )
  good_fat = (totals.get("mufa", 0) or 0) + polyunsaturated
  good_fat_target = targets["mufa"]["value"] + targets["pufa"]["value"]
  good_fat_detail = remaining_detail(good_fat, good_fat_target, "g")
  chips.append(
    f'<div class="ct-chip"><i class="ct-dot" style="background:'
    f'{MACRO_COLORS["good_fat"]}"></i><span>Good fat</span>'
    f'<b>{good_fat:.1f}g</b>'
    f'<span class="ct-chip-detail">{good_fat_detail}</span>'
    f'{progress_line(good_fat, good_fat_target, MACRO_COLORS["good_fat"], floor=floors.get("good_fat"))}</div>'
  )

  saturated = totals.get("bad_fat", 0) or 0
  trans = totals.get("trans_fat", 0) or 0
  bad_fat = saturated + trans
  bad_fat_target = targets["bad_fat"]["value"]
  bad_fat_detail = remaining_detail(bad_fat, bad_fat_target, "g", "limit")
  if trans > 0:
    bad_fat_detail += f" · {trans:.1f}g trans fat"
  chips.append(
    f'<div class="ct-chip"><i class="ct-dot" style="background:'
    f'{MACRO_COLORS["bad_fat"]}"></i><span>Bad fat</span>'
    f'<b>{bad_fat:.1f}g</b>'
    f'<span class="ct-chip-detail">{bad_fat_detail}</span>'
    f'{progress_line(bad_fat, bad_fat_target, MACRO_COLORS["bad_fat"])}</div>'
  )

  fiber = totals.get("fiber", 0) or 0
  fiber_target = targets["fiber"]
  fiber_detail = remaining_detail(fiber, fiber_target["value"], fiber_target["unit"])
  chips.append(
    f'<div class="ct-chip"><i class="ct-dot" style="background:'
    f'{MACRO_COLORS["fiber"]}"></i><span>{LABEL["fiber"]}</span>'
    f'<b>{fiber:.0f}{UNIT["fiber"]}</b>'
    f'<span class="ct-chip-detail">{fiber_detail}</span>'
    f'{progress_line(fiber, fiber_target["value"], MACRO_COLORS["fiber"], floor=floors.get("fiber"))}</div>'
  )

  st.markdown(
    '<div class="ct-hero">'
    f'<div class="ct-hero-top"><div class="ct-kcal">{kcal:,.0f}</div>'
    f'<div class="ct-kcal-unit">kcal</div></div>'
    f'<div class="ct-kcal-meta">{calorie_detail}</div>'
    f'{progress_line(kcal, calorie_target, MACRO_COLORS["calories"], "ct-progress ct-kcal-progress", floor=floors.get("calories"))}'
    f'<div class="ct-chips">{"".join(chips)}</div>'
    '</div>',
    unsafe_allow_html=True,
  )


def nutrient_chips(values, keys):
    """Compact pill list of every nutrient with a non-zero value."""
    chips = [
        f'<span class="ct-nchip">{LABEL[k]} <b>{values[k]:.1f}{UNIT[k]}</b></span>'
        for k in keys if values.get(k)
    ]
    if not chips:
        return
    st.markdown(
        f'<div class="ct-nutrients">{"".join(chips)}</div>',
        unsafe_allow_html=True,
    )
