# Spec Delta

## MODIFIED Requirements

### Requirement: Fehler bei der Entscheidung protokollieren
Bricht die Fortsetzung nach einer Entscheidung mit einem Fehler ab, SHALL das System den wartenden Lauf mit status = failed, finished_at und output.error (type, message) abschließen und mit 500 antworten. output MUST außerdem approval (decision, decided_by, decided_at) und alle Tool-Aufrufe dieses Austauschs enthalten, die vor dem Fehler schon ein Ergebnis hatten, jeweils mit name, args und result. messages MUST unverändert bleiben. Eine spätere Entscheidung für denselben, weiter ausstehenden Vorschlag MUST einen neuen Lauf anlegen.

#### Scenario: Fehler nach der Freigabe
- **WHEN** das Modell nach einer Freigabe beim Aufruf einen Fehler auslöst
- **THEN** antwortet die API mit 500, der Lauf des Austauschs hat status = failed und output.error, und messages enthält keine neue Zeile

#### Scenario: Incident angelegt, Antwort fehlgeschlagen
- **WHEN** ein berechtigter Benutzer einen Vorschlag freigibt, der Incident angelegt wird und erst danach das Modell einen Fehler auslöst
- **THEN** hat der Lauf status = failed, output.approval.decision = approved, und output.tool_calls enthält create_incident mit dem Ergebnis "Incident <id> angelegt: <title>"
