# Design

## Context

Den Grund für diese Änderung beschreibt proposal.md unter „Why“. Hier nur der Ist-Zustand, der den Ansatz bestimmt.

- **Tabelle `documents`:** gibt es seit der ersten Migration, mit `title`, `source` (100 Zeichen), `document_type`, `version` (50 Zeichen), `content` und `created_at`. Sie ist in `pea_db` und `pea_test` leer und wird bisher von keinem Code benutzt. Im Modell steht nur der Hinweis „Chunks mit `embedding = Vector(1536)` in eigener Tabelle“.
- **Datenbank:** Das Docker-Image ist `pgvector/pgvector:pg17`. Die Extension `vector` 0.8.6 ist verfügbar, aber in keiner der beiden Datenbanken angelegt. Der Benutzer `pea_app` ist Superuser und darf die Extension anlegen.
- **Pakete:** Das Python-Paket `pgvector` fehlt. `PyYAML` und `tiktoken` sind schon als Abhängigkeiten anderer Pakete installiert. `langchain-openai` bringt `OpenAIEmbeddings` mit, `langchain-core` bringt `DeterministicFakeEmbedding`.
- **Muster im Projekt:**
  - Die Fachlogik liegt in `app/services/` und hängt nicht an FastAPI.
  - Router nutzen `DbSession` und `CurrentUser` aus `app/routers/common.py`. Ohne gültigen `X-User-Id` antwortet `CurrentUser` mit 403.
  - `app/llm.py` baut die Modelle aus den Settings und meldet fehlende Einstellungen mit einem `RuntimeError`.
- **Tests:**
  - Zu Beginn jeder Sitzung läuft `alembic downgrade base` und danach `upgrade head`. Jede Migration muss also sauber zurück- und vorwärtslaufen.
  - Live-Tests tragen den Marker `live` und laufen nur mit `pytest -m live`.

## Goals / Non-Goals

**Goals:**
- Erneutes Einlesen ist **idempotent**: Ein zweiter Lauf ohne Änderung kostet nichts und ändert nichts.
- Das Zerlegen in Stücke ist eine **reine Funktion** ohne Datenbank und ohne Netz. Sie lässt sich mit kurzen Beispieltexten testen.
- Vor jedem Lauf, der Geld kostet, kann man mit dem Probelauf sehen, wie viel er kosten würde.

**Non-Goals:**
- keine Suche, kein Vektor-Index und kein Tool für den Assistenten (4b)
- kein Klonen oder Aktualisieren der Repos durch die App. Der Benutzer klont selbst, die App braucht weder Netz zu GitHub noch ein Token.
- kein Einlesen über die API und keine Hintergrund-Jobs
- keine Unterstützung für Binärdateien, Bilder oder Notebooks (`.ipynb`)

## Decisions

### 1. Eine Datei = ein Dokument, erkannt an Quelle und Pfad
`documents` bekommt drei neue Spalten:
- **`path`** (String 500): der Pfad im Repo, zum Beispiel `examples/default/main.tf`
- **`content_hash`** (String 64): SHA-256 des Inhalts
- **`updated_at`**

Dazu kommt ein Unique-Constraint auf `(source, path)`. `source` ist der Repo-Name wie `Azure/terraform-azurerm-avm-res-databricks-workspace`. Diese Spalte wird auf 200 Zeichen verlängert, denn 100 reichen für lange Repo-Namen knapp nicht. `version` ist der Commit-Hash des Klons (40 Zeichen). `title` bleibt und bekommt den Dateinamen.

**Warum ein eigener Hash und nicht der Commit-Hash?** Ein neuer Commit ändert meist nur wenige Dateien. Mit dem Commit-Hash allein müsste man bei jedem Commit **alle** Dateien neu einbetten. Der Hash pro Datei erkennt genau die geänderten.

- **Alternative:** Dateien mit `git diff` zwischen zwei Commits finden. Das ist genauer bei Umbenennungen, braucht aber den alten Commit-Stand und mehr Git-Logik. Der Hash ist einfacher und genügt hier.

