from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models import Incident
from app.schemas.incident import IncidentStatus, IncidentSeverity


def list_incidents(
    db: Session,
    platform_id: int | None = None,
    status: IncidentStatus | None = None,
    severity: IncidentSeverity | None = None,
    limit: int | None = None,
) -> list[Incident]:
    query = select(Incident).order_by(Incident.created_at.desc(), Incident.id.desc())

    if platform_id is not None:
        query = query.where(Incident.platform_id == platform_id)
    if status is not None:
        query = query.where(Incident.status == status)
    if severity is not None:
        query = query.where(Incident.severity == severity)
    if limit is not None:
        query = query.limit(limit)

    return list(db.scalars(query).all())
