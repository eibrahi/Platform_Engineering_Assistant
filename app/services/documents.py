"""
Dokumente speichern und aktuell halten (Phase 4a, RAG-Grundlage).

Das Embedding-Modell kommt als Parameter (`embedder`), so wie build_graph das
Chat-Modell bekommt: In der App ist es get_embedding_model(), in den Tests ein Fake.
Wie die übrigen Services macht dieser nur flush(), kein commit(). Einzige Ausnahme:
ingest_repos() committet nach JEDEM Repo, damit ein Fehler in Repo 2 die Arbeit an
Repo 1 nicht verwirft.
"""
import hashlib
import logging
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from langchain_core.embeddings import Embeddings
from sqlalchemy import Row, delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Document, DocumentChunk
from app.services import chunking
from app.services.chunking import chunk_text, kind_for_path
from app.services.sources import RepoConfig, select_files

logger = logging.getLogger(__name__)

# Preis für text-embedding-3-small in US-Dollar pro 1 Mio. Token, Stand Dezember 2026.
# Nur für die Schätzung im Probelauf; die Rechnung kommt von OpenAI.
EMBEDDING_PRICE_PER_MILLION_USD = 0.02

IngestResult = Literal['created', 'updated', 'unchanged']


@dataclass
class RepoSummary:
    """Ergebnis für ein Repo; daraus wird die Übersicht am Ende des Skripts."""
    name: str
    status: Literal['ingested', 'missing']
    version: str | None = None
    files: int = 0        # passende Dateien im Klon
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    skipped: int = 0      # nicht lesbar (binär oder kein UTF-8)


def content_hash(content: str) -> str:
    """SHA-256 aus Version der Zerlegungsregeln und Inhalt, als 64 Hex-Zeichen.

    Erkennt geänderte Dateien UND geänderte Regeln: Steigt CHUNKER_VERSION, passt kein
    gespeicherter Hash mehr, und jede Datei wird beim nächsten Einlesen neu zerlegt.
    chunking.CHUNKER_VERSION wird bei jedem Aufruf gelesen (nicht beim Import kopiert),
    damit ein Test die Version mit monkeypatch ändern kann.
    """
    data = f'chunker-v{chunking.CHUNKER_VERSION}\n{content}'
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def ingest_file(
        db: Session,
        source: str,
        path: str,
        content: str,
        version: str | None,
        document_type: str,
        embedder: Embeddings,
) -> IngestResult:
    """
    Speichert eine Datei als Dokument mit Stücken und Embeddings.

    source: Repo, z. B. 'databricks/bundle-examples'; path: Pfad im Repo mit '/'.
    version: Commit-Hash des Klons. Liefert, was passiert ist:
    - 'created':   neu angelegt
    - 'unchanged': Inhalt gleich -> nichts angefasst, KEIN Embedding berechnet
    - 'updated':   Inhalt anders -> Dokument aktualisiert, alle Stücke ersetzt
    """
    new_hash = content_hash(content)
    document = db.scalar(select(Document).where(Document.source == source, Document.path == path))

    if document is not None and document.content_hash == new_hash:
        # Vor jedem Embedding prüfen: Das ist der Teil, der Geld kostet
        return 'unchanged'

    # Erst einbetten, dann ändern: Scheitert der Aufruf, ist noch nichts angefasst
    chunks = _build_chunks(path, content, embedder)

    if document is not None:
        _replace(db, document, content, new_hash, version, document_type, chunks)
        return 'updated'

    document = Document(
        source=source,
        path=path,
        title=PurePosixPath(path).name,   # Dateiname, z. B. 'README.md'
        document_type=document_type,
        version=version,
        content=content,
        content_hash=new_hash,
    )
    document.chunks = chunks
    db.add(document)
    db.flush()
    return 'created'


def _replace(
        db: Session,
        document: Document,
        content: str,
        new_hash: str,
        version: str | None,
        document_type: str,
        chunks: list[DocumentChunk],
) -> None:
    """Aktualisiert ein vorhandenes Dokument und ersetzt alle seine Stücke."""
    document.content = content
    document.content_hash = new_hash
    document.version = version
    document.document_type = document_type   # falls die Konfiguration geändert wurde
    # updated_at setzt die Datenbank selbst (onupdate=func.now() im Modell)

    # Alte Stücke ZUERST löschen (delete-orphan) und flushen. Sonst schreibt SQLAlchemy
    # die neuen Stücke vor dem Löschen der alten, und (document_id, chunk_index)
    # wäre doppelt -> IntegrityError.
    document.chunks.clear()
    db.flush()
    document.chunks = chunks
    db.flush()


