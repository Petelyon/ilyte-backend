"""
Shared helpers for moving money between wallets safely.

Three things matter here that a naive version gets wrong:

1. Row locking: without `SELECT ... FOR UPDATE`, two concurrent requests
   that both read the same wallet's balance before either writes can
   both "see" enough funds and both proceed, over-drawing the wallet.
   `get_wallet_locked` takes a row lock so a second concurrent request
   for the same wallet blocks until the first transaction commits.
   (SQLite has no real row locking — this is a no-op there — but it
   takes effect for real under Postgres/MySQL, which is what matters
   for production.)

2. Lock ordering: if transaction A locks wallet 1 then wallet 2, while
   transaction B locks wallet 2 then wallet 1 at the same time, they can
   deadlock waiting on each other. Always locking wallets in a fixed
   order (sorted by id) avoids that regardless of transfer direction.

3. `.populate_existing()` — the subtle one. If a wallet was already
   loaded into this session earlier in the request (e.g. via
   `current_user.wallet`, a lazy-loaded relationship touched before
   this function runs), SQLAlchemy's identity map returns that SAME
   cached Python object for any later query matching the same row —
   by default WITHOUT refreshing its attributes from the new query's
   result. That means `SELECT ... FOR UPDATE` correctly waits for and
   acquires the lock at the database level, but the balance you then
   read off the returned object can still be the stale pre-lock value
   from the earlier, unlocked access. `.populate_existing()` forces
   SQLAlchemy to overwrite the cached object's attributes with what
   the locked query actually returned, closing that gap. Caught via
   real concurrent-request testing against Postgres — SQLite's lack of
   real locking meant this bug was invisible until tested there.
"""
from sqlalchemy.orm import Session

from app import models


def get_two_wallets_locked(db: Session, wallet_id_a: str, wallet_id_b: str):
    """
    Lock two wallets in a deadlock-safe order and return them as
    (wallet_a, wallet_b) — i.e. still matching the order the caller
    asked for, even though they were locked sorted by id internally.
    """
    ordered_ids = sorted([wallet_id_a, wallet_id_b])
    locked = {
        w.id: w
        for w in db.query(models.Wallet)
        .filter(models.Wallet.id.in_(ordered_ids))
        .order_by(models.Wallet.id)
        .populate_existing()
        .with_for_update()
        .all()
    }
    return locked[wallet_id_a], locked[wallet_id_b]


def get_wallet_locked(db: Session, wallet_id: str) -> models.Wallet:
    return (
        db.query(models.Wallet)
        .filter(models.Wallet.id == wallet_id)
        .populate_existing()
        .with_for_update()
        .first()
    )
