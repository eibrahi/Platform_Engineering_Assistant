from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.incident import IncidentSeverity
from app.schemas.search import SourceRef


class ChatRequest(BaseModel):
    conversation_id: int | None = None
    message: str = Field(min_length=1, max_length=4000)


class IncidentProposal(BaseModel):
    """
    Ein Incident, den der Assistent anlegen möchte und der auf Freigabe wartet.

    Das Tool create_incident übergibt ihn als Dict an interrupt(). Die API
    liefert ihn später als pending_approval an Oberfläche und Client.
    """
    platform_id: int
    platform_name: str  # damit der Mensch sieht, welche Plattform gemeint ist
    title: str
    description: str | None = None
    severity: IncidentSeverity


class ChatResponse(BaseModel):
    conversation_id: int
    answer: str
    # Gesetzt, wenn der Assistent einen Incident vorschlägt und auf Freigabe wartet
    pending_approval: IncidentProposal | None = None
    # Treffer von search_knowledge in DIESEM Austausch (ohne Text); sonst leer
    sources: list[SourceRef] = Field(default_factory=list)


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    platform_id: int | None
    created_at: datetime


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    created_at: datetime

