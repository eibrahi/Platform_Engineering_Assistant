# agent-runs Specification

## Purpose
Jeder Lauf des Assistenten wird in agent_runs protokolliert, damit nachprüfbar ist, welche Tools er mit welchen Daten benutzt hat und warum ein Lauf fehlschlug. Die Protokolle sind über /api/agent-runs lesbar.

## Requirements

### Requirement: Lauf pro Chat-Austausch protokollieren
Das System SHALL für jeden Aufruf von POST /api/assistant/chat genau einen Lauf in agent_runs speichern, mit agent_type = assistant, dem Benutzer, der Unterhaltung, der Frage als input, started_at und finished_at. Endet der Austausch mit einem Vorschlag, der auf Freigabe wartet, MUST der Lauf status = running, finished_at = null und den Vorschlag in output.pending_approval haben.

#### Scenario: Erfolgreicher Austausch
- **WHEN** ein Benutzer in einer Unterhaltung eine Frage stellt und der Assistent antwortet
- **THEN** gibt es genau einen neuen Lauf mit agent_type = assistant, status = succeeded, der user_id des Benutzers, der conversation_id der Unterhaltung, input.message = Frage, output.answer = Antwort und finished_at nach started_at

#### Scenario: Mehrere Fragen
- **WHEN** ein Benutzer in derselben Unterhaltung zwei Fragen stellt
- **THEN** gibt es zwei Läufe mit derselben conversation_id

#### Scenario: Austausch endet mit Vorschlag
- **WHEN** der Assistent einen Incident vorschlägt
- **THEN** gibt es genau einen neuen Lauf mit status = running, finished_at = null und output.pending_approval mit den Werten des Vorschlags

### Requirement: Tool-Aufrufe protokollieren
Das System SHALL im output eines erfolgreichen Laufs alle Tool-Aufrufe dieses Austauschs in der Reihenfolge ihrer Ausführung speichern, jeweils mit Name, Argumenten und dem Ergebnis, das das Modell bekommen hat. Tool-Aufrufe früherer Austausche derselben Unterhaltung MUST NOT erneut erscheinen.

#### Scenario: Zwei Tools nacheinander
- **WHEN** der Assistent für eine Antwort erst list_platforms und dann list_incidents aufruft
- **THEN** enthält output.tool_calls zwei Einträge in dieser Reihenfolge, jeweils mit name, args und result, und result von list_platforms enthält die gelieferten Plattformen

#### Scenario: Antwort ohne Tool
- **WHEN** der Assistent ohne Tool-Aufruf antwortet
- **THEN** ist output.tool_calls eine leere Liste

#### Scenario: Folgefrage in derselben Unterhaltung
- **WHEN** in Frage 1 ein Tool aufgerufen wurde und Frage 2 derselben Unterhaltung ohne Tool beantwortet wird
- **THEN** ist output.tool_calls im Lauf von Frage 2 leer

### Requirement: Token-Verbrauch protokollieren
Das System SHALL im output eines erfolgreichen Laufs die Summe der Eingabe- und Ausgabe-Token aller Modell-Aufrufe dieses Austauschs speichern, soweit das Modell sie meldet.

#### Scenario: Zwei Modell-Aufrufe
- **WHEN** ein Austausch aus zwei Modell-Aufrufen besteht, die 100 und 150 Eingabe-Token sowie 20 und 30 Ausgabe-Token melden
- **THEN** enthält output.usage input_tokens = 250 und output_tokens = 50

### Requirement: Fehlgeschlagene Läufe protokollieren
Das System SHALL einen Lauf auch dann speichern, wenn der Graph mit einem Fehler abbricht, mit status = failed und der Fehlerart und Fehlermeldung in output.error. Die Antwort des Endpunkts bleibt ein Fehler (500).

#### Scenario: Modell wirft einen Fehler
- **WHEN** das Modell beim Aufruf einen Fehler auslöst
- **THEN** antwortet die API mit 500, und es gibt einen neuen Lauf mit status = failed, finished_at gesetzt und output.error mit type und message

#### Scenario: Fehler in neuer Unterhaltung
- **WHEN** die erste Frage einer neuen Unterhaltung fehlschlägt
- **THEN** wird keine Unterhaltung angelegt, und der fehlgeschlagene Lauf hat conversation_id = null und die user_id des Benutzers

### Requirement: Läufe auflisten
Das System SHALL über GET /api/agent-runs die Läufe auflisten, die neuesten zuerst, optional gefiltert nach conversation_id und status (running, succeeded, failed). Jeder Lauf enthält id, agent_type, user_id, conversation_id, platform_id, status, input, output, started_at und finished_at.

#### Scenario: Filter nach Unterhaltung
- **WHEN** ein Benutzer GET /api/agent-runs?conversation_id=<id> für seine Unterhaltung mit zwei Läufen aufruft
- **THEN** antwortet die API mit 200 und genau diesen zwei Läufen, der neueste zuerst

#### Scenario: Filter nach Status
- **WHEN** ein Benutzer GET /api/agent-runs?status=failed aufruft
- **THEN** enthält die Liste nur Läufe mit status = failed

#### Scenario: Ungültiger Status
- **WHEN** ein Client status = done sendet
- **THEN** antwortet die API mit 422

