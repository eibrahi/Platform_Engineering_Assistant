"""Tests für die Suche in der Wissensbasis (Schemas, Link, später die Abfrage)."""
import pytest
from pydantic import ValidationError
from sqlalchemy import text

from app.models import Document, DocumentChunk
from app.schemas.search import SearchHit, SearchRequest, SourceRef
from app.services.search import (
    github_url, hit_label, search_chunks, search_knowledge, search_statement,
)

AVM = 'Azure/terraform-azurerm-avm-res-databricks-workspace'
BUNDLES = 'databricks/bundle-examples'


def test_github_url_points_to_commit():
    """Szenario 'Link auf den Commit'."""
    assert github_url('databricks/bundle-examples', 'abc123', 'README.md') == (
        'https://github.com/databricks/bundle-examples/blob/abc123/README.md'
    )


def test_github_url_keeps_folders_and_encodes_spaces():
    assert github_url('o/r', 'abc123', 'examples/my job/main.tf') == (
        'https://github.com/o/r/blob/abc123/examples/my%20job/main.tf'
    )


@pytest.mark.parametrize('version', [None, ''])
def test_github_url_without_commit(version):
    """Szenario 'Ohne Commit kein Link'."""
    assert github_url('databricks/bundle-examples', version, 'README.md') is None


def _ref(meta: dict) -> SourceRef:
    return SourceRef(document_id=1, chunk_index=0, source='o/r', path='main.tf',
                     document_type='terraform_module', version=None, meta=meta,
                     similarity=0.5, url=None)


@pytest.mark.parametrize(('meta', 'expected'), [
    ({'headings': ['Modul', 'Inputs']}, 'o/r › main.tf › Modul › Inputs'),
    ({'block': 'variable a', 'blocks': ['variable a', 'variable b']},
     'o/r › main.tf › variable a, variable b'),
    ({'block': 'variable a', 'blocks': ['variable a', 'variable b', 'variable c', 'variable d']},
     'o/r › main.tf › variable a, variable b, variable c, …'),
    ({'key': 'bundle', 'keys': ['bundle', 'targets']}, 'o/r › main.tf › bundle, targets'),
    ({}, 'o/r › main.tf'),
    ({'headings': []}, 'o/r › main.tf'),
])
def test_hit_label(meta, expected):
    """Quellenangabe: Überschriften-Pfad, sonst höchstens drei Blöcke/Schlüssel."""
    assert hit_label(_ref(meta)) == expected


def test_search_request_defaults():
    request = SearchRequest(query='  Workspace mit Private Link  ')
    assert request.query == 'Workspace mit Private Link'   # Rand abgeschnitten
    assert request.limit == 5
    assert request.source is None
    assert request.document_type is None


@pytest.mark.parametrize('data', [
    {'query': ''},
    {'query': '   '},                      # nur Leerraum zählt als leer
    {'query': 'x' * 1001},
    {'query': 'x', 'limit': 0},
    {'query': 'x', 'limit': 21},           # Spec: höchstens 20
])
def test_search_request_rejects_invalid(data):
    with pytest.raises(ValidationError):
        SearchRequest(**data)


@pytest.mark.parametrize('data', [
    {'query': 'x' * 1000},
    {'query': 'x', 'limit': 1},
    {'query': 'x', 'limit': 20},
])
def test_search_request_accepts_limits(data):
    SearchRequest(**data)


def test_source_ref_has_no_content_and_hit_has_no_embedding():
    """Quellen tragen keinen Text, Treffer kein Embedding."""
    assert 'content' not in SourceRef.model_fields
    assert 'content' in SearchHit.model_fields
    assert 'embedding' not in SearchHit.model_fields


# --- Suche in der Datenbank --------------------------------------------------------------
# Das Fake-Embedding liefert für denselben Text denselben Vektor, sonst zufällige Vektoren.
# Wer nach dem genauen Text eines Stücks sucht, bekommt es also mit Ähnlichkeit 1.0 zuerst;
# alle anderen Stücke liegen bei etwa 0. Deshalb prüfen die Tests nur den ersten Treffer genau.


def _add_document(db_session, embedder, source, path, contents, *,
                  document_type='terraform_module', version='abc123') -> Document:
    """Ein Dokument mit einem Stück pro Text, Embeddings vom Fake."""
    vectors = embedder.embed_documents(contents)
    document = Document(
        title=path, source=source, path=path, document_type=document_type, version=version,
        content='\n\n'.join(contents), content_hash='0' * 64,
        chunks=[
            DocumentChunk(chunk_index=i, content=content, token_count=10,
                          meta={'headings': [f'Abschnitt {i}']}, embedding=vector)
            for i, (content, vector) in enumerate(zip(contents, vectors, strict=True))
        ],
    )
    db_session.add(document)
    db_session.flush()
    return document


def test_exact_text_comes_first(db_session, fake_embedder):
    """Szenario 'Passendes Stück zuerst': gleicher Text, Ähnlichkeit 1, Quelle vollständig."""
    _add_document(db_session, fake_embedder, AVM, 'README.md',
                  ['Workspace mit Private Link', 'Kundenseitige Schlüssel', 'Diagnose'])
    _add_document(db_session, fake_embedder, BUNDLES, 'jobs/README.md', ['Ein Job pro Bundle'])

    hits = search_chunks(db_session, fake_embedder.embed_query('Kundenseitige Schlüssel'))

    first = hits[0]
    assert first.content == 'Kundenseitige Schlüssel'
    assert first.similarity == pytest.approx(1.0)
    assert (first.source, first.path, first.chunk_index) == (AVM, 'README.md', 1)
    assert first.document_type == 'terraform_module'
    assert first.version == 'abc123'
    assert first.meta == {'headings': ['Abschnitt 1']}
    assert first.url == f'https://github.com/{AVM}/blob/abc123/README.md'
    # ähnlichste zuerst, alle vier Stücke gefunden
    similarities = [hit.similarity for hit in hits]
    assert similarities == sorted(similarities, reverse=True)
    assert len(hits) == 4


