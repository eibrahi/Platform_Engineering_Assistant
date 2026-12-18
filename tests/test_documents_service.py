"""Tests für das Einlesen von Dateien (mit Fake-Embedding, ohne OpenAI)."""
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import func, select

from app.models import EMBEDDING_DIMENSIONS, Document, DocumentChunk
from app.services import chunking
from app.services.documents import content_hash, ingest_file, remove_missing

SOURCE = 'Azure/terraform-azurerm-avm-res-databricks-workspace'
VERSION = 'a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2'   # Commit-Hash, 40 Zeichen
NEW_VERSION = 'f' * 40
OLD_TIME = datetime(2020, 1, 1, tzinfo=UTC)

# Jeder Abschnitt hat mindestens 30 Token, sonst wanderte er vor sein Unterkapitel
README = """# Databricks-Workspace

Dieses Modul legt einen Azure Databricks Workspace an. Es unterstützt Private Link, kundenseitig verwaltete Schlüssel und Diagnoseeinstellungen für Log Analytics.

## Usage

Siehe examples/default.

## Inputs

Alle Variablen des Moduls.
"""


def _ingest(db_session, embedder, path='README.md', content=README):
    return ingest_file(
        db_session, source=SOURCE, path=path, content=content, version=VERSION,
        document_type='terraform_module', embedder=embedder,
    )


def test_ingest_new_file(db_session, fake_embedder):
    """Neue Datei einlesen: ein Dokument mit Quelle, Pfad, Version, Typ und Stücken."""
    result = _ingest(db_session, fake_embedder)

    assert result == 'created'
    db_session.expire_all()   # alles neu aus der Datenbank laden, nicht aus dem Speicher der Session
    documents = db_session.scalars(select(Document).where(Document.source == SOURCE)).all()
    assert len(documents) == 1
    document = documents[0]
    assert (document.path, document.version, document.document_type) == ('README.md', VERSION, 'terraform_module')
    assert document.title == 'README.md'
    assert document.content == README
    assert document.content_hash == content_hash(README)
    assert document.updated_at is not None

    # Markdown: drei Kapitel -> drei Stücke, durchnummeriert ab 0, jedes mit 1536 Werten
    assert [chunk.chunk_index for chunk in document.chunks] == [0, 1, 2]
    assert [chunk.meta['headings'][-1] for chunk in document.chunks] == ['Databricks-Workspace', 'Usage', 'Inputs']
    assert all(len(chunk.embedding) == EMBEDDING_DIMENSIONS for chunk in document.chunks)
    # Jedes Stück hat den Vektor SEINES Textes (pgvector speichert float4, daher nur ungefähr gleich)
    for chunk in document.chunks:
        expected = fake_embedder.embed_query(chunk.content)
        assert np.allclose(chunk.embedding, expected, atol=1e-5)

    # Alle Stücke mit EINEM Aufruf eingebettet
    assert (fake_embedder.calls, fake_embedder.texts) == (1, 3)


def test_ingest_empty_file_does_not_call_embedder(db_session, fake_embedder):
    """Eine leere Datei wird gespeichert, kostet aber keinen Embedding-Aufruf."""
    assert _ingest(db_session, fake_embedder, path='examples/.gitkeep', content='') == 'created'

    document = db_session.scalar(select(Document).where(Document.path == 'examples/.gitkeep'))
    assert document.chunks == []
    assert fake_embedder.calls == 0


def test_content_hash():
    """64 Hex-Zeichen, gleicher Inhalt -> gleicher Hash, anderer Inhalt -> anderer."""
    assert len(content_hash('a')) == 64
    assert content_hash('a') == content_hash('a')
    assert content_hash('a') != content_hash('b')


def test_content_hash_depends_on_chunker_version(monkeypatch):
    """Gleicher Inhalt, andere Regelversion -> anderer Hash."""
    before = content_hash('a')
    monkeypatch.setattr(chunking, 'CHUNKER_VERSION', chunking.CHUNKER_VERSION + 1)
    assert content_hash('a') != before


def _chunk_ids(db_session, document_id: int) -> list[int]:
    return list(db_session.scalars(
        select(DocumentChunk.id).where(DocumentChunk.document_id == document_id).order_by(DocumentChunk.chunk_index)
    ))


def _backdate(db_session, document: Document) -> None:
    """updated_at in die Vergangenheit setzen. Grund: now() ist in Postgres die Startzeit
    der Transaktion, und der ganze Test läuft in EINER Transaktion; ohne diesen Schritt
    wäre ein neu gesetztes updated_at nicht vom alten zu unterscheiden."""
    document.updated_at = OLD_TIME
    db_session.flush()


def test_second_run_without_change(db_session, fake_embedder):
    """Zweiter Lauf ohne Änderung: kein Embedding, Anzahl und Ids der Stücke gleich."""
    _ingest(db_session, fake_embedder)
    document = db_session.scalar(select(Document).where(Document.path == 'README.md'))
    _backdate(db_session, document)
    ids_before = _chunk_ids(db_session, document.id)
    calls_before = fake_embedder.calls

    result = _ingest(db_session, fake_embedder)

    assert result == 'unchanged'
    assert fake_embedder.calls == calls_before   # kein einziger Aufruf
    db_session.expire_all()
    assert _chunk_ids(db_session, document.id) == ids_before
    assert db_session.get(Document, document.id).updated_at == OLD_TIME   # nicht angefasst


