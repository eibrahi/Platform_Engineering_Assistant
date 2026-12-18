from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# Länge eines Vektors von text-embedding-3-small
EMBEDDING_DIMENSIONS = 1536

# Erlaubte Werte (werden in den Pydantic-Schemas validiert)
USER_ROLES = ('admin', 'platform_engineer', 'viewer')
ENVIRONMENTS = ('dev', 'test', 'prod')
PLATFORM_STATUSES = ('healthy', 'degraded', 'down', 'unknown')
DEPLOYMENT_STATUSES = ('planned', 'approved', 'running', 'succeeded', 'failed')
INCIDENT_SEVERITIES = ('low', 'medium', 'high', 'critical')
INCIDENT_STATUSES = ('open', 'investigating', 'resolved')
AGENT_RUN_STATUSES = ('running', 'succeeded', 'failed')
MESSAGE_ROLES = ('user', 'assistant', 'system', 'tool')


def created_at_column() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class User(Base):
    __tablename__ = 'users'

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    role: Mapped[str] = mapped_column(String(50), default='viewer')
    # Deaktivieren statt löschen: Deployments und Chats verweisen weiter auf den User
    is_active: Mapped[bool] = mapped_column(server_default=true())
    created_at: Mapped[datetime] = created_at_column()

    deployments: Mapped[list['Deployment']] = relationship(back_populates='creator')
    conversations: Mapped[list['Conversation']] = relationship(back_populates='user')
    agent_runs: Mapped[list['AgentRun']] = relationship(back_populates='user')


class Platform(Base):
    __tablename__ = 'platforms'

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    environment: Mapped[str] = mapped_column(String(20))
    cloud_provider: Mapped[str] = mapped_column(String(50), default='azure')
    azure_subscription_id: Mapped[str | None] = mapped_column(String(64))
    azure_region: Mapped[str | None] = mapped_column(String(50))
    databricks_workspace_url: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(20), default='unknown')
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    deployments: Mapped[list['Deployment']] = relationship(back_populates='platform', cascade='all, delete-orphan')
    incidents: Mapped[list['Incident']] = relationship(back_populates='platform', cascade='all, delete-orphan')
    agent_runs: Mapped[list['AgentRun']] = relationship(back_populates='platform')
    conversations: Mapped[list['Conversation']] = relationship(back_populates='platform')


class Deployment(Base):
    __tablename__ = 'deployments'

    id: Mapped[int] = mapped_column(primary_key=True)
    platform_id: Mapped[int] = mapped_column(ForeignKey('platforms.id'), index=True)
    deployment_type: Mapped[str] = mapped_column(String(50), default='terraform')
    status: Mapped[str] = mapped_column(String(20), default='planned')
    git_commit: Mapped[str | None] = mapped_column(String(40))
    terraform_plan: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), index=True)

    platform: Mapped['Platform'] = relationship(back_populates='deployments')
    creator: Mapped['User | None'] = relationship(back_populates='deployments')


class Incident(Base):
    __tablename__ = 'incidents'

    id: Mapped[int] = mapped_column(primary_key=True)
    platform_id: Mapped[int] = mapped_column(ForeignKey('platforms.id'), index=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20), default='medium')
    status: Mapped[str] = mapped_column(String(20), default='open')
    root_cause: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    platform: Mapped['Platform'] = relationship(back_populates='incidents')


class Document(Base):
    """Eine Datei aus einer Wissensquelle (z. B. ein GitHub-Repo); später auch Runbooks."""
    __tablename__ = 'documents'
    # Eine Datei gibt es pro Quelle nur einmal; Name selbst vergeben, sonst None in der Migration
    __table_args__ = (UniqueConstraint('source', 'path', name='documents_source_path_key'),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(200))  # Repo, z. B. 'databricks/bundle-examples'
    path: Mapped[str] = mapped_column(String(500))  # Pfad im Repo, z. B. 'examples/main.tf'
    document_type: Mapped[str] = mapped_column(String(50))
    version: Mapped[str | None] = mapped_column(String(50))  # Commit-Hash des Klons
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))  # SHA-256 aus Regelversion und Inhalt
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # delete-orphan: Stücke, die aus der Liste fliegen, werden gelöscht (Ersetzen in 4.2).
    # passive_deletes: Beim Löschen des Dokuments erledigt das ON DELETE CASCADE der DB.
    chunks: Mapped[list['DocumentChunk']] = relationship(
        back_populates='document',
        cascade='all, delete-orphan',
        passive_deletes=True,
        order_by='DocumentChunk.chunk_index',
    )


class DocumentChunk(Base):
    """Ein Stück eines Dokuments mit seinem Embedding."""
    __tablename__ = 'document_chunks'
    __table_args__ = (
        UniqueConstraint('document_id', 'chunk_index',
                         name='document_chunks_document_id_chunk_index_key'),
        # HNSW-Index für die Suche nach Kosinus-Abstand (Operator <=>).
        # vector_cosine_ops muss zum Abstand der Abfrage passen, sonst nutzt
        # Postgres den Index nicht. m und ef_construction sind die Standardwerte.
        Index(
            'document_chunks_embedding_hnsw_idx',
            'embedding',
            postgresql_using='hnsw',
            postgresql_with={'m': 16, 'ef_construction': 64},
            postgresql_ops={'embedding': 'vector_cosine_ops'},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey('documents.id', ondelete='CASCADE'))
    chunk_index: Mapped[int]  # Reihenfolge im Dokument, ab 0
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int]
    # Nicht 'metadata': der Name ist in SQLAlchemy reserviert (Base.metadata)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))

    document: Mapped['Document'] = relationship(back_populates='chunks')


class AgentRun(Base):
    __tablename__ = 'agent_runs'

    id: Mapped[int] = mapped_column(primary_key=True)
    platform_id: Mapped[int | None] = mapped_column(ForeignKey('platforms.id'), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), index=True)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey('conversations.id'), index=True)
    agent_type: Mapped[str] = mapped_column(String(50))
    input: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), default='running')
    started_at: Mapped[datetime] = created_at_column()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    platform: Mapped['Platform | None'] = relationship(back_populates='agent_runs')
    user: Mapped['User | None'] = relationship(back_populates='agent_runs')
    conversation: Mapped['Conversation | None'] = relationship(back_populates='agent_runs')


class Conversation(Base):
    __tablename__ = 'conversations'

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    platform_id: Mapped[int | None] = mapped_column(ForeignKey('platforms.id'), index=True)
    created_at: Mapped[datetime] = created_at_column()

    user: Mapped['User'] = relationship(back_populates='conversations')
    platform: Mapped['Platform | None'] = relationship(back_populates='conversations')
    messages: Mapped[list['Message']] = relationship(
        back_populates='conversation', cascade='all, delete-orphan', order_by='Message.created_at'
    )
    agent_runs: Mapped[list['AgentRun']] = relationship(back_populates='conversation')


class Message(Base):
    __tablename__ = 'messages'

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey('conversations.id'), index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()

    conversation: Mapped['Conversation'] = relationship(back_populates='messages')
