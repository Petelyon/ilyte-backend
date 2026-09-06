from collections import Counter
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import models, schemas, auth
from app.database import get_db

router = APIRouter(prefix="/outages", tags=["outages"])


@router.post("", response_model=schemas.OutageReportOut, status_code=201, operation_id="reportOutage")
def report_outage(
    payload: schemas.OutageReportCreate,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    report = models.OutageReport(
        reporter_id=current_user.id,
        area_name=payload.area_name,
        latitude=payload.latitude,
        longitude=payload.longitude,
        suspected_cause=payload.suspected_cause,
        description=payload.description,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


@router.get("/area/{area_name}", response_model=list[schemas.OutageReportOut], operation_id="listAreaOutageReports")
def list_area_reports(area_name: str, db: Session = Depends(get_db)):
    return (
        db.query(models.OutageReport)
        .filter(models.OutageReport.area_name == area_name)
        .order_by(models.OutageReport.created_at.desc())
        .limit(50)
        .all()
    )


@router.get("/area/{area_name}/summary", response_model=schemas.AreaOutageSummary, operation_id="getAreaOutageSummary")
def area_summary(area_name: str, db: Session = Depends(get_db)):
    """
    Simple 'crowdsourced radar' aggregate: how many reports came in for
    this area in the last 24h, and what cause is reported most often.
    """
    cutoff = datetime.utcnow() - timedelta(hours=24)
    reports = (
        db.query(models.OutageReport)
        .filter(models.OutageReport.area_name == area_name, models.OutageReport.created_at >= cutoff)
        .all()
    )

    if not reports:
        return schemas.AreaOutageSummary(
            area_name=area_name, report_count_last_24h=0, likely_cause=models.OutageCause.unknown
        )

    cause_counts = Counter(r.suspected_cause for r in reports)
    likely_cause = cause_counts.most_common(1)[0][0]

    return schemas.AreaOutageSummary(
        area_name=area_name,
        report_count_last_24h=len(reports),
        likely_cause=likely_cause,
    )
