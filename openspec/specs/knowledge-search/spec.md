# knowledge-search Specification

## Purpose

Der Assistent und die Benutzer finden in der eingelesenen Wissensbasis die Textstellen, die zu einer Frage passen, auch wenn sie andere Wörter benutzen. Jeder Treffer nennt seine Quelle, damit eine Antwort nachprüfbar ist.

## Requirements

### Requirement: Nach Bedeutung suchen
Das System SHALL zu einer Frage die Stücke der Wissensbasis liefern, deren Embedding dem Embedding der Frage am ähnlichsten ist, sortiert nach Ähnlichkeit absteigend. Ähnlichkeit ist 1 minus Kosinus-Abstand. Für eine Suche MUST genau ein Embedding berechnet werden, das der Frage.

#### Scenario: Passendes Stück zuerst
- **WHEN** die Wissensbasis mehrere Stücke enthält und nach dem genauen Text eines dieser Stücke gesucht wird
- **THEN** steht dieses Stück an erster Stelle, mit einer Ähnlichkeit von 1

#### Scenario: Ein Embedding pro Suche
- **WHEN** eine Suche ausgeführt wird
- **THEN** wird genau ein Embedding berechnet

#### Scenario: Leere Wissensbasis
- **WHEN** gesucht wird und keine Stücke gespeichert sind
- **THEN** ist das Ergebnis eine leere Liste und kein Fehler

### Requirement: Treffer mit Quelle
Jeder Treffer SHALL den Text des Stücks, die Ähnlichkeit und seine Quelle enthalten: id des Dokuments, Repo (`source`), Pfad, Dokumenttyp, Commit (`version`), Position des Stücks und die Überschriften bzw. den Terraform-Block. Hat das Dokument einen Commit, MUST der Treffer einen Link auf die Datei in genau diesem Commit bei GitHub enthalten, sonst keinen Link. Das Embedding MUST NOT im Treffer stehen.

#### Scenario: Link auf den Commit
- **WHEN** ein Treffer aus `databricks/bundle-examples`, Pfad `README.md`, Commit `abc123` stammt
- **THEN** lautet sein Link `https://github.com/databricks/bundle-examples/blob/abc123/README.md`

#### Scenario: Ohne Commit kein Link
- **WHEN** das Dokument eines Treffers keinen Commit hat
- **THEN** ist der Link leer

### Requirement: Anzahl und Filter
Die Suche SHALL standardmäßig 5 Treffer liefern, auf Wunsch 1 bis 20. Sie SHALL sich optional auf ein Repo (`source`) und auf einen Dokumenttyp (`document_type`) beschränken lassen.

#### Scenario: Begrenzte Anzahl
- **WHEN** die Wissensbasis 8 Stücke enthält und ohne Angabe der Anzahl gesucht wird
- **THEN** kommen genau 5 Treffer zurück

#### Scenario: Filter auf ein Repo
- **WHEN** mit `source` = `databricks/bundle-examples` gesucht wird
- **THEN** stammen alle Treffer aus diesem Repo, auch wenn Stücke aus anderen Repos ähnlicher wären

### Requirement: Such-Endpunkt
Das System SHALL unter `POST /api/rag/search` eine Suche mit Frage (1 bis 1000 Zeichen), Anzahl und Filtern annehmen und die Treffer zurückgeben. Der Endpunkt MUST den Benutzer wie die übrigen Endpunkte über `X-User-Id` erkennen. Ungültige Eingaben MUST mit 422 abgewiesen werden. Ist kein Embedding-Modell konfiguriert, MUST er mit 503 und einer Meldung antworten, die `OPENAI_API_KEY` nennt.

#### Scenario: Suche über die API
- **WHEN** ein aktiver Benutzer `POST /api/rag/search` mit einer Frage aufruft
- **THEN** antwortet das System mit 200 und einer Liste von Treffern mit Quelle

#### Scenario: Unbekannter Benutzer
- **WHEN** der Header `X-User-Id` einen unbekannten Benutzer nennt
- **THEN** antwortet das System mit 403

#### Scenario: Ungültige Eingabe
- **WHEN** die Frage leer ist oder mehr als 20 Treffer verlangt werden
- **THEN** antwortet das System mit 422

#### Scenario: Kein API-Key
- **WHEN** `OPENAI_API_KEY` nicht gesetzt ist und gesucht wird
- **THEN** antwortet das System mit 503, und die Meldung nennt `OPENAI_API_KEY`

### Requirement: Such-Tool für den Assistenten
Der Assistent SHALL über ein Tool in der Wissensbasis suchen können, mit Frage und optional Dokumenttyp. Ein Filter auf das Repo MUST NOT angeboten werden, denn die Repo-Namen kennt das Modell nicht. Das Tool MUST dem Modell höchstens 5 Treffer als Text liefern, jeden nummeriert mit Repo, Pfad und Überschriften. Findet es nichts, MUST es das als verständliche Meldung sagen. Die Treffer MUST zusätzlich so vorliegen, dass das System sie als Quellen der Antwort ausgeben kann.

#### Scenario: Treffer für das Modell
- **WHEN** das Modell das Such-Tool mit einer Frage aufruft und es passende Stücke gibt
- **THEN** enthält das Ergebnis für das Modell die Treffer nummeriert, jeweils mit Repo, Pfad, Überschriften und Text

#### Scenario: Nichts gefunden
- **WHEN** das Modell das Such-Tool aufruft und die Wissensbasis leer ist
- **THEN** meldet das Tool, dass nichts gefunden wurde

#### Scenario: Kein Filter auf das Repo
- **WHEN** das Modell das Such-Tool aufruft
- **THEN** kann es nur die Frage und den Dokumenttyp angeben, kein Repo

### Requirement: Antworten mit Quelle
Bei Fragen zu Terraform, Databricks, Azure-Modulen und Asset Bundles SHALL der Assistent zuerst in der Wissensbasis suchen und in seiner Antwort die genutzten Quellen mit Repo und Pfad nennen. Er MUST NOT Inhalte als Teil einer Quelle ausgeben, die die Suche nicht geliefert hat. Findet die Suche nichts Passendes, MUST er das sagen.

#### Scenario: Frage zum Workspace-Modul
- **WHEN** die Wissensbasis die README des AVM-Workspace-Moduls enthält und ein Benutzer fragt, welche Eingaben das Modul verlangt
- **THEN** ruft der Assistent das Such-Tool auf und nennt in der Antwort den Pfad der README als Quelle
