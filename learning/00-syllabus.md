# From single-user to multi-user: a course built on this repo

You asked how to turn this app into something many people can use, and to be
taught the engineering underneath rather than handed a patch. That is the right
instinct. "Multi-user" is not a feature you bolt on. It is a *property* of a
system, and it has to be true in six independent places at the same time. Miss
one and you do not get a half-working app — you get an app that silently shows
one person another person's food diary.

Every lesson here uses this repo. No invented examples. When a lesson says a
line is wrong, you can open the file and look at it.

**Nothing in this course changes the app.** These are notes. The code stays as
it is until you decide otherwise.

---

## The six places

Write these down. The rest of the course is just these six, in detail.

| # | Place | The question it answers | Where it lives here |
|---|-------|------------------------|---------------------|
| 1 | **The door** | Who are you? | Nowhere. There is no login. |
| 2 | **The data model** | Whose row is this? | Nowhere. No table has an owner column. |
| 3 | **Every query** | Show me only *their* rows. | `db/queries.py` — not one query filters by person. |
| 4 | **The database** | Refuse the wrong rows even if the query forgot. | Policies exist but say `using (true)` — "yes, to everyone". |
| 5 | **Every cache** | Don't hand B a result computed for A. | `services/cache.py` — caches are shared by every visitor. |
| 6 | **Configuration** | Whose goals are 180 g of protein? | `config/daily_targets.json` — one file, one person. |

A useful way to hold it: **1 and 2 are things you add. 3, 4, 5 and 6 are things
you must not forget.** The forgettable ones are where real applications leak.

---

## How to study this

Each module is one file. They build on each other, so read in order.

For each module:

1. **Read it once** without opening the editor. Get the shape.
2. **Read it again with the repo open.** Every file:line reference is real.
   Go look. Reading about `services/cache.py:24` teaches you much less than
   looking at `services/cache.py:24` while reading about it.
3. **Do the exercises.** They are all "open this file and answer a question
   about it", not "write code". You are building a diagnostic eye, which is
   the skill that makes the code obvious later.
4. **Answer the check questions out loud.** If you cannot explain it in a
   sentence, you have not got it yet. Come back and ask me.

Terms you need are introduced in **bold** the first time, with a definition
right there. There is no separate glossary to flip to.

---

## Syllabus

### Part I — Diagnosis: understanding what you have

- **[01 — Find the user](01-find-the-user.md)**
  Twelve concrete reasons this app cannot serve two people, each one a line
  you can open. Two of them would not leak data — they would crash. Introduces
  the single most important idea in the course: the **invariant**, an
  assumption your code depends on that is written down nowhere.

- **[02 — Where state lives](02-where-state-lives.md)**
  Process, session, run, database. Four lifetimes, and the rule that decides
  which one a thing belongs in. This module explains *why* half the findings in
  module 01 exist: Streamlit's execution model makes it very easy to put
  per-person data somewhere shared without noticing. Contains the subtlest leak
  in the app.

- **[03 — Identity: authentication vs authorization](03-identity-and-auth.md)**
  Who are you, what may you do, and whose row is this — three different
  questions beginners merge into one. Password hashing, sessions vs tokens, what
  a JWT actually is, and the exact mechanism by which a person's identity
  travels from their browser all the way into a SQL `WHERE` clause.

### Part II — Design: shaping the data

- **04 — Multi-tenancy patterns**
  Shared schema with a tenant column, schema-per-tenant, database-per-tenant.
  Why almost everyone should pick the first, what the other two buy, and how
  the choice is nearly irreversible.

- **05 — Whose row is it?**
  A table-by-table classification of this app. Not everything becomes
  per-user: `foods` is a *shared catalog* and should probably stay one. That
  distinction — private data vs shared reference data vs user-contributed
  shared data — is the central design decision, and getting it wrong is
  expensive.

- **06 — Keys, constraints and uniqueness**
  `foods.name` is globally unique. `quick_picks.food_id` is globally unique.
  `(date, food_id, recipe_id)` on `daily_logs` is globally unique. All three
  are correct for one person and actively broken for two. How a unique
  constraint is a business rule written in SQL, and what happens to those rules
  when the world gains a second inhabitant.

- **07 — Migrations**
  How to change a schema that already holds data you cannot lose. Why
  migrations are numbered and forward-only, what a backfill is, and the
  expand/contract pattern that lets you add a `NOT NULL` column to a live
  table without downtime. Also: why `foods` and `daily_logs` are not in
  `db/supabase_setup.sql` at all, and why that is a problem.

### Part III — Enforcement: making it actually hold

- **08 — Defense in depth and the missing `WHERE`**
  The most common serious vulnerability in web applications is forgetting one
  filter in one query. It has a name (IDOR / broken object-level
  authorization). Why "just be careful" is not a strategy, and why you enforce
  ownership in two layers that do not trust each other.

- **09 — Row Level Security**
  Postgres policies in depth: `using` vs `with check`, `auth.uid()`, how the
  user's token reaches the policy, the index you must add or your app gets
  slow, and how to test a policy. Rewrites migration 010 as it would have to
  look.

- **10 — Caching with identity**
  Why `@st.cache_data` is a data leak the moment there are two users, how to
  reason about cache keys, the difference between `cache_data` and
  `cache_resource`, and why "invalidate everything on write" stops being
  acceptable when the cache is shared.

### Part IV — Correctness, scale, operations

- **11 — Concurrency**
  `services/logs.py:28-34` reads a row, adds to it, writes it back. With one
  person on one phone that is fine forever. Races, lost updates, atomicity,
  transactions, idempotency, optimistic locking — and why the fix is to let
  the database do the arithmetic.

- **12 — Per-user configuration**
  Moving `config/daily_targets.json` into the database. File-based config vs
  data, the defaults-plus-overrides pattern, and why `@lru_cache(maxsize=1)`
  at `analytics/targets.py:27` is a one-line summary of the whole problem.

- **13 — Does Streamlit scale?**
  One Python process, many sessions, a global interpreter lock, and blocking
  I/O on every rerun. An honest account of where this architecture stops
  working, what you would measure first, and what the next architecture looks
  like if you ever need it.

- **14 — Operating a system with real users**
  Logging, error tracking, audit trails, backups you have actually restored
  from. Then the duties: this app stores health data about named people. Data
  export, deletion, retention, and what you owe someone who asks you to forget
  them.

- **15 — The plan**
  A sequenced, reversible migration from this app to a multi-user one. Each
  step small enough to deploy on its own, each with a way back. By this point
  you will be able to write most of it yourself, which is the point.

---

## What I am optimising for

Not speed. You said you want to learn properly, so these notes explain *why*
a thing is the way it is, including the trade-offs where there is no single
right answer. Where I have an opinion I will say so and say it is an opinion.

Where something in this repo is done well, I will say that too. A few things
here are better than they need to be — the nutrient registry in
`db/nutrients.py`, meals-as-data in migration 003, the comment at the top of
`.streamlit/config.toml` explaining what it deliberately does *not* do. Good
instincts are worth noticing in your own work, not just mistakes.

Start with [01 — Find the user](01-find-the-user.md).