def _build_chunks(path: str, content: str, embedder: Embeddings) -> list[DocumentChunk]:
    """Zerlegt den Inhalt passend zur Dateiart und bettet alle Stücke mit EINEM Aufruf ein."""
    chunks = chunk_text(content, kind_for_path(path))
    if not chunks:
        return []   # leere Datei: kein Aufruf, keine Kosten
    vectors = embedder.embed_documents([chunk.content for chunk in chunks])
    return [
        DocumentChunk(
            chunk_index=index,
            content=chunk.content,
            token_count=chunk.token_count,
            meta=chunk.meta,
            embedding=vector,
        )
        for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
    ]


def remove_missing(db: Session, source: str, keep_paths: Iterable[str]) -> int:
    """
    Löscht die Dokumente der Quelle, deren Pfad nicht in keep_paths steht.

    keep_paths sind die Pfade, die beim Einlesen im Klon gefunden wurden. Was dort
    fehlt, wurde im Repo gelöscht (oder fällt nicht mehr unter die Muster).
    Andere Quellen bleiben unberührt. Liefert die Zahl der gelöschten Dokumente.
    """
    statement = (
        delete(Document)
        .where(Document.source == source, Document.path.not_in(list(keep_paths)))
        # Ein einziges DELETE per SQL: Die Stücke löscht ON DELETE CASCADE in der
        # Datenbank. Über die Session müsste SQLAlchemy erst alle Stücke samt Vektoren laden.
        .execution_options(synchronize_session='fetch')
    )
    return db.execute(statement).rowcount


def ingest_repos(
        db: Session,
        repos: list[RepoConfig],
        repos_dir: Path,
        embedder: Embeddings,
) -> list[RepoSummary]:
    """
    Liest mehrere Repos ein und committet nach jedem einzelnen.

    Fehlt der Ordner eines Repos, gibt es eine Warnung mit seinem Namen; seine
    Dokumente bleiben unangetastet, und es geht mit dem nächsten Repo weiter.
    """
    summaries = []
    for repo in repos:
        repo_path = repos_dir / repo.dir
        if not repo_path.is_dir():
            logger.warning('Klon für %s fehlt: %s – übersprungen, Dokumente bleiben', repo.name, repo_path)
            summaries.append(RepoSummary(name=repo.name, status='missing'))
            continue
        summaries.append(ingest_repo(db, repo, repo_path, embedder))
        db.commit()   # Repo fertig: festschreiben, bevor das nächste beginnt
    return summaries


def ingest_repo(db: Session, repo: RepoConfig, repo_path: Path, embedder: Embeddings) -> RepoSummary:
    """Liest die passenden Dateien EINES Klons ein und löscht Dokumente entfernter Dateien."""
    version = git_head(repo_path)
    paths = select_files(repo_path, repo.include, repo.exclude)
    summary = RepoSummary(name=repo.name, status='ingested', version=version, files=len(paths))

    for path in paths:
        content = read_text_file(repo_path / path)
        if content is None:
            logger.warning('%s: %s ist keine Textdatei – übersprungen', repo.name, path)
            summary.skipped += 1
            continue
        result = ingest_file(db, repo.name, path, content, version, repo.document_type, embedder)
        setattr(summary, result, getattr(summary, result) + 1)   # created/updated/unchanged hochzählen

    # Übersprungene Dateien zählen mit: Sie gibt es ja noch, ihr altes Dokument bleibt
    summary.removed = remove_missing(db, repo.name, keep_paths=paths)
    return summary


def git_head(repo_path: Path) -> str:
    """Commit-Hash des Klons (40 Zeichen); wird zu documents.version."""
    try:
        completed = subprocess.run(
            ['git', '-C', str(repo_path), 'rev-parse', 'HEAD'],
            capture_output=True, text=True, check=True,
        )
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f'{repo_path} ist kein Git-Klon: {error.stderr.strip()}') from error
    return completed.stdout.strip()


