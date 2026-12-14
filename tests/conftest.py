from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from contextlib import nullcontext
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.assistant.tools import build_tools
from app.config import settings
from app.db import get_db
from app.main import app


class FakeToolModel(GenericFakeChatModel):
    """Liefert vorbereitete AIMessages der Reihe nach; bind_tools, ändert nichts."""

    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture(scope='session')
def engine():
    if not settings.test_database_url:
        pytest.exit('TEST_DATABASE_URL fehlt in .env', returncode=1)
    # Schema über die echten Migrationen aufbauen, damit Tests auch die Migrationen prüfen
    alembic_cfg = Config('alembic.ini')
    alembic_cfg.set_main_option('sqlalchemy.url', settings.test_database_url.replace('%', '%%'))
    command.downgrade(alembic_cfg, 'base')
    command.upgrade(alembic_cfg, 'head')

    engine = create_engine(settings.test_database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(engine) -> Iterator[Session]:
    """Jeder Test läuft in einer Transaktion, die am Ende zurückgerollt wird."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def client(db_session) -> Iterator[TestClient]:
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def tools(db_session):
    tool_list = build_tools(session_factory=lambda: nullcontext(db_session))
    return {t.name: t for t in tool_list}


class FailingModel(GenericFakeChatModel):
    """Wirft bei jedem Aufruf eine Exception, z. B. 'OpenAI nicht erreichbar'."""

    def bind_tools(self, tools, **kwargs):
        # Wie bei FakeToolModel: Der Graph ruft bind_tools auf, wir ändern nichts
        return self

    def _generate(self, *args, **kwargs):
        # _generate ist die Stelle, an der ein echtes Modell die API aufrufen würde
        raise RuntimeError('OpenAI nicht erreichbar')


class ToolThenFailModel(GenericFakeChatModel):
    """
    Liefert zuerst die vorbereiteten Antworten (z. B. den Aufruf von create_incident)
    und wirft danach eine Exception, z. B. beim Aufruf nach einer Freigabe.
    """

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, *args, **kwargs):
        try:
            return super()._generate(*args, **kwargs)
        except StopIteration:
            # Keine vorbereitete Antwort mehr: so tun, als wäre OpenAI weg
            raise RuntimeError('OpenAI nicht erreichbar')


@pytest.fixture
def failing_client(db_session) -> Iterator[TestClient]:
    """Wie client, aber Server-Exceptions werden zur 500, so wie bei einem echten Client."""
    app.dependency_overrides[get_db] = lambda: db_session
    # Standardmäßig reicht TestClient die Exception an den Test weiter.
    # Mit False bekommt der Test die Antwort 500 und kann danach in die DB schauen.
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    app.dependency_overrides.clear()
