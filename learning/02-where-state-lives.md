# 02 — Where state lives

> Prerequisite: [01 — Find the user](01-find-the-user.md)
> Goal: for any variable in this app, say out loud how long it lives and who
> shares it — and know the one rule that makes findings 3, 5 and 6 obvious.

---

## 1. Why this module exists

Findings 3, 5 and 6 in module 01 look like three unrelated problems:

- a shared database client,
- a shared read cache,
- a shared targets file.

They are the same problem wearing three hats. All three are **process-global
state in an application that is about to have more than one person in it**.

The reason they are easy to get wrong is that in Python nothing announces
scope. `supabase = create_client(...)` looks identical to any other
assignment. A decorator like `@st.cache_data` looks like a performance hint,
not a declaration that "this value is now shared by every human being
connected to this server". Nothing in the syntax tells you the lifetime.

So you have to carry the model in your head. That is what this module builds.

---

## 2. Four lifetimes

Every piece of data in a running web application lives in exactly one of four
scopes. Learn these four and you can place anything.

I will go from longest-lived to shortest.

### Scope 1 — Durable (the database)

Lives until something deletes it. Survives restarts, deploys, crashes, and
being read by a different server entirely. Shared by every process and every
user.

In this app: every row in `foods`, `daily_logs`, `recipes`, `recipe_items`,
`quick_picks`.

This is the only scope that is a **source of truth**.

> **Term — source of truth**: the one place a fact is authoritatively stored.
> Everything else holding that fact is a copy, and copies can be stale.

### Scope 2 — Process-global

Lives as long as the Python process. Created the first time the code runs,
destroyed on restart or redeploy. **Shared by every user served by that
process.**

In this app:

- `supabase` — `db/connection.py:5`
- the `@lru_cache` on `load_daily_targets` — `analytics/targets.py:27`
- all seven `@st.cache_data` entries — `services/cache.py:23-54`
- `NUTRIENTS`, `COLUMN`, `KEYS` etc. — `db/nutrients.py`
- `CSS` and `MACRO_COLORS` — `ui/theme.py`
- `TTL = 300`, `COLUMNS = 2`, `LOOKBACK_DAYS = 60` — module constants

Notice that this scope contains both completely harmless things and the worst
bug in the app. More on that in section 5.

### Scope 3 — Session

Lives as long as one person's connection to the app. One per browser tab.
Created when they open the page, destroyed when they close it or the server
restarts. **Not shared** — each session has its own.

In this app, this is `st.session_state` and nothing else:

- `active_date` — `ui/date_bar.py:11`
- `nav_section` — `ui/dashboard.py:17`
- `show_full_form`, `history_window` — `ui/dashboard.py:18-19`
- `quick_log_target` — `ui/quick_log.py:20`
- `entry_edit_target` — `ui/entries.py:21`

> **Term — session**: server-side state associated with one client's ongoing
> interaction with the application.

Every one of these is a correct use of session scope: they are all "what is
this person currently looking at", which is per-person and does not need to
survive a closed tab.

### Scope 4 — Run (the shortest)

Lives for one execution of the script. Local variables. Gone when the
function returns.

In this app: `rows` in `render_log_section` (`ui/dashboard.py:75`), `totals`,
`entries`, `df` inside the chart functions — every ordinary local variable.

---

## 3. Streamlit's execution model

You cannot reason about scope here without knowing how Streamlit runs your
code, and it is unusual enough to surprise people coming from Flask or
Django. Four facts:

**Fact 1 — One Python process serves everybody.**

`streamlit run app.py` starts one process. Every visitor is served by it.
(Streamlit Cloud may run more than one replica, which makes things *worse*
for caching, not better — see section 7.)

**Fact 2 — Each browser connection is a session.**

Streamlit tracks sessions itself. Each has its own `st.session_state` dict and
its own copy of the widget values.

**Fact 3 — Every interaction re-runs the entire script, top to bottom.**

