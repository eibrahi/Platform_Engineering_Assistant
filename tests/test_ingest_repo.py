"""Tests für das Einlesen ganzer Repos aus lokalen Git-Klonen (in tmp_path, Fake-Embedding)."""
import logging
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models import Document, DocumentChunk
from app.services.chunking import chunk_text, kind_for_path
from app.services.documents import (
    EMBEDDING_PRICE_PER_MILLION_USD,
    RepoEstimate,
    estimate_repos,
    ingest_file,
    ingest_repo,
    ingest_repos,
)
from app.services.sources import RepoConfig

WORKSPACE = RepoConfig(
    name='Azure/terraform-azurerm-avm-res-databricks-workspace',
    dir='workspace',
    document_type='terraform_module',
    enabled=True,
    include=['*.tf', 'README.md'],
)
BUNDLES = RepoConfig(
    name='databricks/bundle-examples',
    dir='bundles',
    document_type='bundle_example',
    enabled=True,
    include=['**/databricks.yml'],
)


def _git(repo: Path, *args: str) -> str:
    """git mit eigener Identität und ohne Signatur: unabhängig von der globalen Git-Konfiguration."""
    completed = subprocess.run(
        ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
         '-c', 'commit.gpgsign=false', '-C', str(repo), *args],
        capture_output=True, text=True, check=True,
    )
    return completed.stdout.strip()


def make_git_repo(folder: Path, files: dict[str, str | bytes]) -> str:
    """Legt ein Git-Repo mit diesen Dateien und einem Commit an; liefert den Commit-Hash."""
    folder.mkdir(parents=True)
    _git(folder, 'init', '--quiet')
    write_files(folder, files)
    return commit_all(folder)


def write_files(folder: Path, files: dict[str, str | bytes]) -> None:
    for relative, content in files.items():
        file = folder / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            file.write_bytes(content)
        else:
            file.write_text(content, encoding='utf-8')


def commit_all(folder: Path) -> str:
    _git(folder, 'add', '--all')
    _git(folder, 'commit', '--quiet', '-m', 'Stand')
    return _git(folder, 'rev-parse', 'HEAD')


WORKSPACE_FILES = {
    'main.tf': 'resource "azurerm_databricks_workspace" "this" {\n  name = var.name\n}\n',
    'variables.tf': 'variable "name" {\n  type = string\n}\n',
    'README.md': '# Workspace\n\nLegt einen Workspace an.\n',
    'main.go': 'package main\n',                       # passt nicht zu den Mustern
    'examples/default/main.tf': 'module "x" {}\n',     # '*.tf' gilt nur im Wurzelordner
}


def _documents(db_session, source: str) -> dict[str, Document]:
    return {d.path: d for d in db_session.scalars(select(Document).where(Document.source == source))}


def test_version_is_commit_hash(db_session, fake_embedder, tmp_path):
    """Jedes Dokument trägt den Commit-Hash des Klons; nur passende Dateien werden gelesen."""
    commit = make_git_repo(tmp_path / 'workspace', WORKSPACE_FILES)

    summary = ingest_repo(db_session, WORKSPACE, tmp_path / 'workspace', fake_embedder)

    assert len(commit) == 40
    documents = _documents(db_session, WORKSPACE.name)
    assert set(documents) == {'README.md', 'main.tf', 'variables.tf'}
    assert {d.version for d in documents.values()} == {commit}
    assert {d.document_type for d in documents.values()} == {'terraform_module'}
    assert (summary.status, summary.version, summary.files, summary.created) == ('ingested', commit, 3, 3)


def test_second_run_and_changes(db_session, fake_embedder, tmp_path):
    """Zweiter Lauf: alles unverändert. Nach neuem Commit: geändert, gelöscht, neu."""
    repo = tmp_path / 'workspace'
    make_git_repo(repo, WORKSPACE_FILES)
    ingest_repo(db_session, WORKSPACE, repo, fake_embedder)
    calls_after_first_run = fake_embedder.calls

    second = ingest_repo(db_session, WORKSPACE, repo, fake_embedder)
    assert (second.unchanged, second.created, second.updated, second.removed) == (3, 0, 0, 0)
    assert fake_embedder.calls == calls_after_first_run   # kein Embedding im zweiten Lauf

    # Neuer Commit: README geändert, variables.tf gelöscht, outputs.tf neu
    write_files(repo, {'README.md': '# Workspace\n\nNeu: mit Private Link.\n', 'outputs.tf': 'output "id" {}\n'})
    (repo / 'variables.tf').unlink()
    new_commit = commit_all(repo)

    third = ingest_repo(db_session, WORKSPACE, repo, fake_embedder)

    assert (third.created, third.updated, third.unchanged, third.removed) == (1, 1, 1, 1)
    documents = _documents(db_session, WORKSPACE.name)
    assert set(documents) == {'README.md', 'main.tf', 'outputs.tf'}
    assert documents['README.md'].version == new_commit
    assert 'Private Link' in documents['README.md'].content


