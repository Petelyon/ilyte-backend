from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app import models, schemas, auth
from app.database import get_db
from app.services.wallet_ops import get_two_wallets_locked, get_wallet_locked
from app.services.idempotency import get_idempotency_key, check_idempotency, save_idempotency
from app.rate_limit import limiter, user_or_ip_key

router = APIRouter(prefix="/wallet", tags=["wallet"])


@router.get("/me", response_model=schemas.WalletOut, operation_id="getMyWallet")
def get_my_wallet(
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    return current_user.wallet


@router.post("/deposit", response_model=schemas.TransactionOut, operation_id="deposit")
def deposit(
    payload: schemas.DepositRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
    idem_key: str | None = Depends(get_idempotency_key),
):
    """
    Mock funding endpoint — stands in for a real payment rail (card,
    bank transfer, USSD) that would move money into the wallet.

    Pass an `Idempotency-Key` header to make retries safe: a repeated
    request with the same key returns the original transaction instead
    of crediting the wallet twice.
    """
    existing = check_idempotency(db, idem_key, current_user.id, "wallet.deposit")
    if existing:
        return existing

    wallet = get_wallet_locked(db, current_user.wallet.id)
    wallet.balance += payload.amount

    txn = models.Transaction(
        wallet_id=wallet.id,
        type=models.TransactionType.deposit,
        amount=payload.amount,
        balance_after=wallet.balance,
        note=payload.note,
    )
    db.add(txn)
    db.flush()
    save_idempotency(db, idem_key, current_user.id, "wallet.deposit", txn.id)
    db.commit()
    db.refresh(txn)
    return txn


@router.get("/transactions", response_model=list[schemas.TransactionOut], operation_id="listTransactions")
def list_transactions(
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    return (
        db.query(models.Transaction)
        .filter(models.Transaction.wallet_id == current_user.wallet.id)
        .order_by(models.Transaction.created_at.desc())
        .all()
    )


@router.post("/transfer", response_model=schemas.TransactionOut, operation_id="transferFunds")
@limiter.limit("20/minute", key_func=user_or_ip_key)
def transfer(
    request: Request,
    payload: schemas.TransferRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
    idem_key: str | None = Depends(get_idempotency_key),
):
    """
    Zero-fee P2P transfer between two LytePay wallets.

    Pass an `Idempotency-Key` header so a retried request (dropped
    connection, timeout) can't send the money twice.
    """
    existing = check_idempotency(db, idem_key, current_user.id, "wallet.transfer")
    if existing:
        return existing

    if payload.recipient_email == current_user.email:
        raise HTTPException(400, "Cannot transfer to yourself")

    recipient = (
        db.query(models.User).filter(models.User.email == payload.recipient_email).first()
    )
    if not recipient:
        raise HTTPException(404, "Recipient not found")

    # Lock both wallets (in a fixed, id-sorted order) before reading balances,
    # so a concurrent transfer touching either wallet can't race this one.
    sender_wallet, recipient_wallet = get_two_wallets_locked(
        db, current_user.wallet.id, recipient.wallet.id
    )

    if sender_wallet.balance < payload.amount:
        raise HTTPException(400, "Insufficient balance")

    sender_wallet.balance -= payload.amount
    recipient_wallet.balance += payload.amount

    send_txn = models.Transaction(
        wallet_id=sender_wallet.id,
        type=models.TransactionType.p2p_send,
        amount=-payload.amount,
        balance_after=sender_wallet.balance,
        counterparty_wallet_id=recipient_wallet.id,
        note=payload.note,
    )
    receive_txn = models.Transaction(
        wallet_id=recipient_wallet.id,
        type=models.TransactionType.p2p_receive,
        amount=payload.amount,
        balance_after=recipient_wallet.balance,
        counterparty_wallet_id=sender_wallet.id,
        note=payload.note,
        reference=send_txn.reference,
    )
    db.add_all([send_txn, receive_txn])
    db.flush()
    save_idempotency(db, idem_key, current_user.id, "wallet.transfer", send_txn.id)
    db.commit()
    db.refresh(send_txn)
    return send_txn
