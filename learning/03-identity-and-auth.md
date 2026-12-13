# 03 — Identity: authentication vs authorization

> Prerequisite: [02 — Where state lives](02-where-state-lives.md)
> Goal: understand the three distinct questions about identity, how proof of
> identity is built and transported, and the exact path by which "I am Asha"
> becomes `where user_id = 'asha-uuid'` inside Postgres.

---

## 1. Three questions, not one

Beginners say "auth" and mean one thing. It is three, and almost every
identity bug is a confusion between them.

**Authentication — *who are you?***
Establishing, with evidence, that the person making this request is a
particular known person. Done once per session. Abbreviated **authn**.

**Authorization — *what are you allowed to do?***
Given a known identity, deciding whether this particular action on this
particular thing is permitted. Done on *every* request, for *every* object.
Abbreviated **authz**.

**Attribution / ownership — *whose thing is this?***
A property of stored data: this row belongs to that person. Not a check at
all — a fact you record at write time.

Separate them with an example from your app. Asha taps delete on a log entry
(`ui/entries.py:_food_controls` → `remove_log(row["id"])`):

- **authn**: is this request really from Asha? (Her token is valid.)
- **authz**: may Asha delete log #4172? (Only if she owns it.)
- **attribution**: who owns log #4172? (`daily_logs.user_id` — a column that
  does not exist yet.)

Notice the dependency chain: **authz needs attribution, and attribution is
useless without authn.** You cannot check ownership of a row that does not
record an owner, and you cannot trust an owner check if anyone can claim to be
anyone.

This is why module 01 insisted that adding a login screen first would
accomplish nothing. Authn without attribution gives you a system that knows
who you are and still shows you everyone's data.

Right now this app has **none of the three**. `remove_log(row["id"])` deletes
whatever id it is given.

---

## 2. Authentication: how proof works

Identity is proved with **factors** — things you know, have, or are:

| Factor | Examples |
|---|---|
| something you **know** | password, PIN |
| something you **have** | phone receiving an OTP, hardware key, email inbox |
| something you **are** | fingerprint, face |

**Multi-factor authentication (MFA)** means requiring two from *different*
categories. Password + SMS code is two factors. Password + security question is
one factor twice, which is why security questions are near-worthless.

For your app, realistically, one of:

- **Email + password** — familiar, and the most work to do safely.
- **Magic link** — you enter an email, get a one-time link, click it. No
  passwords to store at all. Proves control of an inbox.
- **OAuth / "Sign in with Google"** — you delegate authn entirely to Google.
  They prove identity, you receive an assertion. Least work, no credentials in
  your database, dependency on a third party.

My opinion, for a personal health app with a handful of users: magic link or
Google. Passwords are the option with the most ways to get it wrong and the
least benefit to the user.

### Passwords, if you ever do store them

Even if you never implement this, you must understand it, because it is the
clearest example of a security principle you will meet everywhere.

**Never store a password.** Store a **hash** of it.

> **Term — hash function**: a one-way function. Easy to compute `h(x)` from
> `x`, infeasible to recover `x` from `h(x)`. Same input always gives the same
> output.

At signup you store `h(password)`. At login you compute `h(attempt)` and
compare. You never need the original, so you never keep it — and a stolen
database does not hand an attacker working passwords.

Three refinements, each fixing a specific attack:

**Use a salt.** A **salt** is a random value, unique per user, stored
alongside the hash, mixed in before hashing. Without it, identical passwords
produce identical hashes, so an attacker can (a) see that two users share a
password and (b) precompute hashes of common passwords once and look up the
whole table at a glance — a **rainbow table**. A per-user salt means the
attacker must attack each user separately.

**Use a slow hash.** This is the counterintuitive one. SHA-256 is designed to
be *fast*, which is exactly wrong here: fast means an attacker with a GPU can
try billions of guesses per second. Password hashing wants a function that is
deliberately expensive — **bcrypt**, **scrypt** or **Argon2** — tuned so one
hash takes ~100 ms. Nobody notices 100 ms at login; it cuts an offline
guessing attack by a factor of millions. Argon2 additionally burns *memory*,
which blunts GPUs specifically.