### 2. Neue Tabelle `document_chunks`
| Spalte | Typ |
|---|---|
| `id` | Primärschlüssel |
| `document_id` | FK auf `documents.id`, **`ON DELETE CASCADE`** |
| `chunk_index` | int, ab 0 |
| `content` | Text |
| `token_count` | int |
| `meta` | JSONB, zum Beispiel `{"headings": ["Usage", "Inputs"]}` oder `{"block": "resource azurerm_databricks_workspace.this"}` |
| `embedding` | `Vector(1536)` |

Dazu kommt ein Unique-Constraint auf `(document_id, chunk_index)`.

- `ON DELETE CASCADE` in der Datenbank **und** `cascade='all, delete-orphan'` an der Beziehung im Modell. So verschwinden die Stücke beim Ersetzen und beim Löschen ohne eigene Schleife.
- Die Spalte heißt `meta` und nicht `metadata`, denn `metadata` ist in SQLAlchemy-Modellen reserviert, als `Base.metadata`.
- **Kein HNSW-Index in 4a.** Er gehört zur Suche und wird in 4b angelegt, wenn man ihn auch messen kann.

### 3. Migration mit Extension
Die Migration beginnt mit `op.execute('CREATE EXTENSION IF NOT EXISTS vector')`.

`downgrade` löscht die Tabelle und die Spalten, **nicht** aber die Extension. Die Tests machen bei jedem Lauf `downgrade base` und `upgrade head`, und `IF NOT EXISTS` sorgt dafür, dass das Anlegen beim zweiten Mal nicht scheitert. Würde `downgrade` die Extension löschen, wäre das auch in Ordnung, aber unnötig.

**Falle:** Autogenerate schreibt `pgvector.sqlalchemy.vector.VECTOR(dim=1536)` in die Migration, ohne `import pgvector` oben in der Datei. Den Import muss man selbst ergänzen.

### 4. Zerlegen: eigene reine Funktionen
`app/services/chunking.py` mit `chunk_text(text, kind) -> list[Chunk]`. `Chunk` enthält `content`, `token_count` und `meta`. Welche Art eine Datei ist, ergibt sich aus der Endung:

| Art | Endungen | Teilt an |
|---|---|---|
| `markdown` | `.md` | Zeilen, die mit `#` bis `###` beginnen. Das Stück merkt sich den Überschriften-Pfad. |
| `terraform` | `.tf`, `.tfvars` | Zeilen in Spalte 0, die einen Block beginnen (`resource`, `data`, `module`, `variable`, `output`, `locals`, `provider`, `terraform`) |
| `yaml` | `.yml`, `.yaml` | Schlüssel der obersten Ebene (Zeile in Spalte 0 mit `key:`) |
| `text` | alles andere | Leerzeilen |

**Ablauf für alle Arten:**
1. An den Grenzen der jeweiligen Art in **Abschnitte** teilen.
2. Benachbarte Abschnitte **zusammenfassen**, solange das Stück höchstens `MAX_TOKENS = 800` hat.
   - **Ausnahme Markdown:** Hier wird nie über eine Überschrift hinweg zusammengefasst. Jedes Stück beginnt an einer Überschrift, auch wenn zwei Kapitel zusammen klein genug wären. So verlangt es das Szenario „Zwei Abschnitte“, und ein Suchtreffer gehört so immer zu genau einem Kapitel. Bemerkt bei Aufgabe 3.2.
   - Ein Abschnitt mit weniger als 30 Token (`MIN_SECTION_TOKENS`) wird kein eigenes Stück, wenn danach eines seiner Unterkapitel folgt. Er steht dann am Anfang dieses Unterkapitels. Das gilt auch für eine Überschrift ganz ohne Text. Beispiele sind `## Inputs` direkt vor `### location` oder der Textbaustein von terraform-docs „`## Required Inputs` / The following input variables are required:“ (11 Token). Vor ein **Nachbarkapitel** wandert so ein Abschnitt nicht, sonst stünde er unter der falschen Überschrift: „`## Outputs` / No outputs.“ bleibt allein.
     - Bemerkt beim Probelauf in Aufgabe 8.1: 31 von 172 Stücken im AVM-Repo hatten weniger als 20 Token, danach sind es noch 11. Das sind nur Sätze wie „No outputs.“ unter ihrer eigenen Überschrift.
