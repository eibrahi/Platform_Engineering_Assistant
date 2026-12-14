"""Tests für Vorschläge im Chat-Endpunkt (Freigabe mit interrupt())."""
from contextlib import nullcontext

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func, select

from app.assistant.graph import build_graph
from app.main import app
from app.models import AgentRun, Incident, Message, Platform
from app.routers.assistant import get_graph, get_pending_proposal
from tests.conftest import FakeToolModel, ToolThenFailModel

QUESTION = 'Leg für DBTX_Prod einen Incident an: Job customer_load schlägt fehl'


def _create_user(client, email, role='platform_engineer'):
    """Legt einen User über die API an und liefert die Header für den Chat."""
    user = client.post('/api/users', json={'name': 'Test', 'email': email, 'role': role}).json()
    return {'X-User-Id': str(user['id'])}


def _make_platform(db_session) -> Platform:
    platform = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(platform)
    db_session.flush()
    return platform


def _install_graph(db_session, *answers):
    """
    Setzt einen Graphen mit Fake-Modell und InMemorySaver als get_graph ein.
    Die vorbereiteten Antworten reichen über das Fortsetzen hinweg:
    erst der Tool-Aufruf, nach der Entscheidung die Endantwort.
    """
    graph = build_graph(
        checkpointer=InMemorySaver(),
        model=FakeToolModel(messages=iter(answers)),
        session_factory=lambda: nullcontext(db_session),
    )
    app.dependency_overrides[get_graph] = lambda: graph
    return graph


def _create_call(platform_id: int) -> AIMessage:
    """Die Modellantwort, die das Tool create_incident anfordert."""
    return AIMessage(content='', tool_calls=[{
        'name': 'create_incident',
        'args': {'platform_id': platform_id, 'title': 'Job customer_load schlägt fehl'},
        'id': 'call_1',
    }])


def _count_incidents(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(Incident))


def test_assistant_proposes_incident(client, db_session):
    """Szenario „Assistent schlägt einen Incident vor“."""
    # 1. Vorbereiten
    headers = _create_user(client, 'propose@example.com')
    platform = _make_platform(db_session)
    before = _count_incidents(db_session)
    graph = _install_graph(db_session, _create_call(platform.id))

    # 2. Ausführen
    response = client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)

    # 3. Prüfen: Vorschlag in der Antwort, aber noch kein Incident
    assert response.status_code == 200, response.text
    data = response.json()
    expected = {
        'platform_id': platform.id,
        'platform_name': 'DBTX_Prod',
        'title': 'Job customer_load schlägt fehl',
        'description': None,
        'severity': 'medium',
    }
    assert data['pending_approval'] == expected
    assert 'Bitte freigeben oder ablehnen' in data['answer']
    assert _count_incidents(db_session) == before
    # Der Graph wartet wirklich: get_pending_proposal findet denselben Vorschlag
    assert get_pending_proposal(graph, data['conversation_id']) == expected


def test_answer_without_proposal(client, db_session):
    """Szenario „Antwort ohne Vorschlag“: pending_approval ist null."""
    headers = _create_user(client, 'noproposal@example.com')
    _install_graph(db_session, AIMessage(content='Hallo!'))

    response = client.post('/api/assistant/chat', json={'message': 'Hi'}, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()['pending_approval'] is None
    assert response.json()['answer'] == 'Hallo!'


def test_unknown_platform(client, db_session):
    """Szenario „Unbekannte Plattform“: kein Vorschlag, kein Incident."""
    headers = _create_user(client, 'unknown@example.com')
    before = _count_incidents(db_session)
    _install_graph(
        db_session,
        _create_call(999999),
        AIMessage(content='Die Plattform 999999 gibt es nicht.'),
    )

    response = client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()['pending_approval'] is None
    assert response.json()['answer'] == 'Die Plattform 999999 gibt es nicht.'
    assert _count_incidents(db_session) == before


def test_proposal_in_history(client, db_session):
    """Szenario „Vorschlag im Verlauf“: Frage und Vorschlagstext in messages."""
    headers = _create_user(client, 'history@example.com')
    platform = _make_platform(db_session)
    _install_graph(db_session, _create_call(platform.id))

    response = client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)
    conversation_id = response.json()['conversation_id']

    messages = db_session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
    ).all()
    assert [m.role for m in messages] == ['user', 'assistant']
    assert messages[0].content == QUESTION
    assert 'Job customer_load schlägt fehl' in messages[1].content
    assert messages[1].content == response.json()['answer']


