# Tasks

## 1. Service-Schicht für Plattformen und Incidents

- [x] 1.1 `app/services/__init__.py` und `app/services/platforms.py` mit `list_platforms(db, environment=None)` und `get_platform(db, platform_id)` anlegen. `app/routers/platforms.py` nutzt sie für GET. Prüfen: `pytest tests/test_platforms.py` bleibt grün.
- [x] 1.2 `app/services/incidents.py` mit `list_incidents(db, platform_id=None, status=None, severity=None, limit=None)` anlegen. `app/routers/incidents.py` nutzt die Funktion für GET (ohne Limit). Prüfen: `pytest tests/test_incidents.py` bleibt grün.
- [x] 1.3 `tests/test_services.py`: Ein Test, dass `list_incidents` mit `limit=2` die zwei neuesten liefert, und ein Test, dass `get_platform` bei unbekannter id `None` liefert. Prüfen: `pytest tests/test_services.py` grün.

## 2. Lese-Tools

- [x] 2.1 `app/assistant/tools.py` mit `build_tools(session_factory)` und dem Tool `list_platforms` (Filter environment) anlegen, mit deutschem Docstring. Test-Fixture `tools` in `tests/conftest.py` mit `session_factory=lambda: nullcontext(db_session)`. Tests für die Szenarien „Alle Plattformen“ und „Nur Prod-Plattformen“ in `tests/test_assistant_tools.py`. Prüfen: Tests grün.
- [x] 2.2 Tool `get_platform(platform_id)` ergänzen. Tests für die Szenarien „Vorhandene Plattform“ und „Unbekannte Plattform“ (Meldung „Plattform <id> nicht gefunden“). Prüfen: Tests grün.
- [x] 2.3 Tool `list_incidents(platform_id, status, severity)` mit Limit 50 ergänzen. Tests für „Offene Incidents einer Plattform“, „Keine Treffer“ und „Mehr als 50 Incidents“. Prüfen: Tests grün.
- [x] 2.4 Test für das Szenario „Datenbestand bleibt gleich“: alle drei Tools aufrufen und vorher und nachher Anzahl und Inhalt von Plattformen und Incidents vergleichen. Prüfen: Test grün.

## 3. Tool-Schleife im Graphen

- [x] 3.1 `build_graph(checkpointer=None, model=None, session_factory=SessionLocal)`: Modell mit `bind_tools`, Node `tools` mit `ToolNode`, Kanten mit `tools_condition` und tools → assistant. Ohne `model` wird erst beim Aufruf `get_chat_model()` benutzt. Prüfen: uvicorn startet, und eine normale Frage in der Oberfläche wird weiter beantwortet.
- [x] 3.2 Fake-Modell für Tests (Unterklasse von `GenericFakeChatModel` mit `bind_tools`, das sich selbst zurückgibt) in `tests/conftest.py`. Test für das Szenario „Frage nach Plattformen“: Das Fake-Modell fordert `list_platforms` an, danach steht eine `ToolMessage` mit den Plattformen im State, und die letzte Nachricht ist die Antwort des Fake-Modells. Prüfen: Test grün.
- [x] 3.3 Test für das Szenario „Zwei Tools nacheinander“: Das Fake-Modell fordert erst `list_platforms`, dann `list_incidents` an. Beide `ToolMessage`s stehen in dieser Reihenfolge im State. Prüfen: Test grün.

## 4. System-Prompt und Chat-Endpunkt

- [x] 4.1 System-Prompt ergänzen: Tools für Fragen zu Plattformen und Incidents nutzen, nichts erfinden, sagen, wenn nichts gefunden wird, nur lesen. Prüfen: In der Oberfläche liefern „Welche Plattformen gibt es?“ und „Welche Incidents sind bei DBTX_Prod offen?“ die echten Daten aus der Datenbank.
- [x] 4.2 Test für das Szenario „Austausch mit Tool-Aufruf“: `get_graph` mit einem Graphen aus Fake-Modell und Test-Session überschreiben, `POST /api/assistant/chat` aufrufen, danach liefert `GET .../messages` genau eine user- und eine assistant-Nachricht. Prüfen: Test grün, und die ganze Suite `pytest` ist grün.
- [x] 4.3 Obsidian: neue Notiz „Assistant Tools“ (Tool-Schleife mit Diagramm, `@tool` und Docstring, `build_tools` als Closure, Fake-Modell). Dazu Stolperfallen ergänzen und Schritt 4 im Fahrplan auf ✅ setzen. Prüfen: Die Notiz ist von „00 Übersicht“ aus verlinkt.

## Workflow follow-up

- `openspec validate add-assistant-read-tools --strict` vor dem Archivieren
- `/opsx:archive`, danach PR von `feature/add-assistant-read-tools` nach `main`