def read_text_file(path: Path) -> str | None:
    """Inhalt als UTF-8-Text, oder None für Binärdateien (Postgres speichert kein \\x00 in TEXT)."""
    try:
        content = path.read_text(encoding='utf-8')
    except UnicodeDecodeError:
        return None
    return None if '\x00' in content else content


@dataclass
class RepoEstimate:
    """Ergebnis des Probelaufs für ein Repo: was ein VOLLSTÄNDIGES Einlesen kosten würde."""
    name: str
    status: Literal['estimated', 'missing']
    files: int = 0
    chunks: int = 0
    tokens: int = 0
    skipped: int = 0

    @property
    def cost_usd(self) -> float:
        return self.tokens / 1_000_000 * EMBEDDING_PRICE_PER_MILLION_USD


def estimate_repos(repos: list[RepoConfig], repos_dir: Path) -> list[RepoEstimate]:
    """
    Probelauf: Dateien lesen, zerlegen, Token zählen. Ohne Datenbank und ohne Embedding-Modell.

    Die Funktion bekommt beides gar nicht erst als Parameter: So kann sie weder etwas
    speichern noch Geld kosten. Unveränderte Dateien zählen mit (obere Grenze der Kosten).
    """
    estimates = []
    for repo in repos:
        repo_path = repos_dir / repo.dir
        if not repo_path.is_dir():
            logger.warning('Klon für %s fehlt: %s – übersprungen', repo.name, repo_path)
            estimates.append(RepoEstimate(name=repo.name, status='missing'))
            continue
        estimates.append(estimate_repo(repo, repo_path))
    return estimates


def estimate_repo(repo: RepoConfig, repo_path: Path) -> RepoEstimate:
    """Zählt Dateien, Stücke und Token eines Klons, genau so zerlegt wie beim echten Einlesen."""
    paths = select_files(repo_path, repo.include, repo.exclude)
    estimate = RepoEstimate(name=repo.name, status='estimated', files=len(paths))
    for path in paths:
        content = read_text_file(repo_path / path)
        if content is None:
            estimate.skipped += 1
            continue
        chunks = chunk_text(content, kind_for_path(path))
        estimate.chunks += len(chunks)
        estimate.tokens += sum(chunk.token_count for chunk in chunks)
    return estimate


# Sortierung unabhängig von der Collation der Datenbank: ohne Rücksicht auf Groß- und
# Kleinschreibung (wie die Dateiliste auf GitHub), Gleichstand byteweise ("C"). Ohne das
# hinge die Reihenfolge davon ab, mit welchem Locale die Datenbank angelegt wurde.
_SORT_BY_SOURCE_AND_PATH = (
    func.lower(Document.source).collate('C'),
    func.lower(Document.path).collate('C'),
    Document.id,
)


def list_documents(
        db: Session,
        source: str | None = None,
        document_type: str | None = None,
) -> list[Row]:
    """
    Dokumente ohne Inhalt, mit der Zahl ihrer Stücke, sortiert nach Quelle und Pfad.

    Liefert Zeilen mit genau den Spalten von DocumentRead. Der Inhalt wird gar nicht
    erst geladen, und die Stücke werden per Unterabfrage gezählt statt geladen.
    """
    chunk_count = (
        select(func.count(DocumentChunk.id))
        .where(DocumentChunk.document_id == Document.id)
        .scalar_subquery()   # eine Zahl pro Zeile der äußeren Abfrage (korreliert über Document.id)
        .label('chunk_count')
    )
    query = select(
        Document.id, Document.title, Document.source, Document.path,
        Document.document_type, Document.version, Document.updated_at, chunk_count,
    ).order_by(*_SORT_BY_SOURCE_AND_PATH)

    if source is not None:
        query = query.where(Document.source == source)
    if document_type is not None:
        query = query.where(Document.document_type == document_type)

    return list(db.execute(query).all())


def get_document(db: Session, document_id: int) -> Document | None:
    """
    Ein Dokument mit seinen Stücken (sortiert nach chunk_index, siehe Modell), oder None.

    Die Stücke werden in EINER zweiten Abfrage geladen (selectinload), und zwar ohne
    die Spalte embedding: Die API zeigt sie nicht, und 1536 Zahlen pro Stück zu laden
    wäre reine Verschwendung.
    """
    query = (
        select(Document)
        .where(Document.id == document_id)
        .options(selectinload(Document.chunks).defer(DocumentChunk.embedding))
    )
    return db.scalar(query)
