# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: Entscheidung schließt den Lauf ab
Eine Freigabe oder Ablehnung SHALL den wartenden Lauf derselben Unterhaltung abschließen, statt einen neuen anzulegen: status = succeeded, finished_at gesetzt, output mit answer, allen Tool-Aufrufen des Austauschs samt Ergebnis, usage und approval (decision = approved oder rejected, decided_by, decided_at). output.pending_approval MUST danach fehlen.

#### Scenario: Freigabe im Protokoll
- **WHEN** ein berechtigter Benutzer einen Vorschlag freigibt
- **THEN** hat der Lauf des Austauschs status = succeeded, output.approval.decision = approved, output.approval.decided_by = id des Benutzers, und output.tool_calls enthält create_incident mit dem Ergebnis des Anlegens

#### Scenario: Ablehnung im Protokoll
- **WHEN** der Besitzer einen Vorschlag ablehnt
- **THEN** hat der Lauf des Austauschs status = succeeded und output.approval.decision = rejected

### Requirement: Fehler bei der Entscheidung protokollieren
Bricht die Fortsetzung nach einer Entscheidung mit einem Fehler ab, SHALL das System den wartenden Lauf mit status = failed, finished_at und output.error (type, message) abschließen und mit 500 antworten. messages MUST unverändert bleiben. Eine spätere Entscheidung für denselben, weiter ausstehenden Vorschlag MUST einen neuen Lauf anlegen.

#### Scenario: Fehler nach der Freigabe
- **WHEN** das Modell nach einer Freigabe beim Aufruf einen Fehler auslöst
- **THEN** antwortet die API mit 500, der Lauf des Austauschs hat status = failed und output.error, und messages enthält keine neue Zeile
