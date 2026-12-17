"""Tests für Vorschläge im Chat-Endpunkt (Freigabe mit interrupt())."""
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import func, select

from app.models import AgentRun, Incident, Message
from app.routers.assistant import get_pending_proposal
from tests.conftest import ToolThenFailModel, create_incident_call

QUESTION = 'Leg für DBTX_Prod einen Incident an: Job customer_load schlägt fehl'


def _count_incidents(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(Incident))


@pytest.fixture
def propose(client, make_user, make_platform, install_graph):
    """
    propose(role='platform_engineer', final='Erledigt.')
        -> (user_id, headers, conversation_id, platform, chat_data)

    Führt einen Austausch bis zum Vorschlag aus.
    final ist die Antwort, die das Modell NACH der Entscheidung gibt.
    """
    def _propose(role: str = 'platform_engineer', final: str = 'Erledigt.'):
        user_id, headers = make_user(role)
        platform = make_platform()
        install_graph(create_incident_call(platform.id), AIMessage(content=final))
        response = client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)
        assert response.status_code == 200, response.text
        data = response.json()
        return user_id, headers, data['conversation_id'], platform, data

    return _propose


def test_assistant_proposes_incident(client, db_session, make_user, make_platform, install_graph):
    """Szenario „Assistent schlägt einen Incident vor“."""
    # 1. Vorbereiten
    _, headers = make_user()
    platform = make_platform()
    before = _count_incidents(db_session)
    graph = install_graph(create_incident_call(platform.id))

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


def test_answer_without_proposal(client, make_user, install_graph):
    """Szenario „Antwort ohne Vorschlag“: pending_approval ist null."""
    _, headers = make_user()
    install_graph(AIMessage(content='Hallo!'))

    response = client.post('/api/assistant/chat', json={'message': 'Hi'}, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()['pending_approval'] is None
    assert response.json()['answer'] == 'Hallo!'


def test_unknown_platform(client, db_session, make_user, install_graph):
    """Szenario „Unbekannte Plattform“: kein Vorschlag, kein Incident."""
    _, headers = make_user()
    before = _count_incidents(db_session)
    install_graph(
        create_incident_call(999999),
        AIMessage(content='Die Plattform 999999 gibt es nicht.'),
    )

    response = client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()['pending_approval'] is None
    assert response.json()['answer'] == 'Die Plattform 999999 gibt es nicht.'
    assert _count_incidents(db_session) == before


def test_proposal_in_history(client, db_session, make_user, make_platform, install_graph):
    """Szenario „Vorschlag im Verlauf“: Frage und Vorschlagstext in messages."""
    _, headers = make_user()
    platform = make_platform()
    install_graph(create_incident_call(platform.id))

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


def test_exchange_with_proposal_creates_running_run(
        client, db_session, make_user, make_platform, install_graph,
):
    """Szenario „Austausch endet mit Vorschlag“ (agent-runs)."""
    _, headers = make_user()
    platform = make_platform()
    install_graph(create_incident_call(platform.id))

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


def test_question_while_waiting_is_blocked(client, db_session, propose):
    """Szenario „Frage während des Wartens“: 409, nichts wird gespeichert."""
    # 1. Vorbereiten: ein Austausch, der mit einem Vorschlag endet
    _, headers, conversation_id, _, _ = propose()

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

def test_pending_approval_returns_proposal(client, propose):
    """Szenario „Vorschlag steht aus“: dieselben Werte wie in der Chat-Antwort."""
    _, headers, conversation_id, _, chat_data = propose()

    response = client.get(
        f'/api/assistant/conversations/{conversation_id}/pending-approval', headers=headers
    )

    assert response.status_code == 200, response.text
    assert response.json() == chat_data['pending_approval']


def test_pending_approval_none(client, make_user, install_graph):
    """Szenario „Nichts steht aus“: 200 und null."""
    _, headers = make_user()
    install_graph(AIMessage(content='Hallo!'))
    chat = client.post('/api/assistant/chat', json={'message': 'Hi'}, headers=headers)
    conversation_id = chat.json()['conversation_id']

    response = client.get(
        f'/api/assistant/conversations/{conversation_id}/pending-approval', headers=headers
    )

    assert response.status_code == 200, response.text
    assert response.json() is None


# --- 4.2 Freigeben und ablehnen ----------------------------------------------

def test_approve_creates_incident(client, db_session, propose):
    """Szenario „Freigabe legt den Incident an“."""
    # 1. Vorbereiten
    before = _count_incidents(db_session)
    _, headers, conversation_id, platform, _ = propose(final='Der Incident ist angelegt.')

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


def test_reject_creates_nothing(client, db_session, propose):
    """Szenario „Ablehnung legt nichts an“."""
    before = _count_incidents(db_session)
    _, headers, conversation_id, _, _ = propose(final='Ich habe nichts angelegt.')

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


def test_approval_in_run_log(client, db_session, propose):
    """Szenario „Freigabe im Protokoll“ (agent-runs): derselbe Lauf, jetzt abgeschlossen."""
    user_id, headers, conversation_id, platform, _ = propose(final='Der Incident ist angelegt.')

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


def test_rejection_in_run_log(client, db_session, propose):
    """Szenario „Ablehnung im Protokoll“ (agent-runs)."""
    _, headers, conversation_id, _, _ = propose()

    client.post(f'/api/assistant/conversations/{conversation_id}/reject', headers=headers)

    run = _run_of(db_session, conversation_id)
    assert run.status == 'succeeded'
    assert run.output['approval']['decision'] == 'rejected'
    assert run.output['tool_calls'][0]['result'] == 'Vom Benutzer abgelehnt. Es wurde nichts angelegt.'


# --- 4.3 Regeln für Entscheidungen ---------------------------------------------

def test_viewer_cannot_approve(client, db_session, propose):
    """Szenario „Viewer gibt frei“: 403, der Vorschlag steht weiter aus."""
    before = _count_incidents(db_session)
    _, headers, conversation_id, _, chat_data = propose(role='viewer')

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


def test_viewer_can_reject(client, db_session, propose):
    """Szenario „Viewer lehnt ab“: 200, kein Incident."""
    before = _count_incidents(db_session)
    _, headers, conversation_id, _, _ = propose(role='viewer')

    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/reject', headers=headers
    )

    assert response.status_code == 200, response.text
    assert _count_incidents(db_session) == before


