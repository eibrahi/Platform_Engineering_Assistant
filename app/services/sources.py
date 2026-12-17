"""
Konfiguration der Wissensquellen (knowledge/sources.yaml) und Auswahl der Dateien.

Die Konfiguration wird mit Pydantic geprüft: Ein Tippfehler wie 'enabeld' ist ein
Fehler, statt still ignoriert zu werden (extra='forbid').
Muster gelten für den Pfad RELATIV zum Repo, mit '/' als Trenner, auch unter Windows.
`*` überspringt keinen '/': '*.tf' trifft nur Dateien im Wurzelordner, '**/*.tf' alle.
"""
import os
from pathlib import Path, PurePosixPath
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

# Gilt für jedes Repo zusätzlich zu dessen eigenem exclude
DEFAULT_EXCLUDE = ('.git/**', '**/node_modules/**')
# Ordner, in die os.walk gar nicht erst hineinschaut (spart Zeit bei großen Klonen)
SKIPPED_DIRS = {'.git', 'node_modules'}

# Längen wie in der Tabelle documents (source 200, document_type 50)
SourceName = Annotated[str, Field(min_length=1, max_length=200)]
DocumentType = Annotated[str, Field(min_length=1, max_length=50)]


class RepoConfig(BaseModel):
    """Ein Repository in knowledge/sources.yaml."""
    model_config = ConfigDict(extra='forbid')

    name: SourceName                  # wird zu documents.source, z. B. 'databricks/bundle-examples'
    dir: str = Field(min_length=1)    # Ordner relativ zu --repos-dir
    document_type: DocumentType
    enabled: bool                     # Pflicht: wer Kosten verursacht, soll es ausdrücklich sagen
    include: list[str] = Field(min_length=1)
    exclude: list[str] = []


class SourcesConfig(BaseModel):
    """Die ganze Datei knowledge/sources.yaml."""
    model_config = ConfigDict(extra='forbid')

    repos: list[RepoConfig]

    @field_validator('repos')
    @classmethod
    def names_are_unique(cls, repos: list[RepoConfig]) -> list[RepoConfig]:
        names = [repo.name for repo in repos]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f'Repository mehrfach eingetragen: {", ".join(duplicates)}')
        return repos

    def active(self) -> list[RepoConfig]:
        """Nur die Repos mit enabled: true; aus den übrigen wird nichts eingelesen."""
        return [repo for repo in self.repos if repo.enabled]


def load_sources(path: Path) -> SourcesConfig:
    """Liest und prüft die Konfiguration; wirft pydantic.ValidationError bei Fehlern."""
    data = yaml.safe_load(path.read_text(encoding='utf-8'))
    return SourcesConfig.model_validate(data)


def matches(path: str, include: list[str], exclude: list[str]) -> bool:
    """Passt der relative Pfad zu einem include-Muster und zu keinem exclude-Muster?"""
    posix = PurePosixPath(path)
    if not any(posix.full_match(pattern) for pattern in include):
        return False
    return not any(posix.full_match(pattern) for pattern in (*exclude, *DEFAULT_EXCLUDE))


def select_files(repo_path: Path, include: list[str], exclude: list[str]) -> list[str]:
    """Alle Dateien im Repo, die zu den Mustern passen: relative Pfade mit '/', sortiert."""
    selected: list[str] = []
    for folder, dirs, files in os.walk(repo_path):
        # In-place ändern, damit os.walk diese Ordner überspringt
        dirs[:] = [name for name in dirs if name not in SKIPPED_DIRS]
        for file_name in files:
            relative = (Path(folder) / file_name).relative_to(repo_path).as_posix()
            if matches(relative, include, exclude):
                selected.append(relative)
    return sorted(selected)