3. Ist ein einzelner Abschnitt zu groß, an Leerzeilen teilen, notfalls an Zeilen. Hat er gar keinen Zeilenumbruch, zum Beispiel bei minifiziertem JSON, wird er in der Mitte halbiert, bis jedes Teil passt. Diese Stufe kam bei Aufgabe 3.1 dazu, damit die Grenze von 800 Token immer gilt.
4. Leere Stücke entfallen.

**Terraform und YAML im Detail** (bei den Aufgaben 3.3 und 3.4 ergänzt):
- Kommentarzeilen direkt über einem Block, ohne Leerzeile dazwischen, gehören zu diesem Block.
- Text vor dem ersten Block, etwa ein Lizenz-Kommentar, gehört zum ersten Block.
- Liegen mehrere Blöcke in einem Stück, nennt `meta['block']` den ersten. `meta['blocks']` listet alle Blöcke des Stücks auf.
- YAML (Aufgabe 3.4) teilt nach denselben Regeln, nur an Schlüsseln statt Blöcken: `meta['key']` nennt den ersten Schlüssel, `meta['keys']` alle. Die Endung wird ohne Rücksicht auf Groß- und Kleinschreibung erkannt, `.YAML` gilt also auch.

Gezählt wird mit `tiktoken` und der Kodierung `cl100k_base`, derselben wie bei `text-embedding-3-small`.

**Warum 800 Token?** Kleine Stücke treffen bei der Suche genauer, große haben mehr Zusammenhang. 800 passt für eine typische Terraform-Ressource oder einen README-Abschnitt. Die Zahl ist eine Konstante und lässt sich nach 4b anpassen.

- **Alternative:** `langchain-text-splitters` (`MarkdownHeaderTextSplitter` und `RecursiveCharacterTextSplitter`). Das ist weniger Code, kennt aber kein Terraform, und die eigentliche Idee steckt dann in einer Bibliothek. Weil das Projekt dem Lernen dient, schreiben wir die Funktionen selbst. Sie bleiben kurz.

### 5. Embeddings über eine Schnittstelle mit Fake für Tests
`app/llm.py` bekommt `get_embedding_model()`. Die Funktion liefert `OpenAIEmbeddings(model=settings.openai_embedding_model, api_key=…)`. Der Standardwert für das Modell ist `text-embedding-3-small`. Fehlt `OPENAI_API_KEY`, wirft sie einen `RuntimeError` mit dem Namen der Variablen, genau wie `get_chat_model()`.

Der Service bekommt das Embedding-Modell **als Parameter** (`embedder`), so wie `build_graph` das Chat-Modell bekommt. Die Tests übergeben `DeterministicFakeEmbedding(size=1536)`. Es liefert für denselben Text immer denselben Vektor und kostet nichts.

Zusätzlich zählt ein kleiner Test-Wrapper die Aufrufe. Damit lässt sich das Szenario „zweiter Lauf berechnet kein Embedding“ prüfen.

Für viele Stücke ruft der Service `embed_documents([...])` einmal pro Datei auf und nicht einmal pro Stück.

### 6. Einlesen: Service plus dünnes Skript
**`app/services/documents.py`:**
- `ingest_file(db, source, path, content, version, document_type, embedder) -> 'created' | 'updated' | 'unchanged'`
  - Hash vergleichen.
  - Ist die Datei unverändert, sofort `'unchanged'` zurückgeben, **ohne** das Embedding-Modell aufzurufen.
  - Sonst zerlegen, einbetten und die Stücke ersetzen.
  - **Falle beim Ersetzen** (bemerkt bei Aufgabe 4.2): Weist man einfach `document.chunks = neue` zu, schreibt SQLAlchemy beim `flush()` die neuen Stücke **vor** dem Löschen der alten. Dann ist `(document_id, chunk_index)` doppelt, und es gibt eine `UniqueViolation`. Deshalb wird zuerst `chunks.clear()` und `flush()` aufgerufen, erst danach kommen die neuen Stücke dazu. Eingebettet wird vorher: Scheitert der Aufruf an OpenAI, ist noch nichts verändert.
- `remove_missing(db, source, keep_paths) -> int`: löscht die Dokumente der Quelle, deren Pfad nicht in `keep_paths` steht.
- `list_documents(...)` und `get_document(...)` für die API

