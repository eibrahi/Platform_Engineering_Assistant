"""Lese-API für die eingelesenen Dokumente (Phase 4a). Schreiben geht nur über das Skript."""
from fastapi import APIRouter, HTTPException, status

from app.routers.common import CurrentUser, DbSession
from app.schemas.document import DocumentDetail, DocumentRead
from app.services import documents as document_service

router = APIRouter(prefix='/api/documents', tags=['documents'])


@router.get('', response_model=list[DocumentRead])
def list_documents(
        db: DbSession,
        user: CurrentUser,   # Pflicht: später kommen interne Runbooks dazu
        source: str | None = None,
        document_type: str | None = None,
):
    rows = document_service.list_documents(db, source=source, document_type=document_type)
    # Row hat Attribute wie ein Objekt: from_attributes liest id, title, ..., chunk_count
    return [DocumentRead.model_validate(row) for row in rows]


@router.get('/{document_id}', response_model=DocumentDetail)
def get_document(document_id: int, db: DbSession, user: CurrentUser):
    # Nicht get_or_404: Das würde die Stücke samt Embeddings nachladen
    document = document_service.get_document(db, document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, 'Dokument nicht gefunden')
    return DocumentDetail.model_validate(document)


# Absichtlich kein POST/PUT/DELETE: Eingelesen wird nur über scripts/ingest_repos.py.
# FastAPI antwortet auf POST /api/documents dann von selbst mit 405 Method Not Allowed.
