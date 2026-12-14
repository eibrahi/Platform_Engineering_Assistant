# Design

## Context

- Der Graph (`app/assistant/graph.py`) ist eine Tool-Schleife `assistant → tools → assistant` mit `ToolNode`. Im Betrieb läuft er mit `PostgresSaver`, `thread_id = str(conversation.id)`.
- Die Tools entstehen in `build_tools(session_factory)` und sind bisher nur lesend. Das Anlegen eines Incidents steht heute direkt im Router `POST /api/incidents`, mit der Prüfung „Plattform existiert“ (422).
- Der Chat-Endpunkt schreibt pro Austausch einen Lauf in `agent_runs` (Schritt 5). Der Status `running` ist erlaubt, wurde aber noch nie geschrieben.
- **In LangGraph 1.2.18 ausprobiert:** `interrupt(wert)` in einem Tool, das `ToolNode` ausführt, hält den Graphen im Knoten `tools` an. `graph.invoke(...)` kehrt mit dem zusätzlichen Schlüssel `__interrupt__` zurück, einer Liste von `Interrupt(value=…, id=…)`. `graph.get_state(config)` zeigt dann `next == ('tools',)` und `interrupts`. `graph.invoke(Command(resume=x), config)` setzt fort, und `interrupt()` gibt dabei `x` zurück. **Der Code des Tools vor `interrupt()` läuft beim Fortsetzen ein zweites Mal.**
- `interrupt()` braucht einen Checkpointer. Tests ohne Checkpointer können keinen Vorschlag anhalten.
- Die Oberfläche (`ui/chat.py`) spricht nur HTTP mit `/api/assistant`.

## Goals / Non-Goals

**Goals:**
- Ein wiederverwendbares Muster „vorschlagen → anhalten → Mensch entscheidet → fortsetzen“ für spätere schreibende Tools (Databricks, Azure).
- Ein Lauf in `agent_runs` erzählt den ganzen Vorgang: Frage, Vorschlag, Entscheidung, Ergebnis.
- Kein Schreiben in die Datenbank, bevor die Freigabe da ist, auch nicht beim zweiten Durchlauf des Tools.

**Non-Goals:**
- Vorschläge vor dem Freigeben ändern (Titel, Severity korrigieren). Wer etwas ändern will, lehnt ab und fragt neu.
- Mehrere Vorschläge gleichzeitig (siehe Entscheidung 6).
- Andere schreibende Aktionen (Incident schließen, Deployments). Die folgen mit eigenen Änderungen.
- Ablauf von Vorschlägen nach einer Zeit. Ein Vorschlag wartet, bis jemand entscheidet.
- Benachrichtigungen, Vier-Augen-Prinzip durch einen zweiten Benutzer.

## Decisions

### 1. `interrupt()` im Tool, Schreiben erst danach
`create_incident(platform_id, title, description=None, severity='medium')` in `build_tools`:
1. Plattform lesen. Gibt es sie nicht, sofort `"Plattform <id> nicht gefunden"` zurückgeben, **ohne** `interrupt()`. Ein Vorschlag, der nie gelingen kann, wäre nur Arbeit für den Menschen.
2. `decision = interrupt(proposal)` mit `proposal = {platform_id, platform_name, title, description, severity}`.
3. Erst danach, nur bei `decision['approved']`: Incident über den Service anlegen, `commit()`, Text `"Incident <id> angelegt: <title>"` zurückgeben. Sonst `"Vom Benutzer abgelehnt. Es wurde nichts angelegt."`.
- Schritt 1 läuft beim Fortsetzen zweimal. Das ist unbedenklich, weil er nur liest.
- Alternative: ein eigener Knoten `approval` im Graphen zwischen `assistant` und `tools`. Das wäre sauberer getrennt, verlangt aber eine eigene Weiche, die erkennt, welche Tool-Aufrufe schreibend sind. Für ein einziges schreibendes Tool ist `interrupt()` im Tool einfacher und in der LangGraph-Doku das übliche Muster.

### 2. Wert für das Fortsetzen
`Command(resume={'approved': True})` beziehungsweise `{'approved': False}`. Als Dict statt `bool`, damit später zum Beispiel ein Kommentar dazukommen kann, ohne das Tool umzubauen.

### 3. Ausstehenden Vorschlag erkennen
- Nach `graph.invoke(...)`: `result.get('__interrupt__')`. Ist die Liste nicht leer, ist `interrupts[0].value` der Vorschlag.
- Ohne vorherigen Aufruf (für die Sperre in `chat`, für approve, reject und `pending-approval`): `graph.get_state(config).interrupts`.
- Daraus wird eine kleine Hilfsfunktion `get_pending_proposal(graph, conversation_id) -> dict | None` im Router. Alle vier Stellen fragen dasselbe.