**`scripts/ingest_repos.py`** mit `argparse`:
- Parameter `--repos-dir`, `--sources` (Standard `knowledge/sources.yaml`), `--only <name>` und `--dry-run`
- Pro aktivem Repo:
  1. Ordner prüfen.
  2. `git -C <ordner> rev-parse HEAD` für die Version.
  3. Dateien mit den Mustern auswählen.
  4. `ingest_file` pro Datei, dann `remove_missing`.
  5. `commit()` **pro Repo**, damit ein Fehler in Repo 2 die Arbeit an Repo 1 nicht verwirft.
- Am Ende eine Übersicht pro Repo: neu, geändert, unverändert, gelöscht.

Das Skript selbst hat kaum Logik. Die Tests prüfen deshalb vor allem den Service und eine Funktion `ingest_repo(db, repo_config, repo_path, embedder, dry_run)`. Diese Funktion liegt im Service, damit der Test keinen Prozess starten muss.

**Umsetzung** (Aufgabe 5.2):
- Auch die Schleife über die Repos liegt im Service, als `ingest_repos(db, repos, repos_dir, embedder)`. Sonst ließe sich das Szenario „Ein Klon fehlt“ nicht ohne Prozessstart testen. Sie ist die **einzige Stelle im Service, die `commit()` aufruft**, einmal pro Repo. Das Skript ruft nur noch diese Funktion auf.
- `ingest_repo` liefert eine `RepoSummary` mit diesen Feldern: Dateien, neu, geändert, unverändert, gelöscht, übersprungen.
- Ein fehlender Klon erzeugt eine Warnung über `logging` mit dem Namen des Repos. Die Spalte `status` ist dann `missing`, und es wird nichts gelöscht.
- Binärdateien werden übersprungen und gezählt, statt den Lauf abzubrechen. Das gilt für Dateien ohne gültiges UTF-8 und für Dateien mit `\x00`, das Postgres in `TEXT` nicht speichern kann. Ihre alten Dokumente bleiben erhalten.
- Ist ein Ordner kein Git-Klon, bricht der Lauf mit einer klaren Meldung ab, statt `version` leer zu lassen.
- **Falle** (bemerkt bei Aufgabe 5.2): `fileConfig()` in `migrations/env.py` schaltet ohne `disable_existing_loggers=False` alle Logger ab, die es schon gibt. Da die Tests zu Beginn `alembic upgrade` ausführen, kam die Warnung nie an. Behoben in `env.py`.

**Fehlende Einstellungen:** Das Skript ruft `get_embedding_model()` auf, **bevor** es die erste Datei anfasst. So bricht es ohne Key sofort ab. Im Probelauf ruft es die Funktion nicht auf.

**Skript** (Aufgabe 5.4):
- `main(argv, session_factory, make_embedder)` liefert den Exit-Code. Die Tests ersetzen die Session durch die Test-Session und das Modell durch das Fake.
- `--only` wählt nur unter den **aktiven** Repos. Ein abgeschaltetes Repo lässt sich so nicht nebenbei einschalten. Bei einem unbekannten Namen bricht das Skript ab und listet die aktiven Repos auf.
- Weil das Skript als `python scripts/ingest_repos.py` laufen soll, trägt es den Projektordner selbst in `sys.path` ein.

