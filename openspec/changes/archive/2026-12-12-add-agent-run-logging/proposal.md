# Proposal

## Why

Seit Schritt 4 ruft der Assistent selbst Tools auf. Bisher sieht aber niemand, *welche* Tools er bei einer Antwort benutzt hat, mit welchen Argumenten und was sie geliefert haben. Fehler (OpenAI nicht erreichbar, endlose Tool-Schleife) verschwinden spurlos: Der Endpunkt antwortet mit 500, gespeichert wird nichts. Ein Protokoll macht nachprüfbar, ob eine Antwort auf echten Daten beruht, und ist die Grundlage für die Databricks-Analyse (Phase 5) und die Freigaben (Schritt 6), bei denen man nachvollziehen muss, was der Assistent getan hat.

## What Changes

- Jeder Chat-Austausch erzeugt genau einen Eintrag in der vorhandenen Tabelle `agent_runs`: Frage, Antwort, alle Tool-Aufrufe mit Name, Argumenten und Ergebnis, Token-Verbrauch, Status und Dauer.
- **Auch fehlgeschlagene Läufe** werden protokolliert (`status = failed` mit Fehlermeldung). Der Endpunkt antwortet weiterhin mit 500, und im lesbaren Verlauf (`messages`) wird wie bisher nichts gespeichert.
- `agent_runs` bekommt die Spalten `user_id` und `conversation_id` (Migration), damit ein Lauf einem Benutzer und einer Unterhaltung (= `thread_id` des Checkpointers) zugeordnet werden kann.
- Neue Endpunkte `GET /api/agent-runs` (Liste, neueste zuerst, Filter nach Unterhaltung und Status) und `GET /api/agent-runs/{id}`. Jeder Benutzer sieht seine eigenen Läufe, Benutzer mit `role = admin` sehen alle.
- `get_current_user` (Header `X-User-Id`) zieht aus dem Assistant-Router nach `app/routers/common.py`, weil ihn jetzt zwei Router brauchen. Das Verhalten bleibt gleich.

## Capabilities

### New Capabilities
- `agent-runs`: Protokoll der Assistant-Läufe in `agent_runs` (was gespeichert wird, auch bei Fehlern) und die Lese-API unter `/api/agent-runs` mit Zugriffsregeln.

### Modified Capabilities
- `assistant-chat`: Die Anforderung „Lesbaren Verlauf speichern“ sagt heute, dass bei einem Fehler des Modells *nichts* gespeichert wird. Künftig bleibt `messages` leer, aber der fehlgeschlagene Lauf steht in `agent_runs`.

## Impact

- **Datenbank:** Migration für `agent_runs.user_id` und `agent_runs.conversation_id` (beide nullable, mit Fremdschlüssel und Index). Die Tabelle wird bisher nicht benutzt, es gibt keine Daten zu übernehmen.
- **Neuer Code:** `app/services/agent_runs.py` (Lauf aus den Graph-Nachrichten zusammenbauen, abfragen), `app/schemas/agent_run.py`, `app/routers/agent_runs.py`.
- **Geänderter Code:** `app/routers/assistant.py` (Lauf protokollieren, Fehler abfangen und erneut auslösen), `app/routers/common.py` (`get_current_user`), `app/main.py` (Router einbinden), `app/models.py` (neue Spalten und Beziehungen).
- **Tests:** neue Tests für Protokoll, Fehlerfall und API. Der Fehlerfall wird mit einem Fake-Modell getestet, das eine Exception wirft.
- **Speicher:** Tool-Ergebnisse können groß sein (bis 50 Incidents pro Aufruf). Das ist für die aktuelle Datenmenge in Ordnung. Aufräumen alter Läufe ist nicht Teil dieser Änderung.
- **Keine** neuen Pakete.
