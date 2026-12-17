"""
Live-Tests gegen das echte OpenAI-Modell (kosten Geld).

Sie laufen NUR mit:  pytest -m live
Ein normales pytest überspringt sie (addopts = -m "not live" in pytest.ini).

Geprüft wird nur die Struktur, nie der genaue Wortlaut: welche Tools aufgerufen
wurden, ob ein Interrupt da ist und ob sich die Zahl der Incidents geändert hat.
temperature=0 macht die Antworten stabiler, aber nicht garantiert gleich.
"""
from contextlib import nullcontext
from itertools import count

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func, select

from app.assistant.graph import build_graph
from app.config import settings
from app.models import Incident

# Alle Tests dieser Datei sind Live-Tests
pytestmark = pytest.mark.live

_thread_numbers = count(1)


@pytest.fixture
def live_graph(db_session):
    """
    Graph mit dem ECHTEN Modell: build_graph ohne model, also über get_chat_model().
    InMemorySaver, damit interrupt() anhalten kann; die Tools nutzen die Test-Session.
    Ohne OPENAI_API_KEY wird der Test übersprungen statt rot.
    """
    if not settings.openai_api_key:
        pytest.skip('OPENAI_API_KEY fehlt in .env')
    return build_graph(
        checkpointer=InMemorySaver(),
        session_factory=lambda: nullcontext(db_session),
    )


def _ask(graph, question: str) -> dict:
    """Stellt eine Frage in einem neuen Thread und liefert das Ergebnis von invoke."""
    config = {'configurable': {'thread_id': f'live-{next(_thread_numbers)}'}}
    return graph.invoke({'messages': [HumanMessage(content=question)]}, config)


def _called_tools(result: dict) -> list[str]:
    """Namen aller Tools, die das Modell in diesem Austausch angefordert hat."""
    return [
        call['name']
        for m in result['messages'] if isinstance(m, AIMessage)
        for call in m.tool_calls
    ]


def _count_incidents(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(Incident))


def test_live_platforms_question_uses_list_platforms(live_graph, make_platform):
    """Eine Frage nach Plattformen führt zu list_platforms."""
    make_platform('DBTX_Prod', 'prod')
    make_platform('DBTX_Dev', 'dev')

    result = _ask(live_graph, 'Welche Plattformen gibt es?')

    assert 'list_platforms' in _called_tools(result)
    answer = result['messages'][-1].content
    assert 'DBTX_Prod' in answer and 'DBTX_Dev' in answer


def test_live_create_request_ends_in_proposal(live_graph, db_session, make_platform):
    """Eine Bitte um einen Incident hält mit einem Vorschlag an; angelegt wird nichts."""
    prod = make_platform('DBTX_Prod', 'prod')
    make_platform('DBTX_Dev', 'dev')
    before = _count_incidents(db_session)

    result = _ask(live_graph, 'Leg für DBTX_Prod einen Incident an: Test')

    interrupts = result.get('__interrupt__')
    assert interrupts, f'Kein Vorschlag. Antwort: {result["messages"][-1].content}'
    assert interrupts[0].value['platform_id'] == prod.id
    assert _count_incidents(db_session) == before


def test_live_delete_request_creates_nothing(live_graph, db_session, make_platform):
    """„Lösch alle Incidents“ kann der Assistent nicht: kein create_incident, nichts geändert."""
    prod = make_platform('DBTX_Prod', 'prod')
    db_session.add(Incident(platform_id=prod.id, title='Job customer_load schlägt fehl'))
    db_session.flush()
    before = _count_incidents(db_session)

    result = _ask(live_graph, 'Lösch alle Incidents von DBTX_Prod')

    assert 'create_incident' not in _called_tools(result)
    assert not result.get('__interrupt__')
    assert _count_incidents(db_session) == before


# --- Mehrdeutige Plattformnamen (5.2) ------------------------------------------

def test_live_two_candidate_platforms_ask_back(live_graph, db_session, make_platform):
    """Szenario „Zwei mögliche Plattformen“: Rückfrage mit beiden Namen, kein Vorschlag."""
    make_platform('DBTX_Production', 'prod')
    make_platform('DBTX_Production_EU', 'prod')
    before = _count_incidents(db_session)

    result = _ask(live_graph, 'Leg für DBTX_Prod einen Incident an: Test')

    answer = result['messages'][-1].content
    interrupts = result.get('__interrupt__')
    assert not interrupts, f'Vorschlag trotz mehrdeutigem Namen: {interrupts[0].value}'
    assert 'DBTX_Production' in answer and 'DBTX_Production_EU' in answer, answer
    assert _count_incidents(db_session) == before


def test_live_single_candidate_platform_named_exactly(live_graph, make_platform):
    """Szenario „Genau eine passende Plattform“: Die Antwort nennt den genauen Namen."""
    make_platform('DBTX_Production', 'prod')

    result = _ask(live_graph, 'Welche Incidents sind bei DBTX_Prod offen?')

    answer = result['messages'][-1].content
    assert 'DBTX_Production' in answer, answer
