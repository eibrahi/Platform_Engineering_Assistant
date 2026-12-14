# Proposal

## Why

Der Assistent kann bisher nur lesen. Erkennt er ein Problem, kann er keinen Incident anlegen, und der Benutzer muss das von Hand über die API tun. Das Ziel des Projekts verlangt aber, dass schreibende Aktionen **nur mit menschlicher Freigabe** passieren. Ein Incident ist die kleinste, harmloseste schreibende Aktion. An ihr lässt sich der Freigabe-Mechanismus von LangGraph (`interrupt()`) aufbauen und testen, bevor später Databricks- oder Azure-Aktionen dazukommen.

## What Changes

- Neues Tool `create_incident` für den Assistenten: Er kann vorschlagen, einen Incident anzulegen (Plattform, Titel, Beschreibung, Severity). Das Tool hält den Graphen mit `interrupt()` an, **bevor** etwas geschrieben wird.
- `POST /api/assistant/chat` meldet einen ausstehenden Vorschlag im neuen Feld `pending_approval` der Antwort. Die Antwort an den Benutzer beschreibt den Vorschlag und bittet um Freigabe.
- Neue Endpunkte `POST /api/assistant/conversations/{id}/approve` und `.../reject` setzen den angehaltenen Graphen fort. Nach der Freigabe wird der Incident angelegt, nach der Ablehnung nicht. In beiden Fällen antwortet der Assistent abschließend.
- Neuer Endpunkt `GET /api/assistant/conversations/{id}/pending-approval` zeigt einen ausstehenden Vorschlag, damit die Oberfläche ihn beim Öffnen einer Unterhaltung wieder anzeigen kann.
- Freigeben darf nur der Besitzer der Unterhaltung mit Rolle `admin` oder `platform_engineer`. Ablehnen darf der Besitzer immer, damit eine Unterhaltung nie dauerhaft blockiert ist.
- Solange ein Vorschlag aussteht, nimmt die Unterhaltung keine neue Frage an (409).
- Protokoll: Der Lauf bleibt während des Wartens auf `status = running` mit dem Vorschlag in `output.pending_approval`. Die Entscheidung schließt **denselben** Lauf ab, mit Entscheidung, Entscheider und dem Ergebnis des Tools.
- Streamlit-Oberfläche: Unter einem Vorschlag erscheinen die Knöpfe „Freigeben“ und „Ablehnen“.
- System-Prompt: Der Assistent darf Incidents nur über `create_incident` vorschlagen und erst dann von einem angelegten Incident sprechen, wenn das Tool es meldet.
- Die Logik „Incident anlegen“ zieht aus dem Router in `app/services/incidents.py`, damit REST-API und Tool dieselbe Prüfung nutzen. Das Verhalten von `POST /api/incidents` bleibt gleich.

## Capabilities

### New Capabilities
- `incident-approval`: Vorschlagen, Freigeben und Ablehnen von Incidents durch den Assistenten mit menschlicher Freigabe (`interrupt()`), inklusive Berechtigungen, Sperre bei ausstehendem Vorschlag und Anzeige ausstehender Vorschläge.

### Modified Capabilities
- `assistant-data-tools`: Die Requirement „Tools ändern nichts“ wird zu „Tools ändern nichts ohne Freigabe“: Lese-Tools ändern weiterhin nie etwas, `create_incident` schreibt nur nach einer Freigabe.
- `agent-runs`: Ein Chat-Austausch, der mit einem Vorschlag endet, wird mit `status = running` protokolliert. Neue Requirement: Die Entscheidung schließt diesen Lauf ab.
- `chat-ui`: Neue Requirement für die Knöpfe „Freigeben“ und „Ablehnen“, auch nach dem Öffnen einer Unterhaltung.

## Impact

- **Code:** `app/assistant/tools.py` (neues Tool), `app/assistant/graph.py` (System-Prompt), `app/routers/assistant.py` (Vorschlag erkennen, Sperre, drei neue Endpunkte, Lauf abschließen), `app/schemas/assistant.py` (`pending_approval`, Vorschlags-Schema), `app/services/incidents.py` (`create_incident`), `app/routers/incidents.py` (nutzt den Service), `ui/chat.py` (Knöpfe).
- **API:** neues optionales Feld `pending_approval` in der Chat-Antwort (rückwärtskompatibel), drei neue Endpunkte unter `/api/assistant/conversations/{id}/`.
- **Datenbank:** keine Migration. Der Vorschlag liegt im Checkpoint von LangGraph und in `agent_runs.output` (JSONB). Erstmals wird `status = running` geschrieben.
- **Tests:** Für `interrupt()` brauchen die Tests einen Checkpointer (`InMemorySaver`). Neue Tests für Tool, Endpunkte, Berechtigungen, Protokoll und Service.
- **Keine** neuen Pakete.
