# Design

## Context

- Die Datenbank-Abfragen stecken heute direkt in den Routern (`app/routers/platforms.py`, `app/routers/incidents.py`). Tools können Router-Funktionen nicht sinnvoll aufrufen, weil diese an FastAPI hängen (Dependencies, `HTTPException`).
- Der Graph (`app/assistant/graph.py`) hat einen einzigen Node `assistant`: START → assistant → END. Er ruft `get_chat_model()` direkt auf, daher ist er ohne OpenAI nicht testbar.
- Der Graph wird einmal im Lifespan gebaut (`app.state.graph`) und von allen Requests geteilt. Er hat keinen Zugriff auf die Request-Session.
- Tests laufen gegen `pea_test`. Jeder Test läuft in einer Transaktion, die am Ende zurückgerollt wird (`db_session`-Fixture). Was der Test anlegt, ist also nur über genau diese Session sichtbar.

## Goals / Non-Goals

**Goals:**
- Ein Ort für die Abfragen (Services), den REST-API und Tools gemeinsam nutzen.
- Die übliche LangGraph-Tool-Schleife, mit Bausteinen aus `langgraph.prebuilt`.
- Graph und Tools lassen sich mit Fake-Modell und Test-Session testen.

**Non-Goals:**
- Schreibende Tools (`create_incident`): Die kommen mit Freigabe in `add-incident-approval`.
- Protokoll der Tool-Aufrufe in `agent_runs`: Das kommt in `add-agent-run-logging`.
- Tool-Aufrufe in der Streamlit-Oberfläche anzeigen.
- Umfassende Graph-Tests: Die kommen in `add-assistant-graph-tests`. Hier gibt es nur die Tests, die diese Specs verlangen.

## Decisions

### 1. Service-Schicht als einfache Funktionen
`app/services/platforms.py` und `app/services/incidents.py` enthalten Funktionen, die eine `Session` und die Filter bekommen und ORM-Objekte zurückgeben, zum Beispiel `list_platforms(db, environment=None)`, `get_platform(db, platform_id)` (liefert `None`, wenn es die Plattform nicht gibt) und `list_incidents(db, platform_id=None, status=None, severity=None, limit=None)`.
- Die Services kennen **kein** FastAPI. Aus `None` wird ein 404 erst im Router (über das vorhandene `get_or_404` oder eine kleine Prüfung). Im Tool wird daraus eine Meldung.
- Nur die Lese-Abfragen ziehen um. Anlegen, Ändern und Löschen bleiben vorerst in den Routern, weil sie niemand sonst braucht.
- Alternative: Klassen (Repository-Pattern). Das ist für drei Funktionen zu viel Aufwand.

### 2. Tools mit `@tool`, gebaut in einer Fabrikfunktion
`app/assistant/tools.py` enthält `build_tools(session_factory) -> list`. Darin stehen drei mit `@tool` dekorierte Funktionen (`list_platforms`, `get_platform`, `list_incidents`). Sie holen sich ihre Session über `with session_factory() as db:`.
- Der **Docstring** und die **Typ-Hinweise** jedes Tools sind das, was das Modell sieht. Sie müssen deshalb sorgfältig auf Deutsch beschreiben, wann das Tool zu benutzen ist. `Literal`-Typen für environment, status und severity zeigen dem Modell die erlaubten Werte.
- Rückgabe: Listen und Objekte über die vorhandenen Pydantic-Schemas (`PlatformRead`, `IncidentRead`) mit `model_dump(mode='json')`. So sieht das Modell dieselben Felder wie die REST-API, und Datumswerte werden serialisierbar.
- Das Limit von 50 Incidents setzt das Tool und gibt es an den Service weiter. Die REST-API bleibt ohne Limit.
- **Warum eine Fabrik (Closure) und keine globale Session?** Der Graph wird einmal gebaut, Sessions gibt es aber pro Aufruf. In Produktion ist `session_factory` gleich `SessionLocal`. Im Test ist es `lambda: nullcontext(db_session)`. Dann sehen die Tools die Testdaten, und `with` schließt die Test-Session nicht.
- Alternative: Session über LangGraph-Kontext (`context_schema`/Runtime) pro Aufruf übergeben. Das ist sauberer, wenn später der Benutzer pro Request gebraucht wird, aber für den Einstieg mehr Magie. Wir merken es uns für später vor.
- Alternative: Session im `config` über `configurable` übergeben. Das scheidet aus, weil die Config mit dem Checkpointer zusammenspielt und keine nicht serialisierbaren Objekte enthalten sollte.