> The general principle, worth extracting: **in security, think about the
> attacker's cost, not just your own correctness.** A fast correct answer can
> be a vulnerability.

**Compare in constant time.** A naive string comparison returns early on the
first differing byte, so it takes slightly longer the more of the prefix is
right. Measured over many attempts, that leaks the answer. This is a **timing
side-channel**, and you avoid it with a constant-time comparison function. The
real libraries do this for you.

Also: never *encrypt* passwords. Encryption is reversible by design, so it just
moves the problem to protecting the key.

### Why you should not build this yourself

The hashing is the easy part, and it is already five non-obvious details.
The full surface of a real password system:

- email verification, so people cannot register addresses they do not own
- password reset — single-use, short-lived, invalidated on use, and it must
  not reveal whether an address is registered
- rate limiting and lockout, without letting an attacker lock out a victim
- session invalidation on password change (every other device logs out)
- breached-password checks
- MFA enrolment and recovery codes
- not leaking account existence anywhere, including through response timing

Every item is a known CVE class. Use **Supabase Auth** (already in your
stack), or Auth0 / Clerk, or a vetted framework library. Writing your own is a
good *learning exercise* and a bad *production decision* — and knowing the
difference between those two is itself part of the craft.

---

## 3. Transporting identity: HTTP is stateless

Here is the problem that produces every design decision in this section.

> **Term — stateless protocol**: each request is independent; the server
> remembers nothing about previous requests from the same client.

HTTP is stateless. Asha logs in, proving she is Asha. She then taps a button,
which is a **new, unrelated HTTP request** that the server has no inherent way
to connect to the login. If you did nothing, she would have to log in on every
tap.

So after authn you must issue her something her browser sends back on every
subsequent request. There are two families of answer, and the difference is one
of the genuinely important architectural trade-offs in web development.

### Option A — Server-side session with an opaque cookie

1. After login, the server generates a long random **session id** and stores
   `session_id → user_id` in its own storage (database, Redis).
2. It sends the id to the browser as a **cookie**.
3. The browser sends the cookie on every request automatically.
4. The server looks the id up to learn who it is.

The id is **opaque** — a meaningless random string. It carries no information;
it is a pointer into server state.

Trade-offs: easy to revoke (delete the row and they are logged out instantly),
but requires a storage lookup on every request, and that storage is shared
state that must be reachable from every replica.

### Option B — Self-contained signed token

1. After login, the server builds a small document — "user = asha-uuid,
   expires = 14:32" — and **signs** it with a secret key.
2. It sends the whole document to the browser.
3. The browser sends it back on every request.
4. The server **verifies the signature** and reads the user id straight out of
   the document. No storage lookup.

> **Term — digital signature**: a value computed from a message plus a secret,
> such that anyone with the key can confirm the message has not been altered.
> Not encryption — it hides nothing, it proves *integrity and origin*.

The signature is what makes this safe. The browser holds a document saying
"user = asha-uuid" and could try editing it to `bimal-uuid`, but it cannot
produce a valid signature without the server's key, so the server rejects it.

Trade-offs: no lookup, scales horizontally beautifully — and **revocation is
hard**. The token is valid until it expires, by construction. You cannot
un-issue it. The standard mitigation: make the token short-lived (an hour) and
pair it with a long-lived **refresh token** that is checked against server
storage when exchanged for a new access token. That buys back revocation at an
hour's granularity, which is the usual compromise.

Supabase uses Option B, so that is the one to understand properly.

---

## 4. What a JWT actually is

**JWT** = JSON Web Token. You will meet it constantly, and it is widely
half-understood.

A JWT is three base64url-encoded chunks joined by dots:

```
eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJhc2hhLXV1aWQiLCJleHAiOjE3NjMwMDAwMDB9.dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk
└───────── header ──────────┘ └──────────── payload ─────────────┘ └──────── signature ────────┘
```

**Header** — the algorithm: `{"alg": "HS256", "typ": "JWT"}`

**Payload** — the **claims**, i.e. the statements being made:

