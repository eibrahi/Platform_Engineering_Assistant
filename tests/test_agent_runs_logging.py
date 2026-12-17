"""Tests für das Protokollieren der Läufe im Chat-Endpunkt (Erfolg und Fehler)."""
from langchain_core.messages import AIMessage
from sqlalchemy import select

from app.models import AgentRun, Conversation, Incident, Message
from tests.conftest import FailingModel


def test_successful_exchange_creates_one_run(client, db_session, make_user, install_graph):
    """Szenario „Erfolgreicher Austausch“: genau ein Lauf mit allen Feldern."""
    # Arrange: Das Modell antwortet ohne Tool
    user_id, headers = make_user()
    install_graph(AIMessage(content='Hallo!'))

    # Act
    response = client.post('/api/assistant/chat', json={'message': 'Hi'}, headers=headers)
    assert response.status_code == 200, response.text
    conversation_id = response.json()['conversation_id']

    # Assert: Der Endpunkt nutzt dieselbe db_session (Override in conftest),
    # deshalb sehen wir den Lauf hier direkt
    runs = db_session.scalars(select(AgentRun)).all()
    assert len(runs) == 1  # genau einer, nicht einer pro Modell-Aufruf
    run = runs[0]
    assert run.agent_type == 'assistant'
    assert run.status == 'succeeded'
    assert run.user_id == user_id
    assert run.conversation_id == conversation_id
    assert run.input == {'message': 'Hi'}
    assert run.output['answer'] == 'Hallo!'
    assert run.finished_at > run.started_at


def test_two_questions_create_two_runs_in_same_conversation(
        client, db_session, make_user, install_graph,
):
    """Szenario „Mehrere Fragen“: zwei Läufe mit derselben conversation_id."""
    # Arrange: install_graph nutzt einen InMemorySaver, damit die zweite Frage den
    # ersten Austausch im State hat, so wie im echten Betrieb mit PostgresSaver
    _, headers = make_user()
    install_graph(AIMessage(content='Antwort 1'), AIMessage(content='Antwort 2'))

    # Act: zweite Frage in derselben Unterhaltung
    first = client.post('/api/assistant/chat', json={'message': 'Frage 1'}, headers=headers)
    conversation_id = first.json()['conversation_id']
    second = client.post(
        '/api/assistant/chat',
        json={'message': 'Frage 2', 'conversation_id': conversation_id},
        headers=headers,
    )
    assert second.status_code == 200, second.text

    # Assert: Reihenfolge über id, weil started_at in Python gesetzt wird und beide sehr nah liegen
    runs = db_session.scalars(select(AgentRun).order_by(AgentRun.id)).all()
    assert [r.conversation_id for r in runs] == [conversation_id, conversation_id]
    assert [r.input['message'] for r in runs] == ['Frage 1', 'Frage 2']
    # Lauf 2 enthält trotz Checkpointer nur seine eigene Antwort
    assert [r.output['answer'] for r in runs] == ['Antwort 1', 'Antwort 2']


def _existing_conversation(db_session, user_id):
    """Legt eine Unterhaltung mit einem früheren Austausch an und schreibt sie fest."""
    conversation = Conversation(user_id=user_id)
    db_session.add(conversation)
    db_session.flush()  # vergibt conversation.id
    db_session.add(Message(conversation_id=conversation.id, role='user', content='Alte Frage'))
    db_session.add(Message(conversation_id=conversation.id, role='assistant', content='Alte Antwort'))
    # commit ist nötig: Der rollback() im Endpunkt rollt alles seit dem letzten commit zurück.
    # Ohne commit wäre die Unterhaltung danach weg (im Test nur bis zum Savepoint).
    db_session.commit()
    return conversation.id


