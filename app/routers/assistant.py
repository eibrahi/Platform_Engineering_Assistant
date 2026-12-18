from datetime import UTC, datetime
from typing import Annotated

# Header fällt weg: Der einzige Header-Parameter saß in get_current_user, und der ist umgezogen
from fastapi import APIRouter, Depends, HTTPException, Request, status
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

# User bleibt: get_own_conversation verwendet ihn als Typ
from app.models import AgentRun, Conversation, Message, User
# CurrentUser kommt jetzt aus common.py, genau wie DbSession
from app.routers.common import CurrentUser, DbSession
from app.schemas.assistant import (
    ChatRequest,
    ChatResponse,
    ConversationRead,
    IncidentProposal,
    MessageRead,
)
from app.services.agent_runs import build_run_output, extract_sources

router = APIRouter(prefix='/api/assistant', tags=['assistant'])

# Wer einen Vorschlag freigeben darf. Ablehnen darf jeder Besitzer der Unterhaltung.
APPROVER_ROLES = {'admin', 'platform_engineer'}


def get_graph(request: Request) -> CompiledStateGraph:
    return request.app.state.graph


AssistantGraph = Annotated[CompiledStateGraph, Depends(get_graph)]


def _thread_config(conversation_id: int) -> dict:
    """Config für den Graphen: thread_id ist die Unterhaltungs-ID."""
    return {'configurable': {'thread_id': str(conversation_id)}}


def get_pending_proposal(graph: CompiledStateGraph, conversation_id: int) -> dict | None:
    """
    Liefert den Vorschlag, der in dieser Unterhaltung auf Freigabe wartet, sonst None.

    Fragt den gespeicherten Zustand im Checkpointer ab. Steht der Graph in einem
    interrupt(), enthält state.interrupts den Vorschlag aus dem Tool create_incident.
    Wegen parallel_tool_calls=False gibt es höchstens einen.
    """
    state = graph.get_state(_thread_config(conversation_id))
    if not state.interrupts:
        return None
    return state.interrupts[0].value


def _proposal_text(proposal: dict) -> str:
    """
    Baut die Antwort an den Benutzer für einen Vorschlag.

    Der Text kommt vom Server, nicht vom Modell: Er nennt genau die Werte,
    die bei einer Freigabe angelegt würden.
    """
    text = (
        f"Ich schlage vor, auf {proposal['platform_name']} einen Incident anzulegen: "
        f"'{proposal['title']}' (Severity {proposal['severity']})."
    )
    if proposal['description']:
        text += f" Beschreibung: {proposal['description']}"
    return text + ' Bitte freigeben oder ablehnen.'


def get_own_conversation(db: Session, conversation_id: int, user: User) -> Conversation:
    # Fremde Unterhaltungen sehen aus wie nicht vorhandene (404 statt 403)
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, 'Unterhaltung nicht gefunden')
    return conversation


