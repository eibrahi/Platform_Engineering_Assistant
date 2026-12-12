from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

# Muss zu AGENT_RUN_STATUSES in app/models.py passen.
# Als Literal ergibt ein ungültiger ?status=done im Router automatisch 422.
AgentRunStatus = Literal['running', 'succeeded', 'failed']


class AgentRunRead(BaseModel):
    """Ein Lauf des Assistenten, so wie ihn GET /api/agent-runs liefert."""

    # from_attributes: Pydantic liest die Werte direkt aus dem ORM-Objekt AgentRun
    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_type: str
    # nullable: Ein Lauf ohne Benutzer (später Monitoring) oder ohne Unterhaltung
    # (fehlgeschlagene erste Frage) ist erlaubt
    user_id: int | None
    conversation_id: int | None
    platform_id: int | None
    status: AgentRunStatus
    # JSONB-Spalten: beliebige Dicts. Ihre Form legt build_run_output
    # bzw. der Fehlerfall fest, nicht das Schema
    input: dict[str, Any] | None
    output: dict[str, Any] | None
    started_at: datetime
    finished_at: datetime | None
