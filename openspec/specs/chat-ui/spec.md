# chat-ui Specification                                                                                                                               
                                                                                                                                                    
## Purpose                                                                                                                                            
Eine Chat-Oberfläche mit Streamlit (ui/chat.py) für den Assistenten. Sie spricht nur über HTTP mit der API und kennt weder das Datenbank-Passwort noch
den OpenAI-Key.                                                                                                                                       
                                                                                                                                                    
## Requirements                                                                                                                                       
                                                                                                                                                    
### Requirement: Nur über die API                                                                                                                     
Die Oberfläche SHALL ausschließlich über HTTP mit der API unter /api/assistant sprechen und MUST NOT Code aus app/ importieren. Sie sendet bei jedem  
Aufruf den Header X-User-Id (vorerst fest Benutzer 1).                                                                                                
                                                                                                                                                    
#### Scenario: Backend läuft nicht                                                                                                                    
- **WHEN** die API nicht erreichbar ist                                                                                                               
- **THEN** zeigt die Oberfläche einen Fehler statt Daten                                                                                              
                                                                                                                                                    
### Requirement: Chatten                                                                                                                              
Die Oberfläche SHALL ein Eingabefeld bieten, die Frage sofort anzeigen, während des Wartens einen Hinweis zeigen und danach die Antwort des           
Assistenten anzeigen. Der Verlauf der aktuellen Unterhaltung MUST bei jeder Aktion erhalten bleiben.                                                  
                                                                                                                                                    
#### Scenario: Frage stellen                                                                                                                          
- **WHEN** ein Benutzer eine Frage abschickt                                                                                                          
- **THEN** erscheinen Frage und Antwort untereinander im Chat                                                                                         
                                                                                                                                                    
### Requirement: Unterhaltungen in der Seitenleiste                                                                                                   
Die Oberfläche SHALL in der Seitenleiste alle eigenen Unterhaltungen als Buttons mit Nummer und Uhrzeit in lokaler Zeit (TT.MM. HH:MM) zeigen, die    
neueste oben, und die aktuelle hervorheben.                                                                                                           
                                                                                                                                                    
#### Scenario: Neue Unterhaltung erscheint sofort                                                                                                     
- **WHEN** ein Benutzer die erste Nachricht einer neuen Unterhaltung abschickt                                                                        
- **THEN** erscheint die Unterhaltung nach der Antwort sofort in der Seitenleiste und ist hervorgehoben

### Requirement: Unterhaltung öffnen                                                                                                                  
Die Oberfläche SHALL beim Klick auf eine Unterhaltung ihren Verlauf aus der API laden und anzeigen, sodass der Benutzer dort weiterschreiben kann.    
                                                                                                                                                    
#### Scenario: Alte Unterhaltung fortsetzen                                                                                                           
- **WHEN** ein Benutzer auf eine ältere Unterhaltung klickt und eine Frage stellt                                                                     
- **THEN** wird ihr Verlauf angezeigt und die Frage in dieser Unterhaltung beantwortet                                                                
                                                                                                                                                    
### Requirement: Neue Unterhaltung starten                                                                                                            
Die Oberfläche SHALL einen Button "Neue Unterhaltung" bieten, der den Chat leert. Die nächste Nachricht MUST eine neue Unterhaltung anlegen.          
                                                                                                                                                    
#### Scenario: Neu anfangen                                                                                                                           
- **WHEN** ein Benutzer auf "Neue Unterhaltung" klickt                                                                                                
- **THEN** ist der Chat leer, und die nächste Frage legt eine neue Unterhaltung an                                                                    
                                                                                                                                                    
### Requirement: Verhalten nach Neuladen                                                                                                              
Nach einem Neuladen der Seite (F5) SHALL die Oberfläche leer starten. Alle Unterhaltungen MUST über die Seitenleiste weiter erreichbar sein.          
                                                                                                                                                    
#### Scenario: F5 drücken                                                                                                                             
- **WHEN** ein Benutzer die Seite neu lädt                                                                                                            
- **THEN** ist der Chat leer, und die bisherigen Unterhaltungen stehen in der Seitenleiste

### Requirement: Vorschläge freigeben oder ablehnen
Steht in der aktuellen Unterhaltung ein Vorschlag aus, SHALL die Oberfläche unter dem Chat die Knöpfe "Freigeben" und "Ablehnen" zeigen. Ein Klick MUST die Entscheidung an die API senden, die Antwort des Assistenten im Chat anzeigen und die Knöpfe entfernen. Das Eingabefeld MUST gesperrt sein, solange ein Vorschlag aussteht.

#### Scenario: Vorschlag freigeben
- **WHEN** der Assistent einen Incident vorschlägt und der Benutzer auf "Freigeben" klickt
- **THEN** erscheint die Antwort des Assistenten im Chat, und die Knöpfe verschwinden

#### Scenario: Vorschlag ablehnen
- **WHEN** der Benutzer auf "Ablehnen" klickt
- **THEN** erscheint die Antwort des Assistenten im Chat, und die Knöpfe verschwinden

#### Scenario: Unterhaltung mit ausstehendem Vorschlag öffnen
- **WHEN** ein Benutzer in der Seitenleiste eine Unterhaltung öffnet, in der ein Vorschlag aussteht
- **THEN** erscheinen der Verlauf und darunter die Knöpfe "Freigeben" und "Ablehnen"

#### Scenario: Freigabe verweigert
- **WHEN** die API die Freigabe mit 403 ablehnt
- **THEN** zeigt die Oberfläche die Meldung der API, und die Knöpfe bleiben stehen

### Requirement: Fehler bei der Entscheidung anzeigen
Antwortet die API auf Freigeben oder Ablehnen mit einem Serverfehler (5xx), SHALL die Oberfläche eine verständliche Meldung anzeigen, statt abzubrechen. Danach MUST sie erneut abfragen, ob noch ein Vorschlag aussteht: Steht er weiter aus, bleiben die Knöpfe stehen. Steht keiner mehr aus, verschwinden die Knöpfe, das Eingabefeld wird frei, und die Meldung sagt, dass die Entscheidung ausgeführt wurde, der Assistent aber nicht antworten konnte.

#### Scenario: Fehler, Vorschlag steht weiter aus
- **WHEN** der Benutzer auf "Freigeben" klickt, die API mit 500 antwortet und der Vorschlag danach weiter aussteht
- **THEN** zeigt die Oberfläche eine Fehlermeldung, und die Knöpfe bleiben stehen

#### Scenario: Fehler nach ausgeführter Entscheidung
- **WHEN** der Benutzer auf "Freigeben" klickt, die API mit 500 antwortet und danach kein Vorschlag mehr aussteht
- **THEN** zeigt die Oberfläche die Meldung, dass die Entscheidung ausgeführt wurde, aber der Assistent nicht antworten konnte, die Knöpfe verschwinden, und das Eingabefeld ist frei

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
