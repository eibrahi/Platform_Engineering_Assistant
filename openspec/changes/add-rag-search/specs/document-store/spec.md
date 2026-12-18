# Spec Delta

## MODIFIED Requirements

### Requirement: Markdown an Überschriften zerlegen
Bei Markdown-Dateien SHALL ein Stück an einer Überschrift beginnen und die Überschriften, unter denen es steht, als Zusatzangabe tragen. Die Überschriften in der Zusatzangabe MUST bereinigt sein: ohne HTML-Tags, Markdown-Links auf ihren Text gekürzt, Escapes wie `\_` aufgelöst und Leerraum zusammengefasst. Der Text des Stücks selbst bleibt unverändert.

#### Scenario: Zwei Abschnitte
- **WHEN** eine Markdown-Datei die Abschnitte `## Usage` und `## Inputs` enthält
- **THEN** stehen beide Abschnitte in getrennten Stücken, und das zweite Stück trägt die Überschrift `Inputs` als Zusatzangabe

#### Scenario: Überschrift mit Anker und Link
- **WHEN** eine Überschrift `### <a name="input_location"></a> [location](#input\_location)` lautet
- **THEN** trägt das Stück die Überschrift `location` als Zusatzangabe, und sein Text enthält die Überschrift weiterhin unverändert

### Requirement: Unveränderte Dateien überspringen
Hat sich der Inhalt einer Datei seit dem letzten Einlesen nicht geändert und gelten dieselben Zerlegungsregeln wie damals, SHALL das System das Dokument und seine Stücke unverändert lassen und für diese Datei kein Embedding berechnen. Haben sich die Zerlegungsregeln geändert, MUST das System die Datei beim nächsten Einlesen neu zerlegen und ihre Stücke ersetzen, auch wenn der Inhalt gleich ist.

#### Scenario: Zweiter Lauf ohne Änderung
- **WHEN** dasselbe Repository zweimal hintereinander ohne Änderung eingelesen wird
- **THEN** berechnet der zweite Lauf kein Embedding, und Anzahl und Ids der Stücke bleiben gleich

#### Scenario: Geänderte Zerlegungsregeln
- **WHEN** eine Datei eingelesen wurde, danach die Version der Zerlegungsregeln erhöht wird und dieselbe Datei erneut eingelesen wird
- **THEN** gilt das Dokument als geändert, und seine Stücke werden neu berechnet
