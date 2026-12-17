# Tasks

## 1. Grundlagen: Pakete und Embedding-Modell

- [x] 1.1 `pgvector` installieren und mit der installierten Version in `requirements.txt` eintragen. Dazu `PyYAML` und `tiktoken` mit ihren installierten Versionen eintragen, denn sie werden jetzt direkt benutzt. In `app/config.py` `openai_embedding_model: str = 'text-embedding-3-small'` und in `.env.example` `OPENAI_EMBEDDING_MODEL` ergänzen. Prüfen: `pytest` bleibt bei 105 passed.
- [x] 1.2 `get_embedding_model()` in `app/llm.py` nach Design-Entscheidung 5, mit `RuntimeError`, der `OPENAI_API_KEY` nennt, wenn der Key fehlt. Test in `tests/test_embeddings.py`: ohne Key kommt die Meldung (Settings per `monkeypatch`). Prüfen: Test grün.

## 2. Datenmodell und Migration

- [x] 2.1 In `app/models.py` `Document` um `path`, `content_hash`, `updated_at` und den Unique-Constraint `(source, path)` erweitern, `source` auf 200 Zeichen. Neues Modell `DocumentChunk` mit `Vector(1536)`, `meta` (JSONB), Unique-Constraint `(document_id, chunk_index)` und Beziehung mit `cascade='all, delete-orphan'` nach Design-Entscheidung 2.
- [x] 2.2 Migration mit Autogenerate erzeugen, dann von Hand `CREATE EXTENSION IF NOT EXISTS vector` an den Anfang und `import pgvector` ergänzen (Design-Entscheidung 3). In `pea_db` `alembic upgrade head`, dann `alembic downgrade -1` und wieder `upgrade head`. Prüfen: beide Richtungen laufen ohne Fehler, `alembic check` meldet nichts, und `pytest` bleibt grün. Die Tests bauen `pea_test` mit `downgrade base` und `upgrade head` neu auf.
- [x] 2.3 Test in `tests/test_document_models.py`: Ein Dokument mit zwei Stücken anlegen und löschen, danach gibt es keine Stücke mehr (Kaskade). Ein zweites Dokument mit derselben Quelle und demselben Pfad ergibt einen `IntegrityError`. Prüfen: Tests grün.

## 3. Zerlegen in Stücke

- [x] 3.1 `app/services/chunking.py` mit `Chunk`, `count_tokens()` und dem allgemeinen Ablauf aus Design-Entscheidung 4: Abschnitte zusammenfassen bis `MAX_TOKENS = 800`, zu große Abschnitte an Leerzeilen und notfalls an Zeilen teilen, leere Stücke weglassen. Erst die Art `text`. Tests in `tests/test_chunking.py` für „Langes Dokument“ (mehrere Stücke, jedes ≤ 800 Token, keines leer) und „Kurzes Dokument“ (genau ein Stück). Prüfen: Tests grün.
- [x] 3.2 Art `markdown`: an Überschriften `#` bis `###` teilen, `meta['headings']` mit dem Überschriften-Pfad. Test „Zwei Abschnitte“. Prüfen: Test grün.
- [x] 3.3 Art `terraform`: an Blöcken der obersten Ebene teilen, `meta['block']` wie `resource azurerm_databricks_workspace.this`. Test „Ressource und Variable“ und ein Test, dass ein Block nie auf zwei Stücke verteilt wird, solange er höchstens 800 Token hat. Prüfen: Tests grün.
- [x] 3.4 Art `yaml`: an Schlüsseln der obersten Ebene teilen, kleine Datei bleibt ganz. Dazu die Funktion, die die Art aus der Dateiendung bestimmt. Test „Kleine Bundle-Datei“. Prüfen: Tests grün.

## 4. Dokumente speichern und aktuell halten

- [x] 4.1 `app/services/documents.py` mit `ingest_file(...)` nach Design-Entscheidung 6: Hash berechnen, neues Dokument anlegen, zerlegen, mit `embed_documents` einmal pro Datei einbetten. In `tests/conftest.py` ein Fixture `fake_embedder`: `DeterministicFakeEmbedding(size=1536)` mit Aufrufzähler. Test „Neue Datei einlesen“: Quelle, Pfad, Version und Typ stimmen, jedes Stück hat 1536 Werte. Prüfen: Test grün.
- [x] 4.2 In `ingest_file` den Fall „unverändert“ (sofort zurück, kein Aufruf des Embedding-Modells) und „geändert“ (Inhalt, Version, `updated_at` neu, Stücke ersetzt). Tests „Zweiter Lauf ohne Änderung“ (Zähler bleibt gleich, Ids der Stücke gleich) und „Datei geändert“ (ein Dokument, neuer Abschnitt enthalten, keine alten Stücke). Prüfen: Tests grün.
- [x] 4.3 `remove_missing(db, source, keep_paths)`. Test „Datei gelöscht“: Das Dokument ist weg, das Dokument einer anderen Quelle bleibt. Prüfen: Test grün.

## 5. Repositories einlesen

