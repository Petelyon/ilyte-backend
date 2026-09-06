from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app import models, schemas, auth
from app.database import get_db
from app.services.wallet_ops import get_two_wallets_locked
from app.services.idempotency import get_idempotency_key, check_idempotency, save_idempotency
from app.rate_limit import limiter, user_or_ip_key

router = APIRouter(prefix="/merchants", tags=["merchants"])


@router.post("", response_model=schemas.MerchantOut, status_code=201, operation_id="createMerchant")
def create_merchant_profile(
    payload: schemas.MerchantCreate,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.merchant_profile:
        raise HTTPException(400, "Merchant profile already exists for this user")

    merchant = models.Merchant(
        user_id=current_user.id,
        business_name=payload.business_name,
        category=payload.category,
    )
    db.add(merchant)
    db.commit()
    db.refresh(merchant)
    return merchant


@router.get("/me", response_model=schemas.MerchantOut, operation_id="getMyMerchant")
def get_my_merchant(
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    """
    The current user's own merchant profile, if they have one.

    Registered before /{merchant_id} deliberately — FastAPI matches
    routes in registration order, so a /{merchant_id} route defined
    first would swallow "/me" as merchant_id="me".
    """
    if not current_user.merchant_profile:
        raise HTTPException(404, "You don't have a merchant profile yet")
    return current_user.merchant_profile


@router.get("/{merchant_id}", response_model=schemas.MerchantOut, operation_id="getMerchant")
def get_merchant(merchant_id: str, db: Session = Depends(get_db)):
    merchant = db.query(models.Merchant).filter(models.Merchant.id == merchant_id).first()
    if not merchant:
        raise HTTPException(404, "Merchant not found")
    return merchant


@router.post("/pay", response_model=schemas.TransactionOut, operation_id="payMerchant")
@limiter.limit("30/minute", key_func=user_or_ip_key)
def pay_merchant(
    request: Request,
    payload: schemas.MerchantPaymentRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
    idem_key: str | None = Depends(get_idempotency_key),
):
    """
    Flat-fee (currently fee-free in this MVP) checkout against a merchant.

    Pass an `Idempotency-Key` header so a retried checkout (e.g. a
    flaky connection at a POS terminal) can't charge the customer twice.
    """
    existing = check_idempotency(db, idem_key, current_user.id, "merchants.pay")
    if existing:
        return existing

    merchant = db.query(models.Merchant).filter(models.Merchant.id == payload.merchant_id).first()
    if not merchant:
        raise HTTPException(404, "Merchant not found")

    payer_wallet, merchant_wallet = get_two_wallets_locked(
        db, current_user.wallet.id, merchant.owner.wallet.id
    )

    if payer_wallet.balance < payload.amount:
        raise HTTPException(400, "Insufficient balance")

    payer_wallet.balance -= payload.amount
    merchant_wallet.balance += payload.amount

    payer_txn = models.Transaction(
        wallet_id=payer_wallet.id,
        type=models.TransactionType.merchant_payment,
        amount=-payload.amount,
        balance_after=payer_wallet.balance,
        counterparty_wallet_id=merchant_wallet.id,
        merchant_id=merchant.id,
        note=payload.note,
    )
    merchant_txn = models.Transaction(
        wallet_id=merchant_wallet.id,
        type=models.TransactionType.merchant_payment,
        amount=payload.amount,
        balance_after=merchant_wallet.balance,
        counterparty_wallet_id=payer_wallet.id,
        merchant_id=merchant.id,
        note=payload.note,
        reference=payer_txn.reference,
    )
    db.add_all([payer_txn, merchant_txn])
    db.flush()
    save_idempotency(db, idem_key, current_user.id, "merchants.pay", payer_txn.id)
    db.commit()
    db.refresh(payer_txn)
    return payer_txn
