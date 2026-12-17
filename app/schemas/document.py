"""Antworten der Lese-API für Dokumente. Embeddings stehen bewusst in keinem Schema."""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class DocumentBase(BaseModel):
    """Felder, die Liste und Einzelansicht gemeinsam haben."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    source: str             # Repo, z. B. 'databricks/bundle-examples'
    path: str               # Pfad im Repo
    document_type: str
    version: str | None     # Commit-Hash des Klons
    updated_at: datetime


class DocumentRead(DocumentBase):
    """Eintrag in GET /api/documents: ohne Inhalt, dafür mit der Zahl der Stücke."""
    chunk_count: int


class ChunkRead(BaseModel):
    """Ein Stück ohne embedding: 1536 Zahlen würden die Antwort aufblähen und niemandem helfen."""
    model_config = ConfigDict(from_attributes=True)

    chunk_index: int
    content: str
    token_count: int
    meta: dict[str, Any]


class DocumentDetail(DocumentBase):
    """GET /api/documents/{id}: mit vollem Inhalt und den Stücken in Reihenfolge."""
    content: str
    chunks: list[ChunkRead]
