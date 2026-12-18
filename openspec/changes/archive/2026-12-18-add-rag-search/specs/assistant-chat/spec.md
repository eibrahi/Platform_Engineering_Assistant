# Spec Delta

## ADDED Requirements

### Requirement: Quellen in der Antwort
Die Antwort von `POST /api/assistant/chat` SHALL das Feld `sources` enthalten: die Treffer des Such-Tools aus dem **aktuellen** Austausch, in der Reihenfolge ihres ersten Auftretens und ohne doppelte Stücke. Jede Quelle MUST Repo, Pfad, Überschriften, Ähnlichkeit und Link enthalten, aber nicht den Text des Stücks.

#### Scenario: Antwort nach einer Suche
- **WHEN** der Assistent im aktuellen Austausch das Such-Tool aufruft und Treffer bekommt
- **THEN** enthält `sources` diese Treffer mit Repo, Pfad und Link

#### Scenario: Zweimal dasselbe Stück
- **WHEN** der Assistent in einem Austausch zweimal sucht und beide Suchen dasselbe Stück liefern
- **THEN** steht dieses Stück nur einmal in `sources`

#### Scenario: Austausch ohne Suche
- **WHEN** der Assistent im vorigen Austausch gesucht hat und im aktuellen nicht
- **THEN** ist `sources` eine leere Liste