This is the big one. When Asha taps a button, Streamlit does not call a
handler. It re-executes `app.py` from line 1 for Asha's session. So
`render_dashboard()` runs again, `cache.logs_for_date(selected_date)` is called
again, the whole screen is rebuilt.

That is why `services/cache.py` exists at all, and why its docstring says:

> Streamlit re-executes the whole script on every tap, so an uncached read is
> a Supabase round-trip per interaction -- the app was making seven, twice of
> them full-table.

That is a correct and well-reasoned response to fact 3. The caching is not a
mistake. It is the right answer to the wrong-sized problem — it optimises
*reruns*, and accidentally shares across *users*.

**Fact 4 — `import` happens once per process, not once per run.**

This is the fact that creates finding 3, and it is the one beginners miss.

Python caches imported modules in `sys.modules`. The *first* time anything
does `from db.connection import supabase`, Python executes `db/connection.py`
top to bottom — including line 5 — and keeps the resulting module object. Every
later import of it, in any session, at any time, gets the same already-executed
module.

So:

```
process starts
  ↓
Asha opens app → script run 1 → imports db.connection → create_client() RUNS
  ↓
Asha taps      → script run 2 → imports db.connection → cached, line 5 SKIPPED
  ↓
Bimal opens app→ script run 3 → imports db.connection → cached, line 5 SKIPPED
```

`create_client` is called **once ever**, by whoever happens to arrive first.
Bimal's session uses an object created during Asha's visit.

Say that back to yourself, because it is the crux of the module: **module-level
code runs once per process, so module-level variables are shared by every user
of that process — regardless of which session caused them to be created.**

---

## 4. The map of this app

Here is every notable piece of state, placed. This table is the module in one
page; I would copy it into your own notes.

| Thing | File | Scope | Shared between users? | OK? |
|---|---|---|---|---|
| `supabase` client | `db/connection.py:5` | process | **yes** | fine now, breaks in module 09 |
| `load_daily_targets()` result | `analytics/targets.py:27` | process | **yes** | **no** — finding 6 |
| `cache.logs_for_date(day)` | `services/cache.py:24` | process | **yes** | **no** — finding 5 |
| `cache.logs_between(a,b)` | `services/cache.py:29` | process | **yes** | **no** |
| `cache.foods()` | `services/cache.py:44` | process | **yes** | fine — reference data |
| `cache.recipes()` | `services/cache.py:39` | process | **yes** | depends on module 05 |
| `cache.picks()` | `services/cache.py:49` | process | **yes** | **no** |
| `cache.suggestions(day)` | `services/cache.py:54` | process | **yes** | **no** |
| `NUTRIENTS`, `COLUMN`, … | `db/nutrients.py` | process | yes | fine — immutable constants |
| `CSS` | `ui/theme.py` | process | yes | fine — immutable |
| `active_date` | `ui/date_bar.py:11` | session | no | correct |
| `nav_section` | `ui/dashboard.py:17` | session | no | correct |
| `quick_log_target` | `ui/quick_log.py:20` | session | no | correct |
| `rows` | `ui/dashboard.py:75` | run | no | correct |
| `daily_logs` rows | Postgres | durable | yes, with no owner | **no** — finding 2 |

Read down the "shared" column. Everything in process scope is shared. That is
not a bug in any one line — it is what process scope *means*.

---

## 5. The rule

Here is the rule the whole module exists to deliver:

> **Anything in process scope must either be identical for every user, or be
> keyed by user. There is no third option.**

Apply it to the table above and every verdict falls out mechanically:

- `NUTRIENTS`, `CSS`, `TTL` — **identical for every user.** The calorie column
  of an egg is `calories_per_100g` for everybody. Correct in process scope,
  and good design: computed once, costs nothing.
- `supabase` client — **identical for every user** *today*, because it holds
  only a URL and a key. The moment it must carry Asha's token it stops being
  identical, and it has to move out of process scope. This is a real and
  slightly painful consequence, and module 09 deals with it.
