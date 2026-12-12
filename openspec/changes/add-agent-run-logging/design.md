# Design

## Context

- Die Tabelle `agent_runs` gibt es seit der ersten Migration (`platform_id`, `agent_type`, `input`/`output` als JSONB, `status` mit `running`/`succeeded`/`failed`, `started_at` mit Server-Default `now()`, `finished_at`). Sie wird noch nirgends befüllt. Ein Bezug zu Benutzer oder Unterhaltung fehlt.
- Der Chat-Endpunkt (`app/routers/assistant.py`) legt bei Bedarf eine Unterhaltung an (`flush`, noch kein Commit), speichert die Frage, ruft `graph.invoke` auf und schreibt dann Antwort und alles andere mit **einem** `commit()` fest. Bei einer Exception schließt `get_db` die Session, alles wird zurückgerollt, FastAPI antwortet mit 500.
- `graph.invoke` liefert mit Checkpointer den **ganzen** State der Unterhaltung, also auch Nachrichten früherer Austausche. Jeder Austausch beginnt mit genau einer neuen `HumanMessage`, danach folgen nur `AIMessage`s (eventuell mit `tool_calls`) und `ToolMessage`s.
- `AIMessage.usage_metadata` enthält `input_tokens` und `output_tokens`, wenn das Modell sie meldet (OpenAI tut das, Fake-Modelle nur, wenn man sie mitgibt).
- `get_current_user` (Header `X-User-Id`) liegt heute in `app/routers/assistant.py`.
- Tests laufen in einer Transaktion mit Savepoint (`join_transaction_mode='create_savepoint'`). Ein `rollback()` im Endpunkt rollt nur bis zum Savepoint zurück, der Test kann danach weiter lesen.
- `TestClient` gibt Exceptions aus dem Server standardmäßig an den Test weiter, statt mit 500 zu antworten.

## Goals / Non-Goals

**Goals:**
- Ein Lauf pro Chat-Austausch, auch bei Fehlern, ohne den lesbaren Verlauf zu verändern.
- Die Auswertung der Graph-Nachrichten (Tool-Aufrufe, Token, Antwort) als reine Funktion, die ohne Datenbank testbar ist.
- Dieselben Zugriffsregeln wie bei Unterhaltungen: eigene Daten, fremde wie nicht vorhanden (404).

**Non-Goals:**
- Tool-Aufrufe eines **fehlgeschlagenen** Laufs. Bei einer Exception gibt es kein `result`. Der Lauf enthält dann nur die Frage und den Fehler.
- Läufe in der Streamlit-Oberfläche anzeigen.
- Läufe löschen oder alte Läufe aufräumen.
- `platform_id` befüllen. Die Spalte bleibt `null`, bis Unterhaltungen an Plattformen gebunden werden.
- Den Status `running` schreiben. Er bleibt als erlaubter Wert für später (lange Läufe, Freigaben in Schritt 6), wird aber in dieser Änderung nie gespeichert.
- Fehler vor dem Graph-Aufruf (403, 404, 422) sind keine Läufe und werden nicht protokolliert.

## Decisions