@pytest.mark.parametrize('content', [
    b'\x89PNG\r\n\x1a\n\x00\x00',   # kein gültiges UTF-8
    b'Text\x00mit NUL',               # gültiges UTF-8, aber Postgres speichert kein \x00 in TEXT
])
def test_binary_file_is_skipped(db_session, fake_embedder, tmp_path, content):
    """Eine Datei, die kein Text ist, wird übersprungen und gezählt, statt den Lauf abzubrechen."""
    repo = tmp_path / 'workspace'
    make_git_repo(repo, {'main.tf': 'variable "a" {}\n', 'README.md': content})

    summary = ingest_repo(db_session, WORKSPACE, repo, fake_embedder)

    assert (summary.files, summary.created, summary.skipped) == (2, 1, 1)
    assert set(_documents(db_session, WORKSPACE.name)) == {'main.tf'}


def test_folder_without_git_is_an_error(db_session, fake_embedder, tmp_path):
    """Ein Ordner ohne Git hat keinen Commit-Hash: klare Meldung statt Version None."""
    (tmp_path / 'workspace').mkdir()

    with pytest.raises(RuntimeError, match='kein Git-Klon'):
        ingest_repo(db_session, WORKSPACE, tmp_path / 'workspace', fake_embedder)


def test_missing_clone(db_session, fake_embedder, tmp_path, caplog):
    """Ein Klon fehlt: Warnung mit dem Namen, das zweite Repo wird eingelesen, die Dokumente des ersten bleiben."""
    # Vom ersten Repo gibt es schon ein Dokument aus einem früheren Lauf, sein Klon fehlt aber
    ingest_file(db_session, WORKSPACE.name, 'README.md', '# alt', 'a' * 40, 'terraform_module', fake_embedder)
    make_git_repo(tmp_path / 'bundles', {'jobs/databricks.yml': 'bundle:\n  name: jobs\n'})

    with caplog.at_level(logging.WARNING):
        summaries = ingest_repos(db_session, [WORKSPACE, BUNDLES], tmp_path, fake_embedder)

    assert [(s.name, s.status) for s in summaries] == [
        (WORKSPACE.name, 'missing'),
        (BUNDLES.name, 'ingested'),
    ]
    assert WORKSPACE.name in caplog.text
    assert set(_documents(db_session, WORKSPACE.name)) == {'README.md'}          # bleibt
    assert set(_documents(db_session, BUNDLES.name)) == {'jobs/databricks.yml'}  # eingelesen


def _table_sizes(db_session) -> tuple[int, int]:
    return (
        db_session.scalar(select(func.count()).select_from(Document)),
        db_session.scalar(select(func.count()).select_from(DocumentChunk)),
    )


def test_dry_run(db_session, fake_embedder, tmp_path):
    """Probelauf: Dateien, Stücke, Token und Kosten; kein Embedding, Tabellen unverändert."""
    repo = tmp_path / 'workspace'
    make_git_repo(repo, WORKSPACE_FILES)
    ingest_repo(db_session, WORKSPACE, repo, fake_embedder)   # Stand aus einem früheren Lauf
    # Zwei Kapitel: Markdown macht daraus zwei Stücke (die Art 'text' nur eines)
    write_files(repo, {'README.md': '# Workspace\n\nNur im Probelauf gelesen. ' + 'Mit genug Text für ein eigenes Stück. ' * 4
                                    + '\n\n## Usage\n\nBeispiel.\n'})
    sizes_before = _table_sizes(db_session)
    calls_before = fake_embedder.calls

    [estimate] = estimate_repos([WORKSPACE], tmp_path)

    # Genau so zerlegt wie beim echten Einlesen: README zwei Stücke, die .tf-Dateien je eins
    expected_tokens = sum(
        chunk.token_count
        for path in ('README.md', 'main.tf', 'variables.tf')
        for chunk in chunk_text((repo / path).read_text(encoding='utf-8'), kind_for_path(path))
    )
    assert (estimate.status, estimate.files, estimate.chunks) == ('estimated', 3, 4)
    assert estimate.tokens == expected_tokens > 0
    assert estimate.cost_usd == pytest.approx(expected_tokens / 1_000_000 * EMBEDDING_PRICE_PER_MILLION_USD)

    # Nichts eingebettet, nichts geändert (auch nicht die geänderte README)
    assert fake_embedder.calls == calls_before
    assert _table_sizes(db_session) == sizes_before
    db_session.expire_all()
    assert 'Probelauf' not in _documents(db_session, WORKSPACE.name)['README.md'].content


def test_dry_run_missing_clone(tmp_path, caplog):
    """Auch im Probelauf: fehlender Klon -> Warnung mit Namen, weiter mit dem nächsten."""
    make_git_repo(tmp_path / 'bundles', {'jobs/databricks.yml': 'bundle:\n  name: jobs\n'})

    with caplog.at_level(logging.WARNING):
        estimates = estimate_repos([WORKSPACE, BUNDLES], tmp_path)

    assert [(e.name, e.status, e.files) for e in estimates] == [
        (WORKSPACE.name, 'missing', 0),
        (BUNDLES.name, 'estimated', 1),
    ]
    assert WORKSPACE.name in caplog.text


def test_cost_estimate():
    """Eine Million Token kosten genau den Preis pro Million."""
    estimate = RepoEstimate(name='x', status='estimated', tokens=1_000_000)
    assert estimate.cost_usd == pytest.approx(EMBEDDING_PRICE_PER_MILLION_USD)
