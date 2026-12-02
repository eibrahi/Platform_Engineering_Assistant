# Proposal

## Why

Der Assistent kennt bisher nur sein allgemeines Wissen. Fragt man ihn „Welche Plattformen gibt es?“ oder „Welche Incidents sind bei DBTX_Prod offen?“, kann er nur raten oder ausweichen. Mit Lese-Tools schaut er selbst in die Datenbank. Damit entsteht dieselbe Tool-Mechanik, mit der später (Phase 5) die echte Databricks-Instanz DBTX_Prod angebunden wird, hier zunächst gefahrlos an den eigenen Daten.

## What Changes

- Der Assistent bekommt drei **nur lesende** Tools: Plattformen auflisten, eine Plattform lesen, Incidents auflisten (mit Filtern).
- Der Graph bekommt eine Tool-Schleife: Das Modell entscheidet selbst, ob es ein Tool braucht, bekommt das Ergebnis und antwortet dann. Mehrere Tool-Aufrufe nacheinander sind möglich.
- Der System-Prompt verlangt, Fragen zu Plattformen und Incidents mit den Tools zu beantworten und keine Daten zu erfinden.
- Die Datenbank-Abfragen für Plattformen und Incidents ziehen aus den Routern in eine Service-Schicht (`app/services/`). REST-API und Tools nutzen denselben Code. Das Verhalten der REST-API bleibt unverändert.
- Der Graph wird testbar: Modell und Datenbank-Zugang können beim Bauen übergeben werden, damit Tests ohne OpenAI und gegen die Test-Datenbank laufen.

## Capabilities

### New Capabilities
- `assistant-data-tools`: Welche Daten der Assistent über seine Tools lesen darf, wie er sie nutzt und dass er dabei nichts verändern kann.

### Modified Capabilities
<!-- Keine: Die REST-API (`platforms`, `incidents`) und der Chat-Endpunkt (`assistant-chat`) verhalten sich nach außen gleich. Die Service-Schicht ist ein reines Refactoring. -->

## Impact

- **Neuer Code:** `app/services/` (Plattform- und Incident-Abfragen), `app/assistant/tools.py`.
- **Geänderter Code:** `app/routers/platforms.py` und `app/routers/incidents.py` (rufen die Services auf), `app/assistant/graph.py` (Tools, Tool-Schleife, neuer System-Prompt, übergebbares Modell und Session-Fabrik).
- **Tests:** neue Tests für Services, Tools und die Tool-Schleife des Graphen (mit Fake-Modell). Die bestehenden REST-Tests sichern das Refactoring ab.
- **Kosten:** Ein Chat-Austausch kann jetzt mehrere Modell-Aufrufe brauchen (Tool-Aufruf und Antwort). Tool-Ergebnisse kosten zusätzliche Token.
- **Keine** neuen Pakete (`langgraph.prebuilt` und `langchain_core.tools` sind schon installiert), **keine** Migration.