- `load_daily_targets()` — **not identical** once goals are per-person, and
  **not keyed by user** (it takes no arguments, and `maxsize=1` could not hold
  two answers anyway). Violates the rule.
- `logs_for_date(day)` — **not identical** (your logs are not my logs) and
  **keyed by `day` only**. Violates the rule. This is finding 5 restated in one
  line, and notice how much more obvious it is once you have the rule than when
  you are staring at the decorator.
- `foods()` — **identical for every user**, provided you keep `foods` as a
  shared catalog. Correct. Which is a nice demonstration that module 05's
  classification question has direct consequences for the cache.

So the rule also gives you your audit procedure for Part III: list everything
in process scope, and for each one answer "identical, or keyed?" Anything that
can answer neither is a bug.

---

## 6. Session state is not identity

A tempting shortcut: `st.session_state` is already per-person, so why not put
the user id there and be done?

```python
# Do not do this.
st.session_state["user_id"] = whatever_the_user_typed
```

Three reasons it is wrong, and they are worth separating because they are
different kinds of wrong.

**A session identifies a connection, not a person.** Asha on her phone and
Asha on her laptop are two sessions. The same session, if a tab is left open
and a friend picks up the phone, is now a different person. The mapping
between sessions and people is not one-to-one in either direction.

**It is unverified.** This is the important one. Session state is *per-session
storage*, and storage is not proof. If the only thing making Bimal "Bimal" is
that something wrote `"bimal"` into his session dict, then whatever wrote it is
your security boundary. If the UI wrote it from a dropdown — "who are you?" —
then Bimal can pick Asha. There is no step at which anyone demonstrated they
are who they claim.

> **Term — authentication** (again, because it matters here): *proof* of
> identity, not mere assertion of it. Identity you store without verifying is
> just a variable with a flattering name.

**It is not durable.** Server restarts on every deploy. Streamlit Cloud sleeps
idle apps. Both wipe every session. A person's *identity* has to survive that —
which means it must be re-establishable from something the browser keeps (a
cookie or token) and the server can verify (a signature or a database lookup).

The correct shape, which module 03 builds out:

1. The person proves who they are **once** (password, magic link, OAuth).
2. They receive a **credential** — signed, expiring, verifiable.
3. The browser stores it and sends it on every request.
4. The server **verifies** it on every request and derives the user id from
   the verified credential, never from anything it stored unverified.
5. The verified user id may then be put in session state as a *cache* of the
   verification — and if it ever disagrees with the credential, the credential
   wins.

Step 4 is the one beginners skip. Trusting a user id you put in session state
earlier is fine. Trusting one you received from the client is the single most
common serious authentication bug there is.

---

## 7. Two things that make process scope worse than it looks

**Horizontal scaling.** If Streamlit Cloud ever runs two replicas of your app,
you have two processes, each with its own caches. Now the same user can get
different data depending on which replica their request lands on, and
`cache.clear()` in one process does not clear the other.

> **Term — horizontal scaling**: adding more copies of a process rather than
> making one bigger. Cheap for stateless apps, and every piece of
> process-global mutable state is a reason your app is not stateless.

This is why real systems put shared caches somewhere external (Redis,
Memcached) rather than in process memory: a cache in the process is also a
*cache per process*.

`services/cache.py` has an honest version of this already:

> TTL is a safety net for edits made from another device, not the mechanism:
> correctness comes from clearing on write.

Correct — and `clear()` only clears *this* process's memo. A second replica
would keep serving stale data for up to 300 seconds. With one user that is a
mild annoyance. The docstring even names the scenario ("another device").

**`cache_data` vs `cache_resource`.** Streamlit has two decorators and the
distinction is exactly about scope semantics:

- `st.cache_data` — for **data**. Returns a *copy* each time, so one session
  mutating the result cannot corrupt another's. Keyed by arguments.