def test_exchange_with_proposal_creates_running_run(client, db_session):
    """Szenario „Austausch endet mit Vorschlag“ (agent-runs)."""
    headers = _create_user(client, 'running@example.com')
    platform = _make_platform(db_session)
    _install_graph(db_session, _create_call(platform.id))

    response = client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)
    conversation_id = response.json()['conversation_id']

    runs = db_session.scalars(
        select(AgentRun).where(AgentRun.conversation_id == conversation_id)
    ).all()
    assert len(runs) == 1
    run = runs[0]
    assert run.status == 'running'
    assert run.finished_at is None
    assert run.output['pending_approval'] == response.json()['pending_approval']
    assert run.output['answer'] == response.json()['answer']
    # Der Tool-Aufruf ist protokolliert, hat aber noch kein Ergebnis
    assert run.output['tool_calls'] == [{
        'name': 'create_incident',
        'args': {'platform_id': platform.id, 'title': 'Job customer_load schlägt fehl'},
        'result': None,
    }]


def test_question_while_waiting_is_blocked(client, db_session):
    """Szenario „Frage während des Wartens“: 409, nichts wird gespeichert."""
    # 1. Vorbereiten: ein Austausch, der mit einem Vorschlag endet
    headers = _create_user(client, 'blocked@example.com')
    platform = _make_platform(db_session)
    _install_graph(db_session, _create_call(platform.id))
    first = client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)
    conversation_id = first.json()['conversation_id']

    # 2. Ausführen: neue Frage in derselben Unterhaltung, ohne zu entscheiden
    response = client.post(
        '/api/assistant/chat',
        json={'message': 'Und was ist mit DBTX_Dev?', 'conversation_id': conversation_id},
        headers=headers,
    )

    # 3. Prüfen: 409 mit Meldung, keine neue Zeile in messages, kein neuer Lauf
    assert response.status_code == 409
    assert response.json()['detail'] == 'Freigabe ausstehend'
    roles = db_session.scalars(
        select(Message.role).where(Message.conversation_id == conversation_id)
    ).all()
    assert len(roles) == 2  # nur Frage und Vorschlag aus Schritt 1
    runs = db_session.scalars(
        select(AgentRun).where(AgentRun.conversation_id == conversation_id)
    ).all()
    assert len(runs) == 1


# --- 4.1 Ausstehenden Vorschlag abfragen -------------------------------------

def _propose(client, db_session, email, role='platform_engineer', final='Erledigt.'):
    """
    Führt einen Austausch bis zum Vorschlag aus.
    final ist die Antwort, die das Modell NACH der Entscheidung gibt.
    Liefert Header, conversation_id, Plattform und die Chat-Antwort.
    """
    headers = _create_user(client, email, role)
    platform = _make_platform(db_session)
    _install_graph(db_session, _create_call(platform.id), AIMessage(content=final))
    response = client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)
    assert response.status_code == 200, response.text
    return headers, response.json()['conversation_id'], platform, response.json()


def test_pending_approval_returns_proposal(client, db_session):
    """Szenario „Vorschlag steht aus“: dieselben Werte wie in der Chat-Antwort."""
    headers, conversation_id, _, chat_data = _propose(client, db_session, 'pending@example.com')

    response = client.get(
        f'/api/assistant/conversations/{conversation_id}/pending-approval', headers=headers
    )

    assert response.status_code == 200, response.text
    assert response.json() == chat_data['pending_approval']


def test_pending_approval_none(client, db_session):
    """Szenario „Nichts steht aus“: 200 und null."""
    headers = _create_user(client, 'nothing@example.com')
    _install_graph(db_session, AIMessage(content='Hallo!'))
    chat = client.post('/api/assistant/chat', json={'message': 'Hi'}, headers=headers)
    conversation_id = chat.json()['conversation_id']

    response = client.get(
        f'/api/assistant/conversations/{conversation_id}/pending-approval', headers=headers
    )

    assert response.status_code == 200, response.text
    assert response.json() is None


# --- 4.2 Freigeben und ablehnen ----------------------------------------------

