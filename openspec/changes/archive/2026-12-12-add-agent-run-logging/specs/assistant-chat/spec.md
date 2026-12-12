# Spec Delta

## MODIFIED Requirements

### Requirement: Lesbaren Verlauf speichern
Das System SHALL Frage und Antwort als zwei Zeilen in messages speichern (role = user und role = assistant). Schlägt der Aufruf des Modells fehl, MUST in messages nichts gespeichert und keine neue Unterhaltung angelegt werden. Der fehlgeschlagene Lauf wird nur im Protokoll (agent_runs) festgehalten.

#### Scenario: Erfolgreicher Austausch
- **WHEN** der Assistent eine Frage beantwortet
- **THEN** enthält messages für diese Unterhaltung genau eine neue Zeile mit role = user und eine mit role = assistant

#### Scenario: Fehlgeschlagener Austausch
- **WHEN** der Aufruf des Modells in einer bestehenden Unterhaltung fehlschlägt
- **THEN** antwortet die API mit 500, und messages enthält für diese Unterhaltung keine neue Zeile