- [x] 5.1 Pydantic-Modell für die Konfiguration und `knowledge/sources.yaml` nach Design-Entscheidung 7: die zwei aktiven Repos und alle übrigen aus der Liste mit `enabled: false` und passenden Mustern. Dazu eine Funktion, die Dateien eines Ordners mit `include` und `exclude` auswählt. Tests „Abgeschaltetes Repository“ und „Nicht passende Datei“ (mit `tmp_path`) sowie ein Test, dass ein Tippfehler in einem Schlüssel einen Validierungsfehler ergibt. Prüfen: Tests grün, und die echte `knowledge/sources.yaml` lässt sich laden.
- [x] 5.2 `ingest_repo(...)` im Service: Commit-Hash per `git rev-parse HEAD`, Dateien auswählen, `ingest_file` pro Datei, `remove_missing`, Zusammenfassung zurückgeben. Test mit einem kleinen Git-Repo in `tmp_path` (`git init` und Commit mit `-c user.name=… -c user.email=…`): Version ist der Commit-Hash. Test „Ein Klon fehlt“: Warnung mit dem Namen, das zweite Repo wird eingelesen, die Dokumente des ersten bleiben. Prüfen: Tests grün.
- [x] 5.3 Probelauf nach Design-Entscheidung 8: Dateien, Stücke, Token und geschätzte Kosten pro Repo, ohne Embedding und ohne Änderung in der Datenbank. Test „Probelauf“ (Zähler des Fake-Embeddings bleibt 0, Tabellen unverändert). Prüfen: Test grün.
- [x] 5.4 `scripts/ingest_repos.py` mit `argparse` (`--repos-dir`, `--sources`, `--only`, `--dry-run`), `commit()` pro Repo und Übersicht am Ende. Ohne `--dry-run` wird `get_embedding_model()` vor der ersten Datei aufgerufen. Test „Kein API-Schlüssel“: Die `main()`-Funktion bricht mit einer Meldung ab, die `OPENAI_API_KEY` nennt, und es gibt kein Dokument. Prüfen: Test grün, und `python scripts/ingest_repos.py --help` zeigt die Parameter.

## 6. Lese-API

- [x] 6.1 `app/schemas/document.py` (`DocumentRead`, `DocumentDetail`, `ChunkRead` ohne Embedding) und `app/routers/documents.py` mit `GET /api/documents` (Filter `source` und `document_type`, `chunk_count` per Unterabfrage, sortiert nach Quelle und Pfad), Router in `app/main.py` einbinden. Tests „Nach Quelle filtern“ und „Ohne Benutzer“ (403). Prüfen: Tests grün.
- [x] 6.2 `GET /api/documents/{id}` mit Stücken in Reihenfolge, ohne Embedding. Tests „Dokument mit Stücken“ (Reihenfolge 0, 1, 2, kein Feld `embedding`), „Unbekanntes Dokument“ (404) und „Schreiben über die API“ (`POST /api/documents` ergibt 405). Prüfen: Tests grün.

## 7. Live-Tests

- [x] 7.1 `tests/test_live_embeddings.py` mit dem Marker `live` nach Design-Entscheidung 10: Das echte Modell liefert 1536 Werte, und zwei Texte mit derselben Bedeutung liegen näher beieinander als ein fremdes Thema. Überspringen ohne `OPENAI_API_KEY`. Prüfen: `pytest -m live` ist dreimal hintereinander grün, `pytest` überspringt die Datei.

## 8. Echte Repositories einlesen

- [x] 8.1 Der Entwickler klont `Azure/terraform-azurerm-avm-res-databricks-workspace` und `databricks/bundle-examples` in einen Ordner außerhalb des Projekts. `--dry-run` ausführen und Dateien, Stücke und Kosten notieren. Passen die Zahlen nicht, die Muster in `knowledge/sources.yaml` anpassen. Prüfen: Der Probelauf nennt für beide Repos eine plausible Zahl Dateien, und kein Go-Code ist dabei.
- [x] 8.2 Echter Lauf, danach ein zweiter Lauf. Prüfen: Der erste Lauf meldet nur „neu“, der zweite nur „unverändert“. In `/docs` zeigt `GET /api/documents` beide Quellen mit `chunk_count`, und ein `README.md` hat Stücke mit sinnvollen Überschriften in `meta`.

## 9. Dokumentation

- [x] 9.1 Obsidian: neue Notiz „RAG Dokumente einlesen“ mit Embeddings und Vektoren, Chunking (Markdown, Terraform, YAML), `documents` und `document_chunks`, Hash statt Commit-Hash, Probelauf und Kosten, `sources.yaml`, Fake-Embedding in Tests. „Datenmodell“ um die neuen Spalten und die Tabelle ergänzen, „Stolperfallen“ um neue Fallen (zum Beispiel `import pgvector` in der Migration, `metadata` ist reserviert, `*` passt nicht über `/`). Im Fahrplan Phase 4 in 4a, 4b und 4c teilen und 4a auf ✅ setzen. README: Status, Endpunkt `GET /api/documents` in der Tabelle, Abschnitt „Wissen einlesen“ mit den Befehlen, Python-Version auf 3.13+ korrigieren. Prüfen: Die Notizen sind von „00 Übersicht“ aus erreichbar.

## 10. Gesamtprüfung

- [x] 10.1 `pytest` ist grün (Live-Tests übersprungen), `pytest -m live` ist grün, die Testabdeckung liegt bei mindestens 97 %, `alembic check` meldet nichts, und `openspec validate add-document-store --strict` ist gültig.

## Workflow follow-up

- Commit, Push und PR macht der Entwickler selbst. Nach dem Merge die Änderung mit `/opsx:archive` archivieren und die Spec-Deltas übernehmen.
- 4b (`add-rag-search`: Suche, HNSW-Index, Tool `search_knowledge`) wird danach als eigene Änderung mit `/opsx:propose` angelegt.
