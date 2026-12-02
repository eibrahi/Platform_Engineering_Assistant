from contextlib import nullcontext

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.assistant.graph import build_graph
from app.main import app
from app.models import Incident, Platform
from app.routers.assistant import  get_graph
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
