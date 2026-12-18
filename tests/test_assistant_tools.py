from contextlib import nullcontext
from pathlib import Path

import pytest
from langchain_core.messages import ToolMessage
from sqlalchemy import func, select

from app.assistant.tools import MAX_INCIDENTS, NO_HITS_MESSAGE, build_tools
from app.config import settings
from app.models import Document, DocumentChunk, Incident, Platform
from app.schemas.incident import IncidentRead
from app.schemas.platform import PlatformRead
from app.services.documents import ingest_file
from app.services.sources import load_sources


def snapshot(db):
    """Aktueller Inhalt von platforms und incidents als vergleichbare Listen."""
    db.expire_all()  # nicht aus dem Speicher der Session lesen, sondern frisch aus der DB

    platforms = db.scalars(select(Platform).order_by(Platform.id)).all()
    incidents = db.scalars(select(Incident).order_by(Incident.id)).all()

    return (
        [PlatformRead.model_validate(p).model_dump() for p in platforms],
        [IncidentRead.model_validate(i).model_dump() for i in incidents],
    )


def test_tools_do_not_change_data(db_session, tools):
    # 1. Vorbereiten: zwei Plattformen und Incidents mit verschiedenen Status
    prod = Platform(name='DBTX_Prod', environment='prod')
    dev = Platform(name='DBTX_Dev', environment='dev')
    db_session.add_all([prod, dev])
    db_session.flush()

    db_session.add_all([
        Incident(platform_id=prod.id, title='Job schlägt fehl', severity='high'),
        Incident(platform_id=prod.id, title='Cluster startet nicht', status='resolved'),
        Incident(platform_id=dev.id, title='Langsame Abfragen'),
    ])
    db_session.flush()

    before = snapshot(db_session)

    # 2. Ausführen: jedes Tool mehrmals, mit Treffern und ohne
    tools['list_platforms'].invoke({})
    tools['list_platforms'].invoke({'environment': 'prod'})
    tools['get_platform'].invoke({'platform_id': prod.id})
    tools['get_platform'].invoke({'platform_id': 999999})
    tools['list_incidents'].invoke({})
    tools['list_incidents'].invoke({'platform_id': prod.id, 'status': 'open'})
    tools['list_incidents'].invoke({'severity': 'critical'})  # keine Treffer

    # 3. Prüfen: Anzahl und Inhalt unverändert
    after = snapshot(db_session)
    assert after == before
    assert len(after[0]) == 2 and len(after[1]) == 3  # der Vergleich lief wirklich über Daten


def test_list_platforms_returns_all_sorted_by_id(db_session, tools):
    # 1. Vorbereiten:
    db_session.add_all([
        Platform(name='DBTX_Prod', environment='prod'),
        Platform(name='DBTX_Dev', environment='dev'),
    ])
    db_session.flush()

    # 2. Ausführen:
    result = tools['list_platforms'].invoke({})

    # 3. Prüfen:
    assert {'id', 'name', 'environment', 'status'} <= result[0].keys()
    assert [p['name'] for p in result] == ['DBTX_Prod', 'DBTX_Dev']


def test_list_platforms_filters_by_environment(db_session, tools):
    # 1. Vorbereiten:
    db_session.add_all([
        Platform(name='DBTX_Prod', environment='prod'),
        Platform(name='DBTX_Dev', environment='dev'),
    ])
    db_session.flush()

    # 2. Ausführen:
    result = tools['list_platforms'].invoke({'environment': 'prod'})

    # 3. Prüfen:
    assert [p['name'] for p in result] == ['DBTX_Prod']


def test_get_platform_returns_platform(db_session, tools):
    # 1. Vorbereiten:
    platform = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(platform)
    db_session.flush()

    # 2. Ausführen:
    result = tools['get_platform'].invoke({'platform_id': platform.id})

    # 3. Prüfen:
    assert {'id', 'name', 'environment', 'status'} <= result.keys()
    assert result['id'] == platform.id
    assert result['name'] == 'DBTX_Prod'


def test_get_platform_unknown_id_returns_message(db_session, tools):
    # 2. Ausführen:
    result = tools['get_platform'].invoke({'platform_id': 999999})

    # 3. Prüfen:
    assert result == 'Plattform 999999 nicht gefunden'


