from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base, get_db
# Neu: get_current_user lädt einen User. Kein Zirkelimport, denn app.models importiert keine Router.
from app.models import User

DbSession = Annotated[Session, Depends(get_db)]


def get_or_404[M: Base](db: Session, model: type[M], object_id: int, label: str) -> M:
    obj = db.get(model, object_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f'{label} nicht gefunden')
    return obj


def commit_or_409(db: Session, message: str) -> None:
    """Speichert; verletzt das eine Unique-Regel (z. B. doppelter Name), gibt es 409."""
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, message)


# --- Wer fragt? Gemeinsam für alle Router, die einen Benutzer brauchen ---
# (assistant.py, ab 4.2 auch agent_runs.py). Steht unter DbSession, weil die Funktion es benutzt.

def get_current_user(db: DbSession, x_user_id: Annotated[int, Header()]) -> User:
    # Übergangslösung bis zum echten Login: Der Client sagt per Header, wer er ist.
    # FastAPI macht aus dem Parameternamen x_user_id automatisch den Header X-User-Id.
    user = db.get(User, x_user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, 'Unbekannter oder deaktivierter User')
    return user


# Typ-Alias: Ein Endpunkt schreibt nur "user: CurrentUser",
# und FastAPI ruft vorher get_current_user auf.
CurrentUser = Annotated[User, Depends(get_current_user)]