### 7. Konfiguration `knowledge/sources.yaml`
```yaml
repos:
  - name: Azure/terraform-azurerm-avm-res-databricks-workspace
    dir: terraform-azurerm-avm-res-databricks-workspace   # relativ zu --repos-dir
    document_type: terraform_module
    enabled: true
    include: ["*.tf", "README.md", "examples/**/*.tf", "examples/**/*.md"]
    exclude: []
  - name: databricks/bundle-examples
    dir: bundle-examples
    document_type: bundle_example
    enabled: true
    include: ["**/databricks.yml", "**/resources/*.yml", "**/README.md"]
    exclude: []
  # weitere Repos mit enabled: false (Provider-Doku, AVM-Index, CLI, MLOps Stacks …)
```
- Die Muster werden auf den **Pfad relativ zum Repo** angewendet, mit `/` als Trenner, auch unter Windows. Dafür nutzen wir `pathlib.PurePosixPath.full_match` (Python 3.13+). Es versteht `**`.
- `*` überspringt keinen `/`: `*.tf` passt nur auf `.tf`-Dateien im Wurzelordner des Repos, `**/*.tf` auf alle. Ausprobiert mit Python 3.14: `PurePosixPath('a/main.tf').full_match('*.tf')` ist `False`, `PurePosixPath('databricks.yml').full_match('**/databricks.yml')` ist `True`.
- Zusätzlich zu `exclude` gelten immer `.git/**` und `**/node_modules/**`, auch wenn ein Repo eigene Ausschlüsse hat. Beim Durchsuchen werden diese Ordner gar nicht erst betreten, das spart bei großen Klonen Zeit.
- Die übrigen Repos aus der Liste des Benutzers stehen schon mit `enabled: false` in der Datei, jeweils mit sinnvollen Mustern. Bei den Providern sind das die Ressourcen-Dokumentation, nicht der Go-Code. Für das noch nicht vorhandene Access-Connector-Modul steht ein Kommentar dabei.
- Die Konfiguration wird mit einem kleinen Pydantic-Modell geprüft. Ein Tippfehler wie `enabeld` fällt dann sofort auf, statt still ignoriert zu werden.
- **Umsetzung** (Aufgabe 5.1): Modell, Laden und Dateiauswahl stehen in `app/services/sources.py`.
  - `enabled` ist ein Pflichtfeld ohne Standardwert. Wer Kosten verursacht, soll es ausdrücklich hinschreiben.
  - Doppelte Repo-Namen sind ein Fehler.
  - Die Muster unterscheiden Groß- und Kleinschreibung, auf jedem Betriebssystem gleich.
  - Die Doku des azurerm-Providers endet auf `.html.markdown`. Deshalb gilt auch `.markdown` als Art `markdown`.
  - AVM-Module enthalten pro Beispiel `_header.md` und `_footer.md`. Das sind Vorlagen von terraform-docs, deren Inhalt schon in der erzeugten `README.md` steht. Sie werden ausgeschlossen, damit die Suche nichts doppelt findet. Bemerkt bei Aufgabe 8.1.

### 8. Probelauf und Kosten
`--dry-run` liest und zerlegt die Dateien und zählt die Token. Es berechnet keine Embeddings und öffnet keine schreibende Transaktion.

Die Kosten sind `Token / 1_000_000 × PREIS_PRO_MIO`. Der Preis steht als Konstante im Skript, mit Datum als Kommentar, Stand bei der Planung: 0,02 US-Dollar pro Million Token für `text-embedding-3-small`. Es ist eine Schätzung, die Rechnung kommt von OpenAI.

Der Probelauf berücksichtigt **nicht**, welche Dateien unverändert sind. Er zeigt also die Kosten für ein **vollständiges** Einlesen, die obere Grenze.

**Umsetzung** (Aufgabe 5.3):
- Der Probelauf ist eine eigene Funktion `estimate_repos(repos, repos_dir)` im Service, kein Schalter `dry_run` in `ingest_repo`. Sie bekommt **weder Datenbank noch Embedding-Modell** als Parameter. Dass sie nichts speichert und nichts kostet, folgt so schon aus ihrer Signatur und nicht erst aus einem `if`.
- Sie zerlegt mit denselben Funktionen wie das echte Einlesen. Die Zahl der Stücke stimmt also überein.
- Der Preis steht deshalb als Konstante `EMBEDDING_PRICE_PER_MILLION_USD` im Service, nicht im Skript. `RepoEstimate.cost_usd` rechnet damit.