def test_approve_creates_incident(client, db_session):
    """Szenario „Freigabe legt den Incident an“."""
    # 1. Vorbereiten
    before = _count_incidents(db_session)
    headers, conversation_id, platform, _ = _propose(
        client, db_session, 'approve@example.com', final='Der Incident ist angelegt.'
    )

    # 2. Ausführen
    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/approve', headers=headers
    )

    # 3. Prüfen: Antwort des Modells, nichts wartet mehr, genau ein offener Incident
    assert response.status_code == 200, response.text
    assert response.json()['answer'] == 'Der Incident ist angelegt.'
    assert response.json()['pending_approval'] is None
    assert _count_incidents(db_session) == before + 1
    incident = db_session.scalars(
        select(Incident).where(Incident.platform_id == platform.id)
    ).one()
    assert incident.title == 'Job customer_load schlägt fehl'
    assert incident.severity == 'medium'
    assert incident.status == 'open'
    # Die Antwort steht als dritte Zeile im Verlauf
    contents = db_session.scalars(
        select(Message.content)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
    ).all()
    assert len(contents) == 3
    assert contents[-1] == 'Der Incident ist angelegt.'


def test_reject_creates_nothing(client, db_session):
    """Szenario „Ablehnung legt nichts an“."""
    before = _count_incidents(db_session)
    headers, conversation_id, _, _ = _propose(
        client, db_session, 'reject@example.com', final='Ich habe nichts angelegt.'
    )

    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/reject', headers=headers
    )

    assert response.status_code == 200, response.text
    assert response.json()['answer'] == 'Ich habe nichts angelegt.'
    assert response.json()['pending_approval'] is None
    assert _count_incidents(db_session) == before


def _run_of(db_session, conversation_id) -> AgentRun:
    """Der einzige Lauf der Unterhaltung (.one() schlägt fehl, wenn es mehr gibt)."""
    return db_session.scalars(
        select(AgentRun).where(AgentRun.conversation_id == conversation_id)
    ).one()


def test_approval_in_run_log(client, db_session):
    """Szenario „Freigabe im Protokoll“ (agent-runs): derselbe Lauf, jetzt abgeschlossen."""
    headers, conversation_id, platform, _ = _propose(
        client, db_session, 'approvelog@example.com', final='Der Incident ist angelegt.'
    )
    user_id = int(headers['X-User-Id'])

    client.post(f'/api/assistant/conversations/{conversation_id}/approve', headers=headers)

    run = _run_of(db_session, conversation_id)  # weiterhin genau EIN Lauf
    assert run.status == 'succeeded'
    assert run.finished_at is not None
    assert run.output['approval']['decision'] == 'approved'
    assert run.output['approval']['decided_by'] == user_id
    assert 'decided_at' in run.output['approval']
    assert 'pending_approval' not in run.output
    assert run.output['answer'] == 'Der Incident ist angelegt.'
    # Der Tool-Aufruf hat jetzt sein Ergebnis
    incident = db_session.scalars(
        select(Incident).where(Incident.platform_id == platform.id)
    ).one()
    assert run.output['tool_calls'] == [{
        'name': 'create_incident',
        'args': {'platform_id': platform.id, 'title': 'Job customer_load schlägt fehl'},
        'result': f'Incident {incident.id} angelegt: Job customer_load schlägt fehl',
    }]


def test_rejection_in_run_log(client, db_session):
    """Szenario „Ablehnung im Protokoll“ (agent-runs)."""
    headers, conversation_id, _, _ = _propose(client, db_session, 'rejectlog@example.com')

    client.post(f'/api/assistant/conversations/{conversation_id}/reject', headers=headers)

    run = _run_of(db_session, conversation_id)
    assert run.status == 'succeeded'
    assert run.output['approval']['decision'] == 'rejected'
    assert run.output['tool_calls'][0]['result'] == 'Vom Benutzer abgelehnt. Es wurde nichts angelegt.'


# --- 4.3 Regeln für Entscheidungen ---------------------------------------------

def test_viewer_cannot_approve(client, db_session):
    """Szenario „Viewer gibt frei“: 403, der Vorschlag steht weiter aus."""
    before = _count_incidents(db_session)
    headers, conversation_id, _, chat_data = _propose(
        client, db_session, 'viewer-approve@example.com', role='viewer'
    )

    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/approve', headers=headers
    )

    assert response.status_code == 403
    assert response.json()['detail'] == 'Keine Berechtigung zur Freigabe'
    assert _count_incidents(db_session) == before
    pending = client.get(
        f'/api/assistant/conversations/{conversation_id}/pending-approval', headers=headers
    )
    assert pending.json() == chat_data['pending_approval']


