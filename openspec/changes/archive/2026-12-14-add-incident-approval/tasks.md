# Tasks

## 1. Incident anlegen als Service

- [x] 1.1 `create_incident(db, platform_id, title, description=None, severity='medium') -> Incident | None` in `app/services/incidents.py` (`None` bei unbekannter Plattform, nur `flush()`, kein `commit()`), `POST /api/incidents` nutzt den Service und übersetzt `None` in 422. Tests in `tests/test_services.py` für „gültiger Incident“ (status = open) und „unbekannte Plattform“ (`None`, kein Incident). Prüfen: neue Tests grün, `tests/test_incidents.py` bleibt unverändert grün.

## 2. Tool `create_incident` mit `interrupt()`

- [x] 2.1 Schema `IncidentProposal` in `app/schemas/assistant.py` (`platform_id`, `platform_name`, `title`, `description`, `severity` als `IncidentSeverity`) und Tool `create_incident` in `build_tools`: Plattform lesen → unbekannt: Meldung „Plattform <id> nicht gefunden“ ohne `interrupt()` → `interrupt(proposal)` → **erst danach** bei `approved` anlegen und `commit()`, sonst „Vom Benutzer abgelehnt. Es wurde nichts angelegt.“. Tests in `tests/test_incident_approval_graph.py` mit Graph aus `FakeToolModel` und `InMemorySaver`: „Vorschlag ohne Freigabe“ (`__interrupt__` mit den Werten, Incidents unverändert), „Unbekannte Plattform“ (kein Interrupt, Meldung als ToolMessage), Fortsetzen mit `approved: True` (genau **ein** neuer Incident, trotz doppeltem Durchlauf des Tools) und mit `approved: False` (keiner). Prüfen: Tests grün.
- [x] 2.2 In `build_graph` `bind_tools(tools, parallel_tool_calls=False)` und den System-Prompt nach Design-Entscheidung 10 anpassen (Absatz „nur lesen“ ersetzen). Prüfen: `pytest` bleibt grün, und von Hand mit OpenAI: „Leg für DBTX_Prod einen Incident an: Test“ erzeugt in `/docs` eine Chat-Antwort mit `pending_approval` (Task 3.1 nötig, sonst nach 3.1 nachholen).

## 3. Chat-Endpunkt mit Vorschlag

- [x] 3.1 Hilfsfunktion `get_pending_proposal(graph, conversation_id)` im Assistant-Router. `ChatResponse.pending_approval` (Standard `None`). In `chat` nach `graph.invoke`: bei `__interrupt__` den Antworttext aus dem Vorschlag bauen (Design-Entscheidung 4), in `messages` speichern und den Lauf mit `status='running'`, `finished_at=None` und `output.pending_approval` anlegen. Tests in `tests/test_incident_approval_api.py` für „Assistent schlägt einen Incident vor“, „Antwort ohne Vorschlag“, „Unbekannte Plattform“, „Vorschlag im Verlauf“ und „Austausch endet mit Vorschlag“ (agent-runs). Prüfen: Tests grün.
- [x] 3.2 Sperre in `chat`: bei vorhandener `conversation_id` und ausstehendem Vorschlag 409 „Freigabe ausstehend“, bevor etwas gespeichert wird. Die zwei Fehler-Tests aus Schritt 5 mit bestehender Unterhaltung (`tests/test_agent_runs_logging.py`) bekommen einen `InMemorySaver`. Test für „Frage während des Wartens“. Prüfen: Test grün, ganze Suite grün.

## 4. Entscheiden

