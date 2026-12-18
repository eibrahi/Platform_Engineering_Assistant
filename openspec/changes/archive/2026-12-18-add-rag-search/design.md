# Design

## Context

Aus 4a (`document-store`) ist schon vorhanden:
- `document_chunks.embedding` als `Vector(1536)` ohne Index
- in `pea_db` 194 Dokumente mit 518 Stücken aus zwei Repos
- `get_embedding_model()` in `app/llm.py`
- das Fixture `fake_embedder` (`CountingFakeEmbedding`) in den Tests

Für den Assistenten gilt:
- `build_tools(session_factory)` baut die Tools als Closures.
- `build_graph(checkpointer, model, session_factory)` baut die Tool-Schleife.
- Den Graph baut `app/main.py` einmal im Lifespan.
- `build_run_output()` schneidet den aktuellen Austausch nach der letzten `HumanMessage` heraus.

Auf dem Docker-Image läuft pgvector 0.8.6.

Motivation und Umfang: siehe proposal.md.

## Goals / Non-Goals

**Goals:**
- Suche und Tool teilen sich **eine** Service-Funktion. Endpunkt und Tool unterscheiden sich nur in der Ausgabe.
- Alles ist ohne Netz und ohne Kosten testbar, mit Fake-Embedding und Fake-Modell.
- Quellen kommen **strukturiert** aus dem Tool, nicht aus dem Text der Antwort herausgelesen.

**Non-Goals:**
- Hybride Suche (Volltext plus Vektor) und Reranking
- Mindest-Ähnlichkeit
- Quellen dauerhaft speichern
- Streaming

## Decisions

### 1. HNSW-Index mit `vector_cosine_ops`, im Modell deklariert

```python
Index('document_chunks_embedding_hnsw_idx', DocumentChunk.embedding,
      postgresql_using='hnsw',
      postgresql_with={'m': 16, 'ef_construction': 64},
      postgresql_ops={'embedding': 'vector_cosine_ops'})
```

- **Warum HNSW statt IVFFlat:** IVFFlat braucht beim Anlegen schon Daten, um seine Listen zu bilden. HNSW funktioniert auch mit einer leeren Tabelle, und die Ergebnisse sind besser.
- **Warum Kosinus:** OpenAI-Embeddings sind normiert. Kosinus ist die übliche Wahl, und der Live-Test aus 4a hat schon mit Kosinus gemessen.
- **Warum im Modell:** Steht der Index nur in der Migration, meldet `alembic check` ihn als Unterschied.
- Die Werte `m` und `ef_construction` sind die Standardwerte von pgvector und stehen nur zur Klarheit da.

### 2. Suche im Service, Abstand über pgvector-SQLAlchemy

`app/services/search.py`:
- `search_chunks(db, query_vector, limit, source, document_type)`: reine Datenbankabfrage
- `search_knowledge(db, embedder, query, ...)`: bettet die Frage ein (`embed_query`, ein Aufruf) und ruft `search_chunks`

```python
distance = DocumentChunk.embedding.cosine_distance(query_vector)
select(DocumentChunk, Document, distance.label('distance')) \
    .join(Document).where(...filter...).order_by(distance).limit(limit)
```

- **Ähnlichkeit = `1 - distance`**, auf 4 Stellen gerundet. Der Abstand liegt zwischen 0 und 2.
- **Treffer als `SearchHit`** (Pydantic, `app/schemas/search.py`), **ohne Embedding**. Die Abfrage selbst lädt das Embedding ebenfalls nicht. **Umsetzung:** Sie wählt einzelne Spalten statt ganzer Objekte, dann ist kein `defer()` nötig. Ein eigenes `search_statement()` liefert die Abfrage ohne sie auszuführen, das ist für den Test.
- **Falle (3.2):** Ein Test mit `EXPLAIN` und `enable_seqscan = off` war einzeln grün und im Gesamtlauf rot. Welchen Plan Postgres wählt, hängt von den Statistiken der Tabelle ab, also davon, welche Tests vorher liefen. Geprüft wird stattdessen, dass die Abfrage den Operator `<=>` benutzt. Dass der Index `vector_cosine_ops` hat, prüft der Test aus 1.1.
- **Nicht testbar:** die äußere Sortierung nach `relaxed_order` (Abschnitt 3). Bei wenigen Stücken nimmt Postgres den Seq Scan, und das Ergebnis ist ohnehin exakt sortiert.
- **Link:** `https://github.com/{source}/blob/{version}/{path}`, nur wenn `version` gesetzt ist. Annahme: `source` hat die Form „Owner/Repo“ bei GitHub, wie bei allen Einträgen in `sources.yaml`. Gebaut wird der Link in einer reinen Funktion `github_url()`.
- **Test-Trick:** Das Fake-Embedding liefert für denselben Text denselben Vektor. Wer nach dem genauen Text eines Stücks sucht, bekommt dieses Stück mit Ähnlichkeit 1.0 an erster Stelle. Die übrigen Fake-Vektoren sind zufällig, also nur das erste Ergebnis prüfen.

