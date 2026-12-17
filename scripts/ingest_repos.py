"""
Liest die aktiven Repos aus knowledge/sources.yaml in die Tabellen documents und document_chunks ein.

Die Repos klont man vorher selbst (die App braucht weder Netz zu GitHub noch ein Token):
    git clone --depth 1 https://github.com/databricks/bundle-examples <repos-dir>/bundle-examples

Aufruf aus dem Projektordner:
    python scripts/ingest_repos.py --repos-dir C:/Users/<name>/repos-knowledge --dry-run
    python scripts/ingest_repos.py --repos-dir C:/Users/<name>/repos-knowledge
    python scripts/ingest_repos.py --repos-dir ... --only databricks/bundle-examples

Immer zuerst --dry-run: zeigt Dateien, Stücke, Token und geschätzte Kosten, ohne etwas
zu speichern und ohne OPENAI_API_KEY. Die Logik steht in app/services/documents.py.
"""
import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from pathlib import Path

# Beim Aufruf als 'python scripts/ingest_repos.py' steht nur scripts/ im Suchpfad, nicht
# der Projektordner; ohne diese Zeile fände Python das Paket 'app' nicht.
PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from langchain_core.embeddings import Embeddings  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.llm import get_embedding_model  # noqa: E402
from app.services.documents import RepoEstimate, RepoSummary, estimate_repos, ingest_repos  # noqa: E402
from app.services.sources import RepoConfig, load_sources  # noqa: E402

DEFAULT_SOURCES = PROJECT_DIR / 'knowledge' / 'sources.yaml'


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='Liest die aktiven Repos aus knowledge/sources.yaml ein (Phase 4a, RAG).',
    )
    parser.add_argument('--repos-dir', type=Path, required=True,
                        help='Ordner mit den lokalen Klonen (dir aus sources.yaml ist relativ dazu)')
    parser.add_argument('--sources', type=Path, default=DEFAULT_SOURCES,
                        help=f'Konfiguration (Standard: {DEFAULT_SOURCES.relative_to(PROJECT_DIR).as_posix()})')
    parser.add_argument('--only', metavar='NAME',
                        help='nur dieses aktive Repo, z. B. databricks/bundle-examples')
    parser.add_argument('--dry-run', action='store_true',
                        help='nur zählen und Kosten schätzen: kein Embedding, nichts gespeichert')
    return parser.parse_args(argv)


def main(
        argv: Sequence[str] | None = None,
        session_factory: Callable[[], AbstractContextManager[Session]] = SessionLocal,
        make_embedder: Callable[[], Embeddings] = get_embedding_model,
) -> int:
    """
    Einstiegspunkt; liefert den Exit-Code (0 = gut, 1 = Abbruch).

    session_factory und make_embedder lassen sich in Tests ersetzen (Test-DB, Fake-Embedding).
    """
    args = parse_args(argv)
    repos = _select_repos(load_sources(args.sources).active(), args.only)
    if repos is None:
        return 1

    if args.dry_run:
        # Kein Embedding-Modell, keine Session: braucht weder Key noch Schreibzugriff
        print(format_estimates(estimate_repos(repos, args.repos_dir)))
        return 0

    try:
        # VOR der ersten Datei: Fehlt der Key, bricht es ab, bevor etwas gespeichert ist
        embedder = make_embedder()
    except RuntimeError as error:
        print(f'Abbruch: {error}', file=sys.stderr)
        return 1

    with session_factory() as db:
        summaries = ingest_repos(db, repos, args.repos_dir, embedder)   # commit() pro Repo
    print(format_summaries(summaries))
    return 0


def _select_repos(active: list[RepoConfig], only: str | None) -> list[RepoConfig] | None:
    """Alle aktiven Repos, oder mit --only genau eines davon; None bei unbekanntem Namen."""
    if only is None:
        return active
    selected = [repo for repo in active if repo.name == only]
    if not selected:
        names = ', '.join(repo.name for repo in active) or '(keine)'
        print(f'Abbruch: {only} ist kein aktives Repo. Aktiv sind: {names}', file=sys.stderr)
        return None
    return selected


def format_summaries(summaries: list[RepoSummary]) -> str:
    """Übersicht nach dem Einlesen, eine Zeile pro Repo."""
    header = ('Repo', 'Status', 'Dateien', 'neu', 'geändert', 'unverändert', 'gelöscht', 'übersprungen')
    rows = [
        (s.name, s.status, s.files, s.created, s.updated, s.unchanged, s.removed, s.skipped)
        for s in summaries
    ]
    return _table(header, rows)


def format_estimates(estimates: list[RepoEstimate]) -> str:
    """Übersicht im Probelauf, eine Zeile pro Repo und eine Summe."""
    header = ('Repo', 'Status', 'Dateien', 'Stücke', 'Token', 'Kosten (USD)')
    rows = [(e.name, e.status, e.files, e.chunks, e.tokens, f'{e.cost_usd:.4f}') for e in estimates]
    total_tokens = sum(e.tokens for e in estimates)
    total_cost = sum(e.cost_usd for e in estimates)
    rows.append(('Summe', '', sum(e.files for e in estimates), sum(e.chunks for e in estimates),
                 total_tokens, f'{total_cost:.4f}'))
    return _table(header, rows) + '\nSchätzung für ein vollständiges Einlesen; die Rechnung kommt von OpenAI.'


def _table(header: tuple, rows: list[tuple]) -> str:
    """Einfache Texttabelle: erste Spalte links-, übrige rechtsbündig."""
    cells = [tuple(str(value) for value in row) for row in (header, *rows)]
    widths = [max(len(row[i]) for row in cells) for i in range(len(header))]

    def line(row: tuple[str, ...]) -> str:
        first = row[0].ljust(widths[0])
        rest = (value.rjust(width) for value, width in zip(row[1:], widths[1:]))
        return '  '.join((first, *rest))

    separator = '  '.join('-' * width for width in widths)
    return '\n'.join([line(cells[0]), separator, *(line(row) for row in cells[1:])])


if __name__ == '__main__':
    # Warnungen (z. B. fehlender Klon) auf der Konsole zeigen
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    sys.exit(main())