def test_model_error_creates_failed_run(failing_client, db_session, make_user, install_graph):
    """Szenario „Modell wirft einen Fehler“: 500 und ein Lauf mit status failed."""
    user_id, headers = make_user()
    conversation_id = _existing_conversation(db_session, user_id)
    # Modell wirft sofort. install_graph bringt einen InMemorySaver mit: Den braucht
    # chat bei bestehender Unterhaltung, weil es zuerst get_state() aufruft.
    install_graph(model_cls=FailingModel)

    response = failing_client.post(
        '/api/assistant/chat',
        json={'message': 'Hi', 'conversation_id': conversation_id},
        headers=headers,
    )

    assert response.status_code == 500
    run = db_session.scalars(select(AgentRun)).one()  # .one(): genau ein Lauf, sonst Fehler
    assert run.status == 'failed'
    assert run.user_id == user_id
    assert run.conversation_id == conversation_id
    assert run.input == {'message': 'Hi'}
    assert run.output == {'error': {'type': 'RuntimeError', 'message': 'OpenAI nicht erreichbar'}}
    assert run.finished_at is not None


def test_error_in_new_conversation(failing_client, db_session, make_user, install_graph):
    """Szenario „Fehler in neuer Unterhaltung“: keine Unterhaltung, conversation_id null."""
    user_id, headers = make_user()
    install_graph(model_cls=FailingModel)

    response = failing_client.post('/api/assistant/chat', json={'message': 'Hi'}, headers=headers)

    assert response.status_code == 500
    # Der Rollback hat die per flush angelegte Unterhaltung wieder entfernt
    conversations = db_session.scalars(
        select(Conversation).where(Conversation.user_id == user_id)
    ).all()
    assert conversations == []
    run = db_session.scalars(select(AgentRun)).one()
    assert run.conversation_id is None
    assert run.user_id == user_id


def test_failed_exchange_adds_no_messages(failing_client, db_session, make_user, install_graph):
    """Szenario „Fehlgeschlagener Austausch“ (assistant-chat): 500, keine neue Zeile in messages."""
    user_id, headers = make_user()
    conversation_id = _existing_conversation(db_session, user_id)
    install_graph(model_cls=FailingModel)

    response = failing_client.post(
        '/api/assistant/chat',
        json={'message': 'Neue Frage', 'conversation_id': conversation_id},
        headers=headers,
    )

    assert response.status_code == 500
    # Nur der alte Austausch, "Neue Frage" wurde zurückgerollt
    contents = db_session.scalars(
        select(Message.content)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
    ).all()
    assert contents == ['Alte Frage', 'Alte Antwort']


def test_two_tools_in_a_row_are_logged_via_chat(
        client, db_session, make_user, make_platform, install_graph,
):
    """Szenario „Zwei Tools nacheinander“ über den echten Chat-Endpunkt."""
    # Arrange: eine Plattform mit einem offenen Incident, damit beide Tools echte Daten liefern
    _, headers = make_user()
    prod = make_platform()
    db_session.add(Incident(platform_id=prod.id, title='Job customer_load schlägt fehl'))
    db_session.flush()

    # Drei Modell-Aufrufe: Tool 1, Tool 2 (mit der id aus Tool 1), Endantwort
    # Die Tools bekommen über install_graph dieselbe Test-Session und sehen die Daten von oben
    install_graph(
        AIMessage(content='', tool_calls=[
            {'name': 'list_platforms', 'args': {}, 'id': 'call_1'},
        ]),
        AIMessage(content='', tool_calls=[
            {'name': 'list_incidents', 'args': {'platform_id': prod.id, 'status': 'open'}, 'id': 'call_2'},
        ]),
        AIMessage(content='Bei DBTX_Prod ist ein Incident offen.'),
    )

    # Act
    response = client.post(
        '/api/assistant/chat',
        json={'message': 'Welche Incidents sind bei DBTX_Prod offen?'},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    # Assert: ein Lauf, beide Aufrufe in Reihenfolge, mit Argumenten und Ergebnis
    run = db_session.scalars(select(AgentRun)).one()
    tool_calls = run.output['tool_calls']
    assert [c['name'] for c in tool_calls] == ['list_platforms', 'list_incidents']
    assert tool_calls[0]['args'] == {}
    assert tool_calls[1]['args'] == {'platform_id': prod.id, 'status': 'open'}
    # result ist der Text, den das Modell bekommen hat (laut Spec: enthält die Plattformen)
    assert 'DBTX_Prod' in tool_calls[0]['result']
    assert 'customer_load' in tool_calls[1]['result']
    assert run.output['answer'] == 'Bei DBTX_Prod ist ein Incident offen.'