```json
{
  "sub": "asha-uuid",
  "email": "asha@example.com",
  "role": "authenticated",
  "exp": 1763000000,
  "iat": 1762996400
}
```

Standard claim names worth knowing: `sub` (**subject** — *the user id*, and
the one that matters most to you), `exp` (expiry, as a Unix timestamp), `iat`
(issued at), `iss` (issuer), `aud` (audience).

**Signature** — HMAC or RSA over `header.payload` using the server's key.

Now the three things people get wrong:

**A JWT is not encrypted.** It is *encoded*, which is not the same thing at
all. base64 is reversible by anybody — paste a token into jwt.io and read it.
So never put anything secret in a JWT payload. It is a signed postcard, not a
sealed envelope.

**The signature is the entire security mechanism.** The payload is attacker-
controlled data until you have verified the signature. Verify first, then
read. A library that decodes without verifying (`jwt.decode(..., verify=False)`)
is a loaded gun.

**`exp` only matters if you check it.** Expiry is a claim inside the document,
not a property enforced by physics. Verification must include "is `exp` in the
past?" Real libraries do; hand-rolled checks forget.

---

## 5. The bridge: from browser to `WHERE` clause

This is the section that ties module 03 back to module 01. The question is:
**how does "I am Asha" reach the database?**

Here is the chain in a Supabase app, which is the one you would build.

**Step 1 — Supabase Auth stores users.** There is a built-in schema, `auth`,
with a table `auth.users`. Each user gets a **UUID** primary key.

> **Term — UUID**: a 128-bit identifier, written like
> `3f2a9c1e-4b7d-4e8a-9f12-6c5d8e0a1b23`. Effectively unguessable and
> generatable without coordinating with anyone. Preferred over sequential
> integers for user ids, because `/user/4` tells an attacker there is a user 3,
> and roughly how many users you have.

That UUID is the thing your `user_id` columns will reference.

**Step 2 — Signing in returns tokens.** Asha signs in; Supabase returns an
**access token** (a JWT whose `sub` is her UUID, valid ~1 hour) and a
**refresh token** (long-lived, exchangeable for a new access token).

**Step 3 — The token rides along on every request.** The Supabase client
attaches it as an HTTP header:

```
Authorization: Bearer eyJhbGciOi...
```

> **Term — bearer token**: a credential where mere possession grants access —
> no further proof needed. Hence: treat it like a password, send it only over
> HTTPS, never log it, never put it in a URL.

**Step 4 — PostgREST verifies and translates.** Supabase's API layer
(PostgREST) verifies the signature, then opens a database transaction that sets
Postgres session variables carrying the claims, and switches the role to
`authenticated`.

**Step 5 — `auth.uid()` makes it visible to SQL.** Supabase provides a function
that reads the `sub` claim out of that request context:

```sql
select auth.uid();   -- 'asha-uuid' during Asha's request
```

**This is the bridge.** A cryptographically verified fact about a human being
is now a value usable in SQL — meaning it is usable in a `WHERE` clause, a
`DEFAULT`, a `CHECK`, and most importantly in an RLS policy:

```sql
create policy "own logs only"
    on daily_logs for select
    using (user_id = auth.uid());
```

Read that policy as English: *"a row of `daily_logs` is visible to you only if
its `user_id` equals the id of the verified user making this request."*

And now re-read `db/queries.py:56`:

```python
.select("...").eq("date", day.isoformat())
```

With that policy in place, this query — **unchanged, with no user filter in
the Python at all** — returns only Asha's rows for Asha and only Bimal's for
Bimal. The database applies the filter. The invariant from module 01 stops
being an unwritten assumption in someone's head and becomes a rule enforced by
Postgres on every query, including the ones you have not written yet.

That is the single most important idea in this course. Sit with it. Module 09
builds it out properly; module 08 explains why you should *also* filter in the
application despite not strictly needing to.

---

## 6. The key hierarchy, and why your app is currently safe-ish

`config/settings.py` reads `SUPABASE_KEY`. Supabase issues more than one kind,
and the difference is important.

