"""Tests für POST /api/rag/search (Fake-Embedding über dependency_overrides, ohne OpenAI)."""
import pytest

from app.config import settings
from app.main import app
from app.routers.rag import get_embedder
from app.services.documents import ingest_file

AVM = 'Azure/terraform-azurerm-avm-res-databricks-workspace'
BUNDLES = 'databricks/bundle-examples'
COMMIT = 'c' * 40
BUNDLE_YAML = 'bundle:\n  name: jobs\n'


@pytest.fixture
def knowledge(db_session, fake_embedder):
    """Drei Dateien mit je einem Stück; der Text des Stücks ist der ganze Inhalt."""
    for source, path, content, document_type in [
        (AVM, 'main.tf', 'variable "location" {}\n', 'terraform_module'),
        (AVM, 'variables.tf', 'variable "sku" {}\n', 'terraform_module'),
        (BUNDLES, 'jobs/databricks.yml', BUNDLE_YAML, 'bundle_example'),
    ]:
        ingest_file(db_session, source, path, content, COMMIT, document_type, fake_embedder)


@pytest.fixture
def fake_search(client, fake_embedder):
    """Ersetzt das echte Embedding-Modell im Endpunkt durch das Fake.
    Das Aufräumen von dependency_overrides übernimmt das Fixture client."""
    app.dependency_overrides[get_embedder] = lambda: fake_embedder
    return client


def test_search_returns_hits_with_source(fake_search, make_user, knowledge, fake_embedder):
    """Szenario 'Suche über die API': 200, Treffer mit Quelle, ohne Embedding."""
    _, headers = make_user()
    queries_before = fake_embedder.queries

    response = fake_search.post('/api/rag/search', headers=headers,
                                json={'query': 'variable "location" {}'})

    assert response.status_code == 200
    hits = response.json()
    assert len(hits) == 3
    first = hits[0]
    assert (first['source'], first['path'], first['chunk_index']) == (AVM, 'main.tf', 0)
    assert first['similarity'] == pytest.approx(1.0)
    assert first['url'] == f'https://github.com/{AVM}/blob/{COMMIT}/main.tf'
    assert first['content'] == 'variable "location" {}'
    assert first['meta']['block'] == 'variable location'
    assert 'embedding' not in first
    assert fake_embedder.queries == queries_before + 1


@pytest.mark.parametrize('filters', [{'source': AVM}, {'document_type': 'terraform_module'}])
def test_search_filter_beats_similarity(fake_search, make_user, knowledge, filters):
    """Gesucht wird der genaue Text der Bundle-Datei; der Filter schließt sie trotzdem aus."""
    _, headers = make_user()

    response = fake_search.post('/api/rag/search', headers=headers,
                                json={'query': BUNDLE_YAML.strip(), **filters})

    assert sorted(hit['path'] for hit in response.json()) == ['main.tf', 'variables.tf']


def test_search_passes_limit(fake_search, make_user, knowledge):
    _, headers = make_user()

    response = fake_search.post('/api/rag/search', headers=headers, json={'query': 'x', 'limit': 2})

    assert len(response.json()) == 2


def test_search_empty_knowledge_base(fake_search, make_user):
    _, headers = make_user()

    response = fake_search.post('/api/rag/search', headers=headers, json={'query': 'irgendwas'})

    assert response.status_code == 200
    assert response.json() == []


def test_search_unknown_user(fake_search):
    """Szenario 'Unbekannter Benutzer': 403."""
    response = fake_search.post('/api/rag/search', headers={'X-User-Id': '999999'},
                                json={'query': 'x'})
    assert response.status_code == 403


def test_search_without_user_header(fake_search):
    response = fake_search.post('/api/rag/search', json={'query': 'x'})
    assert response.status_code == 422


@pytest.mark.parametrize('body', [
    {'query': ''},
    {'query': '   '},
    {'query': 'x', 'limit': 21},
    {'query': 'x', 'limit': 0},
    {},
])
def test_search_invalid_input(fake_search, make_user, body):
    """Szenario 'Ungültige Eingabe': 422."""
    _, headers = make_user()
    response = fake_search.post('/api/rag/search', headers=headers, json=body)
    assert response.status_code == 422


def test_search_without_api_key(client, make_user, monkeypatch):
    """Szenario 'Kein API-Key': 503, Meldung nennt OPENAI_API_KEY (kein Override, echte Abhängigkeit)."""
    monkeypatch.setattr(settings, 'openai_api_key', None)
    _, headers = make_user()

    response = client.post('/api/rag/search', headers=headers, json={'query': 'x'})

    assert response.status_code == 503
    assert 'OPENAI_API_KEY' in response.json()['detail']


def test_search_only_post(fake_search, make_user):
    """Die Frage steht im Body, nicht in der URL; GET gibt es deshalb nicht."""
    _, headers = make_user()
    assert fake_search.get('/api/rag/search', headers=headers).status_code == 405
