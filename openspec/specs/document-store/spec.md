# document-store Specification

## Purpose

Wissensquellen wie öffentliche GitHub-Repositories (und später Runbooks) werden eingelesen, in Stücke zerlegt, mit Embeddings in der Datenbank gespeichert und aktuell gehalten. Das ist die Grundlage, auf der der Assistent später passende Textstellen sucht.

## Requirements

### Requirement: Datei als Dokument speichern
Für jede aufgenommene Datei SHALL das System genau ein Dokument speichern, mit Quelle (Repository), Pfad im Repository, Version (Commit-Hash), Dokumenttyp, vollständigem Inhalt und Zeitpunkt der letzten Änderung. Quelle und Pfad MUST zusammen eindeutig sein.

#### Scenario: Neue Datei einlesen
- **WHEN** eine Datei `README.md` aus dem Repository `Azure/terraform-azurerm-avm-res-databricks-workspace` zum ersten Mal eingelesen wird
- **THEN** gibt es genau ein Dokument mit dieser Quelle, dem Pfad `README.md`, dem Commit-Hash des Klons als Version und dem Dokumenttyp aus der Konfiguration

### Requirement: Dokument in Stücke zerlegen
Das System SHALL jedes Dokument in geordnete Stücke zerlegen und jedes Stück mit seiner Position, seinem Text und einem Embedding mit 1536 Dimensionen speichern. Kein Stück MUST länger als 800 Token sein, und kein Stück MUST leer sein.

#### Scenario: Langes Dokument
- **WHEN** ein Dokument mit mehr als 800 Token eingelesen wird
- **THEN** hat es mehrere Stücke, durchnummeriert ab 0, jedes mit höchstens 800 Token und einem Embedding mit 1536 Werten

#### Scenario: Kurzes Dokument
- **WHEN** ein Dokument mit 50 Token eingelesen wird
- **THEN** hat es genau ein Stück mit dem ganzen Inhalt

### Requirement: Markdown an Überschriften zerlegen
Bei Markdown-Dateien SHALL ein Stück an einer Überschrift beginnen und die Überschriften, unter denen es steht, als Zusatzangabe tragen. Die Überschriften in der Zusatzangabe MUST bereinigt sein: ohne HTML-Tags, Markdown-Links auf ihren Text gekürzt, Escapes wie `\_` aufgelöst und Leerraum zusammengefasst. Der Text des Stücks selbst bleibt unverändert.

#### Scenario: Zwei Abschnitte
- **WHEN** eine Markdown-Datei die Abschnitte `## Usage` und `## Inputs` enthält
- **THEN** stehen beide Abschnitte in getrennten Stücken, und das zweite Stück trägt die Überschrift `Inputs` als Zusatzangabe

#### Scenario: Überschrift mit Anker und Link
- **WHEN** eine Überschrift `### <a name="input_location"></a> [location](#input\_location)` lautet
- **THEN** trägt das Stück die Überschrift `location` als Zusatzangabe, und sein Text enthält die Überschrift weiterhin unverändert

### Requirement: Terraform an Blöcken zerlegen
Bei Terraform-Dateien SHALL das System nur zwischen Blöcken der obersten Ebene teilen, sodass kein Block auf zwei Stücke verteilt wird, solange er höchstens 800 Token hat. Jedes Stück MUST Art und Name seines ersten Blocks als Zusatzangabe tragen.

#### Scenario: Ressource und Variable
- **WHEN** eine `.tf`-Datei einen Block `resource "azurerm_databricks_workspace" "this"` und einen Block `variable "location"` enthält
- **THEN** ist jeder Block vollständig in einem Stück enthalten, und die Zusatzangabe nennt `resource azurerm_databricks_workspace.this` bzw. `variable location`

### Requirement: YAML an Schlüsseln zerlegen
Bei YAML-Dateien SHALL das System nur zwischen Schlüsseln der obersten Ebene teilen. Passt die ganze Datei in ein Stück, MUST sie ungeteilt bleiben.

#### Scenario: Kleine Bundle-Datei
- **WHEN** eine `databricks.yml` mit 200 Token eingelesen wird
- **THEN** hat das Dokument genau ein Stück

### Requirement: Repositories nach Konfiguration einlesen
Das System SHALL nur aktive Repositories aus der Konfiguration einlesen und daraus nur Dateien, die zu den Include-Mustern passen und zu keinem Exclude-Muster.

#### Scenario: Abgeschaltetes Repository
- **WHEN** ein Repository in der Konfiguration als nicht aktiv markiert ist
- **THEN** wird aus ihm nichts eingelesen

#### Scenario: Nicht passende Datei
- **WHEN** die Include-Muster eines Repositorys `*.tf` und `README.md` sind und das Repository eine Datei `main.go` enthält
- **THEN** wird `main.go` nicht eingelesen

### Requirement: Unveränderte Dateien überspringen
Hat sich der Inhalt einer Datei seit dem letzten Einlesen nicht geändert und gelten dieselben Zerlegungsregeln wie damals, SHALL das System das Dokument und seine Stücke unverändert lassen und für diese Datei kein Embedding berechnen. Haben sich die Zerlegungsregeln geändert, MUST das System die Datei beim nächsten Einlesen neu zerlegen und ihre Stücke ersetzen, auch wenn der Inhalt gleich ist.

