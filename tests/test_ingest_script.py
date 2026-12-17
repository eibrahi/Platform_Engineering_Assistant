"""Tests für scripts/ingest_repos.py (Test-DB und Fake-Embedding statt OpenAI)."""
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.config import settings
from app.llm import get_embedding_model
from app.models import Document
from scripts.ingest_repos import PROJECT_DIR, main
from tests.test_ingest_repo import WORKSPACE_FILES, make_git_repo

SOURCES = '''
repos:
  - name: org/workspace
    dir: workspace
    document_type: terraform_module
    enabled: true
    include: ["*.tf", "README.md"]
  - name: org/bundles
    dir: bundles
    document_type: bundle_example
    enabled: true
    include: ["**/databricks.yml"]
  - name: org/aus
    dir: aus
    document_type: bundle_example
    enabled: false
    include: ["**/*"]
'''


@pytest.fixture
def repos_dir(tmp_path) -> Path:
    """Zwei Klone (workspace, bundles) und eine sources.yaml in tmp_path; 'aus' ist abgeschaltet."""
    make_git_repo(tmp_path / 'workspace', WORKSPACE_FILES)
    make_git_repo(tmp_path / 'bundles', {'jobs/databricks.yml': 'bundle:\n  name: jobs\n'})
    make_git_repo(tmp_path / 'aus', {'README.md': '# darf nicht eingelesen werden\n'})
    (tmp_path / 'sources.yaml').write_text(SOURCES, encoding='utf-8')
    return tmp_path


def _run(repos_dir: Path, db_session, *extra: str, make_embedder=get_embedding_model) -> int:
    """main() mit der Test-Session; nullcontext, damit 'with' die Test-Session nicht schließt."""
    return main(
        ['--repos-dir', str(repos_dir), '--sources', str(repos_dir / 'sources.yaml'), *extra],
        session_factory=lambda: nullcontext(db_session),
        make_embedder=make_embedder,
    )


def _document_count(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(Document))


def test_ingest_prints_summary(db_session, fake_embedder, repos_dir, capsys):
    """Echter Lauf: aktive Repos eingelesen, das abgeschaltete nicht; Übersicht pro Repo."""
    assert _run(repos_dir, db_session, make_embedder=lambda: fake_embedder) == 0

    sources = set(db_session.scalars(select(Document.source)))
    assert sources == {'org/workspace', 'org/bundles'}
    out = capsys.readouterr().out
    assert 'neu' in out and 'unverändert' in out and 'gelöscht' in out
    assert 'org/workspace' in out and 'org/bundles' in out and 'org/aus' not in out


def test_dry_run_prints_costs(db_session, fake_embedder, repos_dir, capsys, monkeypatch):
    """Probelauf: Dateien, Stücke, Token, Kosten; auch ohne Key, und nichts gespeichert."""
    monkeypatch.setattr(settings, 'openai_api_key', None)

    assert _run(repos_dir, db_session, '--dry-run', make_embedder=lambda: fake_embedder) == 0

    out = capsys.readouterr().out
    for column in ('Dateien', 'Stücke', 'Token', 'Kosten (USD)', 'Summe'):
        assert column in out
    assert fake_embedder.calls == 0
    assert _document_count(db_session) == 0


def test_without_api_key(db_session, repos_dir, capsys, monkeypatch):
    """Kein API-Schlüssel: Abbruch mit Meldung, die OPENAI_API_KEY nennt; kein Dokument."""
    monkeypatch.setattr(settings, 'openai_api_key', None)

    exit_code = _run(repos_dir, db_session)   # echtes get_embedding_model()

    assert exit_code == 1
    assert 'OPENAI_API_KEY' in capsys.readouterr().err
    assert _document_count(db_session) == 0


def test_only_one_repo(db_session, fake_embedder, repos_dir):
    """--only: nur dieses Repo."""
    assert _run(repos_dir, db_session, '--only', 'org/bundles', make_embedder=lambda: fake_embedder) == 0

    assert set(db_session.scalars(select(Document.source))) == {'org/bundles'}


@pytest.mark.parametrize('name', ['org/gibt-es-nicht', 'org/aus'])
def test_only_unknown_or_disabled_repo(db_session, fake_embedder, repos_dir, capsys, name):
    """--only mit unbekanntem oder abgeschaltetem Repo: Abbruch mit Liste der aktiven Repos."""
    assert _run(repos_dir, db_session, '--only', name, make_embedder=lambda: fake_embedder) == 1

    err = capsys.readouterr().err
    assert name in err and 'org/workspace' in err
    assert fake_embedder.calls == 0


def test_help_as_script():
    """'python scripts/ingest_repos.py --help' läuft (Suchpfad stimmt) und nennt alle Parameter."""
    completed = subprocess.run(
        [sys.executable, 'scripts/ingest_repos.py', '--help'],
        cwd=PROJECT_DIR, capture_output=True, text=True, check=True,
    )
    for option in ('--repos-dir', '--sources', '--only', '--dry-run'):
        assert option in completed.stdout
