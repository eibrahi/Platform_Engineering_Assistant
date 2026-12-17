# Spec Delta

## ADDED Requirements

### Requirement: Fehler bei der Entscheidung anzeigen
Antwortet die API auf Freigeben oder Ablehnen mit einem Serverfehler (5xx), SHALL die Oberfläche eine verständliche Meldung anzeigen, statt abzubrechen. Danach MUST sie erneut abfragen, ob noch ein Vorschlag aussteht: Steht er weiter aus, bleiben die Knöpfe stehen. Steht keiner mehr aus, verschwinden die Knöpfe, das Eingabefeld wird frei, und die Meldung sagt, dass die Entscheidung ausgeführt wurde, der Assistent aber nicht antworten konnte.

#### Scenario: Fehler, Vorschlag steht weiter aus
- **WHEN** der Benutzer auf "Freigeben" klickt, die API mit 500 antwortet und der Vorschlag danach weiter aussteht
- **THEN** zeigt die Oberfläche eine Fehlermeldung, und die Knöpfe bleiben stehen

#### Scenario: Fehler nach ausgeführter Entscheidung
- **WHEN** der Benutzer auf "Freigeben" klickt, die API mit 500 antwortet und danach kein Vorschlag mehr aussteht
- **THEN** zeigt die Oberfläche die Meldung, dass die Entscheidung ausgeführt wurde, aber der Assistent nicht antworten konnte, die Knöpfe verschwinden, und das Eingabefeld ist frei
