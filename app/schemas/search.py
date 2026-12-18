"""Anfrage und Treffer der Suche in der Wissensbasis. Embeddings stehen in keinem Schema."""
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints

# Treffer pro Suche: Standard und Obergrenze (bei bis zu 800 Token pro Stück)
DEFAULT_SEARCH_LIMIT = 5
MAX_SEARCH_LIMIT = 20

# Frage ohne Leerraum am Rand; nur Leerzeichen zählt damit als leer
Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SearchRequest(BaseModel):
    """Body von POST /api/rag/search."""
    query: Query
    limit: int = Field(default=DEFAULT_SEARCH_LIMIT, ge=1, le=MAX_SEARCH_LIMIT)
    source: str | None = None           # nur dieses Repo, z. B. 'databricks/bundle-examples'
    document_type: str | None = None    # nur dieser Typ, z. B. 'terraform_module'


class SourceRef(BaseModel):
    """Quelle eines Treffers, ohne den Text des Stücks (für ChatResponse.sources)."""
    document_id: int
    chunk_index: int
    source: str                 # Repo
    path: str                   # Pfad im Repo
    document_type: str
    version: str | None         # Commit-Hash
    meta: dict[str, Any]        # headings bzw. block/blocks, key/keys
    similarity: float           # 1 - Kosinus-Abstand; 1.0 = gleiche Richtung
    url: str | None             # Datei bei GitHub in genau diesem Commit


class SearchHit(SourceRef):
    """Ein Treffer der Suche: Quelle plus Text des Stücks."""
    content: str
