"""Tests für GET /api/agent-runs und GET /api/agent-runs/{id}.

Die Läufe werden direkt über das ORM angelegt. So hängen die Tests nicht vom Chat ab.
"""
from datetime import UTC, datetime, timedelta

from app.models import AgentRun, Conversation, User

# Feste Startzeit, damit die Reihenfolge "neueste zuerst" eindeutig ist
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _user(db_session, email, role='viewer'):
    """Legt einen User an und liefert ihn mit den passenden Headern."""
    user = User(name='Test', email=email, role=role)
    db_session.add(user)
    db_session.flush()  # vergibt user.id
    return user, {'X-User-Id': str(user.id)}


def _conversation(db_session, user):
    conversation = Conversation(user_id=user.id)
    db_session.add(conversation)
    db_session.flush()
    return conversation


def _run(db_session, user, conversation=None, status='succeeded', minutes=0):
    """Legt einen Lauf an. minutes verschiebt started_at, um die Reihenfolge zu steuern."""
    run = AgentRun(
        agent_type='assistant',
        user_id=user.id,
        conversation_id=conversation.id if conversation else None,
        status=status,
        input={'message': 'Frage'},
        output={'answer': 'Antwort', 'tool_calls': [], 'usage': {'input_tokens': 0, 'output_tokens': 0}},
        started_at=T0 + timedelta(minutes=minutes),
        finished_at=T0 + timedelta(minutes=minutes, seconds=5),
    )
    db_session.add(run)
    db_session.flush()
    return run


def test_filter_by_conversation(client, db_session):
    """Szenario „Filter nach Unterhaltung“: genau die zwei Läufe, der neueste zuerst."""
    user, headers = _user(db_session, 'conv@example.com')
    conversation = _conversation(db_session, user)
    older = _run(db_session, user, conversation, minutes=0)
    newer = _run(db_session, user, conversation, minutes=1)
    _run(db_session, user, _conversation(db_session, user), minutes=2)  # andere Unterhaltung

    response = client.get(f'/api/agent-runs?conversation_id={conversation.id}', headers=headers)

    assert response.status_code == 200, response.text
    assert [r['id'] for r in response.json()] == [newer.id, older.id]


def test_filter_by_status(client, db_session):
    """Szenario „Filter nach Status“: nur Läufe mit status = failed."""
    user, headers = _user(db_session, 'status@example.com')
    _run(db_session, user, status='succeeded')
    failed = _run(db_session, user, status='failed', minutes=1)

    response = client.get('/api/agent-runs?status=failed', headers=headers)

    assert response.status_code == 200, response.text
    runs = response.json()
    assert [r['id'] for r in runs] == [failed.id]
    assert all(r['status'] == 'failed' for r in runs)


def test_invalid_status(client, db_session):
    """Szenario „Ungültiger Status“: status = done ergibt 422."""
    _, headers = _user(db_session, 'invalid@example.com')

    response = client.get('/api/agent-runs?status=done', headers=headers)

    assert response.status_code == 422


