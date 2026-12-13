# 01 — Find the user

> Prerequisite: none. Start here.
> Goal: be able to explain, line by line, why this app cannot serve two people.

---

## 1. What "multi-user" actually means

It is worth being precise, because the vague version ("more people can use
it") hides the hard part.

> **Multi-user**: two or more people use the same running copy of the
> application, at the same URL, and each one sees and changes only their own
> data, without being able to see or change anyone else's — even if they try.

Four separate promises are hiding in that sentence:

1. **Isolation** — I cannot see your data.
2. **Attribution** — the system knows which data is mine.
3. **Authentication** — the system knows *I* am me and not you.
4. **Durability of all three** — they hold even when a developer later writes
   a new query and forgets about you.

The app you have delivers none of the four. Not because it was built badly —
because it was built for one person, which was the correct decision at the
time. Nearly every system starts this way.

---

## 2. The test: imagine two people

This is a technique, not a formality. Get used to it. Whenever you touch a
feature, imagine two named people using it simultaneously and narrate what
happens.

Call them **Asha** and **Bimal**. Both open your deployed Streamlit URL on
their phones. It is 11 November. Asha logs 2 eggs. Bimal logs 1 litre of
water.

Now walk the code with me.

---

## Finding 1 — There is no door

Open `app.py`. Ten lines:

```python
import streamlit as st
from ui.dashboard import render_dashboard

st.set_page_config(page_title="Calorie Tracker", layout="centered")

render_dashboard()
```

Nothing is checked. Whoever loads the URL gets the dashboard. There is no
username, no password, no token, no "are you allowed in".

This is called an **unauthenticated** application. The only thing protecting
the data is that other people do not know the URL. That is **security through
obscurity**, and it is not security: a Streamlit Cloud URL is guessable,
appears in browser history, gets shared in chats, and is indexed if anyone
ever links to it.

The important thing to notice is *what kind of problem* this is. It is not
"the login screen is missing". A login screen is five minutes of work. The
problem is that nothing downstream of `render_dashboard()` has any concept of
a person to receive. Adding a login screen to this app would produce a login
screen and change nothing else. That is why this module exists: you need to
see the other eleven findings before the first one is worth fixing.

> **Term — authentication**: proving who you are. Covered in module 03.

---

## Finding 2 — No row knows whose it is

The `daily_logs` table holds, in the columns this code actually reads and
writes: `id`, `date`, `food_id`, `grams`, `recipe_id`, `updated_at`.

Read that list again and ask: *whose log is this?* There is no answer. The
information was never recorded. Asha's 2 eggs and Bimal's litre of water
become two rows that are indistinguishable in origin.

This is the foundational finding, and everything else follows from it. You
cannot filter by something you did not store. You cannot show a person their
own data if the data does not know who they are.

Same for `quick_picks` (migration 005) and, once you want per-person meals,
`recipes`.

Now look at `db/queries.py:56`:

```python
def get_logs_for_date(day):
    """Full rows for one day, including id and meal name, for edit/delete."""
    return supabase.table("daily_logs") \
        .select("id, date, grams, food_id, recipe_id, foods(*), recipes(name)") \
        .eq("date", day.isoformat()) \
        .execute()
```

Read it as English: *"give me every log row whose date is this day."* Every.
Not "every one of mine".

Here is the part worth sitting with. **That query is not wrong.** It is
exactly right, as long as one thing is true: there is only one person in the
database. The code is correct because of an assumption that appears nowhere in
the code.

> **Term — invariant**: a statement that is always true about your system,
> which your code depends on. Here: *"every row in `daily_logs` belongs to
> the same one person."*

Invariants are the most dangerous things in software, because:

- They are usually **unwritten**. Nobody declared this one. It is in the
  author's head, and in a README sentence about the app being single-user.
- Code that depends on an invariant **looks completely normal**. There is no
  missing line in `get_logs_for_date` to point at. The bug is the absence of a
  concept.
- When an invariant breaks, **every single place that relied on it breaks at
  once**. Not one bug. Twelve, and that is just this small app.

So the real diagnosis is not "it lacks a user column". It is: *this app is
built on an invariant that multi-user violates, and that invariant is load-
bearing in the data model, every query, the cache, and the config file.*

Learning to ask "what is this code assuming that nobody wrote down?" is, in my
opinion, the single highest-value habit in software engineering. It is the
skill underneath debugging, code review, and architecture all three.

**Every function in `db/queries.py` has this property.** Go and read them.
There are 18, and not one takes a person as an argument.

---

## Finding 3 — One connection, one identity

`db/connection.py`, the whole file:

```python
from supabase import create_client
from config.settings import SUPABASE_URL, SUPABASE_KEY

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
```

Line 5 creates **one** client object, with **one** key, at module level. Every
query in the app goes through it. This matters in two ways.

**First: the app authenticates to the database as the app, not as the user.**

The chain of trust today looks like this:

```
Asha's phone ──(no identity at all)──> Streamlit process ──(the app's key)──> Postgres
Bimal's phone ──(no identity at all)──┘
```

Postgres sees one client holding one key. It cannot distinguish Asha's request
from Bimal's, because by the time the request reaches it, both have become
"the app". Any filtering by person would have to happen in Python, before this
point — which brings you right back to Finding 2.

What you want instead, eventually:

```
Asha's phone ──(Asha's token)──> process ──(Asha's token)──> Postgres: "this is Asha"
Bimal's phone ──(Bimal's token)──> process ──(Bimal's token)──> Postgres: "this is Bimal"
```

The user's identity has to *travel all the way down*, not stop at the Python
layer. Module 03 covers the mechanism, module 09 covers what the database then
does with it.

**Second: `supabase` is a module-level global.** Python runs a module's body
once per process, the first time it is imported. So this line executes once,
ever, for the whole server — not once per visitor. Which means Asha and Bimal
*share this object*. That is fine today, since it holds no per-person state.
It stops being fine the moment it needs to carry a per-user token. Hold that
thought: module 02 is entirely about it.

---

## Finding 4 — The database has no opinion

Postgres can enforce "you may only see your own rows" itself, below your
application, using a feature called **Row Level Security** (RLS). A policy is a
rule attached to a table that the database consults on every single query.

> **Term — Row Level Security (RLS)**: per-row access rules enforced by
> Postgres itself. Even a query with no `WHERE` clause only returns rows the
> policy permits.

Open `db/migrations/010_foods_write_policy.sql`:

```sql
alter table foods enable row level security;

create policy "foods are readable"
    on foods for select
    using (true);
```

`using (true)` means *"this row is visible — to everybody, always."* RLS is
switched on, and then told to permit everything. Same for the insert and update
policies below it.

And `db/migrations/005_quick_picks.sql`, last line:

```sql
alter table quick_picks disable row level security;
```

Turned off entirely.

The migration 010 comment is admirably honest about why:

> These policies are open, like the rest of this single-user app. The key
> lives server-side in Streamlit and never reaches the browser; if it ever
> leaks, revoke it in Supabase and these policies become moot.

That reasoning is sound *for one user*. Read what it is actually relying on,
though: the security model is "the key is secret, and there is only one person
anyway." Neither half survives multi-user. In a multi-user Supabase app the
anon key is typically *not* a secret — it is designed to sit in browsers — and
RLS is the thing that makes that safe. Switch to many users and these policies
go from harmless to being the only thing between Asha and Bimal's diary.

There is a second, quieter problem here. The policies for `daily_logs` are not
in this repo at all. Migration 010's comment mentions "daily_logs has write
policies" — those were clicked into the Supabase dashboard. Neither is the
`create table` for `foods` or `daily_logs`; `db/supabase_setup.sql` starts with
`alter table foods add column`, assuming the table already exists.

> **Term — infrastructure as code**: keeping the definition of your
> infrastructure (schema, policies, config) in version-controlled files rather
> than in a web console. Without it you cannot answer "what does production
> look like?" from the repo, cannot review a security change in a diff, and
> cannot rebuild from scratch.

Right now you could not recreate this database from this repo. Module 07.

---

## Finding 5 — The caches are shared, and this is the subtle one

This is the finding I most want you to understand, because it is the one that
survives a careless fix. Picture a developer who adds a `user_id` column, adds
`user_id` to every query in `db/queries.py`, adds a login — and ships.
Data still leaks. Here is why.

`services/cache.py:23-25`:

```python
@st.cache_data(ttl=TTL, show_spinner=False)
def logs_for_date(day):
    return list_logs_for_date(day)
```

`@st.cache_data` **memoises**: it remembers the result for a given set of
arguments and returns it again instead of re-running the function.

> **Term — memoisation**: caching a function's return value keyed by its
> arguments, so repeat calls with the same arguments skip the work.

The key question for any cache: **what is the key?** Here it is derived from
the function and its arguments — so, effectively, `("logs_for_date", day)`.

And critically: `st.cache_data` is stored **per process, not per session**. It
is shared by everyone connected to that server.

Walk it through:

1. Asha opens the app. `logs_for_date(2026-11-11)` runs, hits Postgres,
   returns Asha's rows. They are stored under the key `(logs_for_date,
   2026-11-11)`.
2. Bimal opens the app, same day. `logs_for_date(2026-11-11)` is called with
   the *identical argument*. Cache hit. **No query is sent.**
3. Bimal's screen renders Asha's eggs.

Now notice: in step 2, it does not matter in the slightest what
`list_logs_for_date` would have done. It was never called. The hypothetical
`user_id` filter you so carefully added is in a function the cache skipped.

The lesson generalises, and it is worth memorising:

> **A cache key must include every input the result depends on — including the
> inputs that are not function parameters.**

Identity is an input to `logs_for_date`. It is just an *invisible* one today,
because the invariant from Finding 2 makes it a constant. Make it a variable
and the function signature is now a lie: it claims the result depends only on
`day`, and it does not.

All seven cached functions in that file have this property. `foods()` and
`recipes()` take no arguments at all — one shared answer for the whole world.

Module 10 is this finding in full. For now, hold the shape: **adding
multi-user support to a cached application means auditing the cache, and
nothing about the cache will raise an error to remind you.**

---

## Finding 6 — Goals are a file, not data

`analytics/targets.py:27-29`:

```python
@lru_cache(maxsize=1)
def load_daily_targets():
    data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
