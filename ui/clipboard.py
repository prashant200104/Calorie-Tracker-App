"""A real copy-to-clipboard button. Streamlit has no native one.

It lives in its own iframe (`st.iframe` where this Streamlit has it, else the
older `components.html`), so the ids and styles here cannot collide with the
page or with a second button beside it.
"""

import json

import streamlit as st
import streamlit.components.v1 as components


def copy_button(text, label="Copy", height=46):
    """navigator.clipboard needs a secure context, so a hidden-textarea
    execCommand fallback keeps it working over plain http on the LAN."""
    # "</" is escaped so text from the database (a food name, a note) can
    # never close the <script> early.
    payload = json.dumps(text).replace("</", "<\\/")
    label_json = json.dumps(label).replace("</", "<\\/")
    page = f"""
<style>
  :root {{ color-scheme: light dark; }}
  html, body {{ margin: 0; }}
  button {{
    width: 100%;
    padding: .55rem .75rem;
    font: 600 .9rem/1.2 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    color: #fff;
    background: #10b981;
    border: 0;
    border-radius: .5rem;
    cursor: pointer;
  }}
  button:active {{ opacity: .85; }}
  button.done {{ background: #059669; }}
</style>
<button id="ct-copy"></button>
<script>
  const text = {payload};
  const label = {label_json};
  const button = document.getElementById("ct-copy");
  button.textContent = label;

  function fallback() {{
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {{ ok = document.execCommand("copy"); }} catch (e) {{ ok = false; }}
    document.body.removeChild(area);
    return ok;
  }}

  function done(ok) {{
    button.textContent = ok ? "Copied ✓" : "Press ⌘/Ctrl+C";
    button.classList.toggle("done", ok);
    if (!ok) fallback();
    setTimeout(() => {{
      button.textContent = label;
      button.classList.remove("done");
    }}, 2000);
  }}

  button.addEventListener("click", () => {{
    if (navigator.clipboard && window.isSecureContext) {{
      navigator.clipboard.writeText(text).then(() => done(true), () => done(fallback()));
    }} else {{
      done(fallback());
    }}
  }});
</script>
"""
    if hasattr(st, "iframe"):
        st.iframe(page, height=height)
    else:
        components.html(page, height=height)


def idle_button(label, height=46):
    """The same shape as copy_button, greyed and inert.

    Used where there is nothing to copy: the row keeps its balance and says
    why, instead of collapsing or leaving a line of grey text beside a green
    button.
    """
    label_json = json.dumps(label).replace("</", "<\\/")
    page = f"""
<style>
  :root {{ color-scheme: light dark; }}
  html, body {{ margin: 0; }}
  button {{
    width: 100%;
    padding: .55rem .75rem;
    font: 600 .9rem/1.2 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    color: #fff;
    background: #64748b;
    border: 0;
    border-radius: .5rem;
    cursor: default;
  }}
</style>
<button id="ct-idle" disabled></button>
<script>
  document.getElementById("ct-idle").textContent = {label_json};
</script>
"""
    if hasattr(st, "iframe"):
        st.iframe(page, height=height)
    else:
        components.html(page, height=height)
