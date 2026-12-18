# Tasks

## 1. Index

- [x] 1.1 HNSW-Index `document_chunks_embedding_hnsw_idx` (`vector_cosine_ops`) in `app/models.py` deklarieren und Migration erzeugen. Prüfen: Ein Test findet den Index mit `USING hnsw` und `vector_cosine_ops` in `pg_indexes`, `alembic check` meldet nichts, und `alembic downgrade -1` mit anschließendem `upgrade head` läuft durch.

## 2. Einlesen verbessern (Reste aus 4a)

- [x] 2.1 `clean_heading()` in `app/services/chunking.py` und Anwendung auf `meta['headings']`. Prüfen: Tests für den Anker-Link (`location`), einen Markdown-Link, `\_`, eine Überschrift nur aus einem Anker (Original bleibt), und dass der Text des Stücks unverändert ist.
- [x] 2.2 `CHUNKER_VERSION = 2` in `chunking.py`, Eingang in `content_hash()`, mit einem Kommentar über den Regeln. Prüfen: Szenario „Geänderte Zerlegungsregeln“. Ein Test erhöht die Version per `monkeypatch`, liest dieselbe Datei erneut ein und bekommt `'updated'` mit neuen Embeddings. „Zweiter Lauf ohne Änderung“ bleibt grün.

## 3. Suche im Service

- [x] 3.1 Schemas `SearchRequest`, `SearchHit`, `SourceRef` in `app/schemas/search.py` sowie die reine Funktion `github_url()`. Prüfen: Tests für den Link auf den Commit, für „ohne Commit kein Link“ und für die Grenzen von `SearchRequest` (leere Frage, mehr als 1000 Zeichen, Anzahl 0 und 21).
- [x] 3.2 `search_chunks()` in `app/services/search.py`: Kosinus-Abstand, Ähnlichkeit, Sortierung, `limit`, Filter auf `source`/`document_type`, `iterative_scan` bei Filtern, Embedding nicht geladen. Prüfen: Tests für „Passendes Stück zuerst“ (Ähnlichkeit 1.0), „Begrenzte Anzahl“ (8 Stücke, 5 Treffer), „Filter auf ein Repo“ (das ähnlichste Stück liegt im anderen Repo) und „Leere Wissensbasis“.
- [x] 3.3 `search_knowledge()` bettet die Frage ein und ruft `search_chunks()`. Prüfen: Szenario „Ein Embedding pro Suche“ mit `fake_embedder.calls == 1`.

## 4. Such-Endpunkt

- [x] 4.1 `app/routers/rag.py` mit `POST /api/rag/search`, Abhängigkeit `get_embedder()`, 503 bei fehlendem Key, Router in `app/main.py` eingebunden. Prüfen: API-Tests für „Suche über die API“, „Unbekannter Benutzer“ (403), „Ungültige Eingabe“ (422) und „Kein API-Key“ (503 mit `OPENAI_API_KEY` in der Meldung), jeweils mit Fake-Embedding über `dependency_overrides`.

## 5. Tool für den Assistenten

- [x] 5.1 Tool `search_knowledge` mit `response_format='content_and_artifact'` in `build_tools(session_factory, embedder=None)`, Parameter nur `query` und `document_type` (kein `source`, siehe 8.1), höchstens 5 Treffer, nummerierter Text, Meldung bei leerem Ergebnis. Prüfen: Tests für „Treffer für das Modell“ (Content enthält `[1]`, Repo, Pfad, Überschrift; Artifact enthält die Treffer), „Nichts gefunden“, „Kein Filter auf das Repo“ (`tool.args`), Docstring nennt alle Arten aus `sources.yaml`, und „Suche ändert die Wissensbasis nicht“ (Anzahl Dokumente und Stücke vorher gleich nachher).
- [x] 5.2 `build_graph(..., embedder=None)` reicht das Modell an die Tools weiter, dazu der Block „Wissensbasis“ im System-Prompt. Prüfen: Ein Graph-Test mit Fake-Modell, das `search_knowledge` aufruft: Die `ToolMessage` hat ein Artifact mit den Treffern. Die bestehenden Graph-Tests bleiben grün.

## 6. Quellen in der Chat-Antwort

- [x] 6.1 `extract_sources()` in `app/services/agent_runs.py` (aktueller Austausch, nur `search_knowledge`, ohne Doppelte, ohne `content`) und `ChatResponse.sources`, gefüllt in `POST /api/assistant/chat`. Prüfen: Tests für „Antwort nach einer Suche“, „Zweimal dasselbe Stück“ und „Austausch ohne Suche“ (vorheriger Austausch mit Suche, aktueller ohne). Approve und Reject liefern `sources == []`.

## 7. Oberfläche

- [x] 7.1 `ui/chat.py`: `sources` an der Assistenten-Nachricht speichern und darunter `st.expander('Quellen (n)')` mit Links zeigen. Prüfen: AppTest-Tests für „Antwort mit Quellen“ (zwei Einträge mit Link), „Quellen bleiben bei der Antwort“ und „Antwort ohne Quellen“ (kein Expander).

## 8. Echte Daten

- [x] 8.1 Live-Test (Marker `live`) für „Frage zum Workspace-Modul“: ein kleines README in `pea_test` mit echten Embeddings einlesen, den Graph mit dem echten Modell fragen, welche Eingaben das Modul verlangt. Prüfen: `search_knowledge` wurde aufgerufen, und die Antwort nennt den Pfad der README. Vor dem Lauf fragen, er kostet Geld.
- [x] 8.2 `alembic upgrade head` in `pea_db`, Probelauf und echtes Neu-Einlesen (alle Dateien `updated` wegen `CHUNKER_VERSION`), danach drei echte Fragen über `POST /api/rag/search`. Prüfen: Überschriften in `meta` sind bereinigt, der zweite Lauf meldet nur „unverändert“, die gemessenen Ähnlichkeiten stehen als Notiz in `design.md` unter Open Questions.

## 9. Dokumentation

- [x] 9.1 Obsidian: neue Notiz „RAG Suche“ (HNSW, Kosinus, `content_and_artifact`, Quellen, Prompt-Regeln, gemessene Werte), dazu Ergänzungen in „Datenmodell“ (Index), „Stolperfallen“, „Architektur-Entscheidungen“ (4b ✅) und „00 Übersicht“. README: Status, `POST /api/rag/search` als umgesetzt, Hinweis zum Neu-Einlesen nach Regeländerungen. Prüfen: Die neue Notiz ist von „00 Übersicht“ aus verlinkt.

## 10. Abschluss

- [x] 10.1 `pytest` ist grün (Live-Tests übersprungen), `pytest -m live` ist grün, die Testabdeckung liegt bei mindestens 97 %, `alembic check` meldet nichts, und `openspec validate add-rag-search --strict` ist gültig.

## Workflow follow-up

- PR erstellen, nach dem Merge `/opsx:archive add-rag-search`
- danach Phase 4c (Runbooks und gelöste Incidents) mit `/opsx:propose`
