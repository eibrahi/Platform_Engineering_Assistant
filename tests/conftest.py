from collections.abc import Iterator
from contextlib import ExitStack
from itertools import count

import pytest
from alembic import command
from alembic.config import Config
from contextlib import nullcontext
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.assistant.graph import build_graph
from app.assistant.tools import build_tools
from app.config import settings
from app.db import get_db
from app.main import app
from app.models import EMBEDDING_DIMENSIONS, Platform, User
from app.routers.assistant import get_graph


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
def tools(db_session, fake_embedder):
    tool_list = build_tools(session_factory=lambda: nullcontext(db_session), embedder=fake_embedder)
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


# --- Gemeinsame Bausteine für die Assistant-Tests ------------------------------
# "Fixture als Fabrik": Das Fixture liefert eine Funktion, die der Test so oft
# aufrufen kann, wie er will (z. B. zwei User mit verschiedenen Rollen).

# Fortlaufende Nummer für eindeutige E-Mails (die Spalte ist unique)
_user_numbers = count(1)


@pytest.fixture
def make_user(db_session):
    """
    make_user(role='platform_engineer') -> (user_id, headers)

    Legt den User direkt in der Datenbank an und macht commit(). Das ist nötig,
    weil die Endpunkte im Fehlerfall rollback() aufrufen: Ohne commit wäre der
    User danach weg (im Test nur bis zum Savepoint).
    """
    def _make(role: str = 'platform_engineer') -> tuple[int, dict[str, str]]:
        number = next(_user_numbers)
        user = User(name=f'Test {number}', email=f'user{number}@example.com', role=role)
        db_session.add(user)
        db_session.commit()
        return user.id, {'X-User-Id': str(user.id)}

    return _make


@pytest.fixture
def make_platform(db_session):
    """make_platform(name='DBTX_Prod', environment='prod') -> Platform (mit flush)."""
    def _make(name: str = 'DBTX_Prod', environment: str = 'prod') -> Platform:
        platform = Platform(name=name, environment=environment)
        db_session.add(platform)
        db_session.flush()  # vergibt platform.id
        return platform

    return _make


@pytest.fixture
def install_graph(db_session, fake_embedder):
    """
    install_graph(*answers, model_cls=FakeToolModel, checkpointer=None) -> graph

    Baut einen Graphen mit Fake-Modell und setzt ihn als get_graph ein.
    answers sind die AIMessages, die das Modell der Reihe nach liefert, auch über
    das Fortsetzen hinweg. Ohne checkpointer gibt es einen neuen InMemorySaver.
    Das Aufräumen von dependency_overrides übernimmt das Fixture client.
    """
    def _install(*answers, model_cls=FakeToolModel, checkpointer=None):
        graph = build_graph(
            checkpointer=checkpointer if checkpointer is not None else InMemorySaver(),
            model=model_cls(messages=iter(answers)),
            session_factory=lambda: nullcontext(db_session),
            embedder=fake_embedder,
        )
        app.dependency_overrides[get_graph] = lambda: graph
        return graph

    return _install


def create_incident_call(
        platform_id: int,
        title: str = 'Job customer_load schlägt fehl',
        call_id: str = 'call_1',
        **args,
) -> AIMessage:
    """
    Die Modellantwort, die das Tool create_incident anfordert.
    Weitere Argumente (description, severity) über **args.
    """
    return AIMessage(content='', tool_calls=[{
        'name': 'create_incident',
        'args': {'platform_id': platform_id, 'title': title, **args},
        'id': call_id,
    }])


@pytest.fixture
def postgres_saver():
    """
    postgres_saver() -> PostgresSaver auf pea_test, jeder Aufruf mit NEUER Verbindung.

    Wie in app/main.py, aber mit TEST_DATABASE_URL statt DATABASE_URL.
    Achtung: Der Saver hat seine eigene Verbindung (autocommit). Was er schreibt,
    wird NICHT mit der Test-Transaktion zurückgerollt. Aufräumen mit
    delete_thread() ist Sache des Tests.
    Am Ende des Tests schließt das Fixture alle Verbindungen, die noch offen sind.
    """
    conn_string = settings.test_database_url.replace('+psycopg', '')
    with ExitStack() as stack:
        def _open() -> PostgresSaver:
            saver = stack.enter_context(PostgresSaver.from_conn_string(conn_string))
            saver.setup()  # legt die Tabellen an, falls sie fehlen (idempotent)
            return saver

        yield _open


class CountingFakeEmbedding(DeterministicFakeEmbedding):
    """
    Fake-Embedding, das mitzählt: calls = Aufrufe von embed_documents, texts = eingebettete Texte,
    queries = Aufrufe von embed_query (eine Frage für die Suche).

    Gleicher Text -> gleicher Vektor, kostet nichts, braucht kein Netz.
    Mit dem Zähler lässt sich prüfen, dass unveränderte Dateien NICHT eingebettet werden.
    """
    calls: int = 0
    texts: int = 0
    queries: int = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        self.texts += len(texts)
        return super().embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.queries += 1
        return super().embed_query(text)


@pytest.fixture
def fake_embedder() -> CountingFakeEmbedding:
    """Frisches Fake-Embedding mit 1536 Dimensionen; Zähler beginnt bei 0."""
    return CountingFakeEmbedding(size=EMBEDDING_DIMENSIONS)