def test_list_incidents_open_of_platform_newest_first(db_session, tools):
    # 1. Vorbereiten:
    prod = Platform(name='DBTX_Prod', environment='prod')
    dev = Platform(name='DBTX_Dev', environment='dev')
    db_session.add_all([prod, dev])
    db_session.flush()  # jetzt haben prod und dev eine id

    older_open = Incident(platform_id=prod.id, title='älterer offener')
    resolved = Incident(platform_id=prod.id, title='gelöst', status='resolved')
    newer_open = Incident(platform_id=prod.id, title='neuerer offener')
    other_platform = Incident(platform_id=dev.id, title='offen, aber Dev')
    db_session.add_all([older_open, resolved, newer_open, other_platform])
    db_session.flush()  # jetzt haben auch die Incidents ids

    # 2. Ausführen:
    result = tools['list_incidents'].invoke({'platform_id': prod.id, 'status': 'open'})

    # 3. Prüfen:
    assert [i['id'] for i in result] == [newer_open.id, older_open.id]


def test_list_incidents_no_match_returns_empty_list(db_session, tools):
    # 1. Vorbereiten: eine Plattform mit 1 Incident
    prod = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(prod)
    db_session.flush()

    db_session.add(Incident(platform_id=prod.id, title='neuerer offener'))
    db_session.flush()

    # 2. Ausführen:
    result = tools['list_incidents'].invoke({'status': 'resolved'})

    # 3. Prüfen: Muss leere Liste ergeben
    assert result == []


def test_list_incidents_limits_to_50_newest(db_session, tools):
    # 1. Vorbereiten: eine Plattform mit 60 Incidents
    platform = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(platform)
    db_session.flush()

    incidents = [Incident(platform_id=platform.id, title=f'Incident {n}') for n in
                 range(60)]
    db_session.add_all(incidents)
    db_session.flush()  # ids in Listenreihenfolge: incidents[-1] ist der neueste

    # 2. Ausführen
    result = tools['list_incidents'].invoke({'platform_id': platform.id})

    # 3. Prüfen: genau 50, und zwar die neuesten
    assert len(result) == MAX_INCIDENTS
    assert result[0]['id'] == incidents[-1].id  # neuester zuerst
    assert result[-1]['id'] == incidents[10].id  # die 10 ältesten (0 bis 9) fallen


# --- search_knowledge ---------------------------------------------------------------------

AVM = 'Azure/terraform-azurerm-avm-res-databricks-workspace'
SOURCES_FILE = Path(__file__).parent.parent / 'knowledge' / 'sources.yaml'
COMMIT = 'c' * 40
# Zwei Abschnitte mit je mindestens 30 Token, damit keiner vor den anderen wandert
README = (
    '# Databricks-Workspace\n\n'
    'Dieses Modul legt einen Azure Databricks Workspace an. Es unterstützt Private Link, '
    'kundenseitig verwaltete Schlüssel und Diagnoseeinstellungen für Log Analytics.\n\n'
    '## <a name="input_location"></a> [location](#input\\_location)\n\n'
    'Die Azure-Region, in der der Workspace angelegt wird, zum Beispiel westeurope. '
    'Die Region muss Azure Databricks anbieten und zur Ressourcengruppe passen.\n'
)


def _search_call(tools, **args) -> ToolMessage:
    """Ruft das Tool wie der ToolNode auf: mit einem Tool-Call. Nur dann kommt eine
    ToolMessage mit artifact zurück; tool.invoke({...}) allein liefert nur den Text."""
    return tools['search_knowledge'].invoke(
        {'name': 'search_knowledge', 'args': args, 'id': 'call-1', 'type': 'tool_call'}
    )


@pytest.fixture
def readme(db_session, fake_embedder):
    ingest_file(db_session, AVM, 'README.md', README, COMMIT, 'terraform_module', fake_embedder)
    return db_session.scalars(
        select(DocumentChunk).join(Document).where(Document.path == 'README.md')
        .order_by(DocumentChunk.chunk_index)
    ).all()


