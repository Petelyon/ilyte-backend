"""
Idempotency-key support for endpoints that move money.

Usage pattern in a router:

    existing_txn = check_idempotency(db, key, user.id, "wallet.transfer")
    if existing_txn:
        return existing_txn          # replay the original result
    ... do the actual work, get `txn` back ...
    save_idempotency(db, key, user.id, "wallet.transfer", txn.id)

The key itself is supplied by the client (typically a UUID generated
once per user action, e.g. when a "Send" button is tapped) via an
`Idempotency-Key` header. If the client retries the same request with
the same key — because the first response was lost to a timeout, a
dropped connection, etc. — the second attempt returns the original
transaction instead of moving money again.
"""
from typing import Optional

from fastapi import Header
from sqlalchemy.orm import Session

from app import models


def get_idempotency_key(idempotency_key: Optional[str] = Header(default=None)) -> Optional[str]:
    """FastAPI dependency: pulls the `Idempotency-Key` header, if present."""
    return idempotency_key


def check_idempotency(
    db: Session, key: Optional[str], user_id: str, endpoint: str
) -> Optional[models.Transaction]:
    """Returns the original transaction if this key was already used, else None."""
    if not key:
        return None
    record = (
        db.query(models.IdempotencyKey)
        .filter(
            models.IdempotencyKey.key == key,
            models.IdempotencyKey.user_id == user_id,
            models.IdempotencyKey.endpoint == endpoint,
        )
        .first()
    )
    if record and record.response_transaction_id:
        return (
            db.query(models.Transaction)
            .filter(models.Transaction.id == record.response_transaction_id)
            .first()
        )
    return None


def save_idempotency(
    db: Session, key: Optional[str], user_id: str, endpoint: str, transaction_id: str
) -> None:
    if not key:
        return
    db.add(
        models.IdempotencyKey(
            key=key, user_id=user_id, endpoint=endpoint, response_transaction_id=transaction_id
        )
    )