```

`config/daily_targets.json` says 2200 kcal, 180 g protein, 4 L water. Those
are *your* numbers. A 55 kg person who does not lift has different ones.

Two distinct problems:

**It is a file in the repo.** To change a goal you edit a file, commit, and
redeploy the application. A user cannot. Configuration that belongs to a
*person* is not configuration — it is **data**, and data belongs in the
database. Config files are for things that belong to the *deployment*: which
database to connect to, which port to listen on.

**`maxsize=1`.** `lru_cache` keeps the N most recent results; `maxsize=1`
keeps exactly one. It is a perfect, accidental statement of the invariant:
*there is one set of targets, so one slot suffices.* It is also process-global,
exactly like Finding 5 — so even if the function took a `user_id`, a cache of
size 1 would thrash between two users, and worse, it never expires. A target
changed in the database would never be seen again until the process restarted.

And `ui/theme.py` and `ui/weekly_chart.py` both import `load_daily_targets`
directly, so the goal line on your charts comes from the same single source.

Module 12.

---

## Finding 7 — Food names are globally unique

`db/supabase_setup.sql:82`:

```sql
alter table foods add constraint foods_name_key unique (name);
```

One row may be called `milk`. Ever. Across the whole table.

Combine that with `services/foods.py`:

```python
def save_food(food_dict):
    return upsert_food(food_dict)   # upsert on_conflict="name"
