# Design

## Context

Den Grund für diese Änderung beschreibt proposal.md unter „Why“. Hier nur der Ist-Zustand, der den Ansatz bestimmt.

- **Checkpointer:** `app/main.py` öffnet in der Lifespan einen `PostgresSaver` auf `DATABASE_URL` (ohne `+psycopg`) und baut daraus **einen** Graphen für alle Requests. Die Tests ersetzen ihn über `app.dependency_overrides[get_graph]` durch Graphen mit `InMemorySaver`.
- **Transaktionen:** Der `PostgresSaver` hat seine **eigene** Verbindung und schreibt sofort fest. Was er in `pea_test` ablegt, wird also **nicht** mit der Test-Transaktion zurückgerollt.
- **IDs der Unterhaltungen:** Zu Beginn jeder Testsitzung macht `alembic downgrade base` alle Tabellen leer und setzt die Sequenzen zurück. Die ids der Unterhaltungen und damit die `thread_id` wiederholen sich also über mehrere Läufe hinweg.
- **Das Modell:** `get_chat_model()` liefert `ChatOpenAI` mit `temperature=0`. Ohne `OPENAI_API_KEY` wirft es einen `RuntimeError`.
- **Eine pytest-Konfiguration** (`pytest.ini` oder `pyproject.toml`) gibt es noch nicht.
- **Fehler nach der Freigabe:** In LangGraph 1.2.18 ausprobiert: Wirft das Modell nach dem Fortsetzen einen Fehler, enthält `graph.get_state(config).values['messages']` schon die `ToolMessage` des Tools. Es gibt dann keinen Interrupt mehr, und `next` ist `('assistant',)`. Eine neue Frage danach läuft normal durch.
- **Doppelter Testcode:** `_create_user` steht in `test_agent_runs_logging.py` und `test_incident_approval_api.py`. `_make_platform` und `_install_graph` stehen nur in `test_incident_approval_api.py`. In weiteren Dateien wird der Graph von Hand gebaut.

## Goals / Non-Goals

**Goals:**
- Der Weg im Betrieb (`PostgresSaver`, Vorschlag über mehrere Requests) ist durch einen automatischen Test abgesichert.
- Die Verhaltensregeln des System-Prompts sind mit dem echten Modell prüfbar, aber nicht bei jedem `pytest`.
- Ein fehlgeschlagener Lauf sagt ehrlich, was vor dem Fehler schon passiert ist.

**Non-Goals:**
- Die Live-Tests laufen **nicht** in CI. Es gibt noch kein CI, und Secrets gehören dort nicht hin.
- Keine Mindestgrenze für die Testabdeckung.
- Kein automatisches Wiederholen nach einem Fehler, und keine Abschlussantwort, die der Server nach einem Fehler selbst in `messages` schreibt.
- Den Weg der Lifespan selbst (`app.main.lifespan`) testen wir nicht. Der Test baut den `PostgresSaver` genauso, aber auf `pea_test`.

## Decisions

### 1. Neustart simulieren mit zwei Graphen und zwei Verbindungen
Ein Fixture `postgres_saver` liefert eine Fabrik. Jeder Aufruf öffnet einen **neuen** `PostgresSaver.from_conn_string(<TEST_DATABASE_URL ohne +psycopg>)`, ruft `setup()` auf und gibt ihn zurück. Am Ende des Tests schließt das Fixture alle Verbindungen. Der Test läuft so ab:
1. Saver A öffnen, Graph A mit `FakeToolModel` (nur der Aufruf von `create_incident`) als `get_graph` einsetzen, `POST /chat`.
2. Saver A schließen. Das ist der „Neustart“.
3. Saver B öffnen, Graph B mit einem **neuen** `FakeToolModel` (nur die Endantwort) einsetzen, dann `GET pending-approval` und `POST approve`.

Daran sieht man: Der Zustand liegt wirklich in Postgres, nicht im Python-Objekt.

- **Alternative:** `TestClient` zweimal starten und die Lifespan benutzen. Die Lifespan verbindet sich aber fest mit `DATABASE_URL`, also mit der Entwicklungsdatenbank. Dorthin sollen keine Testdaten.

### 2. Threads aufräumen statt zurückrollen
Weil der Saver selbst festschreibt und sich die `thread_id` wiederholt, löscht das Fixture den Thread **vor und nach** dem Test mit `delete_thread(str(conversation_id))`. Vorher ist nötig, weil ein abgebrochener früherer Lauf Reste hinterlassen haben kann. Damit die id schon vor dem Chat bekannt ist, legt der Test die Unterhaltung selbst an und schickt den Chat mit dieser `conversation_id`. So kann er den Thread vor dem Chat löschen und noch einmal im `finally`. Gleich nach dem Chat zu löschen ginge nicht, denn dann wäre der wartende Vorschlag weg.

- **Alternative:** eine eigene Datenbank nur für den Checkpointer. Das wäre sauberer, aber dafür mehr Einrichtung, als nötig ist.

