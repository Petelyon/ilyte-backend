from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app import models, schemas, auth
from app.database import get_db
from app.services import mock_disco, telemetry
from app.services.token_purchase import load_token
from app.services.idempotency import get_idempotency_key, check_idempotency, save_idempotency

router = APIRouter(prefix="/meters", tags=["meters"])


def _get_owned_meter(meter_id: str, user: models.User, db: Session) -> models.Meter:
    meter = db.query(models.Meter).filter(models.Meter.id == meter_id).first()
    if not meter:
        raise HTTPException(404, "Meter not found")
    if meter.owner_id != user.id:
        raise HTTPException(403, "You do not own this meter")
    return meter


@router.post("", response_model=schemas.MeterOut, status_code=201, operation_id="linkMeter")
def link_meter(
    payload: schemas.MeterCreate,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    if db.query(models.Meter).filter(models.Meter.meter_number == payload.meter_number).first():
        raise HTTPException(400, "Meter number already linked to an account")

    meter = models.Meter(
        owner_id=current_user.id,
        meter_number=payload.meter_number,
        label=payload.label,
        low_balance_threshold_kwh=payload.low_balance_threshold_kwh,
        auto_topup_enabled=payload.auto_topup_enabled,
        auto_topup_amount_naira=payload.auto_topup_amount_naira,
    )
    db.add(meter)
    db.commit()
    db.refresh(meter)
    return meter


@router.get("", response_model=list[schemas.MeterOut], operation_id="listMeters")
def list_my_meters(
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    return db.query(models.Meter).filter(models.Meter.owner_id == current_user.id).all()


@router.post("/{meter_id}/purchase-token", response_model=schemas.TokenLoadOut, operation_id="purchaseToken")
def purchase_token(
    meter_id: str,
    payload: schemas.TokenPurchaseRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
    idem_key: str | None = Depends(get_idempotency_key),
):
    """
    Manual token purchase — the 'no 20-digit typing' flow: token loads
    straight onto the meter.

    Pass an `Idempotency-Key` header so a retried purchase (e.g. the app
    times out waiting for a response but the request went through)
    can't buy the token twice.
    """
    existing_txn = check_idempotency(db, idem_key, current_user.id, "meters.purchase_token")
    if existing_txn:
        token_load = (
            db.query(models.TokenLoad)
            .filter(models.TokenLoad.transaction_id == existing_txn.id)
            .first()
        )
        if token_load:
            return token_load

    meter = _get_owned_meter(meter_id, current_user, db)
    token_load, txn_id = load_token(db, meter, payload.amount_naira, current_user.wallet)
    save_idempotency(db, idem_key, current_user.id, "meters.purchase_token", txn_id)
    db.commit()
    db.refresh(token_load)
    return token_load


@router.post("/{meter_id}/simulate-reading", response_model=schemas.MeterReadingOut, operation_id="simulateReading")
def simulate_reading(
    meter_id: str,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    """
    Pull a (mocked) telemetry snapshot from the meter. In production this
    would be a webhook/poll from the real DisCo or meter gateway; here it's
    manually triggerable so you can demo usage decay and auto-top-up.

    Uses the same poll_meter() logic the background scheduler runs on a
    timer, so a manual demo and a real periodic poll can't drift apart.
    """
    meter = _get_owned_meter(meter_id, current_user, db)
    reading = telemetry.poll_meter(db, meter)
    db.commit()
    db.refresh(reading)
    return reading


@router.get("/{meter_id}/status", response_model=schemas.MeterStatusOut, operation_id="getMeterStatus")
def meter_status(
    meter_id: str,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    """Live unit gauge + predicted days remaining, based on recent readings."""
    meter = _get_owned_meter(meter_id, current_user, db)

    recent_cutoff = datetime.utcnow() - timedelta(days=7)
    readings = (
        db.query(models.MeterReading)
        .filter(models.MeterReading.meter_id == meter.id, models.MeterReading.recorded_at >= recent_cutoff)
        .order_by(models.MeterReading.recorded_at.asc())
        .all()
    )

    avg_daily_usage = None
    predicted_days = None
    if len(readings) >= 2:
        span_days = (readings[-1].recorded_at - readings[0].recorded_at).total_seconds() / 86400
        used = readings[0].units_kwh_remaining - readings[-1].units_kwh_remaining
        if span_days > 0 and used > 0:
            avg_daily_usage = round(used / span_days, 3)
            predicted_days = round(meter.current_units_kwh / avg_daily_usage, 1)

    last_reading = readings[-1] if readings else None

    return schemas.MeterStatusOut(
        meter=meter,
        predicted_days_remaining=predicted_days,
        average_daily_usage_kwh=avg_daily_usage,
        last_reading=last_reading,
    )