def test_admin_cannot_decide_foreign_conversation(client, propose, make_user):
    """Szenario „Fremde Unterhaltung“: Auch ein Admin bekommt 404."""
    _, _, conversation_id, _, _ = propose()
    _, admin_headers = make_user(role='admin')

    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/approve', headers=admin_headers
    )

    assert response.status_code == 404
    assert response.json()['detail'] == 'Unterhaltung nicht gefunden'


def test_double_approve(client, db_session, propose):
    """Szenario „Doppelt freigeben“: 409, weiterhin genau ein neuer Incident."""
    before = _count_incidents(db_session)
    _, headers, conversation_id, _, _ = propose()
    url = f'/api/assistant/conversations/{conversation_id}/approve'

    first = client.post(url, headers=headers)
    second = client.post(url, headers=headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 409
    assert second.json()['detail'] == 'Keine Freigabe ausstehend'
    assert _count_incidents(db_session) == before + 1


# --- 4.4 Fehler beim Fortsetzen ------------------------------------------------

def test_error_after_approval(failing_client, db_session, make_user, make_platform, install_graph):
    """Szenario „Fehler nach der Freigabe“: 500, Lauf failed, messages unverändert."""
    # 1. Vorbereiten: Das Modell fordert das Tool an und wirft beim nächsten Aufruf
    _, headers = make_user()
    platform = make_platform()
    install_graph(create_incident_call(platform.id), model_cls=ToolThenFailModel)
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
    assert run.output['error'] == {'type': 'RuntimeError', 'message': 'OpenAI nicht erreichbar'}
    roles = db_session.scalars(
        select(Message.role).where(Message.conversation_id == conversation_id)
    ).all()
    assert len(roles) == 2  # nur Frage und Vorschlag


def test_incident_created_then_answer_failed(
        failing_client, db_session, make_user, make_platform, install_graph,
):
    """Szenario „Incident angelegt, Antwort fehlgeschlagen“: Das Protokoll sagt, was passiert ist."""
    # 1. Vorbereiten: Das Modell fordert das Tool an und wirft beim nächsten Aufruf,
    #    also erst NACHDEM das Tool den Incident angelegt hat
    user_id, headers = make_user()
    platform = make_platform()
    install_graph(create_incident_call(platform.id), model_cls=ToolThenFailModel)
    chat = failing_client.post('/api/assistant/chat', json={'message': QUESTION}, headers=headers)
    assert chat.status_code == 200, chat.text
    conversation_id = chat.json()['conversation_id']

    # 2. Ausführen
    response = failing_client.post(
        f'/api/assistant/conversations/{conversation_id}/approve', headers=headers
    )

    # 3. Prüfen: 500, aber der Incident existiert, und der Lauf sagt das auch
    assert response.status_code == 500
    incident = db_session.scalars(
        select(Incident).where(Incident.platform_id == platform.id)
    ).one()
    run = _run_of(db_session, conversation_id)
    assert run.status == 'failed'
    assert run.output['approval']['decision'] == 'approved'
    assert run.output['approval']['decided_by'] == user_id
    assert 'decided_at' in run.output['approval']
    assert run.output['tool_calls'] == [{
        'name': 'create_incident',
        'args': {'platform_id': platform.id, 'title': 'Job customer_load schlägt fehl'},
        'result': f'Incident {incident.id} angelegt: Job customer_load schlägt fehl',
    }]


def test_decision_without_waiting_run_creates_new_run(client, db_session, propose):
    """Entscheidung ohne wartenden Lauf: Es entsteht ein neuer Lauf mit input.decision."""
    # 1. Vorbereiten: Vorschlag, dann den wartenden Lauf so tun lassen,
    #    als wäre er bei einem früheren Versuch fehlgeschlagen
    _, headers, conversation_id, _, _ = propose()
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