```

> **Term — upsert**: insert the row, or update the existing one if it collides
> with a unique constraint. "Update or insert."

So: Asha imports `milk` with the numbers from her carton. Bimal imports `milk`
from his. Bimal's import **silently overwrites Asha's**, and every log Asha
has ever made against that food now reports Bimal's calories — retroactively,
for all of history, because nutrition is computed at read time from the
current `foods` row (`analytics/totals.py:scale`).

No error. No warning. Asha's past is quietly rewritten.

This is a **unique constraint as a business rule**. Someone decided "food
names are unique", and that was true and useful in a one-person world — in
fact `add_food.py` leans on it deliberately, documenting re-import as the way
to correct a food's numbers. In a many-person world the rule has to become
something else, and *which* something else is a real design decision:

- `unique (user_id, name)` — everyone has a private food list. Simple,
  isolated, and now the database holds 400 slightly different rows for "milk".
- One shared global catalog nobody can overwrite, plus private additions.
  Better data, much more design work (who may edit a shared food? what
  happens to my logs if someone corrects it?).
- A shared catalog with per-user overrides layered on top. Most powerful,
  most complex.

That is module 05, and it is the most consequential choice in the whole
migration. Notice that the question is not technical. It is *"what is this
app?"* — a private diary, or a shared nutrition database? You cannot answer it
by reading code.

---

## Finding 8 — Only one person may ever pick a given food

`db/migrations/005_quick_picks.sql`:

```sql
-- a thing can only be picked once
create unique index if not exists quick_picks_food_key
    on quick_picks (food_id) where food_id is not null;
