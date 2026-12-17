# Spec Delta

## ADDED Requirements

### Requirement: Vorschlag übersteht einen Neustart
Ein ausstehender Vorschlag SHALL dauerhaft gespeichert sein, sodass er nach einem Neustart des Servers weiter über GET /api/assistant/conversations/{id}/pending-approval abrufbar ist und freigegeben oder abgelehnt werden kann. Zwischen Vorschlag und Entscheidung MUST NOT ein Incident angelegt werden, auch nicht durch den Neustart.

#### Scenario: Freigabe nach Neustart
- **WHEN** der Assistent einen Incident vorschlägt, der Server danach neu startet und ein berechtigter Benutzer den Vorschlag freigibt
- **THEN** liefert pending-approval nach dem Neustart denselben Vorschlag, die Freigabe antwortet mit 200, und es gibt genau einen neuen Incident mit den Werten aus dem Vorschlag

#### Scenario: Ablehnung nach Neustart
- **WHEN** der Assistent einen Incident vorschlägt, der Server danach neu startet und der Besitzer den Vorschlag ablehnt
- **THEN** antwortet die API mit 200, und die Anzahl der Incidents ist unverändert
