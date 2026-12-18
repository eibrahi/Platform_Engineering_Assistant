"""Tests für build_run_output und extract_sources: reine Funktionen, ohne Datenbank und ohne Graph."""
from contextlib import nullcontext

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.assistant.tools import build_tools
from app.services.agent_runs import SEARCH_TOOL_NAME, build_run_output, extract_sources


def test_two_tools_in_a_row():
    """Szenario „Zwei Tools nacheinander“: beide Aufrufe in Reihenfolge, mit Ergebnis."""
    # Arrange: so sähe result['messages'] nach einem Austausch mit zwei Tools aus
    messages = [
        HumanMessage(content='Welche Incidents sind bei DBTX_Prod offen?'),
        # 1. Modell-Aufruf: Plattform-id herausfinden
        AIMessage(content='', tool_calls=[
            {'name': 'list_platforms', 'args': {}, 'id': 'call_1'},
        ]),
        ToolMessage(content='[{"id": 1, "name": "DBTX_Prod"}]', tool_call_id='call_1'),
        # 2. Modell-Aufruf: Incidents dieser Plattform holen
        AIMessage(content='', tool_calls=[
            {'name': 'list_incidents', 'args': {'platform_id': 1, 'status': 'open'}, 'id': 'call_2'},
        ]),
        ToolMessage(content='[{"id": 7, "title": "Cluster startet nicht"}]', tool_call_id='call_2'),
        # 3. Modell-Aufruf: die Antwort ohne Tool
        AIMessage(content='Bei DBTX_Prod ist 1 Incident offen: Cluster startet nicht.'),
    ]

    # Act
    output = build_run_output(messages)

    # Assert: Reihenfolge, Namen, Argumente und das Ergebnis als Text
    assert output['tool_calls'] == [
        {'name': 'list_platforms', 'args': {}, 'result': '[{"id": 1, "name": "DBTX_Prod"}]'},
        {
            'name': 'list_incidents',
            'args': {'platform_id': 1, 'status': 'open'},
            'result': '[{"id": 7, "title": "Cluster startet nicht"}]',
        },
    ]
    assert output['answer'] == 'Bei DBTX_Prod ist 1 Incident offen: Cluster startet nicht.'


def test_answer_without_tool():
    """Szenario „Antwort ohne Tool“: tool_calls ist eine leere Liste."""
    messages = [
        HumanMessage(content='Hallo, was kannst du?'),
        AIMessage(content='Ich beantworte Fragen zu Plattformen und Incidents.'),
    ]

    output = build_run_output(messages)

    # == [] statt "not output['tool_calls']": prüft auch, dass es wirklich eine Liste ist
    assert output['tool_calls'] == []
    assert output['answer'] == 'Ich beantworte Fragen zu Plattformen und Incidents.'
    # Keine usage_metadata gemeldet → beide Werte 0 statt Fehler
    assert output['usage'] == {'input_tokens': 0, 'output_tokens': 0}

def test_follow_up_question_ignores_earlier_exchange():
    """Szenario „Folgefrage in derselben Unterhaltung“: Tools von Frage 1 erscheinen nicht."""
    # Arrange: mit Checkpointer enthält messages BEIDE Austausche
    messages = [
        # Austausch 1 (früher), mit Tool
        HumanMessage(content='Welche Plattformen gibt es?'),
        AIMessage(content='', tool_calls=[
            {'name': 'list_platforms', 'args': {}, 'id': 'call_1'},
        ]),
        ToolMessage(content='[{"id": 1, "name": "DBTX_Prod"}]', tool_call_id='call_1'),
        AIMessage(content='Es gibt DBTX_Prod.'),
        # Austausch 2 (aktuell), ohne Tool
        HumanMessage(content='Danke!'),
        AIMessage(content='Gern geschehen.'),
    ]

    output = build_run_output(messages)

    # list_platforms aus Frage 1 darf hier NICHT auftauchen
    assert output['tool_calls'] == []
    # und die Antwort ist die von Frage 2, nicht die von Frage 1
    assert output['answer'] == 'Gern geschehen.'