```

Asha adds eggs to her quick-log grid. Bimal tries to add eggs. The insert
violates the unique index and fails.

Note the comment: *"a thing can only be picked once."* Perfectly sensible
sentence. It silently means "once per database", which equals "once per
person" only while the invariant holds.

This one does not leak data. It just makes the app unusable for the second
person, with an error message about a database index.

---

## Finding 9 — The second person to log an egg gets an error

`db/supabase_setup.sql:652`:

```sql
create unique index if not exists daily_logs_date_food_recipe_key
    on daily_logs (date, food_id, recipe_id) nulls not distinct;
```

One row per `(date, food, meal)` combination. In the whole table.

Asha logs eggs on 11 November: a row exists. Bimal logs eggs on 11 November:
`services/logs.py:28` calls `get_log(date, food_id, recipe_id)`, which finds
**Asha's row**, and `update_log` at line 34 adds Bimal's grams to it.

So Bimal does not get an error — he gets something worse. His eggs are added
to Asha's row. Both of them now see a combined total. Each believes they ate
more than they did. Neither can tell why.

And if the app had instead tried to insert, Postgres would have rejected it
outright.

This is a good example of how an invariant violation does not fail cleanly. It
produces *plausible wrong answers*. Asha sees 4 eggs and thinks she miscounted.

The comment above the index is also a nice artefact to read:

> add_log() accumulates grams for a repeat (date, food, recipe) triple. This
> index enforces that at the DB level.

The application behaviour and the database constraint were deliberately
matched. That is good engineering — two layers agreeing. They are also both
wrong together the instant there are two users, which is the point of this
whole module: **consistency is not correctness.**

---

## Finding 10 — The write is a race waiting to happen

`services/logs.py:28-34`:

```python
existing = get_log(date, food["id"], recipe_id)

if existing:
    new_grams = (
        existing["grams"] + grams_value if accumulate else grams_value
    )
    return update_log(existing["id"], new_grams)