def test_own_run(client, db_session):
    """Szenario „Eigener Lauf“: 200 und der Lauf mit allen Feldern."""
    user, headers = _user(db_session, 'own@example.com')
    conversation = _conversation(db_session, user)
    run = _run(db_session, user, conversation)

    response = client.get(f'/api/agent-runs/{run.id}', headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body['id'] == run.id
    assert body['agent_type'] == 'assistant'
    assert body['user_id'] == user.id
    assert body['conversation_id'] == conversation.id
    assert body['platform_id'] is None
    assert body['status'] == 'succeeded'
    assert body['input'] == {'message': 'Frage'}
    assert body['output']['answer'] == 'Antwort'
    assert body['started_at'] is not None
    assert body['finished_at'] is not None


def test_unknown_run(client, db_session):
    """Szenario „Unbekannter Lauf“: 404 mit der Meldung „Lauf nicht gefunden“."""
    _, headers = _user(db_session, 'unknown@example.com')

    response = client.get('/api/agent-runs/999999', headers=headers)

    assert response.status_code == 404
    assert response.json() == {'detail': 'Lauf nicht gefunden'}


# --- Zugriffsregeln ---------------------------------------------------------

def test_foreign_runs_not_in_list(client, db_session):
    """Szenario „Fremde Läufe in der Liste“: Benutzer 2 sieht nur seinen eigenen Lauf."""
    user1, _ = _user(db_session, 'user1@example.com')
    user2, headers2 = _user(db_session, 'user2@example.com')
    _run(db_session, user1)
    own = _run(db_session, user2, minutes=1)

    response = client.get('/api/agent-runs', headers=headers2)

    assert response.status_code == 200, response.text
    assert [r['id'] for r in response.json()] == [own.id]


def test_foreign_run_by_id_is_404(client, db_session):
    """Szenario „Fremder Lauf direkt abgefragt“: 404 wie bei einem unbekannten Lauf."""
    user1, _ = _user(db_session, 'owner@example.com')
    _, headers2 = _user(db_session, 'other@example.com')
    foreign = _run(db_session, user1)

    response = client.get(f'/api/agent-runs/{foreign.id}', headers=headers2)

    # Dieselbe Antwort wie in test_unknown_run: fremd ist von unbekannt nicht zu unterscheiden
    assert response.status_code == 404
    assert response.json() == {'detail': 'Lauf nicht gefunden'}


def test_admin_sees_all_runs(client, db_session):
    """Szenario „Admin sieht alle“: Läufe aller Benutzer in der Liste."""
    user1, _ = _user(db_session, 'a1@example.com')
    user2, _ = _user(db_session, 'a2@example.com')
    _, admin_headers = _user(db_session, 'admin@example.com', role='admin')
    run1 = _run(db_session, user1, minutes=0)
    run2 = _run(db_session, user2, minutes=1)

    response = client.get('/api/agent-runs', headers=admin_headers)

    assert response.status_code == 200, response.text
    # Der Admin hat selbst keinen Lauf, sieht aber beide fremden, die neueste zuerst
    assert [r['id'] for r in response.json()] == [run2.id, run1.id]


def test_unknown_user_is_403(client):
    """Szenario „Unbekannter Benutzer“: X-User-Id = 999 ohne passenden User ergibt 403."""
    response = client.get('/api/agent-runs', headers={'X-User-Id': '999'})

    assert response.status_code == 403


# --- Fehlermeldungen nur für Admins -----------------------------------------

FULL_ERROR = 'connection to server at "10.0.0.5", port 5432 failed'


def _failed_run(db_session, user):
    """Ein fehlgeschlagener Lauf mit einer Meldung, die interne Details enthält."""
    run = AgentRun(
        agent_type='assistant',
        user_id=user.id,
        status='failed',
        input={'message': 'Frage'},
        output={'error': {'type': 'OperationalError', 'message': FULL_ERROR}},
        started_at=T0,
        finished_at=T0 + timedelta(seconds=1),
    )
    db_session.add(run)
    db_session.flush()
    return run


def test_own_failed_run_hides_error_message_for_viewer(client, db_session):
    """Szenario „Eigener fehlgeschlagener Lauf als normaler Benutzer“: Liste und Einzelabruf gekürzt."""
    user, headers = _user(db_session, 'viewer@example.com')
    run = _failed_run(db_session, user)
    expected_error = {'type': 'OperationalError', 'message': 'Interner Fehler'}

    single = client.get(f'/api/agent-runs/{run.id}', headers=headers)
    listed = client.get('/api/agent-runs', headers=headers)

    assert single.status_code == 200, single.text
    assert single.json()['output']['error'] == expected_error
    assert listed.json()[0]['output']['error'] == expected_error
    # In der Datenbank steht weiter die volle Meldung (das ORM-Objekt wurde nicht verändert)
    db_session.expire(run)  # erzwingt ein frisches Lesen aus der Datenbank
    assert run.output['error']['message'] == FULL_ERROR


def test_failed_run_shows_full_error_for_admin(client, db_session):
    """Szenario „Fehlgeschlagener Lauf als Admin“: volle Meldung."""
    user, _ = _user(db_session, 'owner2@example.com')
    _, admin_headers = _user(db_session, 'admin2@example.com', role='admin')
    run = _failed_run(db_session, user)

    response = client.get(f'/api/agent-runs/{run.id}', headers=admin_headers)

    assert response.status_code == 200, response.text
    assert response.json()['output']['error'] == {'type': 'OperationalError', 'message': FULL_ERROR}
