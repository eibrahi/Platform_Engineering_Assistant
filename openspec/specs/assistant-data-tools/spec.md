# assistant-data-tools Specification

## Purpose
Der Assistent liest über Tools selbst Plattformen und Incidents aus der Datenbank, um Fragen zu den eigenen Daten richtig zu beantworten. Die Tools können nur lesen, nie ändern.

## Requirements

### Requirement: Plattformen auflisten
Der Assistent SHALL über ein Tool alle Plattformen lesen können, nach id aufsteigend, optional gefiltert nach environment (dev, test oder prod). Jede Plattform enthält dieselben Felder wie bei GET /api/platforms.

#### Scenario: Alle Plattformen
- **WHEN** das Tool ohne Filter aufgerufen wird und es die Plattformen DBTX_Prod und DBTX_Dev gibt
- **THEN** liefert es beide Plattformen mit id, name, environment und status, nach id sortiert

#### Scenario: Nur Prod-Plattformen
- **WHEN** das Tool mit environment = prod aufgerufen wird
- **THEN** liefert es nur Plattformen mit environment = prod

### Requirement: Eine Plattform lesen
Der Assistent SHALL über ein Tool eine Plattform anhand ihrer id lesen können. Gibt es die Plattform nicht, MUST das Tool eine verständliche Meldung zurückgeben statt eines Fehlers, damit der Assistent dem Benutzer antworten kann.

#### Scenario: Vorhandene Plattform
- **WHEN** das Tool mit der id von DBTX_Prod aufgerufen wird
- **THEN** liefert es die Plattform DBTX_Prod mit allen Feldern

#### Scenario: Unbekannte Plattform
- **WHEN** das Tool mit einer id aufgerufen wird, die es nicht gibt
- **THEN** liefert es die Meldung "Plattform <id> nicht gefunden"

### Requirement: Incidents auflisten
Der Assistent SHALL über ein Tool Incidents lesen können, die neuesten zuerst, optional gefiltert nach platform_id, status und severity. Jeder Incident enthält dieselben Felder wie bei GET /api/incidents.

#### Scenario: Offene Incidents einer Plattform
- **WHEN** das Tool mit platform_id von DBTX_Prod und status = open aufgerufen wird
- **THEN** liefert es nur offene Incidents von DBTX_Prod, die neuesten zuerst

#### Scenario: Keine Treffer
- **WHEN** das Tool mit Filtern aufgerufen wird, zu denen es keine Incidents gibt
- **THEN** liefert es eine leere Liste

### Requirement: Begrenzte Ergebnisgröße
Das Tool zum Auflisten von Incidents MUST höchstens 50 Incidents zurückgeben, damit eine Antwort nicht unnötig viele Token kostet.

#### Scenario: Mehr als 50 Incidents
- **WHEN** es zu den Filtern 60 Incidents gibt
- **THEN** liefert das Tool die 50 neuesten

### Requirement: Tools ändern nichts
Die Lese-Tools des Assistenten (Plattformen und Incidents auflisten, eine Plattform lesen, in der Wissensbasis suchen) MUST NOT Daten anlegen, ändern oder löschen. Das einzige schreibende Tool ist das Anlegen eines Incidents, und es MUST NOT etwas speichern, solange ein Mensch den Vorschlag nicht freigegeben hat (siehe incident-approval). Ein Benutzer kann den Assistenten auf keinem anderen Weg dazu bringen, Daten zu verändern.

#### Scenario: Datenbestand bleibt gleich
- **WHEN** alle Lese-Tools mit beliebigen Argumenten aufgerufen werden
- **THEN** sind Anzahl und Inhalt von Plattformen und Incidents danach unverändert

#### Scenario: Suche ändert die Wissensbasis nicht
- **WHEN** das Such-Tool aufgerufen wird
- **THEN** sind Anzahl und Inhalt von Dokumenten und Stücken danach unverändert

#### Scenario: Vorschlag ohne Freigabe
- **WHEN** das Modell das Anlegen eines Incidents anfordert und noch niemand entschieden hat
- **THEN** sind Anzahl und Inhalt der Incidents unverändert

### Requirement: Assistent nutzt Tools selbstständig
Der Assistent SHALL bei Fragen zu Plattformen und Incidents selbst entscheiden, welche Tools er aufruft, auch mehrere nacheinander, und erst mit den Ergebnissen antworten. Er MUST NOT Plattformen oder Incidents erfinden, die die Tools nicht geliefert haben.

#### Scenario: Frage nach Plattformen
- **WHEN** ein Benutzer fragt "Welche Plattformen gibt es?" und das Modell das Tool zum Auflisten anfordert
- **THEN** wird das Tool ausgeführt, sein Ergebnis an das Modell zurückgegeben, und die Antwort des Modells danach geht an den Benutzer

#### Scenario: Zwei Tools nacheinander
- **WHEN** das Modell erst die Plattformen auflistet und danach die Incidents einer gefundenen Plattform anfordert
- **THEN** werden beide Tools nacheinander ausgeführt, bevor die Antwort an den Benutzer geht

### Requirement: Zwischenschritte nicht im lesbaren Verlauf
Das System SHALL Tool-Aufrufe und Tool-Ergebnisse nicht in den lesbaren Verlauf (messages) schreiben. Dort stehen pro Austausch weiterhin nur die Frage des Benutzers und die endgültige Antwort des Assistenten.

#### Scenario: Austausch mit Tool-Aufruf
- **WHEN** der Assistent für eine Antwort ein Tool aufruft
- **THEN** enthält der Verlauf der Unterhaltung danach genau eine neue Nachricht mit role = user und eine mit role = assistant

### Requirement: Nachfragen bei mehrdeutigem Plattformnamen
Nennt ein Benutzer eine Plattform mit einem Namen, der zu keiner Plattform genau passt, aber zu mehreren teilweise, SHALL der Assistent nachfragen, welche gemeint ist, statt eine auszuwählen. Er MUST NOT in diesem Fall einen Incident vorschlagen. Passt genau eine Plattform, SHALL er in seiner Antwort ihren genauen Namen nennen.

#### Scenario: Zwei mögliche Plattformen
- **WHEN** es die Plattformen DBTX_Production und DBTX_Production_EU gibt und ein Benutzer schreibt "Leg für DBTX_Prod einen Incident an: Test"
- **THEN** antwortet der Assistent mit einer Rückfrage, die beide Namen nennt, pending_approval ist null, und es wurde kein Incident angelegt

#### Scenario: Genau eine passende Plattform
- **WHEN** es nur die Prod-Plattform DBTX_Production gibt und ein Benutzer fragt "Welche Incidents sind bei DBTX_Prod offen?"
- **THEN** nennt die Antwort den Namen DBTX_Production