```

Three steps: **read** the row, **compute** in Python, **write** it back. This
is a **read-modify-write**, and it is only safe if nothing else writes that row
in between.

Two taps arriving at nearly the same moment:

| time | request A | request B | row value |
|------|-----------|-----------|-----------|
| t1 | reads grams = 100 | | 100 |
| t2 | | reads grams = 100 | 100 |
| t3 | writes 100 + 50 = 150 | | 150 |
| t4 | | writes 100 + 50 = 150 | **150** |

Two 50 g logs, 50 g recorded. This is a **lost update**.

> **Term — race condition**: a bug whose occurrence depends on the relative
> timing of concurrent operations. **Lost update**: a specific race where one
> writer's change is overwritten by another who read stale data.

With one person on one phone this is nearly unreachable — you would have to
double-tap faster than a round trip to Supabase, and Streamlit's rerun model
serialises your taps anyway. With many users it gets easier (two devices, one
account; a retried request on flaky mobile data). It is still not the most
urgent of the twelve. I am showing it to you now because it illustrates a
category: **bugs that are invisible at one scale and routine at another.**
Those are the ones that reach production, because your testing happens at the
small scale.

The fix is not a lock. It is to stop doing arithmetic in Python and let the
database do it in one atomic statement. Module 11.

---

## Finding 11 — The suggestion engine shares one budget

`db/queries.py:43`:

```python
def get_recent_logs(since_date, limit=2000):
```

2000 rows, 60 days back (`services/suggestions.py:23`), used to rank the
quick-log grid by how often you eat things.

For one person that limit is generous — comfortably more than 60 days of
logging. For 50 people it is about 40 rows each, and the `order("date",
desc=True)` means those 2000 rows are the most recent *globally*. A user who
has not logged in a week would have none of their history in the window, and
their grid would rank arbitrarily.

No error, no leak, just a feature that quietly degrades. Worth noting because
it is a different *kind* of finding from the others: not a correctness bug but
a **shared resource** problem. Multi-user systems are full of them — a 2000-row
budget, a rate limit, a connection pool, a background worker queue. Anything
sized for one user has to be re-sized or re-scoped per user.

The docstring, incidentally, already shows the right instinct:

> Date-bounded on purpose: this powers a screen that renders on every
> interaction, so it must not grow with total history.

It bounds by date so it does not grow with *time*. It does not bound by user,
so it still grows with *people*.

---

## Finding 12 — Not everything should become per-user

I want to end on this one so you do not walk away with the wrong rule.

The naive conclusion from findings 1–11 is "add `user_id` to every table". That
would be a mistake.

Look at what is actually in `foods`: `calories_per_100g` for an egg,
`vitamin_b12_mcg_per_100g` for milk, the amino acid profile of almonds. These
are **facts about the world**. They are not Asha's or Bimal's. The protein
content of an egg does not vary by who is eating it.

> **Term — reference data** (or a *catalog*): data that describes the shared
> world rather than any one user. Usually written by few, read by many.
> Contrast with **transactional data** — records of what a specific user did,
> like a log entry.

`daily_logs` and `quick_picks` are transactional: they are records of what a
person did and chose. They must become per-user.

`foods` is reference data. Making it per-user would mean every new signup gets
a blank database and has to re-enter the calories of an egg — worse for them,
and 10,000 redundant rows for you.

So the real work in Part II is **classification**, not a blanket rule. For each
table: is this about a person, or about the world? And for the genuinely
ambiguous ones — a user-imported food, a user's custom recipe — you have to
decide, and the decision has consequences you will live with for years.

That is why module 05 exists and why I will not give you a schema before it.
Giving you the answer would skip the only part that is actually hard.

---

## Summary table

| # | Finding | Location | Consequence with 2 users |
|---|---------|----------|--------------------------|
| 1 | No authentication | `app.py` | Anyone with the URL is in |
| 2 | No owner column | `daily_logs`, `quick_picks` | Cannot filter; cannot attribute |
| 3 | One DB client, app identity | `db/connection.py:5` | DB cannot tell users apart |
| 4 | RLS open / off | migrations 010, 005 | DB enforces nothing |
| 5 | Process-global caches | `services/cache.py:23-54` | **Leaks even after you fix the queries** |
| 6 | Targets in a file | `analytics/targets.py:27` | One set of goals for everyone |
| 7 | `unique (foods.name)` + upsert | setup:82 | Users silently overwrite each other's food data |
| 8 | `unique (quick_picks.food_id)` | migration 005 | Second user cannot pick the same food |
| 9 | `unique (date, food_id, recipe_id)` | setup:652 | Users' entries merge into one row |
| 10 | Read-modify-write | `services/logs.py:28-34` | Lost updates under concurrency |
| 11 | Global 2000-row budget | `db/queries.py:43` | Suggestions degrade as users grow |
| 12 | `foods` is reference data | — | *Not* a bug — a design decision |

Of the twelve: two are missing features (1, 2), five are forgotten filters
(3, 4, 5, 6, 11), three are constraints encoding a dead assumption (7, 8, 9),
one is a latent concurrency bug (10), and one is a question only you can
answer (12).

---

## Exercises

Do these in the editor. Answers are in the repo, not in your memory.

1. **Count the blast radius.** Open `db/queries.py`. How many functions would
   need a person-filter added? For each, write down whether it filters reads,
   writes, or both. (There are 18 functions. Not all of them need it — work
   out which, and why.)

2. **Find the third unique constraint I did not mention.** Search
   `db/supabase_setup.sql` for `unique`. One of them is genuinely fine in a
   multi-user world. Which, and why is it different from findings 7, 8 and 9?

3. **Trace a leak by hand.** Starting at `ui/dashboard.py:render_log_section`,
   write out the call chain down to the Supabase request for loading a day's
   rows. Mark the exact point where Bimal's request would stop and return
   Asha's data. (Hint: it is above `db/`.)

4. **Find the invariant in `services/picks.py`.** Read the module docstring. It
   explains why there is no `sort_order` to maintain. What does that reasoning
   assume? Does it still hold with many users?

5. **Spot the one that is not a bug.** `ui/quick_log.py:51` calls
   `load_suggestions(date.today(), limit)` — note: `date.today()`, not
   `selected_date`, even though the function is about `selected_date`. Work out
   whether that is a bug or deliberate, and what it has to do with caching.
   (This one is subtle and it is *not* a multi-user issue. I want to see if you
   can tell the difference.)

---

## Check your understanding

Answer in a sentence each, out loud.

1. What is an invariant, and why is code that depends on one hard to review?
2. Why would adding `user_id` to every query in `db/queries.py` *not* be
   enough to stop data leaking between users?
3. What is the difference between reference data and transactional data, and
   which tables here are which?
4. Finding 9 says Bimal's eggs get added to Asha's row. Why is that worse than
   an error message?
5. The migration 010 comment argues the open policies are safe. Restate its
   argument in your own words, then say precisely which part of it multi-user
   breaks.

---

Next: **[02 — Where state lives](02-where-state-lives.md)**, which explains
*why* findings 3, 5 and 6 all exist, and gives you the rule that would have
prevented them.
