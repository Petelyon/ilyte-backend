# LytePay Backend (MVP)

A working FastAPI backend covering the parts of the LytePay concept that
are pure software — with several production-hardening passes applied on
top of the original MVP (see "Hardening applied" below). Built and
smoke-tested end-to-end, including concurrent-safety, idempotent
retries, refresh-token rotation, rate limiting, and the background
telemetry scheduler.

## What's real vs. mocked

**Real, working logic:**
- User signup/login, hashed passwords, JWT access tokens + rotating
  refresh tokens
- Wallet ledger: deposits, P2P transfers, merchant payments, token
  purchases — every entry recorded, balances always reconcile, and
  concurrent requests can't race each other (see below)
- Meter linking, token purchase flow, auto-top-up when units drop
  below a threshold — polled automatically by a background scheduler
- Usage-based prediction ("days remaining") from stored readings
- Crowdsourced outage reports + per-area summary
- Basic merchant profiles + checkout
- Rate limiting on auth and payment endpoints

**Mocked, clearly marked, swappable later:**
- `app/services/mock_disco.py` stands in for a real DisCo / smart-meter
  API — generates a fake 20-digit token and simulates usage decay.
  Swap this module out once you have real DisCo API access.
- No BVN/NIN identity verification, no PCI-DSS-grade card handling, no
  real payment rail behind `/wallet/deposit` (it just credits the
  wallet directly, standing in for a future card/bank/USSD integration).

## Hardening applied (beyond the original MVP)

- **Alembic migrations** — schema is version-controlled
  (`migrations/versions/`), not auto-created on startup. Run
  `alembic upgrade head` before starting the app.
- **Row-locking on money movement** (`app/services/wallet_ops.py`) —
  every balance mutation (deposit, transfer, merchant payment, token
  purchase) locks the wallet row(s) first, in a fixed id-sorted order,
  so concurrent requests can't race or deadlock. (SQLite ignores the
  lock — it has no real row locking — but it takes effect under
  Postgres/MySQL, which is what production should run.)
- **Idempotency keys** (`app/services/idempotency.py`) — pass an
  `Idempotency-Key` header on `/wallet/deposit`, `/wallet/transfer`,
  `/merchants/pay`, and `/meters/{id}/purchase-token`. A retried
  request with the same key replays the original transaction instead
  of moving money twice.
- **Refresh tokens** (`app/auth.py`) — access tokens are short-lived
  (30 min); `/auth/login` also returns a refresh token, exchanged via
  `/auth/refresh` for a new pair. Refresh tokens are single-use and
  rotate on every exchange — reusing an old one is rejected, which
  makes token theft detectable. `/auth/logout` revokes a refresh token.
- **Rate limiting** (`app/rate_limit.py`) — signup/login are limited
  per-IP; money-movement endpoints are limited per-user.
- **Background scheduler** (`app/scheduler.py`) — polls every linked
  meter on a timer (default 15 min, `MITER_POLL_INTERVAL_MINUTES` env
  var) instead of relying on a client calling `/simulate-reading`
  manually. Uses the same `telemetry.poll_meter()` logic as the manual
  endpoint, so there's one code path, not two that can drift.
- **Structured logging + optional error tracking**
  (`app/logging_config.py`) — every request is logged as one JSON line
  (method, path, status, duration, a request ID that's also echoed back
  in the `X-Request-ID` response header). Set `SENTRY_DSN` to turn on
  Sentry error tracking (`sentry-sdk` is already in requirements.txt);
  leave it unset and it's simply off.
- **Automated tests** (`tests/`) — a pytest suite covering auth
  (signup/login/refresh rotation/logout), wallet (deposits, transfers,
  idempotency), meters (linking, token purchase, auto-top-up), outages,
  merchant payments, and rate limiting. Run with `pytest`. Each test
  gets its own throwaway SQLite database, so tests don't interfere with
  each other or with your dev `lytepay.db`.
- **Production secret-key guard** (`app/config.py`) — the app refuses
  to start if `ENVIRONMENT=production` and `SECRET_KEY` is still the
  placeholder value, so a misconfigured deploy fails loudly at startup
  instead of silently running with a guessable key.
- **Input validation** (`app/schemas.py`) — amounts are capped at a
  configurable sane maximum (catches an extra-zero typo before it
  moves real money), meter numbers and phone numbers are checked
  against the expected Nigerian formats, and free-text fields have
  length limits.

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then edit .env — at minimum set a real SECRET_KEY
alembic upgrade head
uvicorn app.main:app --reload
```

Visit `http://127.0.0.1:8000/docs` for interactive Swagger docs — the
fastest way to try every endpoint. To send an idempotency key from
Swagger, add an `Idempotency-Key` header with any unique string.

Run the test suite with:

```bash
pytest
```

Default database is SQLite (`lytepay.db`, file created by the first
migration). For Postgres, set `DATABASE_URL` in `.env` — see
`.env.example` for every setting the app reads, with comments.

