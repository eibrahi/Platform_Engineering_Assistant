# incident-approval Specification

## Purpose
Der Assistent kann vorschlagen, einen Incident anzulegen. Angelegt wird er erst, wenn ein berechtigter Mensch den Vorschlag freigibt. Ein abgelehnter Vorschlag ändert nichts.

## Requirements

### Requirement: Incident vorschlagen statt anlegen
Will der Assistent einen Incident anlegen, SHALL das System den Austausch anhalten, bevor etwas gespeichert wird, und den Vorschlag mit platform_id, Name der Plattform, title, description und severity zurückgeben. Bis zu einer Entscheidung MUST NOT ein Incident angelegt werden.

#### Scenario: Assistent schlägt einen Incident vor
- **WHEN** ein Benutzer schreibt "Leg für DBTX_Prod einen Incident an: Job customer_load schlägt fehl" und das Modell create_incident anfordert
- **THEN** antwortet POST /api/assistant/chat mit 200, pending_approval enthält platform_id, platform_name, title, description und severity, und die Anzahl der Incidents ist unverändert

#### Scenario: Antwort ohne Vorschlag
- **WHEN** der Assistent eine Frage ohne Vorschlag beantwortet
- **THEN** ist pending_approval in der Antwort null

### Requirement: Vorschlag für unbekannte Plattform
Fordert das Modell einen Incident für eine Plattform an, die es nicht gibt, SHALL das System keinen Vorschlag erzeugen, sondern dem Modell die Meldung "Plattform <id> nicht gefunden" zurückgeben, damit der Assistent dem Benutzer antworten kann.

#### Scenario: Unbekannte Plattform
- **WHEN** das Modell create_incident mit platform_id = 999 anfordert und es diese Plattform nicht gibt
- **THEN** antwortet die API mit 200, pending_approval ist null, und es wurde kein Incident angelegt

### Requirement: Vorschlag als lesbare Antwort
Endet ein Austausch mit einem Vorschlag, SHALL die Antwort an den Benutzer den Vorschlag in Worten beschreiben (Plattform, Titel, Severity) und um Freigabe bitten. Frage und diese Antwort MUST wie jeder Austausch als zwei Zeilen in messages gespeichert werden.

#### Scenario: Vorschlag im Verlauf
- **WHEN** ein Austausch mit einem Vorschlag endet
- **THEN** enthält messages eine neue Zeile mit role = user und eine mit role = assistant, deren content den Titel des Vorschlags nennt

### Requirement: Vorschlag freigeben
Über POST /api/assistant/conversations/{id}/approve SHALL das System den angehaltenen Austausch fortsetzen, den vorgeschlagenen Incident mit status = open anlegen und die abschließende Antwort des Assistenten zurückgeben. Die Antwort MUST als neue Zeile mit role = assistant in messages gespeichert werden.

#### Scenario: Freigabe legt den Incident an
- **WHEN** ein berechtigter Benutzer einen ausstehenden Vorschlag freigibt
- **THEN** antwortet die API mit 200 und der Antwort des Assistenten, pending_approval ist null, und es gibt genau einen neuen Incident mit den Werten aus dem Vorschlag und status = open

### Requirement: Vorschlag ablehnen
Über POST /api/assistant/conversations/{id}/reject SHALL das System den angehaltenen Austausch fortsetzen, ohne einen Incident anzulegen, und die abschließende Antwort des Assistenten zurückgeben. Die Antwort MUST als neue Zeile mit role = assistant in messages gespeichert werden.

#### Scenario: Ablehnung legt nichts an
- **WHEN** der Besitzer einen ausstehenden Vorschlag ablehnt
- **THEN** antwortet die API mit 200 und der Antwort des Assistenten, pending_approval ist null, und die Anzahl der Incidents ist unverändert

### Requirement: Berechtigung für Entscheidungen
Nur der Besitzer der Unterhaltung SHALL über einen Vorschlag entscheiden. Freigeben MUST nur mit role = admin oder platform_engineer möglich sein, sonst antwortet die API mit 403 und der Meldung "Keine Berechtigung zur Freigabe". Ablehnen darf der Besitzer mit jeder Rolle. Fremde oder unbekannte Unterhaltungen ergeben 404.