def test_viewer_can_reject(client, db_session):
    """Szenario „Viewer lehnt ab“: 200, kein Incident."""
    before = _count_incidents(db_session)
    headers, conversation_id, _, _ = _propose(
        client, db_session, 'viewer-reject@example.com', role='viewer'
    )

    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/reject', headers=headers
    )

    assert response.status_code == 200, response.text
    assert _count_incidents(db_session) == before


def test_admin_cannot_decide_foreign_conversation(client, db_session):
    """Szenario „Fremde Unterhaltung“: Auch ein Admin bekommt 404."""
    _, conversation_id, _, _ = _propose(client, db_session, 'owner@example.com')
    admin_headers = _create_user(client, 'admin@example.com', role='admin')

    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/approve', headers=admin_headers
    )

    assert response.status_code == 404
    assert response.json()['detail'] == 'Unterhaltung nicht gefunden'


def test_double_approve(client, db_session):
    """Szenario „Doppelt freigeben“: 409, weiterhin genau ein neuer Incident."""
    before = _count_incidents(db_session)
    headers, conversation_id, _, _ = _propose(client, db_session, 'double@example.com')
    url = f'/api/assistant/conversations/{conversation_id}/approve'

    first = client.post(url, headers=headers)
    second = client.post(url, headers=headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 409
    assert second.json()['detail'] == 'Keine Freigabe ausstehend'
    assert _count_incidents(db_session) == before + 1


# --- 4.4 Fehler beim Fortsetzen ------------------------------------------------

def test_error_after_approval(failing_client, db_session):
    """Szenario „Fehler nach der Freigabe“: 500, Lauf failed, messages unverändert."""
    # 1. Vorbereiten: Das Modell fordert das Tool an und wirft beim nächsten Aufruf
    headers = _create_user(failing_client, 'resumefail@example.com')
    platform = _make_platform(db_session)
    graph = build_graph(
        checkpointer=InMemorySaver(),
        model=ToolThenFailModel(messages=iter([_create_call(platform.id)])),
        session_factory=lambda: nullcontext(db_session),
    )
    app.dependency_overrides[get_graph] = lambda: graph
    chat = failing_client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)
    assert chat.status_code == 200, chat.text
    conversation_id = chat.json()['conversation_id']

    # 2. Ausführen: freigeben, das Modell wirft nach dem Tool
    response = failing_client.post(
        f'/api/assistant/conversations/{conversation_id}/approve', headers=headers
    )

    # 3. Prüfen: 500, derselbe Lauf ist failed, keine neue Zeile im Verlauf
    assert response.status_code == 500
    run = _run_of(db_session, conversation_id)
    assert run.status == 'failed'
    assert run.finished_at is not None
    assert run.output == {
        'error': {'type': 'RuntimeError', 'message': 'OpenAI nicht erreichbar'}
    }
    roles = db_session.scalars(
        select(Message.role).where(Message.conversation_id == conversation_id)
    ).all()
    assert len(roles) == 2  # nur Frage und Vorschlag


def test_decision_without_waiting_run_creates_new_run(client, db_session):
    """Entscheidung ohne wartenden Lauf: Es entsteht ein neuer Lauf mit input.decision."""
    # 1. Vorbereiten: Vorschlag, dann den wartenden Lauf so tun lassen,
    #    als wäre er bei einem früheren Versuch fehlgeschlagen
    headers, conversation_id, _, _ = _propose(client, db_session, 'norun@example.com')
    old_run = _run_of(db_session, conversation_id)
    old_run.status = 'failed'
    db_session.commit()

    # 2. Ausführen
    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/reject', headers=headers
    )

    # 3. Prüfen: ein zweiter Lauf, abgeschlossen, mit der Entscheidung als input
    assert response.status_code == 200, response.text
    runs = db_session.scalars(
        select(AgentRun)
        .where(AgentRun.conversation_id == conversation_id)
        .order_by(AgentRun.id)
    ).all()
    assert len(runs) == 2
    new_run = runs[1]
    assert new_run.input == {'decision': 'rejected'}
    assert new_run.status == 'succeeded'
    assert new_run.output['approval']['decision'] == 'rejected'
