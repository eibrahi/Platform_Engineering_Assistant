"""document_chunks HNSW-Index auf embedding

Revision ID: 00d3c7f11b4d
Revises: 8f8679a1ca9b
Create Date: 2026-12-17 23:23:07.130988

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = '00d3c7f11b4d'
down_revision = '8f8679a1ca9b'
branch_labels = None
depends_on = None


def upgrade():
    # HNSW-Index für die Suche nach Kosinus-Abstand; geht auch bei leerer Tabelle
    op.create_index(
        'document_chunks_embedding_hnsw_idx',
        'document_chunks',
        ['embedding'],
        unique=False,
        postgresql_using='hnsw',
        postgresql_with={'m': 16, 'ef_construction': 64},
        postgresql_ops={'embedding': 'vector_cosine_ops'},
    )


def downgrade():
    # Zum Löschen reicht der Name; die Daten in document_chunks bleiben erhalten
    op.drop_index('document_chunks_embedding_hnsw_idx', table_name='document_chunks')
