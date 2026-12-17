"""Tests für knowledge/sources.yaml und die Auswahl der Dateien (ohne DB, ohne Netz)."""
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.services.sources import load_sources, matches, select_files

REAL_SOURCES = Path(__file__).parent.parent / 'knowledge' / 'sources.yaml'


def _write(folder: Path, relative: str, content: str = 'x') -> None:
    """Legt eine Datei samt Unterordnern an."""
    file = folder / relative
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding='utf-8')


def test_real_sources_file_loads():
    """Die echte Konfiguration ist gültig; zum Start sind genau die zwei kleinen Repos aktiv."""
    config = load_sources(REAL_SOURCES)

    assert [repo.name for repo in config.active()] == [
        'Azure/terraform-azurerm-avm-res-databricks-workspace',
        'databricks/bundle-examples',
    ]
    assert len(config.repos) == 10


def test_disabled_repository(tmp_path):
    """Abgeschaltetes Repository: Es gehört nicht zu den aktiven, aus ihm wird nichts gelesen."""
    _write(tmp_path, 'sources.yaml', '''
repos:
  - name: org/an
    dir: an
    document_type: bundle_example
    enabled: true
    include: ["*.md"]
  - name: org/aus
    dir: aus
    document_type: bundle_example
    enabled: false
    include: ["*.md"]
''')

    config = load_sources(tmp_path / 'sources.yaml')

    assert [repo.name for repo in config.active()] == ['org/an']


def test_non_matching_file(tmp_path):
    """Nicht passende Datei: Bei '*.tf' und 'README.md' wird main.go nicht gewählt."""
    for name in ('main.tf', 'variables.tf', 'README.md', 'main.go', 'modules/sub/main.tf'):
        _write(tmp_path, name)

    selected = select_files(tmp_path, include=['*.tf', 'README.md'], exclude=[])

    # '*.tf' bleibt im Wurzelordner: modules/sub/main.tf passt nicht
    assert selected == ['README.md', 'main.tf', 'variables.tf']


def test_exclude_and_default_excludes(tmp_path):
    """Eigenes exclude greift, .git und node_modules sind immer ausgeschlossen."""
    for name in ('README.md', 'docs/a.md', 'docs/internal/b.md',
                 'node_modules/pkg/README.md', 'web/node_modules/x/README.md', '.git/info.md'):
        _write(tmp_path, name)

    selected = select_files(tmp_path, include=['**/*.md'], exclude=['docs/internal/**'])

    assert selected == ['README.md', 'docs/a.md']


def test_typo_in_key_is_rejected(tmp_path):
    """Tippfehler 'enabeld' ist ein Fehler, statt still ignoriert zu werden."""
    _write(tmp_path, 'sources.yaml', '''
repos:
  - name: org/repo
    dir: repo
    document_type: bundle_example
    enabeld: true
    include: ["*.md"]
''')

    with pytest.raises(ValidationError) as error:
        load_sources(tmp_path / 'sources.yaml')

    text = str(error.value)
    assert 'enabeld' in text     # unbekannter Schlüssel
    assert 'enabled' in text     # Pflichtfeld fehlt


def test_duplicate_repository_is_rejected(tmp_path):
    _write(tmp_path, 'sources.yaml', '''
repos:
  - {name: org/repo, dir: a, document_type: t, enabled: true, include: ["*.md"]}
  - {name: org/repo, dir: b, document_type: t, enabled: false, include: ["*.md"]}
''')

    with pytest.raises(ValidationError, match='mehrfach eingetragen: org/repo'):
        load_sources(tmp_path / 'sources.yaml')


@pytest.mark.parametrize('path', ['.git/config.md', 'node_modules/pkg/README.md', 'web/node_modules/x/a.md'])
def test_default_excludes_apply_to_matches(path):
    """matches() schließt .git und node_modules selbst aus, nicht nur os.walk in select_files."""
    assert not matches(path, include=['**/*.md'], exclude=[])
