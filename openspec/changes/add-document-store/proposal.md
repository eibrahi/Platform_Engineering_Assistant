# Proposal

## Why

Der Assistent soll später Deployment-Pläne für Databricks auf Azure erstellen und Lösungen für Incidents vorschlagen. Bisher kennt er dafür nur die eigene Datenbank (Plattformen, Incidents) und das, was das Modell zufällig weiß. Die maßgeblichen Quellen sind aber öffentliche GitHub-Repositories: die Terraform-Provider von Databricks und AzureRM, die Azure Verified Modules (AVM) und die Beispiele für Databricks Asset Bundles.

Damit der Assistent sich in 4b auf diese Quellen stützen kann, müssen sie zuerst **auffindbar gespeichert** sein: in Stücke zerlegt, mit Embeddings, in Postgres mit pgvector. Das ist die Grundlage für RAG (Phase 4). Runbooks gibt es noch nicht, sie kommen später in dieselben Tabellen.

## What Changes

- **pgvector aktivieren:** Eine Migration legt die Extension `vector` an. Das Python-Paket `pgvector` kommt in `requirements.txt`.
- **Tabelle `documents` erweitern:** Pro Datei aus einem Repo gibt es ein Dokument mit Repo (`source`), Pfad im Repo (`path`), Commit-Hash (`version`), Typ (`document_type`), Inhalt und einem Hash des Inhalts, um Änderungen zu erkennen.
- **Neue Tabelle `document_chunks`:** die Stücke eines Dokuments mit Reihenfolge, Text, Zusatzangaben (zum Beispiel Überschrift oder Terraform-Block) und einem Embedding mit 1536 Dimensionen.
- **Zerlegen in Stücke (Chunking)** je nach Dateiart: Markdown an Überschriften, Terraform an Blöcken (`resource`, `module`, `variable` …), YAML an Schlüsseln der obersten Ebene. Zu lange Stücke werden weiter geteilt.
- **Embeddings** mit OpenAI `text-embedding-3-small`. Das Modell ist über `OPENAI_EMBEDDING_MODEL` einstellbar.
- **Einlesen aus lokalen Klonen:**
  - Das Skript `scripts/ingest_repos.py` liest die Konfiguration `knowledge/sources.yaml`. Sie legt pro Repo fest: welche Pfade aufgenommen werden, welcher `document_type` gilt und ob das Repo aktiv ist.
  - Unveränderte Dateien werden übersprungen, geänderte ersetzt. Dateien, die es im Repo nicht mehr gibt, werden gelöscht.
  - Ein fehlender Klon ergibt eine Warnung, aber keinen Abbruch.
  - Ein **Probelauf** (`--dry-run`) zeigt Dateien, Stücke und die geschätzten Kosten, ohne Embeddings zu berechnen.
- **Zum Start nur zwei kleine Repos aktiv:** das AVM-Modul für den Databricks-Workspace und `databricks/bundle-examples`. Die übrigen Repos stehen schon in der Konfiguration, sind aber abgeschaltet.
- **Lese-API:** `GET /api/documents` (Liste mit Filtern) und `GET /api/documents/{id}` (mit den Stücken, ohne die Vektoren). Schreibende Endpunkte gibt es nicht, eingelesen wird nur über das Skript.
- **Tests** mit einem festen Fake-Embedding, das kein Geld kostet und kein Netz braucht, dazu Live-Tests mit dem echten Embedding-Modell unter dem Marker `live`.

**Nicht in dieser Änderung:**
- die Suche (`POST /api/rag/search`), der HNSW-Index und ein Tool für den Assistenten. Das kommt in 4b.
- gelöste Incidents als Wissen (4c) und Runbooks.

## Capabilities

### New Capabilities
- `document-store`: Wissensquellen einlesen, in Stücke zerlegen, mit Embeddings speichern, aktuell halten und über die API ansehen.

### Modified Capabilities
- keine

## Impact

- **Datenbank:**
  - neue Migration: Extension `vector`, neue Spalten in `documents` (`path`, `content_hash`, `updated_at`, eindeutig über `source` und `path`), neue Tabelle `document_chunks`
  - Die Tabelle `documents` ist in `pea_db` und `pea_test` leer. Es gehen also keine Daten verloren.
- **Code:**
  - `app/models.py`
  - `app/llm.py` mit `get_embedding_model()`
  - `app/config.py` mit `openai_embedding_model`
  - neu: `app/services/chunking.py`, `app/services/documents.py`, `app/schemas/document.py`, `app/routers/documents.py`, `scripts/ingest_repos.py`, `knowledge/sources.yaml`
  - `app/main.py` bindet den neuen Router ein
- **Abhängigkeiten:**
  - neu: `pgvector`
  - schon installiert und jetzt ausdrücklich genutzt: `PyYAML` und `tiktoken`. Beide kommen in `requirements.txt`.
- **Kosten:** Embeddings kosten Geld, aber wenig. Der Probelauf zeigt die Schätzung vor jedem echten Lauf.
- **Konfiguration:** `.env.example` bekommt `OPENAI_EMBEDDING_MODEL`. Die Repos klont der Benutzer selbst in einen Ordner außerhalb des Projekts, der Pfad wird dem Skript übergeben.