### 4. Antworttext für den Vorschlag kommt vom Server
Bei einem Vorschlag ist die letzte Nachricht eine `AIMessage` mit `tool_calls` und leerem `content`. Den Text für den Benutzer baut der Server aus dem Vorschlag, zum Beispiel *„Ich schlage vor, auf DBTX_Prod einen Incident anzulegen: ‚Job customer_load schlägt fehl' (Severity medium). Bitte freigeben oder ablehnen.“*
- Er ist damit deterministisch und testbar und nennt genau die Werte, die angelegt würden. Ein vom Modell formulierter Text könnte davon abweichen.
- Der Text wird wie eine normale Antwort in `messages` gespeichert.

### 5. Schemas
- `IncidentProposal` in `app/schemas/assistant.py`: `platform_id`, `platform_name`, `title`, `description`, `severity` (als `IncidentSeverity`).
- `ChatResponse` bekommt `pending_approval: IncidentProposal | None = None`. Das Feld ist rückwärtskompatibel, bestehende Clients ignorieren es.
- approve und reject antworten mit `ChatResponse`. Schlägt der Assistent nach der Entscheidung gleich wieder etwas vor, ist `pending_approval` dort gesetzt.
- `GET …/pending-approval` antwortet mit `IncidentProposal | None`.

### 6. Ein Tool-Aufruf pro Modellantwort
`llm.bind_tools(tools, parallel_tool_calls=False)`. Fordert das Modell zwei `create_incident` in einer Antwort an, entstehen zwei Interrupts gleichzeitig. `Command(resume=…)` müsste sie dann einzeln über ihre id bedienen, und die Oberfläche müsste zwei Vorschläge zeigen.
- Mit `parallel_tool_calls=False` kommt höchstens ein Aufruf pro Antwort. Lese-Tools laufen dadurch nacheinander statt parallel. Bei zwei oder drei Aufrufen kostet das wenige Sekunden.
- Das `FakeToolModel` der Tests nimmt `**kwargs` schon an, an den Tests ändert sich dadurch nichts.

### 7. Endpunkte und Reihenfolge der Prüfungen
Neu sind `POST /api/assistant/conversations/{id}/approve`, `.../reject` und `GET .../pending-approval`. Die Prüfungen laufen in dieser Reihenfolge:
1. `CurrentUser`, sonst 403 (unbekannter Benutzer).
2. `get_own_conversation`, sonst 404.
3. Nur bei approve: Rolle `admin` oder `platform_engineer`, sonst 403 „Keine Berechtigung zur Freigabe“.
4. Vorschlag steht aus, sonst 409 „Keine Freigabe ausstehend“.

approve und reject teilen sich eine Funktion `_decide(conversation, user, approved: bool, db, graph)`.
- **Ablehnen darf jeder Besitzer.** Sonst könnte ein `viewer`, dem der Assistent etwas vorgeschlagen hat, seine Unterhaltung nie wieder benutzen. Ablehnen ändert keine Daten.
- Die Sperre in `chat` prüft nur bei vorhandener `conversation_id` und vor dem Speichern der Frage. Antwort: 409 „Freigabe ausstehend“.

### 8. Ein Lauf über die Entscheidung hinweg
- **chat mit Vorschlag:** `AgentRun(status='running', finished_at=None, output={**build_run_output(messages), 'pending_approval': proposal})`. In `tool_calls` steht `create_incident` mit `result: None`, weil es noch keine `ToolMessage` gibt.
- **Entscheidung:** den neuesten Lauf der Unterhaltung mit `status='running'` laden. Nach dem Fortsetzen `output = {**build_run_output(result['messages']), 'approval': {decision, decided_by, decided_at}}`, `status='succeeded'`, `finished_at` setzen. Das ist alles **ein** `commit()` zusammen mit der Antwort in `messages`.
- `build_run_output` braucht keine Änderung. Das Fortsetzen fügt keine `HumanMessage` hinzu, deshalb ist „nach der letzten `HumanMessage`“ weiterhin der ganze Austausch, jetzt mit `ToolMessage` und Endantwort. `usage` zählt beide Modell-Aufrufe.
- **Fehler beim Fortsetzen:** dasselbe Muster wie in `chat`: `rollback()` → den wartenden Lauf erneut laden → `failed` + `output.error` → `commit()` → `raise`. Die `id` des Laufs wird **vor** dem Fortsetzen gemerkt, weil `rollback()` das Objekt ablaufen lässt.
- **Kein wartender Lauf gefunden** (zum Beispiel nach einem früheren Fehler): einen neuen Lauf mit `input = {'decision': 'approved' | 'rejected'}` anlegen. So bleibt „jede Graph-Ausführung hat einen Lauf“ wahr.
- Alternative: zwei Läufe, einen für den Chat und einen für die Entscheidung. Das ist einfacher, aber der Vorgang wäre nur über `conversation_id` zusammenzusetzen. Die Entscheidung fiel auf einen Lauf (Rückfrage an den Entwickler).