### 1. Lauf am Ende in derselben Request-Session schreiben
Der Lauf wird **nach** `graph.invoke` angelegt, nicht vorher mit `running`.
- **Erfolg:** `AgentRun` mit `status='succeeded'` kommt in dieselbe Session wie Frage und Antwort und wird mit demselben `commit()` gespeichert. Entweder steht alles in der Datenbank oder nichts.
- **Fehler:** `except Exception` → `db.rollback()` (Frage und eventuell neue Unterhaltung verschwinden, wie bisher) → `AgentRun` mit `status='failed'` in derselben Session anlegen → `commit()` → Exception mit `raise` erneut auslösen. FastAPI antwortet weiter mit 500.
- `conversation_id`: bei einer bestehenden Unterhaltung deren id, bei einer neuen nach dem Rollback `None` (die Unterhaltung existiert dann nicht).
- Die `user.id` wird **vor** dem Rollback in einer Variablen gemerkt. Nach `rollback()` sind alle geladenen Objekte abgelaufen.
- Alternative: Lauf vorher mit `running` in einer eigenen Session anlegen und am Ende aktualisieren. Das scheitert an einer neuen Unterhaltung: Sie ist noch nicht festgeschrieben, ein Fremdschlüssel aus einer anderen Session darauf schlägt fehl. Außerdem bräuchte man eine zweite Session-Fabrik für Tests. Für synchrone Requests von wenigen Sekunden bringt `running` keinen Nutzen.
- Warum `except Exception` und nicht enger: Fehler kommen aus OpenAI, aus LangGraph (`GraphRecursionError`) oder aus der Datenbank. Protokolliert werden soll jeder. Weil am Ende `raise` steht, wird kein Fehler verschluckt.

### 2. Zeitstempel in Python setzen
`started_at` wird vor `graph.invoke` mit `datetime.now(UTC)` gemerkt, `finished_at` danach. Beide werden ausdrücklich gesetzt.
- Grund: Der Server-Default `now()` ist der Beginn der **Transaktion**. Da der Lauf erst am Ende geschrieben wird und im Fehlerfall sogar in einer neuen Transaktion, wäre `started_at` sonst falsch. Außerdem gibt `now()` innerhalb einer Transaktion immer denselben Wert (siehe Stolperfallen).

### 3. Auswertung als reine Funktion in `app/services/agent_runs.py`
`build_run_output(messages) -> dict` bekommt `result['messages']` und liefert:
```json
{
  "answer": "…",
  "tool_calls": [{"name": "list_platforms", "args": {}, "result": "[{…}]"}],
  "usage": {"input_tokens": 250, "output_tokens": 50}
}
```
- **Nur dieser Austausch:** alles **nach der letzten `HumanMessage`**. So bleiben Tool-Aufrufe früherer Fragen draußen, auch mit Checkpointer.
- **Tool-Aufrufe:** aus jeder `AIMessage` die `tool_calls` (Name, Argumente, id) in Reihenfolge. Das Ergebnis ist der `content` der `ToolMessage` mit derselben `tool_call_id`.
- `result` bleibt der **Text**, den das Modell bekommen hat (JSON als String, oder eine Meldung wie „Plattform 42 nicht gefunden“). Kein `json.loads`: Das Protokoll zeigt genau, was das Modell gesehen hat.
- **Token:** Summe über alle `AIMessage`s dieses Austauschs, fehlende `usage_metadata` zählt als 0.
- Die Funktion kennt keine Datenbank und kein FastAPI. Sie ist mit selbst gebauten Nachrichten testbar.
- Im Fehlerfall: `output = {"error": {"type": type(exc).__name__, "message": str(exc)}}`.
- `input = {"message": data.message}` in beiden Fällen.

### 4. Neue Spalten `user_id` und `conversation_id`
Beide nullable, mit Fremdschlüssel und Index, plus Beziehungen in `app/models.py`. Eine Alembic-Migration mit `--autogenerate`.
- `user_id` ist nullable, weil später auch Läufe ohne Benutzer entstehen können (Monitoring in Phase 5). Solche Läufe sieht nur ein Admin.
- `conversation_id` ist nullable wegen der fehlgeschlagenen ersten Frage (Entscheidung 1).
- `conversation_id` ist zugleich die `thread_id` des Checkpointers. Damit ist der offene Punkt „`agent_runs` verweist auf `thread_id`“ aus dem Datenmodell erledigt.
- Alternative: Benutzer nur über die Unterhaltung bestimmen. Das funktioniert nicht, weil fehlgeschlagene erste Fragen keine Unterhaltung haben.