### 9. Lese-API
`app/routers/documents.py` mit dem Präfix `/api/documents`:
- **`GET ''`:** Parameter `source` und `document_type`. Antwort ist `DocumentRead` ohne `content`, mit `chunk_count`. Die Anzahl der Stücke kommt per Unterabfrage mit `count()`, nicht durch Laden aller Stücke.
- **`GET '/{id}'`:** Antwort ist `DocumentDetail` mit `content` und `chunks: list[ChunkRead]` (Position, Text, Token, `meta`). **Ohne** `embedding`: 1536 Zahlen pro Stück würden die Antwort aufblähen und niemandem helfen.
- Beide Endpunkte verlangen `CurrentUser`. Die Repos sind zwar öffentlich, aber später kommen interne Runbooks dazu.
- Ein `POST` gibt es nicht. FastAPI antwortet dann von selbst mit 405.
- **Sortierung** (Aufgabe 6.1): `lower(source)` und `lower(path)` mit `COLLATE "C"`. Ohne diese Angabe hinge die Reihenfolge von der Collation der Datenbank ab. Bei uns ist das `en_US.utf8`, und die sortiert ohne Rücksicht auf Groß- und Kleinschreibung. So ist die Reihenfolge auf jeder Datenbank gleich und trotzdem gut lesbar, wie die Dateiliste auf GitHub.
- Die Liste fragt nur die benötigten Spalten ab, ohne `content`. Der Service liefert Zeilen (`Row`), und `DocumentRead` liest sie mit `from_attributes`.
- „Ohne gültigen Benutzer“ heißt wie im übrigen Projekt: Ein unbekannter `X-User-Id` ergibt 403. Fehlt der Header ganz, antwortet FastAPI mit 422.

### 10. Live-Tests
In `tests/test_live_embeddings.py`, mit dem Marker `live`:
1. Das echte Embedding-Modell liefert 1536 Werte.
2. Zwei Texte mit derselben Bedeutung liegen näher beieinander (Kosinus) als ein Text über ein fremdes Thema. Zum Beispiel: „Databricks-Workspace in West Europe anlegen“ und „azurerm_databricks_workspace mit location westeurope“ gegen „Rezept für Apfelkuchen“.

Die Tests prüfen Struktur und Reihenfolge, nie feste Zahlen.

**Ergebnis** (Aufgabe 7.1, 17.12.2026): `pytest -m live tests/test_live_embeddings.py` war dreimal hintereinander grün, je 2 passed. Die Kosinus-Werte lagen weit auseinander: verwandt 0,808, Workspace gegen Apfelkuchen 0,097 bzw. 0,124. Der Test ist also nicht knapp, sondern deutlich. Das Fixture läuft mit `scope='module'`, ein Lauf braucht deshalb nur einen Aufruf.

## Risks / Trade-offs

- [Die Muster passen nicht zur tatsächlichen Struktur eines Repos] → Erst den Probelauf ansehen: Er nennt die Zahl der Dateien pro Repo. Zum Start sind nur zwei kleine Repos aktiv.
- [Große Repos wie die azurerm-Doku erzeugen viele Stücke und Kosten] → abgeschaltet, bis 4b zeigt, dass die Stücke gut geschnitten sind. Vorher immer den Probelauf.
- [Terraform-Erkennung per Zeilenanfang statt echtem HCL-Parser] → Bei normal formatiertem Code (`terraform fmt`) beginnen Blöcke der obersten Ebene immer in Spalte 0. Ausnahmen werden notfalls an Leerzeilen geteilt, das Ergebnis ist schlechter, aber nicht falsch.
- [`PurePosixPath.full_match` gibt es erst ab Python 3.13] → Das Projekt nutzt Python 3.14. In der README steht noch „3.12+“, das wird angepasst.
- [Fehler mitten im Einlesen] → `commit()` pro Repo. Ein abgebrochener Lauf lässt höchstens das aktuelle Repo unvollständig, und der nächste Lauf holt es dank Hash-Vergleich nach.
- [Lizenzen der Repos] → Alle sind öffentlich (Apache-2.0 bzw. MPL-2.0). Wir speichern Quelle und Pfad zu jedem Stück, für die Quellenangaben in 4b.
- [Preis für Embeddings ändert sich] → Der Preis ist eine Konstante mit Datum. Es bleibt eine Schätzung.

## Migration Plan

1. `pip install pgvector`, Version in `requirements.txt`
2. `alembic upgrade head` in `pea_db`. Die Tests bauen `pea_test` von selbst neu auf.
3. Die beiden aktiven Repos klonen, zum Beispiel nach `C:\Users\<name>\repos-knowledge\`
4. `python scripts/ingest_repos.py --repos-dir <ordner> --dry-run`, dann ohne `--dry-run`

**Zurück:** `alembic downgrade -1` entfernt Tabelle und Spalten. Die Extension bleibt, sie stört nicht.