Verworfen wurde `PGVector` aus `langchain-postgres`: Es bringt eigene Tabellen mit und passt nicht zu `documents`/`document_chunks`.

### 3. Filter und HNSW

Mit `WHERE` auf `source` oder `document_type` kann ein HNSW-Index **zu wenige** Treffer liefern. Er sucht erst die `ef_search` (40) nächsten Stücke und filtert danach.
- Ab pgvector 0.8 gibt es dafür `SET LOCAL hnsw.iterative_scan = relaxed_order`: Der Index sucht weiter, bis genug Treffer da sind.
- Wir setzen das in `search_chunks`, wenn ein Filter gesetzt ist. Bei ~500 Stücken wählt Postgres ohnehin meist den Seq Scan, das Ergebnis ist dann exakt.
- **Konsequenz von `relaxed_order`:** Die Reihenfolge kann minimal abweichen. Deshalb sortieren wir in einer äußeren Abfrage noch einmal nach dem Abstand. Das ist die Empfehlung der pgvector-Doku.

### 4. Embedding-Modell als Parameter, wie das Chat-Modell

Endpunkt:
- Abhängigkeit `get_embedder()` in `app/routers/rag.py`, die `get_embedding_model()` ruft
- Tests ersetzen sie über `app.dependency_overrides`
- Den `RuntimeError` bei fehlendem Key fängt der Router ab und antwortet mit **503**. 500 wäre falsch: Am Request ist nichts kaputt, der Dienst ist nicht eingerichtet.

Tool:
- `build_tools(session_factory, embedder=None)` und `build_graph(..., embedder=None)`
- Ohne Angabe wird `get_embedding_model()` erst **beim Tool-Aufruf** geholt, genau wie das Chat-Modell im Node. Die App startet so auch ohne Key, und die Tests brauchen keinen.

### 5. Tool mit `response_format='content_and_artifact'`

```python
@tool(response_format='content_and_artifact')
def search_knowledge(query: str, document_type: str | None = None):
    ...
    return text_for_model, [hit.model_dump(mode='json') for hit in hits]
```

- **Content** ist das, was das Modell liest: nummerierter Text, etwa `[1] databricks/bundle-examples › README.md › Getting started` und darunter der Text des Stücks. Leere Liste: „Keine passenden Stellen in der Wissensbasis gefunden.“
- **Artifact** landet in `ToolMessage.artifact`. Das Modell sieht es **nicht**, die App kann es lesen.
- So kommen die Quellen strukturiert an. Die Alternative wäre, sie aus dem JSON-Text der Tool-Nachricht oder gar aus der Antwort herauszulesen.
- **Parameter des Tools: nur `query` und `document_type`, kein `source`.** Der Endpunkt behält den Filter auf das Repo, dort gibt ihn ein Mensch an.
  - **Fund aus dem Live-Test (8.1):** In 2 von 3 Läufen hat gpt-4.1-mini `source='Azure/terraform-azurerm-databricks'` **geraten**. Das Repo heißt `Azure/terraform-azurerm-avm-res-databricks-workspace`. Der Filter schloss damit alles aus, und die Suche war leer, obwohl die README da war. Das Modell kennt die Repo-Namen nicht, ein Filter, den es nur raten kann, schadet.
  - Verworfen: `source` behalten und bei leerem Ergebnis „versuche es ohne Filter“ melden. Das kostet bei jedem falschen Raten einen zusätzlichen Modellaufruf und behebt die Ursache nicht.
  - `document_type` bleibt, der Docstring nennt alle gültigen Werte. Ein Test hält die Liste im Einklang mit `knowledge/sources.yaml`.