def test_default_limit_is_five(db_session, fake_embedder):
    """Szenario 'Begrenzte Anzahl': 8 Stücke, ohne Angabe genau 5 Treffer."""
    _add_document(db_session, fake_embedder, AVM, 'README.md', [f'Stück {i}' for i in range(8)])

    assert len(search_chunks(db_session, fake_embedder.embed_query('Stück 3'))) == 5
    assert len(search_chunks(db_session, fake_embedder.embed_query('Stück 3'), limit=2)) == 2


def test_filter_by_source(db_session, fake_embedder):
    """Szenario 'Filter auf ein Repo': das ähnlichste Stück liegt im anderen Repo."""
    _add_document(db_session, fake_embedder, AVM, 'README.md', ['Private Link'])
    _add_document(db_session, fake_embedder, BUNDLES, 'README.md', ['Bundle A', 'Bundle B'])

    hits = search_chunks(db_session, fake_embedder.embed_query('Private Link'), source=BUNDLES)

    assert [hit.source for hit in hits] == [BUNDLES, BUNDLES]
    assert 'Private Link' not in [hit.content for hit in hits]


def test_filter_by_document_type(db_session, fake_embedder):
    _add_document(db_session, fake_embedder, AVM, 'main.tf', ['resource x'])
    _add_document(db_session, fake_embedder, BUNDLES, 'databricks.yml', ['bundle: y'],
                  document_type='bundle_example')

    hits = search_chunks(db_session, fake_embedder.embed_query('resource x'),
                         document_type='bundle_example')

    assert [hit.content for hit in hits] == ['bundle: y']


def test_empty_knowledge_base(db_session, fake_embedder):
    """Szenario 'Leere Wissensbasis': leere Liste, kein Fehler."""
    assert search_chunks(db_session, fake_embedder.embed_query('irgendwas')) == []


def _iterative_scan(db_session) -> str | None:
    return db_session.scalar(text("SELECT current_setting('hnsw.iterative_scan', true)"))


@pytest.mark.parametrize('filters', [{'source': BUNDLES}, {'document_type': 'bundle_example'}])
def test_filter_turns_on_iterative_scan(db_session, fake_embedder, filters):
    """Mit Filter darf der Index nicht zu früh aufhören (pgvector 0.8: iterative_scan)."""
    search_chunks(db_session, fake_embedder.embed_query('x'), **filters)
    assert _iterative_scan(db_session) == 'relaxed_order'


def test_without_filter_iterative_scan_stays_off(db_session, fake_embedder):
    search_chunks(db_session, fake_embedder.embed_query('x'))
    assert _iterative_scan(db_session) != 'relaxed_order'


def test_search_uses_cosine_operator(fake_embedder):
    """Die Abfrage sortiert mit <=> (Kosinus-Abstand); nur dazu passt der HNSW-Index mit
    vector_cosine_ops (siehe test_embedding_has_hnsw_cosine_index). Mit <-> (L2) würde
    Postgres den Index nicht benutzen, und die Suche würde unbemerkt langsam.

    Bewusst kein EXPLAIN: Welchen Plan Postgres wählt, hängt von den Statistiken der
    Tabelle ab und damit davon, welche Tests vorher liefen.
    """
    sql = str(search_statement(fake_embedder.embed_query('x'), limit=5).compile())
    # sortiert wird über den Alias der Spalte: '... <=> :embedding_1 AS distance ... ORDER BY distance'
    assert 'document_chunks.embedding <=> :embedding_1 AS distance' in sql
    assert 'ORDER BY distance' in sql


def test_search_knowledge_embeds_question_once(db_session, fake_embedder):
    """Szenario 'Ein Embedding pro Suche': genau ein Embedding, das der Frage."""
    _add_document(db_session, fake_embedder, AVM, 'README.md', ['Private Link', 'Diagnose'])
    calls_before, queries_before = fake_embedder.calls, fake_embedder.queries

    hits = search_knowledge(db_session, fake_embedder, 'Private Link')

    assert fake_embedder.queries == queries_before + 1
    assert fake_embedder.calls == calls_before          # keine Dokumente eingebettet
    # Die Frage wurde wirklich benutzt: Ähnlichkeit 1.0 gibt es nur für genau diesen Text
    assert hits[0].content == 'Private Link'
    assert hits[0].similarity == pytest.approx(1.0)
    assert len(hits) == 2


def test_search_knowledge_passes_limit_and_filters(db_session, fake_embedder):
    """Anzahl und Filter kommen bei search_chunks an."""
    _add_document(db_session, fake_embedder, AVM, 'README.md', ['A', 'B', 'C'])
    _add_document(db_session, fake_embedder, BUNDLES, 'README.md', ['D', 'E', 'F'],
                  document_type='bundle_example')

    assert len(search_knowledge(db_session, fake_embedder, 'A', limit=2)) == 2
    assert {hit.source for hit in search_knowledge(db_session, fake_embedder, 'A',
                                                   source=BUNDLES)} == {BUNDLES}
    assert {hit.document_type for hit in search_knowledge(
        db_session, fake_embedder, 'A', document_type='bundle_example')} == {'bundle_example'}
