"""Suche in der Wissensbasis über die API (Phase 4b): Treffer ansehen, ohne LLM."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from langchain_core.embeddings import Embeddings

from app.llm import get_embedding_model
from app.routers.common import CurrentUser, DbSession
from app.schemas.search import SearchHit, SearchRequest
from app.services import search as search_service

router = APIRouter(prefix='/api/rag', tags=['rag'])


def get_embedder() -> Embeddings:
    """Das Embedding-Modell als Abhängigkeit; die Tests ersetzen es über dependency_overrides.

    Fehlt der Key, ist am Request nichts falsch, der Dienst ist nur nicht eingerichtet:
    503 Service Unavailable statt 500. Die Meldung nennt die fehlende Variable.
    """
    try:
        return get_embedding_model()
    except RuntimeError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error


Embedder = Annotated[Embeddings, Depends(get_embedder)]


@router.post('/search', response_model=list[SearchHit])
def search(data: SearchRequest, db: DbSession, user: CurrentUser, embedder: Embedder):
    # POST statt GET: Die Frage kann lang sein und gehört nicht in die URL (und nicht ins
    # Log des Servers). Gelesen wird trotzdem nur, es wird nichts gespeichert.
    # user steht vor embedder: Ein unbekannter Benutzer bekommt 403, bevor es um den Key geht.
    return search_service.search_knowledge(
        db,
        embedder,
        data.query,
        limit=data.limit,
        source=data.source,
        document_type=data.document_type,
    )