@router.post('/chat', response_model=ChatResponse)
def chat(data: ChatRequest, db: DbSession, graph: AssistantGraph, user: CurrentUser) -> ChatResponse:
    # 1. Unterhaltung: neu anlegen oder vorhandene laden
    if data.conversation_id is None:
        conversation = Conversation(user_id=user.id)
        db.add(conversation)
        db.flush()  # vergibt conversation.id, ohne schon endgültig zu speichern
    else:
        conversation = get_own_conversation(db, conversation_id=data.conversation_id, user=user)
        # Sperre: Wartet ein Vorschlag auf Freigabe, steht der Graph mitten im Tool.
        # Eine neue Frage würde den offenen Tool-Aufruf ohne Ergebnis zurücklassen.
        # Deshalb hier abbrechen, BEVOR etwas gespeichert wird.
        if get_pending_proposal(graph, conversation.id) is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, 'Freigabe ausstehend')

    # 2. Frage des Users für den lesbaren Verlauf speichern
    db.add(Message(conversation_id=conversation.id, role='user', content=data.message))

    # 3. Graph aufrufen - thread_id ist die Unterhaltungs-ID
    config = _thread_config(conversation.id)
    # Startzeit in Python merken: Der Server-Default now() wäre der Beginn der Transaktion
    started_at = datetime.now(UTC)
    # user.id JETZT merken: Nach rollback() sind alle geladenen Objekte abgelaufen
    user_id = user.id
    try:
        result = graph.invoke({'messages': [HumanMessage(data.message)]}, config)
    except Exception as exc:
        # a) Erst zurückrollen: Frage und eine eventuell neue Unterhaltung verschwinden,
        #    der lesbare Verlauf bleibt wie vor dem Request.
        #    WICHTIG: rollback() VOR add(), sonst würde der Rollback den Lauf mit entfernen.
        db.rollback()
        # b) Dann den fehlgeschlagenen Lauf in der jetzt leeren Session anlegen
        db.add(AgentRun(
            agent_type='assistant',
            status='failed',
            user_id=user_id,
            # Bestehende Unterhaltung: deren id (sie existiert weiter).
            # Neue Unterhaltung: None, denn der Rollback hat sie entfernt.
            # Genau das steht schon in data.conversation_id.
            conversation_id=data.conversation_id,
            input={'message': data.message},
            # Kein build_run_output: Bei einer Exception gibt es kein result
            output={'error': {'type': type(exc).__name__, 'message': str(exc)}},
            started_at=started_at,
            finished_at=datetime.now(UTC),
        ))
        # c) Nur den Lauf festschreiben
        db.commit()
        # d) Fehler erneut auslösen: FastAPI antwortet weiter mit 500, nichts wird verschluckt
        raise
    # result['messages'] ist mit Checkpointer die GANZE Unterhaltung,
    # build_run_output nimmt sich nur den aktuellen Austausch heraus
    output = build_run_output(result['messages'])

    # 4. Hat der Graph im Tool create_incident angehalten?
    #    Dann steht der Vorschlag in result['__interrupt__'], und die letzte
    #    Nachricht ist der Tool-Aufruf des Modells mit leerem Text.
    interrupts = result.get('__interrupt__')
    proposal = interrupts[0].value if interrupts else None

    if proposal is None:
        # Normaler Austausch: Antwort des Modells, Lauf ist fertig
        answer = result['messages'][-1].content
        run_status = 'succeeded'
        finished_at = datetime.now(UTC)
    else:
        # Vorschlag: Antworttext vom Server, Lauf wartet auf die Entscheidung
        answer = _proposal_text(proposal)
        output = {**output, 'answer': answer, 'pending_approval': proposal}
        run_status = 'running'
        finished_at = None  # erst die Entscheidung schließt den Lauf ab

    # 5. Antwort speichern
    db.add(Message(conversation_id=conversation.id, role='assistant', content=answer))

    # 6. Lauf protokollieren, in derselben Session: ein commit für Verlauf und Protokoll
    db.add(AgentRun(
        agent_type='assistant',
        status=run_status,
        user_id=user.id,
        conversation_id=conversation.id,
        input={'message': data.message},
        output=output,
        started_at=started_at,
        finished_at=finished_at,
    ))

    # 7. Alles gemeinsam festschreiben
    db.commit()

    return ChatResponse(
        conversation_id=conversation.id,
        answer=answer,
        pending_approval=proposal,
        # Wie build_run_output: nur der aktuelle Austausch, nicht die ganze Unterhaltung
        sources=extract_sources(result['messages']),
    )


@router.get('/conversations', response_model=list[ConversationRead])
def list_conversations(db: DbSession, user: CurrentUser):
    query = (
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
    )
    return db.scalars(query).all()


@router.get('/conversations/{conversation_id}/messages', response_model=list[MessageRead])
def list_messages(conversation_id: int, db: DbSession, user: CurrentUser):
    get_own_conversation(db, conversation_id, user)  # nur zur Prüfung: 404, wenn fremd oder unbekannt
    query = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at, Message.id)
    )
    return db.scalars(query).all()


@router.get(
    '/conversations/{conversation_id}/pending-approval',
    response_model=IncidentProposal | None,
)
def pending_approval(conversation_id: int, db: DbSession, graph: AssistantGraph, user: CurrentUser):
    """Der Vorschlag, der in dieser Unterhaltung auf Freigabe wartet, sonst null."""
    get_own_conversation(db, conversation_id, user)  # 404, wenn fremd oder unbekannt
    return get_pending_proposal(graph, conversation_id)


@router.post('/conversations/{conversation_id}/approve', response_model=ChatResponse)
def approve(conversation_id: int, db: DbSession, graph: AssistantGraph, user: CurrentUser) -> ChatResponse:
    """Gibt den wartenden Vorschlag frei: Der Incident wird angelegt."""
    return _decide(conversation_id, user, approved=True, db=db, graph=graph)


@router.post('/conversations/{conversation_id}/reject', response_model=ChatResponse)
def reject(conversation_id: int, db: DbSession, graph: AssistantGraph, user: CurrentUser) -> ChatResponse:
    """Lehnt den wartenden Vorschlag ab: Es wird nichts angelegt."""
    return _decide(conversation_id, user, approved=False, db=db, graph=graph)


def _executed_tool_calls(graph: CompiledStateGraph, conversation_id: int) -> list[dict]:
    """
    Die Tool-Aufrufe dieses Austauschs, die vor einem Fehler schon ein Ergebnis hatten.

    Der Checkpointer hat den Zustand bis zum Fehler gespeichert, also auch die
    ToolMessage eines Tools, das noch lief. build_run_output schneidet nach der
    letzten HumanMessage; beim Fortsetzen kommt keine dazu, es sind also genau
    die Aufrufe dieses Austauschs. Ohne Ergebnis wurde ein Aufruf nicht ausgeführt.
    """
    try:
        state = graph.get_state(_thread_config(conversation_id))
        tool_calls = build_run_output(state.values['messages'])['tool_calls']
    except Exception:
        # Der ursprüngliche Fehler ist wichtiger: Ein zweiter darf ihn nicht verdecken
        return []
    return [call for call in tool_calls if call['result'] is not None]