### 5. Lese-API mit Sichtbarkeit im Service
- `app/services/agent_runs.py` bekommt `list_runs(db, viewer, conversation_id=None, status=None)` und `get_run(db, run_id, viewer)`. Ist `viewer.role` nicht `admin`, wird mit `AgentRun.user_id == viewer.id` gefiltert. `get_run` liefert für fremde Läufe `None`, genau wie für unbekannte.
- Sortierung `started_at desc, id desc` (zweiter Schlüssel wie bei Incidents).
- `app/routers/agent_runs.py` mit Präfix `/api/agent-runs`, Schema `AgentRunRead` in `app/schemas/agent_run.py`, `status` als `Literal['running', 'succeeded', 'failed']`. Ein ungültiger Wert ergibt automatisch 422.
- `get_current_user` und `CurrentUser` ziehen nach `app/routers/common.py`. `assistant.py` importiert sie von dort.
- Alternative: nur Admins. Das wäre einfacher, aber Benutzer könnten nicht prüfen, worauf eine Antwort an sie beruht.

### 6. Tests
- `build_run_output` direkt testen, mit selbst gebauten `HumanMessage`/`AIMessage`/`ToolMessage` inklusive `usage_metadata`.
- Endpunkt-Tests wie in Schritt 4: `get_graph` mit einem Graphen aus `FakeToolModel` überschreiben. Für „Folgefrage in derselben Unterhaltung“ bekommt der Testgraph einen `InMemorySaver`, sonst gäbe es keinen früheren Austausch im State.
- Fehlerfall: ein Fake-Modell, dessen Aufruf eine Exception wirft, und ein eigener `TestClient(app, raise_server_exceptions=False)`, damit der Test die 500 sieht statt der Exception.
- API-Tests legen Läufe direkt über das ORM an. So hängen sie nicht vom Chat ab.

## Risks / Trade-offs

- [Große Tool-Ergebnisse blähen `agent_runs` auf] → Incidents sind schon auf 50 begrenzt. Aufräumen oder Kürzen kommt bei Bedarf in einer eigenen Änderung.
- [Fehlermeldungen können interne Details enthalten (Host, IP, Port, Datenbank-User, teilweise maskierte Schlüssel)] → In agent_runs wird die Meldung vollständig gespeichert. Die Lese-API ersetzt `output.error.message` für Nicht-Admins durch „Interner Fehler“, `output.error.type` bleibt sichtbar. Nur Admins sehen die vollständige Meldung. Die Zugriffsregeln allein reichen nicht, weil sie nur vor *anderen* Benutzern schützen, nicht vor Details im *eigenen* Lauf (gefunden mit `/code-review`). Das Kürzen passiert im Router beim Umwandeln in `AgentRunRead`, ohne das ORM-Objekt zu verändern.
- [Prozess stirbt während `graph.invoke`] → Dann wird kein Lauf geschrieben, weil der Lauf erst am Ende entsteht. Für synchrone Requests vertretbar. Mit `running` (später) lösbar.
- [Schreiben des Fehler-Laufs schlägt selbst fehl, z. B. Datenbank weg] → Dann bekommt der Client die neue Datenbank-Exception statt der ursprünglichen. Beides ist ein 500, der ursprüngliche Fehler steht im Server-Log über die Verkettung der Exceptions (`During handling of the above exception…`).
- [Rollback läuft vor dem Schreiben des Laufs] → Die Reihenfolge ist wichtig: erst `rollback()`, dann `add`. Andernfalls würde der Rollback den Lauf mit entfernen.

## Migration Plan

1. `alembic revision --autogenerate -m "agent_runs user und conversation"`, generiertes Skript prüfen (nur zwei Spalten, zwei Fremdschlüssel, zwei Indizes).
2. `alembic upgrade head`. Die Tests bauen das Schema über die Migrationen selbst auf.
3. Rückweg: `alembic downgrade -1` entfernt beide Spalten. Läufe ohne diese Spalten bleiben lesbar.
