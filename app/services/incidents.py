from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models import Incident, Platform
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


def create_incident(
        db: Session,
        platform_id: int,
        title: str,
        description: str | None = None,
        severity: IncidentSeverity = 'medium',
) -> Incident | None:
    """
    Legt einen Incident mit status 'open' an.

    Liefert None, wenn es die Plattform nicht gibt. Was das bedeutet, entscheidet
    der Aufrufer: Der Router macht daraus 422, das Tool eine Meldung ans Modell.
    Macht nur flush(), kein commit(): Der Aufrufer bestimmt, wann gespeichert wird.
    """
    if db.get(Platform, platform_id) is None:
        return None

    incident = Incident(
        platform_id=platform_id,
        title=title,
        description=description,
        severity=severity,
        status='open',  # ein neuer Incident ist immer offen
    )
    db.add(incident)
    db.flush()  # vergibt incident.id, festgeschrieben ist noch nichts
    return incident
