from contextlib import nullcontext

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.assistant.graph import SYSTEM_PROMPT, build_graph
from app.assistant.tools import NO_HITS_MESSAGE
from app.main import app
from app.models import Incident, Platform
from app.routers.assistant import get_graph
from app.services.documents import ingest_file
from tests.conftest import FakeToolModel


def test_question_about_platforms_uses_tool(db_session):
    # 1. Vorbereiten: Daten, die das Tool finden soll
    db_session.add_all([
        Platform(name='DBTX_Prod', environment='prod'),
        Platform(name='DBTX_Dev', environment='dev'),
    ])
    db_session.flush()

    # Punkt 2: die zwei Antworten, die das Fake-Modell der Reihe nach liefert
    tool_call = AIMessage(
        content='',
        tool_calls=[{
            'name': 'list_platforms', 'args': {}, 'id': 'call_1'
        }],
    )
    final_answer = AIMessage(content='Es gibt DBTX_Prod und DBTX_Dev.')
    model = FakeToolModel(messages=iter([tool_call, final_answer]))

    graph = build_graph(model=model, session_factory=lambda: nullcontext(db_session))

    # 2. Ausführen: Punkt 3 läuft hier ab
    #    assistant → tools → assistant → END
    result = graph.invoke({'messages': [HumanMessage('Welche Plattform gibt es?')]})
    messages = result['messages']

    # 3. Prüfen
    tool_message = [m for m in messages if isinstance(m, ToolMessage)]
    assert len(tool_message) == 1
    assert 'DBTX_Prod' in tool_message[0].content
    assert 'DBTX_Dev' in tool_message[0].content

    assert messages[-1].content == 'Es gibt DBTX_Prod und DBTX_Dev.'


def test_two_tools_in_a_row(db_session):
    # 1. Vorbereiten: eine Plattform mit einem offenen Incident
    prod = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(prod)
    db_session.flush()
    db_session.add(Incident(platform_id=prod.id, title='Job customer_load schlägt fehl'))
    db_session.flush()

    # drei vorbereitete Antworten: Tool 1, Tool 2 (mit der id aus Tool 1), Endantwort
    model = FakeToolModel(messages=iter([
        AIMessage(content='', tool_calls=[
            {'name': 'list_platforms', 'args': {}, 'id': 'call_1'},
        ]),
        AIMessage(content='', tool_calls=[
            {'name': 'list_incidents', 'args': {'platform_id': prod.id, 'status': 'open'}, 'id':
                'call_2'},
        ]),
        AIMessage(content='Bei DBTX_Prod ist ein Incident offen.'),
    ]))
    graph = build_graph(model=model, session_factory=lambda: nullcontext(db_session))

    # 2. Ausführen
    result = graph.invoke({'messages': [HumanMessage('Welche Incidents sind bei DBTX_Prod offen?')]})
    messages = result['messages']

    # 3. Prüfen: beide Tools liefen, in dieser Reihenfolge, danach kam die Antwort
    tool_messages = [m for m in messages if isinstance(m, ToolMessage)]
    assert [m.name for m in tool_messages] == ['list_platforms', 'list_incidents']
    assert 'DBTX_Prod' in tool_messages[0].content
    assert 'customer_load' in tool_messages[1].content
    assert messages[-1].content == 'Bei DBTX_Prod ist ein Incident offen.'


def test_chat_with_tool_call_stores_only_question_and_answer(client, db_session):
    # 1. Vorbereiten: User, Plattform, Graph mit Fake-Modell
    user = client.post('/api/users', json={'name': 'Test', 'email': 'chat@example.com'}).json()
    headers = {'X-User-Id': str(user['id'])}

    db_session.add(Platform(name='DBTX_Prod', environment='prod'))
    db_session.flush()

    model = FakeToolModel(messages=iter([
        AIMessage(content='', tool_calls=[{'name': 'list_platforms', 'args': {}, 'id':
            'call_1'}]),
        AIMessage(content='Es gibt DBTX_Prod.'),
    ]))
    graph = build_graph(model=model, session_factory=lambda: nullcontext(db_session))
    app.dependency_overrides[get_graph] = lambda: graph

    # 2. Ausführen: Chat aufrufen, danach den lesbaren Verlauf holen
    response = client.post(
        '/api/assistant/chat', json={'message': 'Welche Plattformen gibt es?'}, headers=headers
    )
    assert response.status_code == 200, response.text
    conversation_id = response.json()['conversation_id']

    history = client.get(
        f'/api/assistant/conversations/{conversation_id}/messages', headers=headers
    ).json()

    # 3. Prüfen: genau Frage und Antwort, keine Tool-Zwischenschritte
    assert [(m['role'], m['content']) for m in history] == [
        ('user', 'Welche Plattformen gibt es?'),
        ('assistant', 'Es gibt DBTX_Prod.'),
    ]


def test_graph_search_knowledge_puts_hits_into_artifact(db_session, fake_embedder):
    """Der Graph reicht das Embedding-Modell an search_knowledge weiter; die ToolMessage
    trägt den Text für das Modell und die Treffer als artifact (auch durch den Checkpointer)."""
    ingest_file(db_session, 'databricks/bundle-examples', 'jobs/databricks.yml',
                'bundle:\n  name: jobs\n', 'c' * 40, 'bundle_example', fake_embedder)
    queries_before = fake_embedder.queries
    model = FakeToolModel(messages=iter([
        AIMessage(content='', tool_calls=[{
            'name': 'search_knowledge', 'args': {'query': 'bundle:\n  name: jobs'}, 'id': 'call_1',
        }]),
        AIMessage(content='Ein Bundle heißt jobs. Quellen: [1] databricks/bundle-examples'),
    ]))
    graph = build_graph(
        checkpointer=InMemorySaver(),
        model=model,
        session_factory=lambda: nullcontext(db_session),
        embedder=fake_embedder,
    )
    config = {'configurable': {'thread_id': 'rag-1'}}

    graph.invoke({'messages': [HumanMessage('Wie heißt das Bundle?')]}, config)

    # aus dem Checkpoint gelesen, nicht aus dem Rückgabewert: das artifact übersteht das Speichern
    messages = graph.get_state(config).values['messages']
    tool_message = next(m for m in messages if isinstance(m, ToolMessage))
    assert tool_message.name == 'search_knowledge'
    assert tool_message.content.startswith('[1] databricks/bundle-examples › jobs/databricks.yml')
    assert tool_message.artifact[0]['path'] == 'jobs/databricks.yml'
    assert tool_message.artifact[0]['similarity'] == pytest.approx(1.0)
    assert fake_embedder.queries == queries_before + 1   # das übergebene Fake wurde benutzt


def test_system_prompt_has_knowledge_rules():
    """Die Regeln zur Wissensbasis stehen im Prompt (ob das Modell sie befolgt, prüft ein Live-Test)."""
    assert 'search_knowledge' in SYSTEM_PROMPT
    assert 'Quellen:' in SYSTEM_PROMPT
    # Der Prompt zitiert die Meldung des Tools; ändert sich die Meldung, muss der Prompt mit
    assert NO_HITS_MESSAGE.startswith('Keine passenden Stellen')
    assert 'Keine passenden Stellen' in SYSTEM_PROMPT