### Requirement: Einen Lauf lesen
Das System SHALL über GET /api/agent-runs/{id} einen einzelnen Lauf mit allen Feldern liefern. Unbekannte oder nicht sichtbare Läufe MUST mit 404 und der Meldung "Lauf nicht gefunden" beantwortet werden.

#### Scenario: Eigener Lauf
- **WHEN** ein Benutzer die id eines eigenen Laufs abfragt
- **THEN** antwortet die API mit 200 und dem Lauf

#### Scenario: Unbekannter Lauf
- **WHEN** ein Benutzer eine id abfragt, die es nicht gibt
- **THEN** antwortet die API mit 404 und der Meldung "Lauf nicht gefunden"

### Requirement: Zugriff auf Läufe
Das System SHALL die Endpunkte unter /api/agent-runs nur Benutzern mit gültigem Header X-User-Id öffnen. Ein Benutzer MUST nur seine eigenen Läufe sehen. Ein Benutzer mit role = admin sieht alle Läufe. Fremde Läufe MUST wie nicht vorhandene behandelt werden.

#### Scenario: Fremde Läufe in der Liste
- **WHEN** Benutzer 1 und Benutzer 2 je einen Lauf haben und Benutzer 2 GET /api/agent-runs aufruft
- **THEN** enthält die Liste nur den Lauf von Benutzer 2

#### Scenario: Fremder Lauf direkt abgefragt
- **WHEN** Benutzer 2 die id eines Laufs von Benutzer 1 abfragt
- **THEN** antwortet die API mit 404 und der Meldung "Lauf nicht gefunden"

#### Scenario: Admin sieht alle
- **WHEN** ein Benutzer mit role = admin GET /api/agent-runs aufruft
- **THEN** enthält die Liste die Läufe aller Benutzer

#### Scenario: Unbekannter Benutzer
- **WHEN** ein Client X-User-Id = 999 sendet und es diesen Benutzer nicht gibt
- **THEN** antwortet die API mit 403

### Requirement: Fehlermeldungen nur für Admins
Das System SHALL die Fehlermeldung eines fehlgeschlagenen Laufs vollständig in agent_runs speichern. Über /api/agent-runs MUST ein Benutzer ohne role = admin statt output.error.message den Text "Interner Fehler" erhalten. output.error.type bleibt sichtbar. Ein Admin erhält die vollständige Meldung.

#### Scenario: Eigener fehlgeschlagener Lauf als normaler Benutzer
- **WHEN** ein Benutzer ohne role = admin einen eigenen Lauf mit status = failed über die Liste oder direkt abfragt
- **THEN** enthält output.error.message "Interner Fehler" und output.error.type die Fehlerart, und in agent_runs steht weiter die vollständige Meldung

#### Scenario: Fehlgeschlagener Lauf als Admin
- **WHEN** ein Benutzer mit role = admin einen Lauf mit status = failed abfragt
- **THEN** enthält output.error.message die vollständige gespeicherte Meldung

### Requirement: Entscheidung schließt den Lauf ab
Eine Freigabe oder Ablehnung SHALL den wartenden Lauf derselben Unterhaltung abschließen, statt einen neuen anzulegen: status = succeeded, finished_at gesetzt, output mit answer, allen Tool-Aufrufen des Austauschs samt Ergebnis, usage und approval (decision = approved oder rejected, decided_by, decided_at). output.pending_approval MUST danach fehlen.

#### Scenario: Freigabe im Protokoll
- **WHEN** ein berechtigter Benutzer einen Vorschlag freigibt
- **THEN** hat der Lauf des Austauschs status = succeeded, output.approval.decision = approved, output.approval.decided_by = id des Benutzers, und output.tool_calls enthält create_incident mit dem Ergebnis des Anlegens

#### Scenario: Ablehnung im Protokoll
- **WHEN** der Besitzer einen Vorschlag ablehnt
- **THEN** hat der Lauf des Austauschs status = succeeded und output.approval.decision = rejected

### Requirement: Fehler bei der Entscheidung protokollieren
Bricht die Fortsetzung nach einer Entscheidung mit einem Fehler ab, SHALL das System den wartenden Lauf mit status = failed, finished_at und output.error (type, message) abschließen und mit 500 antworten. output MUST außerdem approval (decision, decided_by, decided_at) und alle Tool-Aufrufe dieses Austauschs enthalten, die vor dem Fehler schon ein Ergebnis hatten, jeweils mit name, args und result. messages MUST unverändert bleiben. Eine spätere Entscheidung für denselben, weiter ausstehenden Vorschlag MUST einen neuen Lauf anlegen.

#### Scenario: Fehler nach der Freigabe
- **WHEN** das Modell nach einer Freigabe beim Aufruf einen Fehler auslöst
- **THEN** antwortet die API mit 500, der Lauf des Austauschs hat status = failed und output.error, und messages enthält keine neue Zeile

#### Scenario: Incident angelegt, Antwort fehlgeschlagen
- **WHEN** ein berechtigter Benutzer einen Vorschlag freigibt, der Incident angelegt wird und erst danach das Modell einen Fehler auslöst
- **THEN** hat der Lauf status = failed, output.approval.decision = approved, und output.tool_calls enthält create_incident mit dem Ergebnis "Incident <id> angelegt: <title>"