def test_search_knowledge_text_and_artifact(tools, readme):
    """Szenario 'Treffer für das Modell': nummeriert, mit Repo, Pfad, Überschrift und Text;
    dieselben Treffer stehen strukturiert im artifact."""
    location = readme[1]

    message = _search_call(tools, query=location.content)

    assert isinstance(message, ToolMessage)
    first_line = message.content.split('\n')[0]
    assert first_line == (
        f'[1] {AVM} › README.md › Databricks-Workspace › location (Ähnlichkeit 1.00)'
    )
    assert location.content in message.content
    assert '[2] ' in message.content
    hits = message.artifact
    assert [hit['chunk_index'] for hit in hits] == [1, 0]
    assert hits[0]['url'] == f'https://github.com/{AVM}/blob/{COMMIT}/README.md'
    assert hits[0]['content'] == location.content


def test_search_knowledge_plain_invoke_gives_text(tools, readme):
    """Ohne Tool-Call liefert invoke() nur den Text für das Modell, kein artifact."""
    result = tools['search_knowledge'].invoke({'query': 'Region'})
    assert isinstance(result, str)
    assert result.startswith('[1] ')


def test_search_knowledge_filters_by_document_type(tools, readme):
    message = _search_call(tools, query='Region', document_type='bundle_example')
    assert message.content == NO_HITS_MESSAGE
    message = _search_call(tools, query='Region', document_type='terraform_module')
    assert len(message.artifact) == 2


def test_search_knowledge_has_no_repo_filter(tools):
    """Szenario 'Kein Filter auf das Repo': Das Modell kann nur Frage und Dokumenttyp angeben."""
    assert set(tools['search_knowledge'].args) == {'query', 'document_type'}


def test_search_knowledge_docstring_lists_all_document_types(tools):
    """Der Docstring nennt jede Art aus knowledge/sources.yaml, auch abgeschaltete Repos:
    Kommt eine neue Art dazu, wird dieser Test rot, bis sie im Docstring steht."""
    types = {repo.document_type for repo in load_sources(SOURCES_FILE).repos}
    description = tools['search_knowledge'].description
    assert all(f"'{t}'" in description for t in types), types


def test_search_knowledge_nothing_found(tools):
    """Szenario 'Nichts gefunden': verständliche Meldung, leeres artifact."""
    message = _search_call(tools, query='Wie lege ich einen Workspace an?')
    assert message.content == NO_HITS_MESSAGE
    assert message.artifact == []


def test_search_knowledge_at_most_five_hits(db_session, tools, fake_embedder):
    for i in range(7):
        ingest_file(db_session, AVM, f'f{i}.tf', f'variable "v{i}" {{}}\n', COMMIT,
                    'terraform_module', fake_embedder)

    message = _search_call(tools, query='variable')

    assert len(message.artifact) == 5
    assert '[5] ' in message.content and '[6] ' not in message.content


def _knowledge_snapshot(db):
    db.expire_all()
    return (
        db.scalar(select(func.count()).select_from(Document)),
        db.scalar(select(func.count()).select_from(DocumentChunk)),
        db.scalars(select(Document.updated_at).order_by(Document.id)).all(),
        db.scalars(select(DocumentChunk.content).order_by(DocumentChunk.id)).all(),
    )


def test_search_knowledge_does_not_change_knowledge(db_session, tools, readme):
    """Szenario 'Suche ändert die Wissensbasis nicht'."""
    before = _knowledge_snapshot(db_session)

    _search_call(tools, query='Region')
    _search_call(tools, query='Region', document_type='terraform_module')
    _search_call(tools, query='gibt es nicht', document_type='bundle_example')

    assert _knowledge_snapshot(db_session) == before


def test_search_knowledge_without_embedder_uses_embedding_model(db_session, monkeypatch):
    """Ohne embedder holt das Tool das Modell erst beim Aufruf (fehlt der Key: RuntimeError)."""
    tool_list = build_tools(session_factory=lambda: nullcontext(db_session))
    search = {t.name: t for t in tool_list}['search_knowledge']   # Bauen geht ohne Key
    monkeypatch.setattr(settings, 'openai_api_key', None)

    with pytest.raises(RuntimeError, match='OPENAI_API_KEY'):
        search.invoke({'query': 'x'})