- Das Tool liefert höchstens 5 Treffer (`MAX_SEARCH_HITS`). Bei bis zu 800 Token pro Stück sind das höchstens rund 4000 Token Kontext.
- **Achtung Checkpointer:** Das Artifact wird mit der `ToolMessage` im Checkpoint gespeichert, mitsamt dem Text der Stücke. Das ist erwünscht, so bleibt es nach einem Neustart erhalten, und die Größe ist überschaubar.

### 6. Quellen für `ChatResponse` aus dem aktuellen Austausch

- `extract_sources(messages)` in `app/services/agent_runs.py`, neben `build_run_output`. Die Funktion nutzt dieselbe Hilfe `_current_exchange()`.
- Sie sammelt aus allen `ToolMessage`s mit `name == 'search_knowledge'` die Artifacts.
- Doppelte entfernt sie anhand von `(document_id, chunk_index)` und behält die Reihenfolge des ersten Auftretens.
- `SourceRef` ist ein `SearchHit` ohne `content`: Die Antwort an die Oberfläche soll nicht 4000 Token Text mitschleppen.
- `ChatResponse.sources: list[SourceRef] = []`. Approve und Reject liefern weiter eine leere Liste. Nach einer Freigabe wird nicht gesucht.
- **Grenze:** `sources` enthält alle **gefundenen** Treffer, nicht nur die, die der Assistent zitiert. Welche er tatsächlich benutzt hat, steht nur im Text. Die Oberfläche nennt die Liste deshalb „Quellen“ mit der Ähnlichkeit dazu, nicht „zitiert“.

### 7. System-Prompt

Neuer Block „Wissensbasis“:
- Bei Fragen zu Terraform, Databricks, Azure-Modulen (AVM) und Asset Bundles zuerst `search_knowledge` aufrufen.
- Die genutzten Quellen am Ende als „Quellen: Repo › Pfad“ nennen.
- Nur Inhalte aus den Treffern als Quelle ausgeben.
- Passt nichts, sagen, dass die Wissensbasis dazu nichts enthält. Allgemeines Wissen darf er dann klar als solches kennzeichnen.

Ob das Modell die Regeln befolgt, prüft **ein** Live-Test (wie in Schritt 7). Die übrigen Tests prüfen mit dem Fake-Modell die Mechanik: Tool-Aufruf, Artifact und `sources`.

### 8. Überschriften bereinigen

`clean_heading(text)` in `chunking.py` ist eine reine Funktion und wird nur auf `meta['headings']` angewendet:
1. HTML-Tags entfernen: `<[^>]+>`
2. Markdown-Links `[Text](Ziel)` auf `Text` kürzen
3. Backslash-Escapes auflösen: `\_` wird zu `_`
4. Leerraum zusammenfassen und trimmen

- Ist danach nichts übrig (eine Überschrift nur aus einem Anker), bleibt der Originaltext stehen. Eine leere Überschrift wäre schlechter als eine hässliche.
- Der **Text des Stücks** bleibt unverändert. Das Embedding sieht den Originaltext, und an der Stelle stört der Anker nicht.

### 9. `CHUNKER_VERSION` geht in den Hash ein

- `CHUNKER_VERSION = 2` steht in `chunking.py`. Die Regeln aus 4a gelten rückwirkend als Version 1.
- `content_hash(content)` wird zu `sha256(f'chunker-v{CHUNKER_VERSION}\n' + content)`.
- Beim ersten Lauf nach der Umstellung passt kein gespeicherter Hash mehr. Jede Datei gilt also als geändert und wird neu zerlegt und eingebettet. Genau das ist gewollt.
- **Verworfen: eine eigene Spalte `chunker_version`.** Sie bräuchte eine Migration und einen zweiten Vergleich, gewonnen wäre nichts. Die Spalte `content_hash` heißt weiter so, im Docstring steht, dass die Regelversion mit eingeht.
- **Verworfen: `--force`.** Es löst dasselbe Problem nur, wenn man daran denkt. Die Version vergisst man beim Ändern der Regeln seltener, wenn ein Kommentar direkt über den Regeln daran erinnert.
- Der Probelauf ist davon nicht betroffen, er vergleicht keine Hashes.

