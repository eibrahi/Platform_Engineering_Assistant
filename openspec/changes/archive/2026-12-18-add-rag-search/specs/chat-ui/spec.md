# Spec Delta

## ADDED Requirements

### Requirement: Quellen anzeigen
Enthält eine Antwort des Assistenten Quellen, SHALL die Oberfläche unter dieser Antwort eine aufklappbare Liste "Quellen" zeigen. Jede Zeile nennt Repo, Pfad und Überschriften als Link auf die Datei und die Ähnlichkeit. Die Quellen MUST bei jedem Neuaufbau der Seite bei ihrer Antwort bleiben. Antworten ohne Quellen zeigen keine Liste. Beim Öffnen einer Unterhaltung aus der Seitenleiste werden keine Quellen gezeigt, denn der Verlauf enthält sie nicht.

#### Scenario: Antwort mit Quellen
- **WHEN** die API eine Antwort mit zwei Quellen liefert
- **THEN** zeigt die Oberfläche unter der Antwort die Liste "Quellen" mit zwei Einträgen samt Link

#### Scenario: Quellen bleiben bei der Antwort
- **WHEN** nach einer Antwort mit Quellen eine weitere Frage ohne Quellen gestellt wird
- **THEN** steht die Liste weiterhin unter der ersten Antwort, und unter der zweiten steht keine

#### Scenario: Antwort ohne Quellen
- **WHEN** die API eine Antwort mit leerer Liste `sources` liefert
- **THEN** zeigt die Oberfläche keine Liste "Quellen"
