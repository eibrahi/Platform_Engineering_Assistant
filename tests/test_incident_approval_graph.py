from contextlib import nullcontext

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import func, select

from app.assistant.graph import build_graph
from app.models import Incident, Platform
from tests.conftest import FakeToolModel

# Jeder Test nutzt einen eigenen Thread im InMemorySaver
CONFIG = {'configurable': {'thread_id': 'test-approval'}}


def count_incidents(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(Incident))


def make_platform(db_session) -> Platform:
    platform = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(platform)
    db_session.flush()
    return platform


def make_graph(db_session, *answers):
    """
    Graph mit Fake-Modell und InMemorySaver.
    Ohne Checkpointer kann interrupt() nicht anhalten, denn der Graph muss
    seinen Zustand bis zum Fortsetzen irgendwo speichern.
    """
    model = FakeToolModel(messages=iter(answers))
    return build_graph(
        checkpointer=InMemorySaver(),
        model=model,
        session_factory=lambda: nullcontext(db_session),
    )


def create_call(platform_id: int) -> AIMessage:
    """Die Modellantwort, die das Tool create_incident anfordert."""
    return AIMessage(content='', tool_calls=[{
        'name': 'create_incident',
        'args': {'platform_id': platform_id, 'title': 'Job customer_load schlägt fehl',
                 'severity': 'high'},
        'id': 'call_1',
    }])


from contextlib import nullcontext

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import func, select

from app.assistant.graph import build_graph
from app.models import Incident, Platform
from tests.conftest import FakeToolModel

# Jeder Test nutzt einen eigenen Thread im InMemorySaver
CONFIG = {'configurable': {'thread_id': 'test-approval'}}


def count_incidents(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(Incident))


def make_platform(db_session) -> Platform:
    platform = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(platform)
    db_session.flush()
    return platform


def make_graph(db_session, *answers):
    """
    Graph mit Fake-Modell und InMemorySaver.
    Ohne Checkpointer kann interrupt() nicht anhalten, denn der Graph muss
    seinen Zustand bis zum Fortsetzen irgendwo speichern.
    """
    model = FakeToolModel(messages=iter(answers))
    return build_graph(
        checkpointer=InMemorySaver(),
        model=model,
        session_factory=lambda: nullcontext(db_session),
    )


def create_call(platform_id: int) -> AIMessage:
    """Die Modellantwort, die das Tool create_incident anfordert."""
    return AIMessage(content='', tool_calls=[{
        'name': 'create_incident',
        'args': {'platform_id': platform_id, 'title': 'Job customer_load schlägt fehl',
                 'severity': 'high'},
        'id': 'call_1',
    }])


def test_proposal_waits_for_approval(db_session):
    # 1. Vorbereiten
    platform = make_platform(db_session)
    before = count_incidents(db_session)
    graph = make_graph(db_session, create_call(platform.id))

    # 2. Ausführen: Der Graph hält im Tool an
    result = graph.invoke({'messages': [HumanMessage('Leg einen Incident an')]}, CONFIG)

    # 3. Prüfen: Vorschlag mit allen Werten, aber noch kein Incident
    assert '__interrupt__' in result
    assert result['__interrupt__'][0].value == {
        'platform_id': platform.id,
        'platform_name': 'DBTX_Prod',
        'title': 'Job customer_load schlägt fehl',
        'description': None,
        'severity': 'high',
    }
    assert graph.get_state(CONFIG).next == ('tools',)
    assert count_incidents(db_session) == before


def test_unknown_platform_no_interrupt(db_session):
    # 1. Vorbereiten: Es gibt keine Plattform 999999
    graph = make_graph(
        db_session,
        create_call(999999),
        AIMessage(content='Die Plattform gibt es nicht.'),
    )

    # 2. Ausführen
    result = graph.invoke({'messages': [HumanMessage('Leg einen Incident an')]}, CONFIG)

    # 3. Prüfen: kein Interrupt, die Meldung ging als ToolMessage ans Modell
    assert '__interrupt__' not in result
    tool_messages = [m for m in result['messages'] if isinstance(m, ToolMessage)]
    assert tool_messages[0].content == 'Plattform 999999 nicht gefunden'
    assert result['messages'][-1].content == 'Die Plattform gibt es nicht.'


def test_approve_creates_exactly_one_incident(db_session):
    # 1. Vorbereiten: anhalten lassen
    platform = make_platform(db_session)
    before = count_incidents(db_session)
    graph = make_graph(
        db_session,
        create_call(platform.id),
        AIMessage(content='Der Incident ist angelegt.'),
    )
    graph.invoke({'messages': [HumanMessage('Leg einen Incident an')]}, CONFIG)

    # 2. Ausführen: freigeben. Das Tool läuft dabei ein zweites Mal von vorn.
    result = graph.invoke(Command(resume={'approved': True}), CONFIG)

    # 3. Prüfen: genau EIN neuer Incident, offen, mit den Werten aus dem Vorschlag
    assert count_incidents(db_session) == before + 1
    incident = db_session.scalars(
        select(Incident).where(Incident.platform_id == platform.id)
    ).one()
    assert incident.title == 'Job customer_load schlägt fehl'
    assert incident.severity == 'high'
    assert incident.status == 'open'

    tool_messages = [m for m in result['messages'] if isinstance(m, ToolMessage)]
    assert tool_messages[-1].content == f'Incident {incident.id} angelegt: {incident.title}'
    assert result['messages'][-1].content == 'Der Incident ist angelegt.'


def test_reject_creates_nothing(db_session):
    # 1. Vorbereiten
    platform = make_platform(db_session)
    before = count_incidents(db_session)
    graph = make_graph(
        db_session,
        create_call(platform.id),
        AIMessage(content='Ich habe nichts angelegt.'),
    )
    graph.invoke({'messages': [HumanMessage('Leg einen Incident an')]}, CONFIG)

    # 2. Ausführen: ablehnen
    result = graph.invoke(Command(resume={'approved': False}), CONFIG)

    # 3. Prüfen: kein neuer Incident, das Modell bekam die Ablehnung
    assert count_incidents(db_session) == before
    tool_messages = [m for m in result['messages'] if isinstance(m, ToolMessage)]
    assert tool_messages[-1].content == 'Vom Benutzer abgelehnt. Es wurde nichts angelegt.'
