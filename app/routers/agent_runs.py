from fastapi import APIRouter, HTTPException, status

from app.models import AgentRun, User
from app.routers.common import CurrentUser, DbSession
from app.schemas.agent_run import AgentRunRead, AgentRunStatus
from app.services import agent_runs as agent_run_service

router = APIRouter(prefix='/api/agent-runs', tags=['agent-runs'])

# Ersatztext für Fehlermeldungen, die nur Admins vollständig sehen
GENERIC_ERROR_MESSAGE = 'Interner Fehler'


def _for_viewer(run: AgentRun, viewer: User) -> AgentRunRead:
    """
    Wandelt einen Lauf in AgentRunRead um und kürzt dabei für Nicht-Admins die Fehlermeldung.

    str(exc) kann interne Details enthalten (Host, IP, Port, Datenbank-User).
    Gespeichert bleibt die volle Meldung, nur die Antwort der API wird gekürzt.
    """
    data = AgentRunRead.model_validate(run)
    if viewer.role == 'admin' or not data.output or 'error' not in data.output:
        return data
    # Neue Dicts bauen statt zu ändern: Das innere Dict gehört noch zum ORM-Objekt,
    # eine Änderung daran könnte beim nächsten commit in der Datenbank landen
    error = {**data.output['error'], 'message': GENERIC_ERROR_MESSAGE}
    data.output = {**data.output, 'error': error}
    return data


@router.get('', response_model=list[AgentRunRead])
def list_agent_runs(
    db: DbSession,
    user: CurrentUser,  # ohne gültigen X-User-Id gibt es schon hier 403
    conversation_id: int | None = None,
    # Literal: ein unbekannter Status wie 'done' ergibt automatisch 422
    status: AgentRunStatus | None = None,
):
    # Die Sichtbarkeit (eigene Läufe oder Admin) regelt der Service
    runs = agent_run_service.list_runs(db, user, conversation_id=conversation_id, status=status)
    return [_for_viewer(run, user) for run in runs]


@router.get('/{run_id}', response_model=AgentRunRead)
def get_agent_run(run_id: int, db: DbSession, user: CurrentUser):
    run = agent_run_service.get_run(db, run_id, user)
    # None heißt "gibt es nicht" ODER "fremd". Beides wird zur selben 404,
    # damit niemand durch Ausprobieren fremde ids erkennen kann.
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, 'Lauf nicht gefunden')
    return _for_viewer(run, user)