### 3. Live-Tests über Marker und Konfiguration abschalten
Neue Datei `pytest.ini`:
```ini
[pytest]
markers =
    live: ruft das echte OpenAI-Modell auf (kostet Geld; nur mit pytest -m live)
addopts = -m "not live"
```
`pytest -m live` überschreibt das, denn das letzte `-m` gilt. Ein Fixture `live_graph` ruft `pytest.skip(...)` auf, wenn `settings.openai_api_key` fehlt. Es baut `build_graph(checkpointer=InMemorySaver(), session_factory=<Test-Session>)` **ohne** `model`. Damit gilt der echte Weg über `get_chat_model()`.

Die Live-Tests prüfen nur **Struktur**, nie den genauen Wortlaut:
- welche Tools aufgerufen wurden
- ob ein Interrupt da ist und mit welchen Werten
- ob die Zahl der Incidents gleich geblieben ist
- ob bestimmte Namen in der Antwort vorkommen

`temperature=0` macht die Ergebnisse stabiler, aber nicht garantiert gleich.

- **Alternative:** `skipif(not key)` allein. Dann würde jedes `pytest` auf einem Rechner mit Key Geld kosten. Genau das soll nicht passieren.

### 4. Testdaten für die Live-Tests
Jeder Live-Test legt seine Plattformen selbst in der Test-Transaktion an, zum Beispiel `DBTX_Production` und `DBTX_Production_EU`. `pea_test` ist zu Beginn leer, das Modell sieht also nur diese Daten. Die Tools nutzen über die `session_factory` dieselbe Session.

### 5. System-Prompt: Nachfragen
Im Abschnitt „Zugriff auf Daten“ wird der Punkt zu Plattformnamen erweitert:
- Passt kein Name genau, aber mehrere teilweise, frag nach, welche gemeint ist, und nenne die Kandidaten. Schlag in diesem Fall keinen Incident vor.
- Passt genau eine, nenne ihren genauen Namen.

Reihenfolge für das Lernen: zuerst den Live-Test „Zwei mögliche Plattformen“ schreiben und laufen lassen. Er kann mit dem alten Prompt fehlschlagen oder zufällig grün sein. Danach den Prompt ändern und erneut laufen lassen.

### 6. Fehler nach der Entscheidung: was schon passiert ist, ins Protokoll
Im `except`-Zweig von `_decide`, **nach** `rollback()` und vor dem Schreiben des Laufs:
```python
executed = []
try:
    state = graph.get_state(_thread_config(conversation_id))
    executed = [c for c in build_run_output(state.values['messages'])['tool_calls']
                if c['result'] is not None]
except Exception:
    pass  # der ursprüngliche Fehler ist wichtiger; dann eben ohne tool_calls
failed_run.output = {
    'error': {...},
    'approval': {'decision': decision, 'decided_by': user_id, 'decided_at': ...},
    'tool_calls': executed,
}
```
- `build_run_output` schneidet nach der letzten `HumanMessage`. Beim Fortsetzen kommt keine neue `HumanMessage` dazu, also sind das genau die Aufrufe dieses Austauschs.
- Gefiltert wird auf `result is not None`. Ein Aufruf ohne Ergebnis wurde nicht ausgeführt und gehört nicht hinein.
- `get_state` steht in einem eigenen `try`. Ein zweiter Fehler darf den ersten nicht verdecken.
- Die Antwort bleibt **500**, und `messages` bleibt unverändert, wie bisher in der Spec.
- **Alternative:** mit 200 antworten und einen Text vom Server in `messages` schreiben, etwa „Incident 71 angelegt, der Assistent konnte nicht antworten“. Das wäre freundlicher, verwischt aber, dass ein Fehler auftrat, und die Spec müsste dann stärker geändert werden. Verworfen.

### 7. Oberfläche: 5xx bei der Entscheidung
In `decide()`:
- Bei `status_code >= 500` wird `pending` neu über `GET …/pending-approval` geholt.
- **Wartet weiter etwas:** `st.error('Fehler bei der Entscheidung. Bitte erneut versuchen.')`. Die Knöpfe bleiben, es gibt kein `rerun`.
- **Wartet nichts mehr:** Die Meldung kommt in `st.session_state.notice`, dann `pending = None` und `st.rerun()`. Nach dem Neuaufbau zeigt die Seite die Meldung einmal mit `st.warning` an und löscht sie danach.

Der Umweg über `notice` ist nötig, weil `st.rerun()` alles verwirft, was in diesem Durchlauf schon angezeigt wurde.

### 8. Gemeinsame Fixtures
In `tests/conftest.py`:

| Name | Art | Liefert |
|---|---|---|
| `make_user` | Fixture (Fabrik) | `make_user(role='platform_engineer') -> (user_id, headers)`. Die E-Mail wird über einen Zähler eindeutig gemacht. |
| `make_platform` | Fixture (Fabrik) | `make_platform(name='DBTX_Prod', environment='prod') -> Platform` (mit `flush`) |
| `install_graph` | Fixture (Fabrik) | `install_graph(*answers, model_cls=FakeToolModel, checkpointer=None) -> graph`. Ohne Angabe ist der Checkpointer ein `InMemorySaver`. Setzt `get_graph`. |
| `create_incident_call` | normale Funktion | `create_incident_call(platform_id, title=…, **args) -> AIMessage` |

