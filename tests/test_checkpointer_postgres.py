"""
Vorschlag übersteht einen Neustart: Tests mit dem echten PostgresSaver.

Der "Neustart" wird mit zwei Savern und zwei Graphen simuliert:
Graph A erzeugt den Vorschlag, dann wird die Verbindung von Saver A geschlossen.
Graph B bekommt einen neuen Saver mit neuer Verbindung und ein neues Modell.
Findet B den Vorschlag trotzdem, lag er in Postgres und nicht im Python-Objekt.
"""
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import func, select

from app.models import Conversation, Incident
from tests.conftest import create_incident_call

QUESTION = 'Leg für DBTX_Prod einen Incident an: Job customer_load schlägt fehl'


def _count_incidents(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(Incident))


@pytest.fixture
def propose_and_restart(client, db_session, make_user, make_platform, install_graph, postgres_saver):
    """
    propose_and_restart(final) -> (headers, conversation_id, platform, proposal)

    Erzeugt mit Graph A einen Vorschlag, simuliert den Neustart und setzt Graph B
    ein. final ist die Antwort, die das Modell von Graph B nach der Entscheidung gibt.
    Räumt die Threads im Checkpointer vor dem Chat und am Testende auf.
    """
    thread_ids = []

    def _run(final: str):
        # 1. Die Unterhaltung legen wir selbst an, damit wir die thread_id VOR dem
        #    Chat kennen. Die ids wiederholen sich zwischen Testläufen
        #    (alembic downgrade base), und ein abgebrochener Lauf kann Reste hinterlassen.
        user_id, headers = make_user()
        platform = make_platform()
        conversation = Conversation(user_id=user_id)
        db_session.add(conversation)
        db_session.commit()
        thread_id = str(conversation.id)
        thread_ids.append(thread_id)  # fürs Aufräumen am Ende merken
        saver_a = postgres_saver()
        saver_a.delete_thread(thread_id)  # Reste eines früheren Laufs entfernen

        # 2. Vor dem Neustart: Graph A erzeugt den Vorschlag
        install_graph(create_incident_call(platform.id), checkpointer=saver_a)
        chat = client.post(
            '/api/assistant/chat',
            json={'message': QUESTION, 'conversation_id': conversation.id},
            headers=headers,
        )
        assert chat.status_code == 200, chat.text
        proposal = chat.json()['pending_approval']
        assert proposal is not None

        # 3. "Neustart": Verbindung von Saver A schließen. Graph A ist damit unbrauchbar.
        saver_a.conn.close()

        # 4. Nach dem Neustart: neuer Saver, neue Verbindung, neues Modell.
        #    Das Modell kennt nur noch die Endantwort, nicht den Tool-Aufruf.
        install_graph(AIMessage(content=final), checkpointer=postgres_saver())
        return headers, conversation.id, platform, proposal

    yield _run

    # Aufräumen, auch wenn der Test rot war: Der Saver schreibt mit eigener
    # Verbindung fest, die Test-Transaktion rollt das nicht zurück.
    # postgres_saver ist noch offen, denn sein Teardown läuft erst nach unserem.
    for thread_id in thread_ids:
        postgres_saver().delete_thread(thread_id)


def _pending(client, conversation_id, headers):
    return client.get(
        f'/api/assistant/conversations/{conversation_id}/pending-approval', headers=headers
    )


def test_approval_after_restart(client, db_session, propose_and_restart):
    """Szenario „Freigabe nach Neustart“."""
    # 1. Vorbereiten
    before = _count_incidents(db_session)
    headers, conversation_id, platform, proposal = propose_and_restart('Der Incident ist angelegt.')

    # 2. Ausführen: nach dem Neustart abfragen und freigeben
    pending = _pending(client, conversation_id, headers)
    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/approve', headers=headers
    )

    # 3. Prüfen: derselbe Vorschlag, 200 und genau ein neuer Incident mit seinen Werten
    assert pending.status_code == 200, pending.text
    assert pending.json() == proposal
    assert response.status_code == 200, response.text
    assert response.json()['pending_approval'] is None
    assert _count_incidents(db_session) == before + 1
    incident = db_session.scalars(
        select(Incident).where(Incident.platform_id == platform.id)
    ).one()
    assert incident.title == proposal['title']
    assert incident.severity == proposal['severity']
    assert incident.description == proposal['description']


def test_rejection_after_restart(client, db_session, propose_and_restart):
    """Szenario „Ablehnung nach Neustart“."""
    # 1. Vorbereiten
    before = _count_incidents(db_session)
    headers, conversation_id, _, proposal = propose_and_restart('Ich habe nichts angelegt.')

    # 2. Ausführen: nach dem Neustart abfragen und ablehnen
    pending = _pending(client, conversation_id, headers)
    response = client.post(
        f'/api/assistant/conversations/{conversation_id}/reject', headers=headers
    )

    # 3. Prüfen: derselbe Vorschlag, 200, keine Incidents dazu, nichts wartet mehr
    assert pending.json() == proposal
    assert response.status_code == 200, response.text
    assert response.json()['answer'] == 'Ich habe nichts angelegt.'
    assert response.json()['pending_approval'] is None
    assert _count_incidents(db_session) == before
    assert _pending(client, conversation_id, headers).json() is None