#### Scenario: Viewer gibt frei
- **WHEN** ein Benutzer mit role = viewer einen Vorschlag in seiner eigenen Unterhaltung freigeben will
- **THEN** antwortet die API mit 403 und der Meldung "Keine Berechtigung zur Freigabe", und der Vorschlag steht weiter aus

#### Scenario: Viewer lehnt ab
- **WHEN** ein Benutzer mit role = viewer einen Vorschlag in seiner eigenen Unterhaltung ablehnt
- **THEN** antwortet die API mit 200, und es wurde kein Incident angelegt

#### Scenario: Fremde Unterhaltung
- **WHEN** ein Admin einen Vorschlag in der Unterhaltung eines anderen Benutzers freigeben will
- **THEN** antwortet die API mit 404 und der Meldung "Unterhaltung nicht gefunden"

### Requirement: Entscheidung ohne ausstehenden Vorschlag
Steht in einer Unterhaltung kein Vorschlag aus, SHALL das System approve und reject mit 409 und der Meldung "Keine Freigabe ausstehend" beantworten und nichts ändern.

#### Scenario: Doppelt freigeben
- **WHEN** ein berechtigter Benutzer denselben Vorschlag ein zweites Mal freigibt
- **THEN** antwortet die API mit 409 und der Meldung "Keine Freigabe ausstehend", und es gibt weiterhin genau einen neuen Incident

### Requirement: Keine neue Frage bei ausstehendem Vorschlag
Steht in einer Unterhaltung ein Vorschlag aus, SHALL das System POST /api/assistant/chat für diese Unterhaltung mit 409 und der Meldung "Freigabe ausstehend" beantworten und nichts speichern.

#### Scenario: Frage während des Wartens
- **WHEN** ein Benutzer in einer Unterhaltung mit ausstehendem Vorschlag eine neue Frage stellt
- **THEN** antwortet die API mit 409 und der Meldung "Freigabe ausstehend", und messages enthält keine neue Zeile

### Requirement: Ausstehenden Vorschlag abfragen
Über GET /api/assistant/conversations/{id}/pending-approval SHALL das System den ausstehenden Vorschlag einer eigenen Unterhaltung liefern, oder null, wenn keiner aussteht. Fremde oder unbekannte Unterhaltungen ergeben 404.

#### Scenario: Vorschlag steht aus
- **WHEN** ein Benutzer die Abfrage für seine Unterhaltung mit ausstehendem Vorschlag aufruft
- **THEN** antwortet die API mit 200 und demselben Vorschlag wie in pending_approval der Chat-Antwort

#### Scenario: Nichts steht aus
- **WHEN** ein Benutzer die Abfrage für eine Unterhaltung ohne ausstehenden Vorschlag aufruft
- **THEN** antwortet die API mit 200 und null

### Requirement: Vorschlag übersteht einen Neustart
Ein ausstehender Vorschlag SHALL dauerhaft gespeichert sein, sodass er nach einem Neustart des Servers weiter über GET /api/assistant/conversations/{id}/pending-approval abrufbar ist und freigegeben oder abgelehnt werden kann. Zwischen Vorschlag und Entscheidung MUST NOT ein Incident angelegt werden, auch nicht durch den Neustart.

#### Scenario: Freigabe nach Neustart
- **WHEN** der Assistent einen Incident vorschlägt, der Server danach neu startet und ein berechtigter Benutzer den Vorschlag freigibt
- **THEN** liefert pending-approval nach dem Neustart denselben Vorschlag, die Freigabe antwortet mit 200, und es gibt genau einen neuen Incident mit den Werten aus dem Vorschlag

#### Scenario: Ablehnung nach Neustart
- **WHEN** der Assistent einen Incident vorschlägt, der Server danach neu startet und der Besitzer den Vorschlag ablehnt
- **THEN** antwortet die API mit 200, und die Anzahl der Incidents ist unverändert