### 3. Tool-Schleife mit `ToolNode` und `tools_condition`
```
START → assistant ──(tool_calls?)──▶ tools ──▶ assistant
                 └──(sonst)────────▶ END
```
- Im Node `assistant` wird das Modell mit `model.bind_tools(tools)` aufgerufen.
- `ToolNode(tools)` führt die angeforderten Tools aus und hängt `ToolMessage`s an den State an.
- `tools_condition` entscheidet: Hat die letzte AIMessage `tool_calls`, geht es zu `tools`, sonst zu END.
- Der Checkpointer speichert die ToolMessages mit. Der Assistent kennt in Folgefragen also auch frühere Tool-Ergebnisse.
- Der Chat-Endpunkt bleibt unverändert. `result['messages'][-1]` ist auch mit Tools die endgültige Antwort, und in `messages` landen weiter nur Frage und Antwort.
- Alternative: `create_react_agent` (fertiger Agent). Das wäre weniger Code, aber du würdest die Schleife nicht selbst bauen und verstehen.

### 4. `build_graph` bekommt Modell und Session-Fabrik als Parameter
`build_graph(checkpointer=None, model=None, session_factory=SessionLocal)`. Ist `model` gleich `None`, wird `get_chat_model()` benutzt, und zwar wie bisher erst beim ersten Aufruf und nicht schon beim Import.
- Tests übergeben ein Fake-Modell. `GenericFakeChatModel` aus `langchain_core` hat kein `bind_tools`, deshalb gibt es in den Tests eine kleine Unterklasse, deren `bind_tools` sich selbst zurückgibt. Sie liefert vorbereitete AIMessages mit `tool_calls`.
- Für den Endpunkt-Test (Verlauf ohne Zwischenschritte) wird die Dependency `get_graph` überschrieben, mit einem Graphen aus Fake-Modell und Test-Session.

### 5. System-Prompt
Ergänzung: Für Fragen zu Plattformen und Incidents immer die Tools benutzen. Nichts erfinden, was die Tools nicht liefern. Wenn nichts gefunden wird, das sagen. Der Assistent kann Daten nur lesen, nicht ändern.

## Risks / Trade-offs

- [Das Modell ruft Tools endlos hintereinander auf] → LangGraph bricht nach dem Standard-`recursion_limit` (25 Schritte) mit `GraphRecursionError` ab. Der Endpunkt antwortet dann mit 500, gespeichert wird nichts (wie bei jedem Modellfehler). Das reicht vorerst. Eine eigene Fehlermeldung kommt später, falls es auftritt.
- [Mehr Token und Kosten pro Frage] → Incidents auf 50 begrenzt. Plattformen sind wenige.
- [Das Modell erfindet trotzdem Daten] → Das lässt sich nicht hart verhindern, nur über den System-Prompt reduzieren. In Phase 3 Schritt 5 macht das Protokoll in `agent_runs` nachprüfbar, was die Tools wirklich geliefert haben.
- [Tools lesen mit eigener Session, nicht mit der des Requests] → Sie sehen nur festgeschriebene Daten. Das ist für reine Lese-Tools richtig. Die gerade erst angelegte, noch nicht festgeschriebene Unterhaltung brauchen sie nicht.
- [Alte Checkpoints ohne Tools] → Bestehende Unterhaltungen laufen weiter. Der State enthält dann einfach noch keine ToolMessages. Eine Migration ist nicht nötig.