### 10. Quellen in Streamlit

- Jede Assistenten-Nachricht in `st.session_state.messages` bekommt optional `sources`.
- Beim Zeichnen des Verlaufs steht unter jeder Nachricht mit Quellen ein `st.expander('Quellen (n)')`.
- Jede Zeile ist ein Markdown-Link `[Repo › Pfad › Überschrift](url)` mit Ähnlichkeit. Ohne Link steht nur der Text da.
- Die Oberfläche spricht weiter nur mit `/api/assistant`. Die Quellen kommen mit der Chat-Antwort, ein Aufruf von `/api/rag/search` ist nicht nötig.

## Risks / Trade-offs

- [Das Modell sucht nicht oder zitiert erfundene Pfade] → Prompt-Regeln, ein Live-Test, und `sources` zeigt unabhängig vom Text, was wirklich gefunden wurde.
- [Schwache Treffer sehen aus wie gute] → Die Ähnlichkeit steht im Tool-Text und in der Oberfläche. Eine Mindest-Ähnlichkeit kommt erst, wenn echte Werte gemessen sind (siehe Open Questions).
- [Nach dem Deploy sind die alten Stücke noch nicht neu eingelesen] → Die Suche funktioniert trotzdem, nur die Überschriften sind noch unbereinigt. Neu einlesen ist eine eigene Aufgabe.
- [`relaxed_order` und `SET LOCAL` gelten bis zum Ende der Transaktion] → `SET LOCAL` statt `SET`, der Wert verschwindet mit dem Commit oder Rollback. Im Test rollt das Fixture ohnehin zurück.
- [Artifacts machen Checkpoints größer] → höchstens 5 Stücke pro Suche. Akzeptiert.

## Migration Plan

1. `alembic upgrade head` legt den HNSW-Index an. Bei 518 Stücken dauert das unter einer Sekunde.
2. `python scripts/ingest_repos.py --repos-dir … --dry-run`, danach ohne `--dry-run`. Weil sich die Regelversion geändert hat, werden alle Dateien neu eingebettet. Das kostet etwa 0,2 Cent.
3. Rückweg: `alembic downgrade -1` entfernt nur den Index. Die Hashes mit Version 2 bleiben gültig.

## Open Questions

- Ab welcher Ähnlichkeit ist ein Treffer brauchbar? Erst nach dem echten Einlesen messbar. Die Werte kommen als Notiz in diese Datei und sind die Grundlage für eine Mindest-Ähnlichkeit in einer späteren Änderung.

  **Gemessen (8.2, 18.12.2026)** mit `pea_db` (194 Dokumente, 518 Stücke, `CHUNKER_VERSION = 2`) über `POST /api/rag/search`, je die 5 besten Treffer:

  | Frage | Ähnlichkeit | Treffer |
  |---|---|---|
  | „Welche Eingaben verlangt das Workspace-Modul?“ | 0,357 – 0,420 | `locals.tf`, README › Required Inputs › name, README › Optional Inputs, `variables.tf`: alle aus dem richtigen Repo |
  | „Wie deploye ich ein Bundle in die Umgebung prod?“ | 0,458 – 0,480 | `targets` in `databricks.yml`, README › Deploy and run, README › Deploying assets: alle passend |
  | „Rezept für Apfelkuchen“ (fremdes Thema) | 0,119 – 0,133 | irgendetwas |

  - Passende Treffer liegen bei **0,35 bis 0,5**, ein fremdes Thema bei **0,12 bis 0,13**. Der Abstand ist groß. Eine Mindest-Ähnlichkeit um **0,25** würde Unpassendes abschneiden, ohne Treffer zu verlieren. Für eine Entscheidung sind drei Fragen aber zu wenig, deshalb vorerst keine.
  - Die Werte sind deutlich niedriger als die 0,808 aus dem Live-Test in 4a. Dort wurden zwei kurze Sätze verglichen, hier eine kurze deutsche Frage mit englischen Stücken von bis zu 800 Token. Absolute Werte sind also nur innerhalb einer Wissensbasis vergleichbar.
  - Bei Frage 1 liegt `locals.tf` vor der README mit „Required Inputs“. Der Code des Moduls ist der Frage nach „Eingaben“ ähnlich genug. Für das Modell reicht es, die README ist unter den 5 Treffern.