- [x] 4.1 `GET /api/assistant/conversations/{id}/pending-approval` (`IncidentProposal | None`, fremd/unbekannt 404). Tests für „Vorschlag steht aus“ (gleich wie `pending_approval` der Chat-Antwort) und „Nichts steht aus“. Prüfen: Tests grün, Endpunkt unter `/docs`.
- [x] 4.2 `POST …/approve` und `…/reject` über eine gemeinsame Funktion `_decide`: Prüfreihenfolge 404 → 403 (nur approve, Rolle) → 409, dann `Command(resume={'approved': …})`, Antwort in `messages`, wartenden Lauf abschließen (`succeeded`, `finished_at`, `output` aus `build_run_output` plus `approval`), ein `commit()`. Antwort als `ChatResponse`. Tests für „Freigabe legt den Incident an“, „Ablehnung legt nichts an“, „Freigabe im Protokoll“ und „Ablehnung im Protokoll“. Prüfen: Tests grün.
- [x] 4.3 Tests für die Regeln: „Viewer gibt frei“ (403, Vorschlag steht weiter aus), „Viewer lehnt ab“ (200), „Fremde Unterhaltung“ (Admin, 404) und „Doppelt freigeben“ (409, weiterhin genau ein Incident). Prüfen: Tests grün.
- [x] 4.4 Fehler beim Fortsetzen: `run_id` vor `graph.invoke` merken, `except Exception` → `rollback()` → Lauf laden → `failed` + `output.error` → `commit()` → `raise`. Kein wartender Lauf vorhanden → neuen Lauf mit `input.decision` anlegen. Fake-Modell, das zuerst `create_incident` anfordert und beim zweiten Aufruf eine Exception wirft (`tests/conftest.py`). Tests mit `failing_client` für „Fehler nach der Freigabe“ (500, Lauf `failed`, `messages` unverändert) und „Entscheidung ohne wartenden Lauf legt neuen Lauf an“. Prüfen: Tests grün, ganze Suite grün.

## 5. Oberfläche

- [x] 5.1 `ui/chat.py`: `st.session_state.pending` aus `pending_approval` und beim Öffnen einer Unterhaltung aus `GET …/pending-approval`. Bei ausstehendem Vorschlag die Knöpfe „Freigeben“ und „Ablehnen“ und `st.chat_input(disabled=True)`. Klick sendet `POST …/approve` oder `…/reject`, hängt die Antwort an und ruft `st.rerun()` auf. Bei 403 oder 409 `st.error(detail)`. Tests in `tests/test_chat_ui.py` mit `streamlit.testing.v1.AppTest` und gepatchtem `httpx` für „Vorschlag freigeben“, „Vorschlag ablehnen“, „Unterhaltung mit ausstehendem Vorschlag öffnen“ und „Freigabe verweigert“. Prüfen: Tests grün, und im Browser erscheinen die Knöpfe nach „Leg für DBTX_Prod einen Incident an: Test“.

## 6. Dokumentation

- [x] 6.1 Obsidian: neue Notiz „Assistant Freigaben“ mit diesen Inhalten: Ablauf mit `interrupt()` und `Command(resume=…)` als Diagramm, „Code vor `interrupt()` läuft zweimal“, warum die Prüfung vor und das Schreiben nach `interrupt()` steht, ein Lauf mit `running`, Berechtigungen, `parallel_tool_calls=False`. Dazu Stolperfallen ergänzen (`get_state` ohne Checkpointer wirft einen Fehler, Tests mit `interrupt()` brauchen `InMemorySaver`) und Schritt 6 im Fahrplan auf ✅ setzen. Prüfen: Die Notiz ist von „00 Übersicht“ aus verlinkt.

## 7. Gesamtprüfung

- [x] 7.1 Von Hand mit OpenAI: In der Oberfläche einen Incident für DBTX_Prod vorschlagen lassen, freigeben, danach einen zweiten vorschlagen lassen und ablehnen. In der Datenbank prüfen: genau ein neuer Incident, zwei Läufe mit `status = succeeded` und `output.approval`. Ganze Suite `pytest` grün.

## Workflow follow-up

- Nach dem Merge die Änderung mit `/opsx:archive` archivieren und die Spec-Deltas übernehmen.