#### Scenario: Zweiter Lauf ohne Änderung
- **WHEN** dasselbe Repository zweimal hintereinander ohne Änderung eingelesen wird
- **THEN** berechnet der zweite Lauf kein Embedding, und Anzahl und Ids der Stücke bleiben gleich

#### Scenario: Geänderte Zerlegungsregeln
- **WHEN** eine Datei eingelesen wurde, danach die Version der Zerlegungsregeln erhöht wird und dieselbe Datei erneut eingelesen wird
- **THEN** gilt das Dokument als geändert, und seine Stücke werden neu berechnet

### Requirement: Geänderte Dateien ersetzen
Hat sich der Inhalt einer Datei geändert, SHALL das System Inhalt, Version und Zeitpunkt des Dokuments aktualisieren und alle seine Stücke durch neue ersetzen.

#### Scenario: Datei geändert
- **WHEN** eine schon eingelesene Datei einen neuen Abschnitt bekommt und erneut eingelesen wird
- **THEN** bleibt es bei einem Dokument für diesen Pfad, es enthält den neuen Abschnitt, und kein altes Stück ist übrig

### Requirement: Entfernte Dateien löschen
Gibt es zu einem Dokument einer eingelesenen Quelle keine passende Datei mehr, SHALL das System das Dokument samt Stücken löschen. Dokumente anderer Quellen MUST unberührt bleiben.

#### Scenario: Datei gelöscht
- **WHEN** eine eingelesene Datei aus dem Klon gelöscht und das Repository erneut eingelesen wird
- **THEN** gibt es dieses Dokument nicht mehr, und die Dokumente anderer Repositories sind unverändert

### Requirement: Fehlender Klon
Fehlt der lokale Ordner eines aktiven Repositorys, SHALL das System eine Warnung mit dem Namen des Repositorys ausgeben und mit den übrigen Repositories weitermachen. Vorhandene Dokumente dieser Quelle MUST erhalten bleiben.

#### Scenario: Ein Klon fehlt
- **WHEN** zwei Repositories aktiv sind und der Ordner des ersten fehlt
- **THEN** erscheint eine Warnung für das erste, das zweite wird eingelesen, und die Dokumente des ersten bleiben bestehen

### Requirement: Probelauf ohne Kosten
Im Probelauf SHALL das System pro Repository die Zahl der Dateien und Stücke, die Summe der Token und die geschätzten Kosten anzeigen. Es MUST NOT Embeddings berechnen und MUST NOT etwas in der Datenbank ändern.

#### Scenario: Probelauf
- **WHEN** ein Repository im Probelauf eingelesen wird
- **THEN** zeigt die Ausgabe Dateien, Stücke, Token und Kosten, und die Tabellen der Dokumente und Stücke sind unverändert

### Requirement: Fehlende Embedding-Einstellungen
Fehlen der API-Schlüssel oder das Embedding-Modell, SHALL das Einlesen mit einer verständlichen Meldung abbrechen, bevor eine Datei gespeichert wird. Der Probelauf MUST auch ohne API-Schlüssel funktionieren.

#### Scenario: Kein API-Schlüssel
- **WHEN** das Einlesen ohne OPENAI_API_KEY gestartet wird
- **THEN** bricht es mit einer Meldung ab, die OPENAI_API_KEY nennt, und es wurde kein Dokument gespeichert

### Requirement: Dokumente auflisten
GET /api/documents SHALL die Dokumente ohne Inhalt und ohne Stücke liefern, mit id, Quelle, Pfad, Dokumenttyp, Version, Zahl der Stücke und Zeitpunkt der letzten Änderung, sortiert nach Quelle und Pfad. Die Abfrage MUST nach Quelle und Dokumenttyp filtern können und MUST einen gültigen Benutzer verlangen.

#### Scenario: Nach Quelle filtern
- **WHEN** ein Benutzer GET /api/documents?source=databricks/bundle-examples aufruft
- **THEN** enthält die Antwort nur Dokumente dieser Quelle, jeweils mit der Zahl ihrer Stücke

#### Scenario: Ohne Benutzer
- **WHEN** GET /api/documents ohne gültigen X-User-Id aufgerufen wird
- **THEN** antwortet die API mit 403

### Requirement: Ein Dokument lesen
GET /api/documents/{id} SHALL ein Dokument mit Inhalt und seinen Stücken in Reihenfolge liefern, jedes Stück mit Position, Text und Zusatzangaben, aber ohne Embedding. Für eine unbekannte id MUST die API mit 404 antworten.

#### Scenario: Dokument mit Stücken
- **WHEN** ein Benutzer ein Dokument mit drei Stücken abruft
- **THEN** enthält die Antwort die drei Stücke in der Reihenfolge 0, 1, 2 und keine Embedding-Werte

#### Scenario: Unbekanntes Dokument
- **WHEN** ein Benutzer GET /api/documents/999999 aufruft
- **THEN** antwortet die API mit 404

### Requirement: Nur lesender Zugriff über die API
Die API SHALL keine Endpunkte zum Anlegen, Ändern oder Löschen von Dokumenten anbieten. Eingelesen wird nur über das Einlese-Skript.

#### Scenario: Schreiben über die API
- **WHEN** ein Benutzer POST /api/documents aufruft
- **THEN** antwortet die API mit 405
