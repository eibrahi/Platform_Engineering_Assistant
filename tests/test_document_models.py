"""Tests für die Tabellen documents und document_chunks (ohne Embedding-Modell)."""
import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.models import EMBEDDING_DIMENSIONS, Document, DocumentChunk


def _document(path: str = 'README.md', source: str = 'databricks/bundle-examples') -> Document:
    """Ein Dokument mit Platzhalterwerten; content_hash muss nur 64 Zeichen haben."""
    return Document(
        title=path, source=source, path=path, document_type='bundle_example',
        version='abc123', content='Inhalt', content_hash='0' * 64,
    )


def _chunk(index: int) -> DocumentChunk:
    """Ein Stück mit einem Null-Vektor; für diese Tests zählt nur, dass es 1536 Werte sind."""
    return DocumentChunk(
        chunk_index=index, content=f'Stück {index}', token_count=2,
        embedding=[0.0] * EMBEDDING_DIMENSIONS,
    )


def _count_chunks(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(DocumentChunk))


def test_deleting_document_deletes_chunks(db_session):
    """ON DELETE CASCADE: Mit dem Dokument verschwinden seine Stücke."""
    # 1. Vorbereiten: ein Dokument mit zwei Stücken
    document = _document()
    document.chunks = [_chunk(0), _chunk(1)]
    db_session.add(document)
    db_session.flush()
    assert _count_chunks(db_session) == 2
    assert len(document.chunks[0].embedding) == EMBEDDING_DIMENSIONS

    # 2. Ausführen: per SQL löschen, damit nur die DATENBANK die Stücke löschen kann
    db_session.execute(delete(Document).where(Document.id == document.id))

    # 3. Prüfen
    assert _count_chunks(db_session) == 0


def test_same_source_and_path_is_rejected(db_session):
    """Unique (source, path): dieselbe Datei aus derselben Quelle gibt es nur einmal."""
    db_session.add(_document())
    db_session.flush()

    db_session.add(_document())
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_embedding_has_hnsw_cosine_index(db_session):
    """Die Suche braucht einen HNSW-Index mit vector_cosine_ops auf embedding."""
    indexdef = db_session.scalar(
        text(
            "SELECT indexdef FROM pg_indexes "
            "WHERE tablename = 'document_chunks' "
            "AND indexname = 'document_chunks_embedding_hnsw_idx'"
        )
    )
    assert indexdef is not None
    assert 'USING hnsw' in indexdef
    assert 'embedding vector_cosine_ops' in indexdef
    assert 'm=16' in indexdef.replace("'", '')
