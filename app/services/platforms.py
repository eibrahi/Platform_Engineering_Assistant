from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Platform
from app.schemas.platform import Environment


def list_platforms(db: Session, environment: Environment | None = None) -> list[Platform]:
    query = select(Platform).order_by(Platform.id)
    if environment is not None:
        query = query.where(Platform.environment == environment)
    return list(db.scalars(query).all())


def get_platform(db: Session, platform_id: int) -> Platform | None:
    return db.get(Platform, platform_id)
