"""
Periodic background polling of every linked meter.

This is what makes telemetry actually "live" instead of only updating
when a client happens to call POST /meters/{id}/simulate-reading — in
production, this loop is what a real DisCo/IoT gateway integration
would replace (or feed into via a webhook instead of a poll).

Started/stopped from app/main.py's lifespan handler so it runs exactly
once per process, regardless of how many workers reload the app in dev.
"""
import logging

from apscheduler.schedulers.background import BackgroundScheduler

from app.config import settings
from app.database import SessionLocal
from app.services import telemetry

logger = logging.getLogger("lytepay.scheduler")

scheduler = BackgroundScheduler()


def _poll_all_meters_job():
    db = SessionLocal()
    try:
        count = telemetry.poll_all_meters(db)
        logger.info("meter poll job completed", extra={"meters_polled": count})
    finally:
        db.close()


def start_scheduler():
    if not scheduler.running:
        scheduler.add_job(
            _poll_all_meters_job,
            "interval",
            minutes=settings.meter_poll_interval_minutes,
            id="poll_all_meters",
            replace_existing=True,
        )
        scheduler.start()
        logger.info(
            "Meter polling scheduler started (every %d min)",
            settings.meter_poll_interval_minutes,
        )


def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)
