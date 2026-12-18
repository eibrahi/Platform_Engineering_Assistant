# Proposal

## Why

Seit 4a liegen das AVM-Modul für Databricks-Workspaces und `databricks/bundle-examples` zerlegt und eingebettet in `document_chunks`. Der Assistent kann dieses Wissen aber noch nicht nutzen. Bei Fragen zu Terraform oder Asset Bundles antwortet er aus dem, was das Modell zufällig weiß, ohne Beleg. Damit er später Deployment-Pläne und Lösungen für Incidents begründen kann, muss er passende Stellen **finden** und **mit Quelle nennen**. Das ist Phase 4b.

Beim Einlesen in 4a sind außerdem zwei Mängel aufgefallen, die die Quellenangaben direkt betreffen:
- Überschriften enthalten HTML und Markdown-Links, zum Beispiel `<a name="input_location"></a> [location](#input\_location)`.
- Geänderte Zerlegungsregeln greifen nicht bei Dokumenten, die schon eingelesen sind.

## What Changes

- **HNSW-Index** auf `document_chunks.embedding` für die Suche per Kosinus-Abstand (neue Migration).
- **Suche:** Eine Frage wird eingebettet, danach kommen die ähnlichsten Stücke mit Ähnlichkeitswert und Quelle zurück: Repo, Pfad, Überschriften, Commit und ein Link auf die Datei bei GitHub. Optional lässt sich nach `source` und `document_type` filtern.
- **Such-Endpunkt** `POST /api/rag/search`: Suchtreffer ohne LLM ansehen, um die Suchqualität zu prüfen.
- **Tool `search_knowledge`** für den Assistenten. Der System-Prompt bekommt Regeln dazu:
  - Bei Fragen zu Terraform, Databricks, AVM-Modulen und Asset Bundles zuerst suchen.
  - Mit Quelle antworten.
  - Findet die Suche nichts Passendes, das ehrlich sagen.
- **Quellen in der Chat-Antwort:** `ChatResponse` bekommt die Liste `sources` mit den Treffern, die der Assistent in diesem Austausch gefunden hat.
- **Quellen in Streamlit:** Unter einer Antwort steht eine aufklappbare Liste der Quellen mit Link.
- **Überschriften bereinigen:** HTML-Tags weg, Markdown-Links auf ihren Text gekürzt, `\_` wird zu `_`.
- **Zerlegungsregeln versioniert:** Eine Versionsnummer der Regeln geht in den Hash ein. Ändern sich die Regeln, werden beim nächsten Lauf alle Dateien neu zerlegt und eingebettet.

**Nicht in dieser Änderung:**
- Runbooks und gelöste Incidents als Quellen (4c)
- Quellen nach dem Wiederöffnen einer Unterhaltung: `messages` speichert nur den Text
- eine Mindest-Ähnlichkeit, unter der Treffer verworfen werden
- Bewertung der Suchqualität mit festen Fragen

## Capabilities

### New Capabilities
- `knowledge-search`: Wissensbasis per Embedding durchsuchen, über die API und über ein Tool des Assistenten, mit Quellenangabe.

### Modified Capabilities
- `document-store`: Überschriften werden bereinigt gespeichert. Geänderte Zerlegungsregeln lösen ein Neu-Einlesen aus.
- `assistant-data-tools`: Das neue Such-Tool gehört zu den Tools, die nichts ändern.
- `assistant-chat`: Die Antwort enthält die gefundenen Quellen.
- `chat-ui`: Die Oberfläche zeigt die Quellen unter der Antwort.

## Impact

- **Datenbank:** Migration mit dem HNSW-Index (`vector_cosine_ops`). Keine neuen Spalten.
- **Code:**
  - `app/models.py`: Index
  - `app/services/chunking.py`: Überschriften, Versionsnummer
  - `app/services/documents.py`: Hash
  - neu: `app/services/search.py`, `app/schemas/search.py`, `app/routers/rag.py`
  - `app/assistant/tools.py` und `app/assistant/graph.py`: Tool, Prompt, Embedding-Modell als Parameter
  - `app/routers/assistant.py` und `app/schemas/assistant.py`: `sources`
  - `app/main.py`: Router
  - `ui/chat.py`: Quellen
- **API:** neu `POST /api/rag/search`. `ChatResponse` bekommt das Feld `sources`. Es ist abwärtskompatibel und standardmäßig leer.
- **Kosten:**
  - Jede Suche bettet die Frage einmal ein. Das sind Bruchteile eines Cents.
  - Nach der Umstellung muss das Wissen einmal neu eingelesen werden, weil sich die Versionsnummer der Regeln ändert. Das kostet etwa 0,2 Cent.
- **Abhängigkeiten:** keine neuen.
