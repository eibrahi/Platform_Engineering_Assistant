"""Tests für die Lese-API GET /api/documents (Fake-Embedding, ohne OpenAI)."""
import pytest
from sqlalchemy import inspect, select

from app.models import Document
from app.services.documents import get_document, ingest_file

BUNDLES = 'databricks/bundle-examples'
WORKSPACE = 'Azure/terraform-azurerm-avm-res-databricks-workspace'
# Drei Stücke: Der Titel hat genug Text (mindestens 30 Token), um nicht vor '## Usage' zu wandern
README = ('# Beispiel\n\nEin Beispiel-Bundle für die Doku. Es zeigt einen Job mit zwei Tasks, eine Pipeline '
          'und die Ziele dev und prod mit eigenen Workspaces.\n\n## Usage\n\nMehr.\n\n## Inputs\n\nNoch mehr.\n')


@pytest.fixture
def documents(db_session, fake_embedder):
    """Drei Dokumente aus zwei Quellen; README.md der Bundles hat drei Stücke."""
    for source, path, content, document_type in [
        (BUNDLES, 'jobs/databricks.yml', 'bundle:\n  name: jobs\n', 'bundle_example'),
        (BUNDLES, 'README.md', README, 'bundle_example'),
        (WORKSPACE, 'main.tf', 'variable "location" {}\n', 'terraform_module'),
    ]:
        ingest_file(db_session, source, path, content, 'c' * 40, document_type, fake_embedder)


def test_filter_by_source(client, make_user, documents):
    """Nach Quelle filtern: nur Dokumente dieser Quelle, jeweils mit der Zahl ihrer Stücke."""
    _, headers = make_user()

    response = client.get('/api/documents', params={'source': BUNDLES}, headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert [(d['source'], d['path'], d['chunk_count']) for d in data] == [
        (BUNDLES, 'jobs/databricks.yml', 1),   # sortiert nach Pfad, ohne Rücksicht auf Groß/klein
        (BUNDLES, 'README.md', 3),
    ]
    readme = data[1]
    assert readme['version'] == 'c' * 40
    assert readme['title'] == 'README.md'
    assert 'content' not in readme and 'chunks' not in readme


def test_filter_by_document_type(client, make_user, documents):
    _, headers = make_user()

    response = client.get('/api/documents', params={'document_type': 'terraform_module'}, headers=headers)

    assert [(d['source'], d['path']) for d in response.json()] == [(WORKSPACE, 'main.tf')]


def test_list_sorted_by_source_and_path(client, make_user, documents):
    """Ohne Filter: alle, sortiert nach Quelle, dann Pfad, ohne Rücksicht auf Groß/klein.

    Byteweise ("C") käme 'README.md' vor 'jobs/...', weil Großbuchstaben vor Kleinbuchstaben
    stehen; so wie hier ist es auf jeder Datenbank gleich, egal mit welchem Locale.
    """
    _, headers = make_user()

    data = client.get('/api/documents', headers=headers).json()

    assert [(d['source'], d['path']) for d in data] == [
        (WORKSPACE, 'main.tf'),     # 'azure' vor 'databricks'
        (BUNDLES, 'jobs/databricks.yml'),
        (BUNDLES, 'README.md'),
    ]


def test_without_user(client, documents):
    """Ohne Benutzer: unbekannter X-User-Id ergibt 403."""
    response = client.get('/api/documents', headers={'X-User-Id': '999999'})

    assert response.status_code == 403


def _readme_id(db_session) -> int:
    return db_session.scalar(select(Document.id).where(Document.source == BUNDLES, Document.path == 'README.md'))


def test_document_with_chunks(client, make_user, documents, db_session):
    """Dokument mit Stücken: voller Inhalt, Stücke in Reihenfolge 0, 1, 2, kein Feld embedding."""
    _, headers = make_user()

    response = client.get(f'/api/documents/{_readme_id(db_session)}', headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert (data['source'], data['path'], data['content']) == (BUNDLES, 'README.md', README)
    assert [chunk['chunk_index'] for chunk in data['chunks']] == [0, 1, 2]
    assert [chunk['meta']['headings'][-1] for chunk in data['chunks']] == ['Beispiel', 'Usage', 'Inputs']
    assert all(chunk['token_count'] > 0 for chunk in data['chunks'])
    assert all('embedding' not in chunk for chunk in data['chunks'])
    assert 'embedding' not in response.text


def test_embedding_is_not_loaded(db_session, documents):
    """Der Service lädt die Stücke ohne die Spalte embedding (spart 1536 Zahlen pro Stück)."""
    db_session.expire_all()   # sonst stünden die Vektoren noch vom Einlesen in der Session

    document = get_document(db_session, _readme_id(db_session))

    assert len(document.chunks) == 3
    assert all('embedding' in inspect(chunk).unloaded for chunk in document.chunks)


def test_unknown_document(client, make_user):
    """Unbekanntes Dokument: 404."""
    _, headers = make_user()

    response = client.get('/api/documents/999999', headers=headers)

    assert response.status_code == 404
    assert response.json()['detail'] == 'Dokument nicht gefunden'


def test_document_without_user(client, documents, db_session):
    response = client.get(f'/api/documents/{_readme_id(db_session)}', headers={'X-User-Id': '999999'})

    assert response.status_code == 403


def test_writing_via_api(client, make_user):
    """Schreiben über die API: POST /api/documents ergibt 405, es gibt keinen Endpunkt dafür."""
    _, headers = make_user('admin')   # auch ein Admin darf nicht

    response = client.post('/api/documents', json={'source': 'x', 'path': 'y'}, headers=headers)

    assert response.status_code == 405
