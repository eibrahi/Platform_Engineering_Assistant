"""
Protokoll der Assistant-Läufe (agent_runs).

build_run_output ist eine reine Funktion ohne Datenbank: Sie baut aus
result['messages'] das output-Dict eines Laufs. list_runs und get_run lesen
Läufe aus der Datenbank, mit Sichtbarkeit pro Benutzer.
"""

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models import AgentRun, User
from app.schemas.agent_run import AgentRunStatus
from app.schemas.search import SourceRef

# Name des Such-Tools in app/assistant/tools.py. Hier als Text statt Import: Der Service
# soll nicht vom Assistant-Paket abhängen (ein Test prüft, dass der Name übereinstimmt).
SEARCH_TOOL_NAME = 'search_knowledge'


def _current_exchange(messages: list[BaseMessage]) -> list[BaseMessage]:
    """
    Liefert nur die Nachrichten NACH der letzten HumanMessage.

    Mit checkpointer enthält messages die ganze Unterhaltung. Jeder Austausch
    beginnt mit genau einer HumanMessage. Alles danach gehört zur aktuellen Frage.
    """
    # Rückwerts laufen: die erste HumanMessage von hinten ist die letzte Frage
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i + 1:]
    # Keine HumanMessage gefunden: Alles gehört zum Austausch
    return messages


def build_run_output(messages: list[BaseMessage]) -> dict[str, Any]:
    """ Baut das output-Dict eines erfolgreichen Laufs: Antwort und Tool-Aufrufe."""
    exchange = _current_exchange(messages)

    # Schritt 1: Ergebnisse nach tool_call_id ablegen, damit wir sie gleich
    # zu jedem Aufruf nachschlagen können
    results = {
        m.tool_call_id: m.content
        for m in exchange
        if isinstance(m, ToolMessage)
    }

    # Schritt 2: Tool-Aufrufe in der Reihenfolge sammeln, in der das Modell sie
    # angefordert hat. AIMessages ohne Tool-Aufruf haben eine leere Liste.
    tool_calls = []
    for m in exchange:
        if isinstance(m, AIMessage):
            for call in m.tool_calls:
                tool_calls.append({
                    'name': call['name'],
                    'args': call['args'],
                    # .get(): falls (theoretisch) kein Ergebnis da ist → None statt KeyError
                    'result': results.get(call['id']),
                })

    # Schritt 3: Token über alle Modell-Aufrufe dieses Austauschs summieren.
    # Jede AIMessage ist ein Modell-Aufruf und meldet ihren eigenen Verbrauch.
    input_tokens = 0
    output_tokens = 0
    for m in exchange:
        if isinstance(m, AIMessage):
            # usage_metadata ist None, wenn das Modell nichts meldet (z.B. Fake-Modelle).
            # "or {}" macht daraus ein leeres Dict, dann liefert .get() die 0.
            usage = m.usage_metadata or {}
            input_tokens += usage.get('input_tokens', 0)
            output_tokens += usage.get('output_tokens', 0)

    return {
        # Die Antwort ist immer die letzte Nachricht (eine AIMessage ohne tool_calls)
        'answer': messages[-1].content,
        'tool_calls': tool_calls,
        # total_tokens lassen wir weg: lässt sich jederzeit ausrechnen, die Spec verlangt nur diese zwei
        'usage': {'input_tokens': input_tokens, 'output_tokens': output_tokens},
    }


def extract_sources(messages: list[BaseMessage]) -> list[SourceRef]:
    """Die Quellen des aktuellen Austauschs: alle Treffer aus search_knowledge.

    Die Treffer stehen strukturiert in ToolMessage.artifact (content_and_artifact), der
    Text der Antwort muss also nicht zerlegt werden. Reihenfolge des ersten Auftretens;
    dasselbe Stück (document_id, chunk_index) nur einmal. SourceRef lässt den Text
    des Stücks weg: Pydantic ignoriert das überzählige Feld content.
    """
    sources: list[SourceRef] = []
    seen: set[tuple[int, int]] = set()
    for m in _current_exchange(messages):
        # artifact kann None sein, z. B. wenn das Tool mit einem Fehler endete
        if not isinstance(m, ToolMessage) or m.name != SEARCH_TOOL_NAME or not m.artifact:
            continue
        for hit in m.artifact:
            key = (hit['document_id'], hit['chunk_index'])
            if key not in seen:
                seen.add(key)
                sources.append(SourceRef.model_validate(hit))
    return sources


# --- Lesen mit Sichtbarkeit -------------------------------------------------
# Regel: Ein Admin sieht alle Läufe, alle anderen nur ihre eigenen.
# Fremde Läufe verhalten sich wie nicht vorhandene (wie bei Unterhaltungen).

def _visible_to(query: Select, viewer: User) -> Select:
    """Hängt den Sichtbarkeitsfilter an eine Abfrage auf AgentRun an."""
    if viewer.role == 'admin':
        return query  # Admin: kein Filter
    # Läufe ohne user_id (NULL) fallen hier automatisch raus,
    # denn NULL == viewer.id ist in SQL nie wahr. Die sieht nur ein Admin.
    return query.where(AgentRun.user_id == viewer.id)


def list_runs(
    db: Session,
    viewer: User,
    conversation_id: int | None = None,
    status: AgentRunStatus | None = None,
) -> list[AgentRun]:
    """Läufe, die viewer sehen darf, die neuesten zuerst. Optional gefiltert."""
    # id desc als zweiter Schlüssel: Zwei Läufe können denselben started_at haben,
    # dann entscheidet die id, und die Reihenfolge ist trotzdem stabil
    query = select(AgentRun).order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
    query = _visible_to(query, viewer)

    if conversation_id is not None:
        query = query.where(AgentRun.conversation_id == conversation_id)
    if status is not None:
        query = query.where(AgentRun.status == status)

    return list(db.scalars(query).all())


def get_run(db: Session, run_id: int, viewer: User) -> AgentRun | None:
    """Ein Lauf, oder None, wenn es ihn nicht gibt ODER viewer ihn nicht sehen darf."""
    query = _visible_to(select(AgentRun).where(AgentRun.id == run_id), viewer)
    # scalar(): erste Zeile oder None. Der Router macht aus None später die 404.
    return db.scalar(query)
