"""
Suche in der Wissensbasis (Phase 4b).

Endpunkt POST /api/rag/search und Tool search_knowledge benutzen dieselben Funktionen
und unterscheiden sich nur darin, was sie aus den Treffern machen.
"""
from urllib.parse import quote

from langchain_core.embeddings import Embeddings
from sqlalchemy import Select, select, text
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk
from app.schemas.search import DEFAULT_SEARCH_LIMIT, SearchHit, SourceRef

GITHUB_URL = 'https://github.com'
# Nachkommastellen der Ähnlichkeit; mehr sagt bei Embeddings nichts aus
SIMILARITY_DIGITS = 4
# Trenner in Quellenangaben: 'Repo › Pfad › Überschrift'
LABEL_SEPARATOR = ' › '
# So viele Terraform-Blöcke bzw. YAML-Schlüssel nennt eine Quellenangabe höchstens
MAX_LABEL_ITEMS = 3


def github_url(source: str, version: str | None, path: str) -> str | None:
    """Link auf die Datei bei GitHub in genau dem eingelesenen Commit.

    Annahme: source ist 'Owner/Repo' bei GitHub, wie alle Einträge in sources.yaml.
    Ohne Commit kein Link: Ein Link auf 'main' könnte eine andere Fassung zeigen als die,
    aus der der Treffer stammt. quote() kodiert z. B. Leerzeichen im Pfad, '/' bleibt.
    """
    if not version:
        return None
    return f'{GITHUB_URL}/{source}/blob/{version}/{quote(path)}'


def hit_label(hit: SourceRef) -> str:
    """Lesbare Quellenangabe, z. B. 'Azure/… › README.md › Required Inputs › location'.

    Markdown: der Pfad der Überschriften. Terraform/YAML: die Blöcke bzw. Schlüssel im
    Stück, höchstens MAX_LABEL_ITEMS, danach '…'. Ohne meta nur Repo und Pfad.
    """
    parts = [hit.source, hit.path]
    if headings := hit.meta.get('headings'):
        parts.extend(headings)
    elif items := hit.meta.get('blocks') or hit.meta.get('keys'):
        shown = ', '.join(items[:MAX_LABEL_ITEMS])
        parts.append(shown + (', …' if len(items) > MAX_LABEL_ITEMS else ''))
    return LABEL_SEPARATOR.join(parts)


def search_statement(
        query_vector: list[float],
        limit: int,
        source: str | None = None,
        document_type: str | None = None,
) -> Select:
    """Die SELECT-Abfrage der Suche, ohne sie auszuführen (der Test prüft daran das SQL).

    Es werden nur Spalten gewählt, keine ganzen Objekte: So wird das Embedding der Stücke
    gar nicht erst geladen. cosine_distance() wird in SQL zum Operator <=>; nur dazu passt
    der HNSW-Index mit vector_cosine_ops. Zweite Sortierung nach id: gleich weit entfernte
    Stücke kommen immer in derselben Reihenfolge.
    """
    distance = DocumentChunk.embedding.cosine_distance(query_vector).label('distance')
    statement = (
        select(
            DocumentChunk.id,
            DocumentChunk.document_id,
            DocumentChunk.chunk_index,
            DocumentChunk.content,
            DocumentChunk.meta,
            Document.source,
            Document.path,
            Document.document_type,
            Document.version,
            distance,
        )
        .join(Document, DocumentChunk.document_id == Document.id)
        .order_by(distance, DocumentChunk.id)
        .limit(limit)
    )
    if source is not None:
        statement = statement.where(Document.source == source)
    if document_type is not None:
        statement = statement.where(Document.document_type == document_type)
    return statement


def search_chunks(
        db: Session,
        query_vector: list[float],
        limit: int = DEFAULT_SEARCH_LIMIT,
        source: str | None = None,
        document_type: str | None = None,
) -> list[SearchHit]:
    """Die limit Stücke, deren Embedding query_vector am ähnlichsten ist, ähnlichste zuerst.

    Mit Filter kann ein HNSW-Index zu wenige Treffer liefern: Er sucht erst die nächsten
    Stücke (ef_search, Standard 40) und filtert danach. iterative_scan (ab pgvector 0.8)
    sucht weiter, bis genug Treffer da sind. 'relaxed_order' kann dabei die Reihenfolge
    leicht vertauschen; deshalb wird außen noch einmal sortiert. SET LOCAL gilt nur bis
    zum Ende der Transaktion.
    """
    statement = search_statement(query_vector, limit, source, document_type)
    if source is not None or document_type is not None:
        db.execute(text('SET LOCAL hnsw.iterative_scan = relaxed_order'))
        inner = statement.subquery()
        statement = select(inner).order_by(inner.c.distance, inner.c.id)

    return [
        SearchHit(
            document_id=row.document_id,
            chunk_index=row.chunk_index,
            source=row.source,
            path=row.path,
            document_type=row.document_type,
            version=row.version,
            meta=row.meta,
            similarity=round(1 - row.distance, SIMILARITY_DIGITS),
            url=github_url(row.source, row.version, row.path),
            content=row.content,
        )
        for row in db.execute(statement)
    ]


def search_knowledge(
        db: Session,
        embedder: Embeddings,
        query: str,
        limit: int = DEFAULT_SEARCH_LIMIT,
        source: str | None = None,
        document_type: str | None = None,
) -> list[SearchHit]:
    """Sucht zu einer Frage in der Wissensbasis: Frage einbetten, dann search_chunks().

    Genau EIN Embedding pro Suche, das der Frage. embed_query statt embed_documents:
    Manche Modelle betten Fragen und Dokumente unterschiedlich ein; bei OpenAI ist es
    dasselbe, die Absicht steht aber so im Code.
    Das Embedding-Modell kommt als Parameter (wie bei ingest_file): In der App ist es
    get_embedding_model(), in den Tests ein Fake.
    """
    query_vector = embedder.embed_query(query)
    return search_chunks(db, query_vector, limit, source, document_type)
