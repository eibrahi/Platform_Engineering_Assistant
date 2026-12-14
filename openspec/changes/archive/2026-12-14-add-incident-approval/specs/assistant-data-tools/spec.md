# Spec Delta

## MODIFIED Requirements

### Requirement: Tools ändern nichts
Die Lese-Tools des Assistenten (Plattformen und Incidents auflisten, eine Plattform lesen) MUST NOT Daten anlegen, ändern oder löschen. Das einzige schreibende Tool ist das Anlegen eines Incidents, und es MUST NOT etwas speichern, solange ein Mensch den Vorschlag nicht freigegeben hat (siehe incident-approval). Ein Benutzer kann den Assistenten auf keinem anderen Weg dazu bringen, Daten zu verändern.

#### Scenario: Datenbestand bleibt gleich
- **WHEN** alle Lese-Tools mit beliebigen Argumenten aufgerufen werden
- **THEN** sind Anzahl und Inhalt von Plattformen und Incidents danach unverändert

#### Scenario: Vorschlag ohne Freigabe
- **WHEN** das Modell das Anlegen eines Incidents anfordert und noch niemand entschieden hat
- **THEN** sind Anzahl und Inhalt der Incidents unverändert
