"""Tests für ChatResponse.sources: Quellen aus search_knowledge in der Chat-Antwort."""
from langchain_core.messages import AIMessage

from app.services.documents import ingest_file
from tests.conftest import create_incident_call

BUNDLES = 'databricks/bundle-examples'
COMMIT = 'c' * 40
JOBS_YAML = 'bundle:\n  name: jobs\n'


def _search_call(query: str, call_id: str = 'call_s1') -> AIMessage:
    return AIMessage(content='', tool_calls=[
        {'name': 'search_knowledge', 'args': {'query': query}, 'id': call_id},
    ])


def _knowledge(db_session, fake_embedder):
    for path, content in [('jobs/databricks.yml', JOBS_YAML), ('pipelines/databricks.yml', 'bundle:\n  name: dlt\n')]:
        ingest_file(db_session, BUNDLES, path, content, COMMIT, 'bundle_example', fake_embedder)


def test_chat_returns_sources_after_search(client, make_user, install_graph, db_session, fake_embedder):
    """Szenario 'Antwort nach einer Suche': Quellen mit Repo, Pfad und Link, ohne Text."""
    _knowledge(db_session, fake_embedder)
    _, headers = make_user()
    install_graph(_search_call(JOBS_YAML.strip()), AIMessage(content='Das Bundle heißt jobs. Quellen: [1]'))

    response = client.post('/api/assistant/chat', json={'message': 'Wie heißt das Bundle?'}, headers=headers)

    assert response.status_code == 200
    sources = response.json()['sources']
    assert len(sources) == 2
    first = sources[0]
    assert (first['source'], first['path']) == (BUNDLES, 'jobs/databricks.yml')
    assert first['url'] == f'https://github.com/{BUNDLES}/blob/{COMMIT}/jobs/databricks.yml'
    assert first['meta']['key'] == 'bundle'
    assert first['similarity'] == 1.0
    assert 'content' not in first


def test_chat_two_searches_same_chunk_once(client, make_user, install_graph, db_session, fake_embedder):
    """Szenario 'Zweimal dasselbe Stück': beide Suchen finden beide Stücke, jedes nur einmal."""
    _knowledge(db_session, fake_embedder)
    _, headers = make_user()
    install_graph(
        _search_call('jobs', 'call_s1'),
        _search_call('dlt', 'call_s2'),
        AIMessage(content='Antwort'),
    )

    response = client.post('/api/assistant/chat', json={'message': 'Frage'}, headers=headers)

    paths = [s['path'] for s in response.json()['sources']]
    assert sorted(paths) == ['jobs/databricks.yml', 'pipelines/databricks.yml']


def test_chat_without_search_has_no_sources(client, make_user, install_graph, db_session, fake_embedder):
    """Szenario 'Austausch ohne Suche': erst mit Suche, dann ohne; die zweite Antwort hat keine."""
    _knowledge(db_session, fake_embedder)
    _, headers = make_user()
    install_graph(
        _search_call('jobs'), AIMessage(content='Erste Antwort'),   # 1. Austausch
        AIMessage(content='Zweite Antwort ohne Suche'),             # 2. Austausch
    )
    first = client.post('/api/assistant/chat', json={'message': 'Erste'}, headers=headers).json()
    assert first['sources'] != []

    second = client.post(
        '/api/assistant/chat',
        json={'conversation_id': first['conversation_id'], 'message': 'Zweite'},
        headers=headers,
    ).json()

    assert second['answer'] == 'Zweite Antwort ohne Suche'
    assert second['sources'] == []


def test_decision_has_no_sources(client, make_user, make_platform, install_graph, db_session, fake_embedder):
    """Suchen vor dem Vorschlag stehen in der Antwort von /chat, nicht in approve."""
    _knowledge(db_session, fake_embedder)
    _, headers = make_user('platform_engineer')
    platform = make_platform()
    install_graph(
        _search_call('jobs'),
        create_incident_call(platform.id),
        AIMessage(content='Incident angelegt.'),
    )
    chat = client.post('/api/assistant/chat', json={'message': 'Leg einen Incident an'}, headers=headers).json()
    assert chat['pending_approval'] is not None
    assert chat['sources'] != []   # gesucht wurde vor dem Vorschlag

    decided = client.post(f"/api/assistant/conversations/{chat['conversation_id']}/approve", headers=headers)

    assert decided.status_code == 200
    assert decided.json()['sources'] == []


def test_reject_has_no_sources(client, make_user, make_platform, install_graph):
    _, headers = make_user()
    platform = make_platform()
    install_graph(create_incident_call(platform.id), AIMessage(content='Nichts angelegt.'))
    chat = client.post('/api/assistant/chat', json={'message': 'Leg einen Incident an'}, headers=headers).json()

    decided = client.post(f"/api/assistant/conversations/{chat['conversation_id']}/reject", headers=headers)

    assert decided.json()['sources'] == []
