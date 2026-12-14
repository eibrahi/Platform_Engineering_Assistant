# Spec Delta

## ADDED Requirements

### Requirement: Vorschläge freigeben oder ablehnen
Steht in der aktuellen Unterhaltung ein Vorschlag aus, SHALL die Oberfläche unter dem Chat die Knöpfe "Freigeben" und "Ablehnen" zeigen. Ein Klick MUST die Entscheidung an die API senden, die Antwort des Assistenten im Chat anzeigen und die Knöpfe entfernen. Das Eingabefeld MUST gesperrt sein, solange ein Vorschlag aussteht.

#### Scenario: Vorschlag freigeben
- **WHEN** der Assistent einen Incident vorschlägt und der Benutzer auf "Freigeben" klickt
- **THEN** erscheint die Antwort des Assistenten im Chat, und die Knöpfe verschwinden

#### Scenario: Vorschlag ablehnen
- **WHEN** der Benutzer auf "Ablehnen" klickt
- **THEN** erscheint die Antwort des Assistenten im Chat, und die Knöpfe verschwinden

#### Scenario: Unterhaltung mit ausstehendem Vorschlag öffnen
- **WHEN** ein Benutzer in der Seitenleiste eine Unterhaltung öffnet, in der ein Vorschlag aussteht
- **THEN** erscheinen der Verlauf und darunter die Knöpfe "Freigeben" und "Ablehnen"

#### Scenario: Freigabe verweigert
- **WHEN** die API die Freigabe mit 403 ablehnt
- **THEN** zeigt die Oberfläche die Meldung der API, und die Knöpfe bleiben stehen