**Anon / publishable key** (`sb_publishable_...`, which is what your `.env`
holds, per the README). Designed to be *public* — shipped in browser
JavaScript, visible in devtools. It identifies the *project*, not a person. On
its own it grants the `anon` role. **It is safe to publish only because RLS is
expected to be doing the real work.** When a user's JWT accompanies it, the
request runs as `authenticated` and `auth.uid()` is populated.

**Service role key**. Bypasses RLS entirely. Full read/write on everything.
Server-side only, never in a browser, never in a repo, never in a client
bundle. For admin jobs and trusted backends.

So here is the honest security assessment of your app today, and it is worth
stating plainly:

- You hold a publishable key, which is **designed to be public**.
- It is kept server-side (`.env` gitignored, or `st.secrets`). Good hygiene,
  but it is protecting a key whose threat model does not assume secrecy.
- RLS — the mechanism that is *supposed* to make that key safe — is set to
  `using (true)` on `foods` and **disabled** on `quick_picks`.
- Therefore the only thing actually protecting your data is that nobody knows
  the URL.

Migration 010's comment says "if it ever leaks, revoke it in Supabase and
these policies become moot." That is a reasonable fallback plan for a personal
app and I would not call it negligent at one user. But notice the shape:
*the safety comes from obscurity plus a manual response, not from a
mechanism.* With real users' health data that is not a position you want to be
in — partly because the first sign of the leak is usually someone else telling
you about it.

The good news: this is the *easiest* of the twelve findings to fix once
attribution exists, because it is a handful of SQL statements. The reason it
cannot be fixed first is that `using (user_id = auth.uid())` is unwritable
until `user_id` exists. Dependencies again: **authn → attribution → authz.**

---

## 7. Authorization models

Once you know who someone is, how do you decide what they may do? Three
models, in order of complexity. Pick the simplest that fits.

**Ownership-based.** "You may act on rows you own." The entire rule is
`user_id = auth.uid()`. This is what your app needs, and almost certainly all
it will ever need.

**RBAC — role-based access control.** Users have **roles**; roles have
permissions. "Admins may edit any food; members may edit their own." You would
want this if you ever add a curated shared food catalog with trusted editors —
which is a live possibility given finding 7.

**ABAC — attribute-based access control.** Decisions from arbitrary attributes
of user, object and context. "A coach may read a client's logs, but only for
the last 30 days, and only while the coaching relationship is active." Very
flexible, hard to reason about, hard to test. You would reach for it if this
became a coaching product.

The engineering advice, which is general: **do not build the model you might
need.** Ownership-based authz is three words of SQL and is correct for your
actual requirements. Adding roles later is a migration; starting with ABAC for
one user is a maze you build for yourself. Simplicity is reversible,
generality usually is not.

---

## 8. What this app would concretely need

Not code — the shape, so module 15's plan is readable when you get there.

1. **A gate before the app.** Something ahead of `render_dashboard()` in
   `app.py` that checks for a valid session and otherwise renders a login
   screen and stops. Streamlit executes top to bottom, so "stop" is a plain
   early `return`/`st.stop()` — the structure is easy.

2. **The user's token on their database client.** This is the painful one, and
   module 02 told you why: `db/connection.py:5` is one process-global client
   shared by everyone. A per-user token cannot live on a shared object. So the
   client has to become per-session, which means `db/connection.py`'s shape
   changes and every module that does `from db.connection import supabase`
   changes with it. **One line of module-level convenience becomes an
   app-wide refactor** — an extremely common pattern in real systems, and a
   good argument for noticing scope decisions early.

3. **`user_id` on the per-user tables**, defaulting to `auth.uid()` so it is
   recorded automatically at insert and cannot be forged by the client. (Never
   accept a `user_id` sent from the client. Derive it from the verified token,
   server-side, always.)

4. **Real RLS policies** replacing `using (true)`.

5. **Cache keys including the user id** — because, as module 01 finding 5
   showed, none of the above helps if the cache answers first.

6. **Targets as per-user rows** rather than a JSON file.

Six items, mapping exactly onto the six places in the syllabus. That is not a
coincidence; it is the whole structure of the problem.

---