def _decide(
        conversation_id: int,
        user: User,
        approved: bool,
        db: Session,
        graph: CompiledStateGraph,
) -> ChatResponse:
    """
    Gemeinsamer Ablauf für approve und reject.

    Prüfungen in fester Reihenfolge (der unbekannte User ergibt schon in
    CurrentUser 403): 404 fremde Unterhaltung → 403 Rolle (nur approve)
    → 409 nichts wartet. Danach den Graphen fortsetzen, Antwort speichern
    und den wartenden Lauf abschließen, alles mit einem commit().
    """
    # 1. Prüfungen
    conversation = get_own_conversation(db, conversation_id, user)
    if approved and user.role not in APPROVER_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, 'Keine Berechtigung zur Freigabe')
    if get_pending_proposal(graph, conversation.id) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, 'Keine Freigabe ausstehend')

    decision = 'approved' if approved else 'rejected'

    # 2. Den wartenden Lauf suchen: der neueste mit status running.
    #    Gibt es keinen (z. B. nach einem früheren Fehler), entsteht ein neuer,
    #    damit jede Ausführung des Graphen einen Lauf hat.
    run = db.scalars(
        select(AgentRun)
        .where(AgentRun.conversation_id == conversation.id, AgentRun.status == 'running')
        .order_by(AgentRun.id.desc())
        .limit(1)
    ).first()
    if run is None:
        run = AgentRun(
            agent_type='assistant',
            status='running',
            user_id=user.id,
            conversation_id=conversation.id,
            input={'decision': decision},
            started_at=datetime.now(UTC),
        )
        db.add(run)

    # Für den Fehlerfall JETZT merken: Nach rollback() sind geladene Objekte
    # abgelaufen. flush() vergibt einem neu angelegten Lauf seine id.
    db.flush()
    run_id = run.id
    user_id = user.id
    started_at = run.started_at

    # 3. Fortsetzen: interrupt() im Tool gibt jetzt {'approved': ...} zurück.
    #    Das Tool läuft dabei von vorn, liest die Plattform also ein zweites Mal.
    try:
        result = graph.invoke(
            Command(resume={'approved': approved}), _thread_config(conversation_id)
        )
    except Exception as exc:
        # Dasselbe Muster wie in chat: erst zurückrollen, dann nur den Lauf schreiben
        db.rollback()
        failed_run = db.get(AgentRun, run_id)
        if failed_run is None:
            # Der Lauf war neu und ist mit dem Rollback verschwunden: neu anlegen
            failed_run = AgentRun(
                agent_type='assistant',
                user_id=user_id,
                conversation_id=conversation_id,
                input={'decision': decision},
                started_at=started_at,
            )
            db.add(failed_run)
        failed_run.status = 'failed'
        failed_run.output = {
            'error': {'type': type(exc).__name__, 'message': str(exc)},
            'approval': {
                'decision': decision,
                'decided_by': user_id,
                'decided_at': datetime.now(UTC).isoformat(),
            },
            # Was vor dem Fehler schon passiert ist, z. B. ein angelegter Incident
            'tool_calls': _executed_tool_calls(graph, conversation_id),
        }
        failed_run.finished_at = datetime.now(UTC)
        db.commit()
        raise  # FastAPI antwortet mit 500

    # 4. Antwort bestimmen. Schlägt das Modell gleich wieder etwas vor,
    #    wartet der Graph erneut, und der Server baut wieder den Text.
    interrupts = result.get('__interrupt__')
    new_proposal = interrupts[0].value if interrupts else None
    answer = _proposal_text(new_proposal) if new_proposal else result['messages'][-1].content

    # 5. Lauf abschließen. build_run_output nimmt alles nach der letzten
    #    HumanMessage: den Tool-Aufruf, jetzt MIT Ergebnis, und die Endantwort.
    #    pending_approval fällt dabei weg, weil output neu gebaut wird.
    output = {
        **build_run_output(result['messages']),
        'answer': answer,
        'approval': {
            'decision': decision,
            'decided_by': user.id,
            'decided_at': datetime.now(UTC).isoformat(),
        },
    }
    if new_proposal is None:
        run.status = 'succeeded'
        run.finished_at = datetime.now(UTC)
    else:
        output['pending_approval'] = new_proposal  # Lauf wartet weiter
    run.output = output

    # 6. Antwort in den lesbaren Verlauf, dann alles gemeinsam festschreiben
    db.add(Message(conversation_id=conversation.id, role='assistant', content=answer))
    db.commit()

    # Ohne sources: Nach einer Entscheidung wird nicht gesucht. Suchen VOR dem Vorschlag
    # gehören zur Antwort von /chat und standen dort schon.
    return ChatResponse(
        conversation_id=conversation.id,
        answer=answer,
        pending_approval=new_proposal,
    )
