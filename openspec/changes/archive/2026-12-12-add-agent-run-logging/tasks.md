# Tasks

## 1. Datenmodell

- [x] 1.1 In `app/models.py` bei `AgentRun` die Spalten `user_id` und `conversation_id` ergänzen (nullable, `ForeignKey`, `index=True`) und die Beziehungen zu `User` und `Conversation` in beide Richtungen anlegen. Prüfen: `python -c "import app.models"` läuft ohne Fehler.
- [x] 1.2 Migration mit `alembic revision --autogenerate -m "agent_runs user und conversation"` erzeugen und das Skript lesen: nur zwei Spalten, zwei Fremdschlüssel, zwei Indizes, `downgrade` entfernt sie wieder. Prüfen: `alembic upgrade head`, danach `alembic check` meldet keine Unterschiede, und `pytest` ist grün.

## 2. Auswertung der Graph-Nachrichten

- [x] 2.1 `app/services/agent_runs.py` mit `build_run_output(messages)`: Antwort und Tool-Aufrufe (name, args, result über `tool_call_id`) nur nach der letzten `HumanMessage`. Tests in `tests/test_agent_runs_service.py` für „Zwei Tools nacheinander“, „Antwort ohne Tool“ und „Folgefrage in derselben Unterhaltung“ mit selbst gebauten Nachrichten. Prüfen: Tests grün.
- [x] 2.2 `build_run_output` um `usage` erweitern (Summe von `input_tokens` und `output_tokens` über alle `AIMessage`s des Austauschs, fehlende Werte als 0). Test für das Szenario „Zwei Modell-Aufrufe“ (100 + 150 und 20 + 30). Prüfen: Tests grün.

## 3. Lauf im Chat-Endpunkt protokollieren

- [x] 3.1 `get_current_user` und `CurrentUser` von `app/routers/assistant.py` nach `app/routers/common.py` verschieben, `assistant.py` importiert sie von dort. Prüfen: `pytest` bleibt grün, und die Oberfläche funktioniert unverändert.
- [x] 3.2 Im Chat-Endpunkt `started_at` vor `graph.invoke` merken und nach Erfolg einen `AgentRun` (`agent_type='assistant'`, `status='succeeded'`, `user_id`, `conversation_id`, `input`, `output` aus `build_run_output`, `finished_at`) vor dem `commit()` anlegen. Tests in `tests/test_agent_runs_logging.py` für „Erfolgreicher Austausch“ (alle Felder aus dem Szenario) und „Mehrere Fragen“ (Testgraph mit `InMemorySaver`). Prüfen: Tests grün.
- [x] 3.3 Fehlerfall: `except Exception` → `rollback()` → `AgentRun` mit `status='failed'` und `output.error` (type, message) → `commit()` → `raise`. Fake-Modell, das beim Aufruf eine Exception wirft, in `tests/conftest.py`. Tests mit `TestClient(app, raise_server_exceptions=False)` für „Modell wirft einen Fehler“, „Fehler in neuer Unterhaltung“ (keine Unterhaltung angelegt, `conversation_id` null) und das Szenario „Fehlgeschlagener Austausch“ aus `assistant-chat` (500, keine neue Zeile in messages). Prüfen: Tests grün.
- [x] 3.4 Endpunkt-Test für „Zwei Tools nacheinander“ über den echten Chat: Fake-Modell ruft `list_platforms` und `list_incidents` auf, danach enthält `output.tool_calls` des Laufs beide Aufrufe in dieser Reihenfolge mit `result`. Prüfen: Test grün, und in der Oberfläche erzeugt „Welche Incidents sind bei DBTX_Prod offen?“ einen Lauf mit beiden Tool-Aufrufen (in der Datenbank ansehen).

## 4. Lese-API `/api/agent-runs`

- [x] 4.1 Schema `AgentRunRead` in `app/schemas/agent_run.py` (alle Felder, `status` als `Literal`). `list_runs(db, viewer, conversation_id=None, status=None)` und `get_run(db, run_id, viewer)` in `app/services/agent_runs.py` mit Sichtbarkeit (Admin alle, sonst nur `user_id == viewer.id`), sortiert nach `started_at desc, id desc`. Prüfen: `pytest` bleibt grün.
- [x] 4.2 `app/routers/agent_runs.py` mit `GET /api/agent-runs` und `GET /api/agent-runs/{id}` (404 „Lauf nicht gefunden“), in `app/main.py` einbinden. Tests in `tests/test_agent_runs_api.py` (Läufe direkt über das ORM anlegen) für „Filter nach Unterhaltung“, „Filter nach Status“, „Ungültiger Status“, „Eigener Lauf“ und „Unbekannter Lauf“. Prüfen: Tests grün, Endpunkte erscheinen unter `/docs`.
- [x] 4.3 Tests für die Zugriffsregeln: „Fremde Läufe in der Liste“, „Fremder Lauf direkt abgefragt“, „Admin sieht alle“ und „Unbekannter Benutzer“. Prüfen: Tests grün, und die ganze Suite `pytest` ist grün.
- [x] 4.4 Fehlermeldungen nur für Admins: In `app/routers/agent_runs.py` beim Umwandeln in `AgentRunRead` für Nicht-Admins `output.error.message` durch „Interner Fehler“ ersetzen (Liste und Einzelabruf, ORM-Objekt unverändert). Tests in `tests/test_agent_runs_api.py` für „Eigener fehlgeschlagener Lauf als normaler Benutzer“ (inkl. Datenbank behält die volle Meldung) und „Fehlgeschlagener Lauf als Admin“. Prüfen: Tests grün, ganze Suite grün.

## 5. Dokumentation

- [x] 5.1 Obsidian: neue Notiz „Agent-Runs Protokoll“ (warum ein Protokoll, Ablauf im Endpunkt mit Erfolg und Fehler als Diagramm, `build_run_output` und „nur nach der letzten HumanMessage“, Rollback-Reihenfolge, `raise_server_exceptions=False`, Zugriffsregeln). Datenmodell aktualisieren (neue Spalten, offener Punkt „`agent_runs` verweist auf `thread_id`“ abhaken), Stolperfallen ergänzen (u. a. Autogenerate erzeugt Fremdschlüssel mit Namen `None`, `downgrade` scheitert → Namen `<tabelle>_<spalte>_fkey` eintragen; offener Punkt `naming_convention` in `Base.metadata`) und Schritt 5 im Fahrplan auf ✅ setzen. Prüfen: Die Notiz ist von „00 Übersicht“ aus verlinkt.

## Workflow follow-up

- `openspec validate add-agent-run-logging --strict` vor dem Archivieren
- `/opsx:archive`, danach PR von `feature/add-agent-run-logging` nach `main`