- `st.cache_resource` — for **resources** like clients and connections.
  Returns the *same object* to everybody, no copying.

`db/connection.py` uses neither — it just uses a module-level global, which
behaves like `cache_resource` with no cache management. For a single-user app
that is simpler and fine. Worth knowing the alternative exists for when the
client needs to become per-session.

The copying in `cache_data` is also why finding 5 is a pure *read* leak and not
a mutation nightmare: Bimal gets a copy of Asha's rows, and if he edits one it
does not corrupt Asha's cached copy. Small mercy. He still sees her diary.

---

## 8. How this generalises beyond Streamlit

You will not use Streamlit forever, so extract the transferable part.

Every web framework has these same four scopes with different names:

| Scope | Streamlit | Flask / Django | Node / Express |
|---|---|---|---|
| durable | the database | the database | the database |
| process | module globals, `@st.cache_*` | module globals, `@lru_cache` | module globals |
| session | `st.session_state` | `session` (cookie-backed) | `req.session` |
| run / request | local variables | `g`, request locals | `req`, locals |

And the rule is framework-independent: **process-global mutable state is shared
by every concurrent user, so it must be identical for all of them or keyed by
one of them.**

The reason this bites people especially hard in Streamlit is fact 3 — reruns
are so expensive that caching is close to mandatory, so you are pushed towards
process scope early, by the framework, for good performance reasons. In Flask
you would more likely have written `logs_for_date(user_id, day)` from the start
because there is no rerun pressure making you memoise it.

That is a genuinely useful thing to notice about tools: **a framework's
performance model shapes which bugs its users write.**

---

## Exercises

1. **Find every process-global mutable thing in the repo.** Start with
   `grep -rn "@st.cache\|@lru_cache" --include=*.py .` then look for
   module-level assignments that are not simple constants. For each, answer the
   rule: identical for all users, or keyed by user? You should end with a short
   list of violations and a longer list of things that are fine.

2. **Predict the deploy.** You push a commit. Streamlit restarts the process.
   Asha has the app open with `active_date` set to 5 November and the "Last 30
   days" window open. What does she see after the restart, and why? Which of
   the four scopes survived?

3. **Trace fact 4.** `analytics/targets.py:27` has `@lru_cache(maxsize=1)`.
   Asha opens the app, the targets load. You edit
   `config/daily_targets.json` on the server without restarting. Bimal opens
   the app. Whose targets does he see, and how long until anyone sees the new
   file? Now explain why module 12 calls this a bug rather than a cache.

4. **The one that is fine.** `db/nutrients.py` builds `KEYS`, `COLUMN`,
   `LABEL`, `GROUPS` and `KEYS_IN_GROUP` at import time, at module level —
   textbook process-global state. Argue, using the rule, why this is good
   design and not a latent bug. Then say what would have to change about the
   app to make it one. (Hint: what if users could define their own nutrients?)

5. **Where does the active date belong?** `active_date` is in session state, so
   it is lost when Asha closes the tab, and her two devices disagree. Is that
   the right scope? Make the case for moving it to the database, then the case
   against. There is a defensible answer either way — I want the reasoning, and
   a note on what question you would need answered to decide.

---

## Check your understanding

1. Name the four scopes, longest-lived first, and give one example of each from
   this repo.
2. `create_client` is called once per process, not once per session. Why? Which
   Python mechanism causes that?
3. State the rule about process-global state in one sentence.
4. Why is `cache.foods()` acceptable in process scope while
   `cache.logs_for_date(day)` is not? Both are `@st.cache_data`.
5. Someone proposes storing the logged-in user's id in `st.session_state`. Give
   the three reasons that is not authentication, and then say the one
   circumstance under which putting it there *is* fine.
6. Your app scales to two replicas. Name two things that break, using the
   scope vocabulary.

---

Next: **[03 — Identity: authentication vs authorization](03-identity-and-auth.md)**
— how a person proves who they are, and how that proof travels from their
browser into a SQL `WHERE` clause.