def test_changed_file_replaces_chunks(db_session, fake_embedder):
    """Datei geändert: ein Dokument, neuer Abschnitt enthalten, keine alten Stücke."""
    _ingest(db_session, fake_embedder)
    document = db_session.scalar(select(Document).where(Document.path == 'README.md'))
    _backdate(db_session, document)
    old_ids = _chunk_ids(db_session, document.id)
    changed = README + '\n## Outputs\n\nDie Id des Workspaces.\n'

    result = ingest_file(
        db_session, source=SOURCE, path='README.md', content=changed, version=NEW_VERSION,
        document_type='terraform_module', embedder=fake_embedder,
    )

    assert result == 'updated'
    db_session.expire_all()
    documents = db_session.scalars(select(Document).where(Document.source == SOURCE)).all()
    assert len(documents) == 1
    document = documents[0]
    assert document.content == changed
    assert document.content_hash == content_hash(changed)
    assert document.version == NEW_VERSION
    assert document.updated_at > OLD_TIME

    # Vier neue Stücke, das letzte ist der neue Abschnitt; kein altes Stück übrig
    assert [chunk.chunk_index for chunk in document.chunks] == [0, 1, 2, 3]
    assert document.chunks[-1].meta['headings'][-1] == 'Outputs'
    assert not set(_chunk_ids(db_session, document.id)) & set(old_ids)
    assert db_session.scalar(select(func.count()).where(DocumentChunk.id.in_(old_ids))) == 0


def test_changed_chunker_version_reingests_unchanged_file(db_session, fake_embedder, monkeypatch):
    """Szenario 'Geänderte Zerlegungsregeln': gleicher Inhalt, höhere Version -> neu zerlegt."""
    _ingest(db_session, fake_embedder)
    document = db_session.scalar(select(Document).where(Document.path == 'README.md'))
    _backdate(db_session, document)
    old_hash = document.content_hash
    old_ids = _chunk_ids(db_session, document.id)
    calls_before = fake_embedder.calls

    monkeypatch.setattr(chunking, 'CHUNKER_VERSION', chunking.CHUNKER_VERSION + 1)
    result = _ingest(db_session, fake_embedder)   # derselbe Inhalt wie vorher

    assert result == 'updated'
    assert fake_embedder.calls == calls_before + 1   # neu eingebettet
    db_session.expire_all()
    document = db_session.get(Document, document.id)
    assert document.content_hash != old_hash
    assert document.content_hash == content_hash(README)   # Hash mit der neuen Version
    assert document.updated_at > OLD_TIME
    assert not set(_chunk_ids(db_session, document.id)) & set(old_ids)


OTHER_SOURCE = 'databricks/bundle-examples'


def _paths(db_session, source: str) -> set[str]:
    return set(db_session.scalars(select(Document.path).where(Document.source == source)))


def test_removed_file_is_deleted(db_session, fake_embedder):
    """Datei gelöscht: Das Dokument ist weg, samt Stücken; das einer anderen Quelle bleibt."""
    _ingest(db_session, fake_embedder, path='README.md')
    _ingest(db_session, fake_embedder, path='main.tf', content='variable "location" {}')
    ingest_file(
        db_session, source=OTHER_SOURCE, path='README.md', content=README, version=VERSION,
        document_type='bundle_example', embedder=fake_embedder,
    )
    readme = db_session.scalar(select(Document).where(Document.source == SOURCE, Document.path == 'README.md'))
    readme_chunk_ids = _chunk_ids(db_session, readme.id)
    assert readme_chunk_ids   # sonst prüft die Zeile unten nichts

    # Im Klon gibt es nur noch main.tf
    removed = remove_missing(db_session, SOURCE, keep_paths={'main.tf'})

    assert removed == 1
    assert _paths(db_session, SOURCE) == {'main.tf'}
    assert _paths(db_session, OTHER_SOURCE) == {'README.md'}   # gleicher Pfad, andere Quelle
    assert db_session.scalar(select(func.count()).where(DocumentChunk.id.in_(readme_chunk_ids))) == 0


def test_remove_missing_without_paths_empties_source(db_session, fake_embedder):
    """Keine Datei mehr im Klon: alle Dokumente der Quelle weg, andere Quellen bleiben."""
    _ingest(db_session, fake_embedder, path='README.md')
    _ingest(db_session, fake_embedder, path='main.tf', content='variable "location" {}')
    ingest_file(
        db_session, source=OTHER_SOURCE, path='README.md', content=README, version=VERSION,
        document_type='bundle_example', embedder=fake_embedder,
    )

    assert remove_missing(db_session, SOURCE, keep_paths=[]) == 2
    assert _paths(db_session, SOURCE) == set()
    assert _paths(db_session, OTHER_SOURCE) == {'README.md'}


def test_remove_missing_nothing_to_do(db_session, fake_embedder):
    """Alle Dateien noch da: nichts gelöscht."""
    _ingest(db_session, fake_embedder, path='README.md')

    assert remove_missing(db_session, SOURCE, keep_paths={'README.md'}) == 0
    assert _paths(db_session, SOURCE) == {'README.md'}
