"""
Live-Test für RAG: echtes Chat-Modell UND echtes Embedding-Modell (kostet Geld, wenig).

Läuft NUR mit:  pytest -m live
Ein normales pytest überspringt ihn (addopts = -m "not live" in pytest.ini).

Geprüft wird, ob das Modell die Regeln aus dem Block "Wissensbasis" im System-Prompt
befolgt: Es sucht selbst und nennt die Quelle. Das kann kein Fake-Modell zeigen, denn dem
schreiben wir die Tool-Aufrufe vor. Geprüft wird nur die Struktur, nie der Wortlaut.
Kosten pro Lauf: ein paar Hundert Token Embeddings und zwei Aufrufe von gpt-4.1-mini,
also deutlich unter einem Cent.
"""
from contextlib import nullcontext

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.assistant.graph import build_graph
from app.config import settings
from app.llm import get_embedding_model
from app.services.agent_runs import extract_sources
from app.services.documents import ingest_file

# Alle Tests dieser Datei sind Live-Tests
pytestmark = pytest.mark.live

AVM = 'Azure/terraform-azurerm-avm-res-databricks-workspace'
BUNDLES = 'databricks/bundle-examples'
COMMIT = 'c' * 40

# Gekürzte README im Stil von terraform-docs, mit Anker-Überschriften wie im echten Repo
AVM_README = """# terraform-azurerm-avm-res-databricks-workspace

This is the Azure Verified Module for an Azure Databricks workspace. It deploys the
workspace with optional private endpoints, customer-managed keys and diagnostic settings.

## Required Inputs

The following input variables are required:

### <a name="input_location"></a> [location](#input\\_location)

Description: Azure region where the Databricks workspace is deployed, e.g. westeurope.

Type: `string`

### <a name="input_name"></a> [name](#input\\_name)

Description: The name of the Databricks workspace. Changing this forces a new resource.

Type: `string`

### <a name="input_resource_group_name"></a> [resource\\_group\\_name](#input\\_resource\\_group\\_name)

Description: The resource group where the Databricks workspace is created.

Type: `string`

### <a name="input_sku"></a> [sku](#input\\_sku)

Description: The SKU of the workspace: standard, premium or trial.

Type: `string`
"""

# Ein Dokument zu einem anderen Thema, damit die Suche wirklich auswählen muss
BUNDLE_README = """# Job with multiple tasks

This example shows a Databricks Asset Bundle with one job and two notebook tasks.
Deploy it with `databricks bundle deploy -t dev` and run it with `databricks bundle run`.
"""


@pytest.fixture
def live_rag_graph(db_session):
    """Wissensbasis mit echten Embeddings in pea_test (Test-Transaktion, wird zurückgerollt)
    und ein Graph mit echtem Chat-Modell. Ohne OPENAI_API_KEY: übersprungen statt rot."""
    if not settings.openai_api_key:
        pytest.skip('OPENAI_API_KEY fehlt in .env')
    embedder = get_embedding_model()
    ingest_file(db_session, AVM, 'README.md', AVM_README, COMMIT, 'terraform_module', embedder)
    ingest_file(db_session, BUNDLES, 'README.md', BUNDLE_README, COMMIT, 'bundle_example', embedder)
    return build_graph(
        checkpointer=InMemorySaver(),
        session_factory=lambda: nullcontext(db_session),
        embedder=embedder,
    )


def test_live_question_about_module_searches_and_cites_source(live_rag_graph):
    """Szenario 'Frage zum Workspace-Modul': search_knowledge, Antwort nennt die README."""
    config = {'configurable': {'thread_id': 'live-rag-1'}}

    result = live_rag_graph.invoke(
        {'messages': [HumanMessage(
            'Welche Eingaben verlangt das AVM-Terraform-Modul für den Databricks-Workspace?'
        )]},
        config,
    )

    messages = result['messages']
    answer = messages[-1].content
    calls = [call for m in messages if isinstance(m, AIMessage) for call in m.tool_calls]
    called = [call['name'] for call in calls]
    assert 'search_knowledge' in called, f'Kein search_knowledge. Antwort: {answer}'

    # Die Suche hat die README des Moduls gefunden (strukturiert, aus dem artifact).
    # Die Argumente stehen in der Meldung: Hat das Modell z. B. einen Filter geraten?
    sources = extract_sources(messages)
    search_args = [call['args'] for call in calls if call['name'] == 'search_knowledge']
    assert (AVM, 'README.md') in [(s.source, s.path) for s in sources], (
        f'README nicht unter den Quellen. Suchargumente: {search_args}. Antwort: {answer}'
    )

    # Die Antwort nennt die Quelle und mindestens zwei der Pflicht-Eingaben
    assert 'README.md' in answer, f'Quelle fehlt in der Antwort: {answer}'
    found = [name for name in ('location', 'name', 'resource_group_name', 'sku') if name in answer]
    assert len(found) >= 2, f'Zu wenige Eingaben genannt ({found}): {answer}'