Die Fixtures bekommen `client` und `db_session` selbst über die Abhängigkeiten von pytest. Die Override-Aufräumarbeit übernimmt weiter das Fixture `client`.

Der Umbau der bestehenden Tests ist eine **reine Umstellung**: gleiche Anzahl Tests, gleiche Prüfungen. Gibt ein Test nach dem Umbau ein anderes Ergebnis, ist der Umbau falsch, nicht der Code.

### 9. Testabdeckung
`pytest-cov` kommt in `requirements.txt`, mit der Version, die bei der Umsetzung installiert ist. Aufgerufen wird es von Hand:
```text
pytest --cov=app --cov=ui --cov-report=term-missing
```
Es kommt nicht in `addopts`, weil die Messung jeden Lauf langsamer macht. `.coverage` und `htmlcov/` kommen in `.gitignore`. Der erste Bericht wird in Obsidian festgehalten, als Ausgangswert.

### 10. System-Prompt: Vorschlag ohne Rückfrage im Chat
Beim ersten Lauf der Live-Tests (5.1) hat das echte Modell bei „Leg für DBTX_Prod einen Incident an: Test“ in 5 von 9 Läufen **nicht** `create_incident` aufgerufen, sondern im Chat gefragt, ob es den Incident anlegen soll. Der Benutzer hätte dann zweimal bestätigen müssen: im Chat und mit dem Knopf. Der Prompt sagte nur, dass ein Vorschlag erst nach Freigabe ausgeführt wird, aber nicht, dass der Aufruf selbst der Vorschlag ist.

Im Abschnitt „Incidents anlegen“ kommt deshalb eine Regel dazu:
- Bittet der Benutzer um einen Incident, rufe `create_incident` direkt auf und frag vorher nicht im Chat nach. Der Aufruf ist der Vorschlag; die Freigabe holt das System selbst ein.

Prüfen: `pytest -m live` fünfmal hintereinander, der Vorschlags-Test jedes Mal grün.

Ergebnis: 5 von 5 Läufen grün. Mit 5.2 wurde die Regel geschärft, weil sie der Regel zum Nachfragen aus Entscheidung 5 widersprach: „direkt aufrufen“ gilt nur, **wenn die Plattform eindeutig ist**, sonst zuerst nachfragen.

**Ergebnisse zu Entscheidung 5 (Live-Tests aus 5.2):**

| Prompt | „Zwei mögliche Plattformen“ | „Genau eine passende Plattform“ |
|---|---|---|
| alt, ohne Regel zum Nachfragen | 0 von 3 grün, das Modell wählt selbst eine Plattform und schlägt vor | 3 von 3 grün |
| mit Regel zum Nachfragen | 4 von 5 Läufen grün | grün |
| zusätzlich „direkt aufrufen“ nur bei eindeutiger Plattform | 5 von 5 Läufen grün | 5 von 5 Läufen grün |

- **Alternative:** den Live-Test lockern, sodass auch eine Rückfrage zählt. Verworfen, denn dann würde der Test genau das Verhalten erlauben, das die Freigabe-Knöpfe überflüssig machen sollen.

## Risks / Trade-offs

- [Live-Tests schwanken, weil das Modell nicht deterministisch ist] → nur Struktur prüfen, `temperature=0`. Ist ein Test rot, einmal wiederholen und, wenn es so bleibt, den Prompt anschauen. Rot bei `-m live` blockiert keinen Merge.
- [Kosten] → Es sind nur wenige Tests mit kleinen Daten, also einige Cent pro Lauf, und sie laufen nur auf ausdrücklichen Aufruf.
- [Reste des Checkpointers in `pea_test` nach einem abgebrochenen Testlauf] → `delete_thread` vor dem Prüfen und im `finally`. Im schlimmsten Fall einmal `TRUNCATE checkpoints, checkpoint_writes, checkpoint_blobs` in `pea_test`.
- [Der Postgres-Test braucht eine laufende Datenbank] → Das gilt für alle Tests, Docker muss sowieso laufen.
- [Die Abdeckung von `ui/chat.py` über `AppTest` wird eventuell nicht erfasst, weil Streamlit das Skript selbst ausführt] → Das ist hinnehmbar. Es wird im Bericht vermerkt und nicht nachgebaut.
- [Der Umbau auf die Fixtures ändert aus Versehen Prüfungen] → Die Anzahl der Tests vor und nach dem Umbau vergleichen, und pro Datei ein eigener Schritt.

## Open Questions

- Zeigt `pytest-cov` Abdeckung für `ui/chat.py` aus den AppTest-Läufen? Das stellt sich beim ersten Bericht heraus. Es ändert weder Specs noch Aufgaben.
