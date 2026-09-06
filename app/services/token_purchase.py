"""
Shared logic for loading an electricity token onto a meter, debiting the
owner's wallet. Lives here (not in meters_router) so both the manual
purchase endpoint and the background scheduler's auto-top-up path call
the exact same code — the bug we're avoiding is two copies of "debit
wallet, call mock DisCo, credit meter" drifting out of sync.
"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import models
from app.services import mock_disco
from app.services.wallet_ops import get_wallet_locked


def load_token(
    db: Session, meter: models.Meter, amount_naira: float, wallet: models.Wallet
) -> tuple[models.TokenLoad, str]:
    """
    Debits `wallet` for `amount_naira`, buys a (mocked) token, credits
    the meter, and records both the transaction and the token load.
    Does NOT commit — caller controls the transaction boundary.
    Returns (token_load, transaction_id).
    """
    wallet = get_wallet_locked(db, wallet.id)
    if wallet.balance < amount_naira:
        raise HTTPException(400, "Insufficient wallet balance for token purchase")

    result = mock_disco.purchase_token(meter.meter_number, amount_naira)

    wallet.balance -= amount_naira
    txn = models.Transaction(
        wallet_id=wallet.id,
        type=models.TransactionType.token_purchase,
        amount=-amount_naira,
        balance_after=wallet.balance,
        meter_id=meter.id,
        note=f"Electricity token for meter {meter.meter_number}",
    )
    db.add(txn)
    db.flush()

    meter.current_units_kwh += result["units_kwh"]

    token_load = models.TokenLoad(
        meter_id=meter.id,
        transaction_id=txn.id,
        amount_naira=amount_naira,
        units_kwh=result["units_kwh"],
        token_code=result["token_code"],
    )
    db.add(token_load)
    db.add(models.MeterReading(meter_id=meter.id, units_kwh_remaining=meter.current_units_kwh))
    db.flush()
    return token_load, txn.id
