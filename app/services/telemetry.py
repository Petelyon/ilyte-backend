"""
Core "pull telemetry from the meter, update state, maybe auto-top-up"
logic, factored out of the router so it can run two ways:

1. On-demand, via POST /meters/{id}/simulate-reading (useful for demos
   and manual testing).
2. On a schedule, via app/scheduler.py, which is how this would
   actually behave in production — meters get polled periodically
   without a person in the loop.

Keeping the logic in one place means the two call sites can't drift.
"""
import logging

from sqlalchemy.orm import Session

from app import models
from app.services import mock_disco
from app.services.token_purchase import load_token

logger = logging.getLogger("lytepay.telemetry")


def poll_meter(db: Session, meter: models.Meter) -> models.MeterReading:
    """Pull a snapshot for one meter, store a reading, and auto-top-up if needed."""
    snapshot = mock_disco.fetch_meter_snapshot(meter.meter_number, meter.current_units_kwh)
    meter.current_units_kwh = snapshot["units_kwh_remaining"]

    reading = models.MeterReading(meter_id=meter.id, units_kwh_remaining=meter.current_units_kwh)
    db.add(reading)
    db.flush()

    if meter.auto_topup_enabled and meter.current_units_kwh < meter.low_balance_threshold_kwh:
        try:
            load_token(db, meter, meter.auto_topup_amount_naira, meter.owner.wallet)
        except Exception:
            logger.warning(
                "auto-topup failed (likely insufficient balance)",
                extra={"meter_id": meter.id, "meter_number": meter.meter_number},
            )

    return reading


def poll_all_meters(db: Session) -> int:
    """Poll every meter in the system. Returns the count polled. Used by the scheduler."""
    meters = db.query(models.Meter).all()
    for meter in meters:
        try:
            poll_meter(db, meter)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception(
                "failed to poll meter", extra={"meter_id": meter.id, "meter_number": meter.meter_number}
            )
    return len(meters)