def test_usage_sums_all_model_calls():
    """Szenario „Zwei Modell-Aufrufe“: Token aller AIMessages werden summiert."""
    # Arrange: ein Austausch mit zwei Modell-Aufrufen (Tool anfordern, dann antworten).
    # total_tokens muss dabei sein: AIMessage prüft usage_metadata gegen den Typ
    # UsageMetadata, und ohne total_tokens gibt es einen ValidationError.
    messages = [
        HumanMessage(content='Welche Plattformen gibt es?'),
        # 1. Modell-Aufruf: 100 rein, 20 raus
        AIMessage(
            content='',
            tool_calls=[{'name': 'list_platforms', 'args': {}, 'id': 'call_1'}],
            usage_metadata={'input_tokens': 100, 'output_tokens': 20, 'total_tokens': 120},
        ),
        # ToolMessage hat keine usage_metadata und darf nicht stören
        ToolMessage(content='[{"id": 1, "name": "DBTX_Prod"}]', tool_call_id='call_1'),
        # 2. Modell-Aufruf: 150 rein (Verlauf ist länger geworden), 30 raus
        AIMessage(
            content='Es gibt DBTX_Prod.',
            usage_metadata={'input_tokens': 150, 'output_tokens': 30, 'total_tokens': 180},
        ),
    ]

    # Act
    output = build_run_output(messages)

    # Assert: 100 + 150 und 20 + 30
    assert output['usage'] == {'input_tokens': 250, 'output_tokens': 50}


# --- extract_sources -------------------------------------------------------------------------

def _hit(document_id: int, chunk_index: int, path: str = 'README.md') -> dict:
    """Ein Treffer, wie search_knowledge ihn ins artifact legt (SearchHit als Dict)."""
    return {
        'document_id': document_id, 'chunk_index': chunk_index,
        'source': 'databricks/bundle-examples', 'path': path, 'document_type': 'bundle_example',
        'version': 'abc', 'meta': {'headings': ['Usage']}, 'similarity': 0.8,
        'url': f'https://github.com/databricks/bundle-examples/blob/abc/{path}',
        'content': 'Text des Stücks',
    }


def _search(call_id: str, hits: list[dict]) -> list:
    """Tool-Aufruf des Modells und Ergebnis von search_knowledge mit artifact."""
    return [
        AIMessage(content='', tool_calls=[
            {'name': 'search_knowledge', 'args': {'query': 'x'}, 'id': call_id},
        ]),
        ToolMessage(content='[1] …', tool_call_id=call_id, name='search_knowledge', artifact=hits),
    ]


def test_extract_sources_without_content():
    """Quellen in Reihenfolge, mit Pfad und Link, ohne den Text des Stücks."""
    messages = [
        HumanMessage('Wie lege ich einen Job an?'),
        *_search('call_1', [_hit(1, 0), _hit(2, 3, 'jobs/README.md')]),
        AIMessage(content='So geht es. Quellen: [1]'),
    ]

    sources = extract_sources(messages)

    assert [(s.document_id, s.chunk_index, s.path) for s in sources] == [
        (1, 0, 'README.md'), (2, 3, 'jobs/README.md'),
    ]
    assert sources[1].url == 'https://github.com/databricks/bundle-examples/blob/abc/jobs/README.md'
    assert 'content' not in sources[0].model_dump()


def test_extract_sources_same_chunk_once():
    """Szenario 'Zweimal dasselbe Stück': zwei Suchen, gemeinsames Stück nur einmal."""
    messages = [
        HumanMessage('Frage'),
        *_search('call_1', [_hit(1, 0), _hit(1, 1)]),
        *_search('call_2', [_hit(1, 1), _hit(2, 0)]),
        AIMessage(content='Antwort'),
    ]

    assert [(s.document_id, s.chunk_index) for s in extract_sources(messages)] == [
        (1, 0), (1, 1), (2, 0),
    ]


def test_extract_sources_only_current_exchange():
    """Szenario 'Austausch ohne Suche': die Suche des vorigen Austauschs zählt nicht."""
    messages = [
        HumanMessage('Erste Frage'),
        *_search('call_1', [_hit(1, 0)]),
        AIMessage(content='Erste Antwort'),
        HumanMessage('Zweite Frage'),
        AIMessage(content='Zweite Antwort ohne Suche'),
    ]

    assert extract_sources(messages) == []


def test_extract_sources_ignores_other_tools_and_missing_artifact():
    messages = [
        HumanMessage('Frage'),
        AIMessage(content='', tool_calls=[{'name': 'list_platforms', 'args': {}, 'id': 'call_1'}]),
        ToolMessage(content='[]', tool_call_id='call_1', name='list_platforms', artifact=[_hit(1, 0)]),
        AIMessage(content='', tool_calls=[{'name': 'search_knowledge', 'args': {}, 'id': 'call_2'}]),
        # Tool mit Fehler: kein artifact
        ToolMessage(content='Error: ...', tool_call_id='call_2', name='search_knowledge', status='error'),
        AIMessage(content='Antwort'),
    ]

    assert extract_sources(messages) == []


def test_search_tool_name_matches_tool():
    """SEARCH_TOOL_NAME ist als Text eingetragen; er muss zum echten Tool passen."""
    names = [t.name for t in build_tools(session_factory=nullcontext)]
    assert SEARCH_TOOL_NAME in names
