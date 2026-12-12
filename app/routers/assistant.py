from datetime import UTC, datetime
from typing import Annotated

# Header fällt weg: Der einzige Header-Parameter saß in get_current_user, und der ist umgezogen
from fastapi import APIRouter, Depends, HTTPException, Request, status
from langchain_core.messages import HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

# User bleibt: get_own_conversation verwendet ihn als Typ
from app.models import AgentRun, Conversation, Message, User
# CurrentUser kommt jetzt aus common.py, genau wie DbSession
from app.routers.common import CurrentUser, DbSession
from app.schemas.assistant import ChatRequest, ChatResponse, ConversationRead, MessageRead
from app.services.agent_runs import build_run_output

router = APIRouter(prefix='/api/assistant', tags=['assistant'])


def get_graph(request: Request) -> CompiledStateGraph:
    return request.app.state.graph


AssistantGraph = Annotated[CompiledStateGraph, Depends(get_graph)]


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

    # 2. Frage des Users für den lesbaren Verlauf speichern
    db.add(Message(conversation_id=conversation.id, role='user', content=data.message))

    # 3. Graph aufrufen - thread_id ist die Unterhaltungs-ID
    config = {'configurable': {'thread_id': str(conversation.id)}}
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
    answer = result['messages'][-1].content

    # 4. Antwort speichern
    db.add(Message(conversation_id=conversation.id, role='assistant', content=answer))

    # 5. Lauf protokollieren, in derselben Session: ein commit für Verlauf und Protokoll
    db.add(AgentRun(
        agent_type='assistant',
        status='succeeded',
        user_id=user.id,
        conversation_id=conversation.id,
        input={'message': data.message},
        # result['messages'] ist mit Checkpointer die GANZE Unterhaltung,
        # build_run_output nimmt sich nur den aktuellen Austausch heraus
        output=build_run_output(result['messages']),
        started_at=started_at,
        finished_at=datetime.now(UTC),
    ))

    # 6. Alles gemeinsam festschreiben
    db.commit()

    return ChatResponse(conversation_id=conversation.id, answer=answer)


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