**Generate a real `SECRET_KEY` before deploying anywhere real:**

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

The app will refuse to start with the placeholder key if
`ENVIRONMENT=production` — this is deliberate, not a bug.

## Project layout

```
app/
  main.py            FastAPI app, lifespan (starts/stops scheduler),
                      logging setup, routers
  config.py          Settings (env-driven) + production secret-key guard
  database.py        SQLAlchemy engine/session
  models.py          All tables incl. RefreshToken, IdempotencyKey
  schemas.py         Pydantic request/response models + input validation
  auth.py            Password hashing, JWT access tokens, refresh-token
                      issue/rotate/revoke
  rate_limit.py      slowapi limiter (per-IP for auth, per-user for payments)
  scheduler.py        APScheduler background job: polls all meters
  logging_config.py  JSON logging, request-logging middleware, Sentry setup
  services/
    mock_disco.py       Fake DisCo/meter integration
    telemetry.py        poll_meter/poll_all_meters — used by both the
                         manual endpoint and the scheduler
    token_purchase.py   Shared "debit wallet, buy token, credit meter"
                         logic (manual purchase + auto-top-up both call this)
    wallet_ops.py       Locked wallet fetch helpers (concurrency safety)
    idempotency.py      Idempotency-key check/save helpers
  routers/
    auth_router.py       signup, login, refresh, logout, me
    wallet_router.py     balance, deposit, transfer, transactions
    meters_router.py     link/list meters, purchase-token, simulate-reading, status
    outages_router.py    report outage, area summary
    merchants_router.py  create profile, pay
migrations/            Alembic migration scripts
tests/                 pytest suite (conftest.py has the shared fixtures)
.env.example           Every setting the app reads, documented
```

## Deployment-readiness pass (tested against real Postgres)

Everything above had only ever been tested against SQLite, where
`SELECT ... FOR UPDATE` is a silent no-op — meaning the concurrency
safety claimed in the "Hardening applied" section had never actually
been exercised for real. Before deploying anywhere, this was tested
against a real PostgreSQL instance, and it caught a genuine, serious
bug:

**The bug:** firing 5 concurrent ₦300 transfers from a ₦1000 wallet
made ALL FIVE succeed (should have been 3), with multiple responses
reporting the identical `balance_after` value — a classic lost-update
anomaly. The database-level lock (`SELECT ... FOR UPDATE`) was being
correctly acquired and was correctly serializing the transactions at
the database level, but SQLAlchemy's **identity map** was returning
already-cached Python objects (loaded earlier in the same request via
`current_user.wallet`) without refreshing their attributes from the
fresh, lock-protected read. The lock worked; the application just kept
looking at stale data anyway.

**The fix:** `.populate_existing()` added to both locked queries in
`app/services/wallet_ops.py`, which forces SQLAlchemy to overwrite the
cached object's attributes with what the locked query actually
returned. Re-ran the identical attack afterward: exactly 3 of 5
transfers succeeded, 2 were correctly rejected as insufficient balance,
and every wallet balance reconciled perfectly. Repeated across several
runs with different amounts — consistent every time.

**This also revealed a second, smaller gap:** `psycopg2-binary` was
never in `requirements.txt` at all — `DATABASE_URL` support for
Postgres existed in `config.py`, but nothing would have actually been
able to connect. Added and confirmed working (migrations + full
functional flow tested against real Postgres).

**A permanent verification tool**, not just a one-off manual test:
`scripts/verify_concurrent_transfers.sh` fires a burst of concurrent
transfers against a running server and fails loudly if the balances
don't reconcile exactly. This can't be meaningfully replicated in
pytest (SQLite has no real locking, and `TestClient` doesn't reliably
simulate true concurrent transactions) — run it against a real
Postgres before every deploy that touches wallet/meter/merchant
money-movement code:

```bash
# with the app already running against a real Postgres DATABASE_URL
./scripts/verify_concurrent_transfers.sh http://127.0.0.1:8000
```

## Not included yet (next steps)

- Real payment rail integration behind `/wallet/deposit`
- Real DisCo integration behind `app/services/mock_disco.py`
- Redis-backed rate limiting (needed once you run more than one worker
  process — the in-memory limiter only works for a single process; the
  scheduler has the same single-process assumption — see
  `app/scheduler.py`)
- CI (a GitHub Actions workflow that runs `pytest` and `alembic upgrade
  head` against a throwaway Postgres on every push) — the test suite
  exists now, but nothing runs it automatically yet. Given the bug
  found above, this CI should also run
  `scripts/verify_concurrent_transfers.sh` against that throwaway
  Postgres — a regression here wouldn't be caught by pytest alone.
- A few `datetime.utcnow()` deprecation warnings (Python 3.12+) in
  `auth.py`, `meters_router.py`, and `outages_router.py` — harmless for
  now, but worth migrating to timezone-aware datetimes together in one
  pass rather than piecemeal, since mixing naive/aware datetimes against
  existing stored data is an easy way to introduce a real bug
