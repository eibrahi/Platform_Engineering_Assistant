# Proposal

## Why

Die 100 Tests aus den Schritten 4 bis 6 laufen alle mit `InMemorySaver` und einem Fake-Modell. Zwei Wege, die im Betrieb laufen, prüft deshalb kein Test:
- **`PostgresSaver`.** Ob ein Vorschlag aus `interrupt()` in Postgres gespeichert wird und zwischen zwei Requests oder nach einem Neustart erhalten bleibt, wurde in Schritt 6 nur von Hand geprüft.
- **Das echte Modell mit dem System-Prompt.** Ob OpenAI wirklich `create_incident` aufruft, ob es Löschwünsche ablehnt und ob es bei unklaren Plattformnamen nachfragt, prüft ebenfalls kein Test.

Dazu kommen zwei offene Punkte aus Schritt 6:
- Ein Fehler **nach** einer Freigabe hinterlässt einen Lauf `failed`, obwohl der Incident schon angelegt ist. Das Protokoll verschweigt das.
- Die Oberfläche stürzt bei einer 500 einfach ab.

Schritt 7 schließt diese Lücken, bevor mit RAG (Phase 4) neue Komplexität dazukommt.

## What Changes

- **Integrationstest mit `PostgresSaver`** gegen die Test-Datenbank: Vorschlag in einem Request, Freigabe in einem späteren Request mit einem **neu gebauten** Graphen und neuer Verbindung. Das simuliert einen Neustart des Servers.
- **Live-Tests gegen OpenAI** mit dem Marker `live`. Ein normales `pytest` überspringt sie, sie laufen nur mit `pytest -m live` und wenn `OPENAI_API_KEY` gesetzt ist. Abgedeckt werden:
  - Frage nach Plattformen
  - Incident vorschlagen
  - Löschwunsch ablehnen
  - Nachfragen bei mehrdeutigem Namen
- **System-Prompt:** Passen mehrere Plattformen zu einem genannten Namen, fragt der Assistent nach, statt zu raten.
- **Fehler nach einer Freigabe:** Der Lauf bleibt `failed`, enthält aber zusätzlich `approval` und die Tool-Aufrufe, die schon ausgeführt wurden, samt Ergebnis. Im Protokoll steht dann zum Beispiel „Incident 71 angelegt“.
- **Oberfläche:** Bei einer 500 nach Freigeben oder Ablehnen zeigt sie eine Meldung statt abzustürzen. Danach fragt sie neu, ob noch ein Vorschlag wartet.
- **Gemeinsame Test-Fixtures** in `tests/conftest.py`: Benutzer anlegen, Plattform anlegen, Graph mit Fake-Modell einsetzen. Die doppelten Hilfsfunktionen in den Testdateien fallen weg. Das ist reines Aufräumen, das Verhalten ändert sich nicht.
- **Testabdeckung messen** mit `pytest-cov` (`--cov=app --cov=ui`). Es gibt nur einen Bericht, keine Mindestgrenze, die den Lauf scheitern lässt.

## Capabilities

### New Capabilities
- keine

### Modified Capabilities
- `incident-approval`: neu ist, dass ein ausstehender Vorschlag einen Neustart des Servers übersteht.
- `assistant-data-tools`: neu ist das Nachfragen bei mehrdeutigem Plattformnamen.
- `agent-runs`: Das Requirement „Fehler bei der Entscheidung protokollieren“ verlangt jetzt zusätzlich `approval` und die bereits ausgeführten Tool-Aufrufe im fehlgeschlagenen Lauf.
- `chat-ui`: neu ist das Anzeigen eines Fehlers bei der Entscheidung.

## Impact

- **Code:**
  - `app/routers/assistant.py`: der Fehlerzweig in `_decide`
  - `app/assistant/graph.py`: der System-Prompt
  - `ui/chat.py`: `decide()`
- **Tests:**
  - `tests/conftest.py`: neue Fixtures und das Modell für die Live-Tests
  - neu: `tests/test_checkpointer_postgres.py` und `tests/test_live_openai.py`
  - Umbau von `test_incident_approval_api.py`, `test_agent_runs_logging.py` und `test_assistant_graph.py` auf die neuen Fixtures
- **Konfiguration:**
  - neue Datei `pytest.ini` mit Registrierung des Markers `live` und `addopts = -m "not live"`
  - `pytest-cov` in `requirements.txt`
  - `.coverage` und `htmlcov/` in `.gitignore`
- **Kosten:** Ein Lauf mit `pytest -m live` ruft OpenAI ein paar Mal auf, das kostet einige Cent. Ein normales `pytest` bleibt kostenlos.
- **Keine** neue Migration, **kein** neuer Endpunkt.
