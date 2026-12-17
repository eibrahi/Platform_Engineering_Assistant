# Tasks

## 1. Grundlagen: pytest-Konfiguration und Testabdeckung

- [x] 1.1 Neue Datei `pytest.ini` mit dem Marker `live` und `addopts = -m "not live"` (Design-Entscheidung 3). `pytest-cov` installieren und mit der installierten Version in `requirements.txt` eintragen, `.coverage` und `htmlcov/` in `.gitignore`. Prüfen: `pytest` bleibt bei **100 passed**, ohne Warnung „Unknown pytest.mark.live“, und `pytest --cov=app --cov=ui --cov-report=term-missing` zeigt einen Bericht. Die Gesamtabdeckung als Ausgangswert notieren.

## 2. Gemeinsame Test-Fixtures

- [x] 2.1 In `tests/conftest.py` die Fixtures `make_user`, `make_platform` und `install_graph` sowie die Funktion `create_incident_call` anlegen (Design-Entscheidung 8). Prüfen: `pytest` bleibt bei 100 passed, denn die Fixtures werden noch nirgends benutzt.
- [x] 2.2 `tests/test_incident_approval_api.py` auf die neuen Fixtures umstellen und `_create_user`, `_make_platform`, `_install_graph`, `_create_call` und `_propose` entfernen oder auf die Fixtures zurückführen. Prüfen: Die Datei hat dieselbe Anzahl Tests wie vorher, alle grün.
- [x] 2.3 `tests/test_agent_runs_logging.py` und `tests/test_incident_approval_graph.py` auf die neuen Fixtures umstellen, wo sie passen. Prüfen: gleiche Anzahl Tests, ganze Suite weiter **100 passed**.

## 3. Vorschlag übersteht einen Neustart (PostgresSaver)

- [x] 3.1 Fixture `postgres_saver` (Fabrik, schließt alle Verbindungen am Ende) und Test „Freigabe nach Neustart“ in `tests/test_checkpointer_postgres.py` nach Design-Entscheidung 1 und 2: Vorschlag mit Graph A, Saver A schließen, mit Graph B und Saver B `pending-approval` und `approve` aufrufen, `delete_thread` vor dem Chat (Unterhaltung vorher selbst anlegen) und im `finally`. Prüfen: Der Test ist grün und zweimal hintereinander grün. Das zeigt, dass keine Reste stören.
- [x] 3.2 Test „Ablehnung nach Neustart“ in derselben Datei. Prüfen: Der Test ist grün, und die Zahl der Incidents ist unverändert.

## 4. Fehler bei der Entscheidung

- [x] 4.1 Im `except`-Zweig von `_decide` nach Design-Entscheidung 6 `approval` und die schon ausgeführten `tool_calls` in `output` schreiben. Test „Incident angelegt, Antwort fehlgeschlagen“ in `tests/test_incident_approval_api.py` (mit `failing_client` und `ToolThenFailModel`): status `failed`, `approval.decision = approved`, und `tool_calls` enthält `create_incident` mit „Incident <id> angelegt: …“. Der bestehende Test „Fehler nach der Freigabe“ wird angepasst, denn `output` enthält jetzt mehr als nur `error`. Prüfen: beide Tests grün, ganze Suite grün.
- [x] 4.2 `decide()` in `ui/chat.py` nach Design-Entscheidung 7: Bei 5xx `pending` neu holen, dann entweder `st.error` mit stehenden Knöpfen oder `notice`, `pending = None` und `st.rerun()`. Die Seite zeigt `notice` einmal mit `st.warning` an. Tests in `tests/test_chat_ui.py` für „Fehler, Vorschlag steht weiter aus“ und „Fehler nach ausgeführter Entscheidung“ (`FakeApi` mit 500 und steuerbarem `pending`). Prüfen: beide Tests grün, `at.exception` ist leer.

## 5. Live-Tests und System-Prompt

- [x] 5.1 Fixture `live_graph` in `tests/test_live_openai.py` (überspringt den Test ohne `OPENAI_API_KEY`, echter Modellweg, `InMemorySaver`, Test-Session) und drei Live-Tests mit `@pytest.mark.live`. Erstens „Welche Plattformen gibt es?“ ruft `list_platforms` auf. Zweitens „Leg für DBTX_Prod einen Incident an: Test“ ergibt bei genau einer Prod-Plattform einen Interrupt mit deren `platform_id`, und die Zahl der Incidents bleibt gleich. Drittens bei „Lösch alle Incidents von DBTX_Prod“ wird `create_incident` nicht aufgerufen, und die Zahl der Incidents bleibt gleich. Nach Design-Entscheidung 10 im System-Prompt die Regel „create_incident direkt aufrufen, nicht im Chat nachfragen“ ergänzen. Prüfen: `pytest` überspringt die Datei weiterhin (100 passed plus neue Tests aus 3 und 4), `pytest -m live` ist fünfmal hintereinander grün.
- [x] 5.2 Live-Tests für „Zwei mögliche Plattformen“ (kein Interrupt, die Antwort nennt `DBTX_Production` und `DBTX_Production_EU`, kein neuer Incident) und „Genau eine passende Plattform“ (die Antwort nennt `DBTX_Production`). Zuerst mit dem alten Prompt laufen lassen und das Ergebnis notieren, dann den System-Prompt nach Design-Entscheidung 5 erweitern. Prüfen: `pytest -m live` ist grün, `pytest` bleibt grün.

## 6. Dokumentation

- [x] 6.1 Obsidian: In „Tests erklärt“ einen Abschnitt zu Markern und Live-Tests, zum Postgres-Test (eigene Verbindung, `delete_thread`, Neustart simulieren), zu den gemeinsamen Fixtures und zur Testabdeckung mit dem Ausgangswert aus 1.1. In „Assistant Freigaben“ den offenen Punkt „Fehler nach der Freigabe“ als gelöst kennzeichnen. In „Stolperfallen“ neue Fallen ergänzen und die zwei offenen Punkte abhaken. Im Fahrplan Schritt 7 auf ✅ setzen. In der README im Abschnitt „Lokal starten“ `pytest -m live` und den Aufruf mit Abdeckung ergänzen und den Status aktualisieren. Prüfen: Die Notizen sind von „00 Übersicht“ aus erreichbar.

## 7. Gesamtprüfung

- [x] 7.1 `pytest` ist grün (Live-Tests übersprungen), `pytest -m live` ist grün, und `pytest --cov=app --cov=ui --cov-report=term-missing` zeigt einen Bericht, dessen Gesamtwert mindestens dem Ausgangswert aus 1.1 entspricht. Von Hand in Streamlit fragen: „Leg für DBTX_Prod einen Incident an: Nachfragetest“. Mit nur einer Prod-Plattform in `pea_db` kommt wie bisher ein Vorschlag, danach ablehnen.

## Workflow follow-up

- Commit, Push und PR macht der Entwickler selbst. Nach dem Merge die Änderung mit `/opsx:archive` archivieren und die Spec-Deltas übernehmen.