### 9. `create_incident` als Service
`incident_service.create_incident(db, platform_id, title, description, severity) -> Incident | None`. Er liefert `None`, wenn es die Plattform nicht gibt, und macht `flush()`, aber kein `commit()`.
- Der Router `POST /api/incidents` übersetzt `None` in 422 und committet selbst.
- Das Tool committet selbst in seiner eigenen Session. So bleibt der Service frei von FastAPI und Transaktionsentscheidungen, wie die Lese-Services.

### 10. System-Prompt
Der Absatz „Du kannst Daten nur lesen …“ wird ersetzt:
- Incidents darfst du nur mit `create_incident` vorschlagen, erst nachdem du die `platform_id` mit `list_platforms` ermittelt hast.
- Ein Vorschlag wird erst nach Freigabe durch einen Menschen ausgeführt. Behaupte nie, etwas angelegt zu haben, bevor das Tool „Incident … angelegt“ meldet.
- Alles andere (ändern, schließen, löschen) kannst du nicht. Sag das dem Benutzer.

### 11. Oberfläche
- `st.session_state.pending` hält den Vorschlag. Er wird gesetzt aus `pending_approval` der Chat-Antwort und beim Öffnen einer Unterhaltung über `GET …/pending-approval`.
- Ist `pending` gesetzt: zwei Knöpfe unter dem Verlauf und `st.chat_input(disabled=True)`.
- Klick: `POST …/approve` oder `…/reject`. Bei 200 die Antwort an den Verlauf anhängen, `pending = data['pending_approval']` und `st.rerun()`. Bei 403 oder 409 die Meldung aus `detail` mit `st.error` anzeigen.

### 12. Tests
- Graphen mit Vorschlag brauchen `InMemorySaver`. Es gibt eine Hilfsfunktion, die `get_graph` mit einem Graphen aus `FakeToolModel` und `InMemorySaver` überschreibt. Die vorbereiteten Antworten des Modells reichen über das Fortsetzen hinweg: erst der Tool-Aufruf, nach der Entscheidung die Endantwort.
- **Bestehende Tests anpassen:** Die Sperre ruft bei vorhandener `conversation_id` `graph.get_state(...)` auf, und das wirft ohne Checkpointer einen Fehler. Die zwei Fehler-Tests aus Schritt 5 mit bestehender Unterhaltung bekommen deshalb einen `InMemorySaver`.
- Fehler beim Fortsetzen: ein Fake-Modell, das zuerst den Tool-Aufruf liefert und beim zweiten Aufruf eine Exception wirft, zusammen mit `failing_client`.

## Risks / Trade-offs

- [Der Code vor `interrupt()` läuft zweimal] → Vor `interrupt()` steht nur Lesen. Ein Test zählt die Incidents nach Vorschlag und Freigabe: genau einer mehr.
- [Incident ist angelegt, aber das Modell scheitert danach an der Endantwort] → Das Tool committet in seiner eigenen Session, bevor das Modell antwortet. Der Lauf ist dann `failed`, der Incident existiert trotzdem. Das ist vertretbar: Die Freigabe war erteilt, und der Incident ist über die API sichtbar. `output.error` erklärt den Lauf.
- [Dauer des Laufs enthält die Wartezeit] → `started_at` bis `finished_at` misst Frage bis Entscheidung, nicht die Rechenzeit. Das ist gewollt, weil der Lauf den ganzen Vorgang beschreibt. Für reine Rechenzeit gibt es `usage`.
- [Vorschlag wartet ewig] → Jeder Besitzer kann ablehnen. Eine Unterhaltung bleibt nie dauerhaft gesperrt.
- [Schlägt der Assistent nach der Entscheidung erneut etwas vor, gehört der neue Vorschlag zum selben Austausch] → Der Lauf bleibt dann `running` mit dem neuen `pending_approval`, und `approval` zeigt nur die letzte Entscheidung. Das ist selten und wird nicht gesondert behandelt.
- [`parallel_tool_calls=False` macht Lese-Fragen etwas langsamer] → Das ist bei zwei oder drei Tools vernachlässigbar. Wenn es stört, gilt es später nur noch, sobald schreibende Tools gebunden sind.

## Migration Plan

Keine Migration. Der Vorschlag liegt im Checkpoint von LangGraph und in `agent_runs.output` (JSONB). Rückweg: den Code zurücksetzen. Vorschläge, die zu dem Zeitpunkt noch ausstehen, bleiben als angehaltene Checkpoints liegen und stören nicht. Eine neue Frage in so einer Unterhaltung würde der alte Code allerdings auf den angehaltenen Zustand setzen. Deshalb vor dem Zurücksetzen ausstehende Vorschläge entscheiden.