## 9. Mistakes to recognise

A checklist you can audit any codebase against, mine included.

- **Trusting a client-supplied user id.** `?user_id=123` in a URL, or a
  `user_id` field in a request body, used without verification. The server must
  derive identity from the verified credential and nothing else. If you
  remember one thing from this module, make it this.
- **Checking authz in the UI only.** Hiding a delete button is not
  authorization; the endpoint is still there. Every check must be server-side.
  The UI check is cosmetic.
- **Authenticating once and never checking again.** Authn is per session;
  authz is per request, per object. "They logged in" does not mean "they may
  delete this row."
- **Long-lived access tokens.** A 30-day JWT is a 30-day unrevocable
  credential. Short access token + refresh token.
- **Tokens in `localStorage` when a cookie would do.** `localStorage` is
  readable by any JavaScript on the page, so one XSS gets your token. An
  `httpOnly` `Secure` `SameSite` cookie is not readable by JS at all. (The
  trade-off is CSRF, which cookies then need protection against — there is no
  free option, only an informed one.)
- **Secrets in the repo.** Your `.gitignore` covers `.env`, which is right.
  Once a secret is committed, rotating it is the only fix; deleting the file
  does not remove it from history.
- **"We'll add auth later."** You have just seen what later costs: twelve
  findings, a schema migration with a backfill, an app-wide refactor of the
  database client, and a cache audit. It is survivable at this size and it is
  genuinely expensive at a larger one. This is the real lesson of the module —
  not that the app was built wrong, but that *identity is load-bearing*, and
  retrofitting load-bearing structure is always more work than it looks.

---

## Exercises

1. **Decode a token.** Get any JWT (Supabase's docs have samples) and
   base64-decode the middle segment by hand — `python -c "import base64;
   print(base64.urlsafe_b64decode(seg + '=='))"`. Confirm for yourself that
   the payload is plainly readable. Then explain why that is fine, and what it
   implies about what you may put in there.

2. **Separate the three questions.** Take `ui/entries.py:_apply`, which runs
   `on_delete` → `remove_log(log_id)`. Write the authn, authz and attribution
   requirement for that one action as three separate sentences. Then say which
   of the three the current code performs. (The answer is a number from 0 to 3.)

3. **Find the forgery.** Suppose someone adds `user_id` as a normal column that
   the application sets from a value passed down from the UI. Describe, in
   steps, how Bimal reads Asha's data anyway — and then name which item in
   section 9 that is.

4. **Trace the bridge.** Write the five steps from "Asha types her password"
   to "`auth.uid()` returns her UUID inside a policy", from memory, without
   looking at section 5. Check yourself after.

5. **Argue the key.** The migration 010 comment says the open policies are
   acceptable because the key stays server-side. Write the strongest version of
   that argument, then the strongest rebuttal. Decide which you believe for (a)
   you alone using this app, (b) you and four friends, (c) 500 strangers. The
   answer may differ, and knowing *why it differs* is the point.

6. **Pick an authn method.** For this app with ~5 users, choose between
   email+password, magic link and Google OAuth. Write three bullet points of
   justification, including one thing you are giving up. There is no single
   right answer; I want to see you weigh it.

---

## Check your understanding

1. Define authentication, authorization and attribution, and state the
   dependency order between them.
2. Why is storing a password hashed with plain SHA-256 insufficient? Name both
   problems and the fix for each.
3. HTTP is stateless. State the problem that creates, and the two families of
   solution with one trade-off each.
4. Is a JWT encrypted? What stops a user editing their own token's `sub`
   claim?
5. What does `auth.uid()` return, where does the value originate, and why can
   the client not influence it?
6. Your `SUPABASE_KEY` is a publishable key designed to be public. Explain why
   that is normally safe, and why it is not currently safe in this app.
7. Why could RLS policies not have been written correctly before a `user_id`
   column existed?

---

Next: **04 — Multi-tenancy patterns**. You now know what identity is and how it
travels. The next question is how to shape the data so there is somewhere for
it to point — and that choice is close to irreversible, so it gets its own
module before anything else.

Ask me when you are ready and I will write it.
