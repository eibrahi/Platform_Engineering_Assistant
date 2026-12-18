<h1 align="center">Platform Engineering Assistant</h1>

<h3 align="center">Technologie-Stack (umgesetzt und geplant)</h3>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL" />
  <img src="https://img.shields.io/badge/pgvector-4169E1?style=flat-square" alt="pgvector" />
  <img src="https://img.shields.io/badge/Azure-0078D4?style=flat-square" alt="Microsoft Azure" />
  <img src="https://img.shields.io/badge/Databricks-FF3621?style=flat-square&logo=databricks&logoColor=white" alt="Databricks" />
  <img src="https://img.shields.io/badge/Terraform-844FBA?style=flat-square&logo=terraform&logoColor=white" alt="Terraform" />
  <img src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square" alt="LangGraph" />
  <img src="https://img.shields.io/badge/OpenAI-412991?style=flat-square" alt="OpenAI" />
  <img src="https://img.shields.io/badge/Streamlit-FF4B4B?style=flat-square&logo=streamlit&logoColor=white" alt="Streamlit" />
  <img src="https://img.shields.io/badge/Langfuse-1F2937?style=flat-square" alt="Langfuse" />
  <img src="https://img.shields.io/badge/LLM%20%26%20RAG-6D28D9?style=flat-square" alt="LLM und RAG" />
  <img src="https://img.shields.io/badge/Git-F05032?style=flat-square&logo=git&logoColor=white" alt="Git" />
</p>


**Ein KI-gestützter Assistent für Aufbau, Änderung und Betrieb von Azure- und Databricks-Datenplattformen.** Er übersetzt Anforderungen in nachvollziehbare technische Schritte: Umgebung prüfen, Unternehmensstandards berücksichtigen, Deployment planen, Freigabe einholen, ausführen und das Ergebnis überwachen.

> **Projektstatus (Dezember 2026):** Diese README beschreibt die Zielarchitektur. Was davon schon im Repository läuft, zeigt die Spalte „Status“ in [API-Konzept](#api-konzept) und [Entwicklungsplan](#entwicklungsplan).
>
> **Umgesetzt:**
> - FastAPI mit PostgreSQL für Plattformen, Users und Incidents
> - Ein Assistant-Chat mit LangGraph und OpenAI. Die Unterhaltungen werden als Postgres-Checkpoints gespeichert.
> - Lese-Tools, mit denen der Assistent Plattformen und Incidents aus der Datenbank abfragt
> - Ein Protokoll jedes Assistant-Laufs in `agent_runs` mit Lese-API
> - Eine Chat-Oberfläche mit Streamlit
> - Freigaben (Human-in-the-loop): Der Assistent schlägt einen Incident vor, und angelegt wird er erst, wenn ein Mensch in der Oberfläche oder per API zustimmt. Technisch läuft das über LangGraph `interrupt()`.
> - Gehärtete Tests: Ein Vorschlag übersteht einen Neustart (geprüft mit dem echten Postgres-Checkpointer), Live-Tests gegen OpenAI laufen getrennt mit `pytest -m live`, und ein Fehler nach der Freigabe wird vollständig protokolliert. Bei mehrdeutigen Plattformnamen fragt der Assistent nach.
> - Grundlage für RAG: Dateien aus öffentlichen GitHub-Repos (zum Start das AVM-Modul für Databricks-Workspaces und `databricks/bundle-examples`) werden zerlegt, mit `text-embedding-3-small` eingebettet und in `pgvector` gespeichert. Unveränderte Dateien werden übersprungen, ein Probelauf zeigt vorher die Kosten. Ansehen lassen sie sich über `GET /api/documents`.
> - RAG-Suche: `POST /api/rag/search` findet die passenden Stellen per Kosinus-Abstand (HNSW-Index). Der Assistent sucht selbst mit dem Tool `search_knowledge`, nennt die Quellen in der Antwort, und die Chat-Oberfläche zeigt sie mit Links auf GitHub.
>
> **Als Nächstes:** Runbooks und gelöste Incidents als Quellen, danach lesender Zugriff auf Databricks.
>
> **Noch nicht angebunden:** Azure, Databricks, Terraform und Langfuse.

## Welches Problem löst das Projekt?

Eine Datenplattform einzurichten oder einen Fehler zu untersuchen erfordert Informationen aus vielen Quellen: Cloud-Ressourcen, Databricks, Terraform-State, Monitoring und internen Standards. Der Assistant führt diese Informationen in einem kontrollierten Workflow zusammen. Nutzer können eine Anforderung in natürlicher Sprache formulieren und erhalten einen prüfbaren Plan. Änderungen an realer Infrastruktur erfolgen erst nach expliziter Freigabe.

**Beispiel:** „Erstelle eine Databricks-DEV-Plattform für Customer360 in West Europe.“ Der Assistant fragt fehlende Angaben ab, prüft die Zielumgebung, lädt geltende Standards, erstellt einen Terraform-Plan und zeigt die geplanten Änderungen zur Freigabe an. Anschließend kann ein berechtigter Ausführungsdienst das Deployment übernehmen und den Status dokumentieren.

## Architektur

```mermaid
flowchart TD
    U["Nutzer / Frontend"] --> API["FastAPI"]
    API --> WF["Workflow / LangGraph"]
    WF --> LLM["LLM: Anforderung verstehen"]
    WF --> DB["PostgreSQL: Zustand und Historie"]
    WF --> RAG["RAG: Standards und Runbooks"]
    WF --> TOOLS["Kontrollierte Tools"]
    TOOLS --> AZ["Azure SDK / Monitor"]
    TOOLS --> DBC["Databricks SDK"]
    TOOLS --> TF["Terraform Runner"]
    TF --> AP["Freigabe vor Apply"]
```

| Komponente | Aufgabe |
| --- | --- |
| **FastAPI** | Stellt fachliche API-Endpunkte und später die Schnittstelle zum Assistant bereit. |
| **PostgreSQL** | Speichert Plattformen, Deployments, Incidents, Nutzerinteraktionen und Prozessstatus. `pgvector` speichert die Embeddings der eingelesenen Dokumente. |
| **LLM** | Interpretiert Nutzeranfragen, strukturiert Anforderungen und formuliert Ergebnisse. Es erhält nur die für den Schritt nötigen Daten. |
| **RAG** | Sucht passende Passagen aus Architekturstandards, Terraform-Dokumentation und Incident-Runbooks und liefert Quellenkontext. |
| **LangGraph** | Steuert die Schritte, Verzweigungen und Freigabepunkte des Workflows. |
| **Agent-Tools** | Bieten eng definierte Operationen zum Lesen, Planen und später Ausführen. Das LLM bekommt keine freie Shell. |
| **Azure / Databricks SDKs** | Lesen den Ist-Zustand und prüfen Ressourcen, Jobs, Logs und Berechtigungen. |
| **Terraform Runner** | Validiert Konfigurationen, erzeugt Pläne und führt freigegebene Pläne aus. |
| **Langfuse (geplant)** | Macht LLM- und Agent-Läufe für Analyse und Qualitätskontrolle nachvollziehbar; sensible Daten müssen in Traces maskiert werden. |

### Daten und Wissen

Die relationale Datenbank beantwortet Fragen wie „Welche Plattform existiert?“ und „Welches Deployment ist fehlgeschlagen?“. Die RAG-Suche beantwortet Fragen wie „Welcher Standard gilt für PROD?“ oder „Was empfiehlt das Runbook bei diesem Fehler?“. Für den aktuellen Zustand in Azure und Databricks fragt der Assistant die jeweiligen Systeme ab, gespeicherte Daten können veraltet sein.

Kernobjekte sind `users`, `platforms`, `deployments`, `incidents`, `documents`, `agent_runs`, `conversations` und `messages`. Alle haben schon eine Tabelle. Per API und Assistant genutzt werden bisher `users`, `platforms`, `incidents`, `agent_runs`, `conversations` und `documents`. Die Stücke der Dokumente mit ihren Embeddings stehen in `document_chunks`. Den eigentlichen Chat-Verlauf speichert der LangGraph-Checkpointer in Postgres, jede Unterhaltung als eigenen Thread. Ein Deployment speichert unter anderem Status, zugehörige Plattform, Planreferenz, Freigabe und Ergebnis. Es wird im regulären Assistant-Workflow intern angelegt, der Nutzer muss keine Folge von CRUD-Endpunkten selbst bedienen.

## Geplanter Ablauf: Plattform bereitstellen

```mermaid
flowchart TD
    A["Anforderung"] --> B["Angaben prüfen"]
    B --> C{"Vollständig?"}
    C -- Nein --> D["Rückfrage"]
    D --> B
    C -- Ja --> E["Standards und Ist-Zustand laden"]
    E --> F["Terraform validieren und planen"]
    F --> G{"Freigabe?"}
    G -- Nein --> H["Beenden oder überarbeiten"]
    G -- Ja --> I["Plan anwenden"]
    I --> J["Ergebnis prüfen und speichern"]
```

1. Der Assistant erfasst Projekt, Umgebung, Region und Zielkonfiguration; fehlende Pflichtangaben werden abgefragt.
2. Er lädt gespeicherte Plattformdaten, sucht relevante Standards per RAG und prüft die tatsächlichen Azure- und Databricks-Ressourcen mit Leserechten.
3. Ein kontrollierter Runner wählt freigegebene Terraform-Module und erzeugt nach Validierung einen Plan. Der Plan zeigt auch Änderungen und mögliche Löschungen.
4. Ein berechtigter Nutzer prüft und genehmigt genau diesen Plan. Bei Änderungen am Plan ist eine neue Freigabe nötig.
5. Der Runner wendet den freigegebenen Plan an, prüft den Zielzustand und schreibt Status sowie Ergebnis in die Datenbank.

## Geplanter Ablauf: Incident untersuchen

Ein Incident kann durch einen Nutzer oder ein Monitoring-Signal entstehen. Der Assistant lädt betroffene Plattform, fehlgeschlagene Databricks-Jobläufe, Logs und jüngste Deployments. RAG ergänzt passende Runbooks. Daraus erstellt das LLM eine **begründete Diagnose mit Belegen und Handlungsvorschlägen**. Die Behebung wird nicht allein aus einer Modellvermutung ausgeführt, Änderungen durchlaufen einen eigenen kontrollierten Freigabeprozess.

## API-Konzept

Nicht jede Tabelle bekommt volles CRUD: **Stammdaten** werden frei verwaltet, **Vorgänge** ändern ihren Status über gezielte Aktionen, **Protokolle** (Agent-Läufe, Nachrichten) schreibt nur das System selbst.

| Bereich | Endpunkte | Status | Zweck |
| --- | --- | --- | --- |
| Plattformen | `POST/GET /api/platforms`, `GET/PUT/DELETE /api/platforms/{id}` | ✅ umgesetzt | Stammdaten verwalten. |
| Users | `POST/GET /api/users`, `GET/PUT /api/users/{id}`, `DELETE /api/users/{id}` (deaktiviert nur) | ✅ umgesetzt | Nutzer und Rollen verwalten; bis zum echten Login. |
| Incidents | `POST/GET /api/incidents`, `GET/PUT /api/incidents/{id}` (kein Löschen) | ✅ umgesetzt | Störungen erfassen; `resolved_at` folgt dem Status. |
| Incidents | `POST /api/incidents/{id}/analyze` | geplant | Störung mit LLM und Runbooks analysieren. |
| Deployments | `POST /api/platforms/{id}/deployments`, `POST /api/deployments/{id}/plan`, `POST /api/deployments/{id}/approve`, `POST /api/deployments/{id}/apply` | geplant | Änderungen planen und freigeben; handelnder User vorläufig über Header `X-User-Id`. |
| Agent-Läufe | `GET /api/agent-runs`, `GET /api/agent-runs/{id}` | ✅ umgesetzt | Nur lesen, der Assistant schreibt pro Chat-Austausch einen Lauf. Jeder sieht nur die eigenen Läufe, Admins sehen alle. Fehlertexte werden für Nicht-Admins verborgen. |
| Dokumente | `GET /api/documents` (Filter `source`, `document_type`), `GET /api/documents/{id}` | ✅ umgesetzt | Eingelesene Dokumente ansehen, mit Zahl bzw. Liste ihrer Stücke, ohne Embeddings. Eingelesen wird nur über `scripts/ingest_repos.py`, ein `POST` gibt es nicht. |
| RAG | `POST /api/rag/search` (Body: `query`, optional `limit` 1–20, `source`, `document_type`) bzw. Tool `search_knowledge` | ✅ umgesetzt | Wissensbasis durchsuchen. Jeder Treffer hat Text, Repo, Pfad, Überschriften, Ähnlichkeit und einen Link auf GitHub beim eingelesenen Commit. Ohne `OPENAI_API_KEY` antwortet der Endpunkt mit 503. Das Tool filtert nur nach `document_type`, weil das Modell die Repo-Namen nicht kennt. |
| Assistant | `POST /api/assistant/chat` | ✅ umgesetzt | Anfragen in natürlicher Sprache. Der Assistent liest Plattformen und Incidents über Tools. Will er einen Incident anlegen, enthält die Antwort einen Vorschlag in `pending_approval`. Bis zur Entscheidung ist die Unterhaltung gesperrt (409). |
| Assistant | `GET /api/assistant/conversations`, `GET /api/assistant/conversations/{id}/messages` | ✅ umgesetzt | Unterhaltungen und Verlauf abrufen. |
| Assistant | `POST /api/assistant/conversations/{id}/approve` und `.../reject`, `GET .../pending-approval` | ✅ umgesetzt | Einen vom Assistenten vorgeschlagenen Incident freigeben oder ablehnen. Freigeben dürfen nur `admin` und `platform_engineer`, ablehnen darf jeder Besitzer der Unterhaltung. |

CRUD liefert die fachlichen Grundfunktionen. Im späteren Nutzerablauf verwendet der Assistant dieselben Services intern. Ein Chat erzeugt also bei Bedarf selbst den passenden Plattform- oder Deployment-Datensatz.

## Identitäten und Sicherheit

- **Keine Zugangsdaten im LLM-Kontext:** Secrets und Access Tokens gehören weder in Prompts noch in Dokumente, Chat-Historie oder unmaskierte Traces.
- **Lokale Entwicklung:** Azure-CLI-Anmeldung oder eine geschützte `.env` für Testzugänge; `.env`, Terraform-State und Plan-Dateien dürfen nicht in Git eingecheckt werden.
- **Betrieb:** Ausführungsdienste authentifizieren sich bevorzugt über Managed Identity oder Workload Identity Federation. Konfiguration wie Subscription-ID, Resource Group und Workspace-URL kann in der Datenbank stehen; Berechtigungen und kurzlebige Tokens kommen aus dem Identity-System.
- **Getrennte Rechte:** Lese-Tools und Deployment-Runner erhalten nur die jeweils nötigen Rechte auf definierte Ressourcen. Databricks-Automation nutzt eine entsprechend berechtigte technische Identität.
- **Freigabe und Nachvollziehbarkeit:** `terraform apply` ist erst nach Authentifizierung, Autorisierung und Freigabe eines konkreten Plans zulässig. Plan, freigebender Nutzer und Ausführung werden protokolliert. Ein freies `terraform destroy` ist nicht als Agent-Tool vorgesehen.
- **Terraform-State:** Der produktive State liegt in einem geschützten Remote-Backend mit Locking und passenden Zugriffsrechten, nicht im Repository.

## Entwicklungsplan

| Phase | Ergebnis |
| --- | --- |
| 1. Fundament ✅ | Datenmodell, FastAPI, PostgreSQL und Platform-CRUD. |
| 2. Prozessdaten | Deployments, Incidents, Dokumente und Agent-Läufe mit Status und Historie. Incidents und Agent-Läufe sind umgesetzt. |
| 3. Wissen | Dokumentaufnahme, Chunking, Embeddings und RAG-Suche mit `pgvector`. Aufnahme, Chunking und Embeddings sind umgesetzt, die Suche fehlt noch. |
| 4. Lese-Tools | Azure- und Databricks-Bestandsaufnahme sowie Monitoring-Abfragen. |
| 5. Deployment-Planung | Freigegebene Terraform-Module, Validierung, Plan und lesbare Zusammenfassung. |
| 6. Orchestrierung | Assistant-Workflow mit LLM, Rückfragen und Freigabeprozess. Teilweise umgesetzt: Chat, Lese-Tools, Laufprotokoll und Freigaben für Incidents laufen. Rückfragen und Freigaben für Deployments fehlen noch. |
| 7. Ausführung und Betrieb | Freigegebenes Apply, Verifikation, Incident-Analyse und Observability. |

Die Phasen laufen nicht streng nacheinander. Der Assistant-Chat (Phase 6) wurde vorgezogen und arbeitet vorerst auf den Daten in der eigenen Datenbank.

**Bisher umgesetzte Schritte** (jeder Schritt ist als OpenSpec-Change unter `openspec/` beschrieben):

| Schritt | Ergebnis | Status |
| --- | --- | --- |
| 1 | FastAPI-Fundament: CRUD für Plattformen, Users und Incidents | ✅ |
| 2 | LangGraph-Assistant mit Postgres-Checkpointer, Chat-Endpunkt und Verlauf | ✅ |
| 3 | Chat-Oberfläche mit Streamlit und einer Seitenleiste für Unterhaltungen | ✅ |
| 4 | Lese-Tools: Der Assistent fragt Plattformen und Incidents ab (`add-assistant-read-tools`) | ✅ |
| 5 | Protokoll der Assistant-Läufe in `agent_runs` mit Lese-API (`add-agent-run-logging`) | ✅ |
| 6 | Freigabe mit `interrupt()`: Der Assistent schlägt einen Incident vor, ein Mensch gibt ihn frei oder lehnt ihn ab (`add-incident-approval`) | ✅ |
| 7 | Tests härten: Neustart mit Postgres-Checkpointer, Live-Tests gegen OpenAI, gemeinsame Fixtures, Fehler nach der Freigabe im Protokoll und in der Oberfläche (`add-assistant-test-hardening`) | ✅ |
| 8 | RAG-Grundlage (Phase 4a): Repos einlesen, Chunking für Markdown, Terraform und YAML, Embeddings in `document_chunks`, Probelauf mit Kosten, Lese-API (`add-document-store`) | ✅ |
| 9 | RAG-Suche (Phase 4b): HNSW-Index, `POST /api/rag/search`, Tool `search_knowledge`, Quellen in Chat-Antwort und Oberfläche, bereinigte Überschriften (`add-rag-search`) | ✅ |

### Technische Entscheidungen

| Bereich | Entscheidung |
| --- | --- |
| API | FastAPI mit Pydantic-Validierung |
| Datenbank | PostgreSQL 17 mit `pgvector`, SQLAlchemy 2.0 (synchron, psycopg3), Migrationen mit Alembic |
| LLM | OpenAI über `langchain-openai`, das Modell steht in `OPENAI_CHAT_MODEL` (zurzeit `gpt-4.1-mini`). Azure OpenAI ist für den Betrieb vorgesehen. |
| Embeddings | `text-embedding-3-small` (1536 Dimensionen), gespeichert in `pgvector`. Das Modell steht in `OPENAI_EMBEDDING_MODEL` (mit Standardwert). In den Tests ersetzt ein Fake-Embedding das echte Modell. |
| Orchestrierung | LangGraph mit Postgres-Checkpoints; Freigaben als Human-in-the-loop-Unterbrechung |
| Tests | pytest gegen eine eigene Postgres-Datenbank `pea_test`. Jeder Test läuft in einer Transaktion, die am Ende zurückgerollt wird. Das LLM wird in den Tests durch ein Fake-Modell ersetzt. Live-Tests gegen das echte Modell sind mit dem Marker `live` markiert und laufen nur mit `pytest -m live`. |
| Oberfläche | Streamlit, ruft die API über `httpx` auf |
| Spezifikation | OpenSpec. Für jeden Schritt gibt es Proposal, Specs, Design und Tasks, abgeschlossene Changes liegen in `openspec/changes/archive/`. |

## Lokal starten

Voraussetzungen: Python 3.13+ (für `PurePosixPath.full_match`), Docker, Git.

```bash
cp .env.example .env              # Passwort setzen, dazu OPENAI_API_KEY und OPENAI_CHAT_MODEL
docker compose up -d              # PostgreSQL mit pgvector
pip install -r requirements.txt
alembic upgrade head              # Tabellen anlegen

# Einmalig: Test-Datenbank anlegen
docker exec pea_postgres psql -U pea_app -d pea_db -c "CREATE DATABASE pea_test OWNER pea_app"

uvicorn app.main:app --reload     # API unter http://localhost:8000/docs
streamlit run ui/chat.py          # Chat-Oberfläche, zweites Terminal, API muss laufen
pytest                            # Tests (Live-Tests werden übersprungen)
pytest -m live                    # nur Live-Tests gegen OpenAI (kostet Geld, braucht OPENAI_API_KEY)
pytest --cov=app --cov=ui --cov-report=term-missing   # mit Testabdeckung
```

### Wissen einlesen

Welche Repos mit welchen Dateien eingelesen werden, steht in `knowledge/sources.yaml`. Aktiv sind zum Start zwei kleine Repos, die übrigen stehen mit `enabled: false` darin. Die Repos klont man selbst in einen Ordner **außerhalb** des Projekts; die App braucht weder Netz zu GitHub noch ein Token.

```bash
git clone --depth 1 https://github.com/Azure/terraform-azurerm-avm-res-databricks-workspace ~/repos-knowledge/terraform-azurerm-avm-res-databricks-workspace
git clone --depth 1 https://github.com/databricks/bundle-examples ~/repos-knowledge/bundle-examples

python scripts/ingest_repos.py --repos-dir ~/repos-knowledge --dry-run   # Dateien, Stücke, Token, geschätzte Kosten; ohne API-Key, speichert nichts
python scripts/ingest_repos.py --repos-dir ~/repos-knowledge             # einlesen (braucht OPENAI_API_KEY)
python scripts/ingest_repos.py --repos-dir ~/repos-knowledge --only databricks/bundle-examples
```

Ein zweiter Lauf ohne Änderung im Repo kostet nichts: Jede Datei hat einen SHA-256-Hash, unveränderte Dateien werden übersprungen, geänderte ersetzt und gelöschte entfernt. Fehlt ein Klon, gibt es eine Warnung, und seine Dokumente bleiben erhalten. Die beiden Start-Repos haben zusammen rund 100.000 Token, das Einlesen kostet etwa 0,2 Cent.

**Nach einer Änderung an den Zerlegungsregeln** (`app/services/chunking.py`) wird `CHUNKER_VERSION` erhöht. Die Regelversion steckt im Hash, deshalb gilt beim nächsten Einlesen jede Datei als geändert und wird neu zerlegt und eingebettet. Vorher mit `--dry-run` die Kosten ansehen.

### Projektstruktur

```
app/
  main.py              FastAPI-App und Router
  config.py            Einstellungen aus .env
  db.py                Engine, Session, Base, get_db()
  models.py            SQLAlchemy-Models
  llm.py               OpenAI-Chatmodell und Embedding-Modell
  assistant/           LangGraph-Graph (graph.py) und Tools (tools.py)
  services/            Fachlogik, die API und Assistant gemeinsam nutzen
  schemas/             Pydantic-Schemas für die API
  routers/             API-Endpunkte (common.py: gemeinsame Helfer)
ui/chat.py             Streamlit-Chat-Oberfläche
scripts/               ingest_repos.py (Wissen einlesen) und Experimentier-Skripte
knowledge/sources.yaml Repos und Muster für die Wissensbasis
migrations/            Alembic-Migrationen
openspec/              Specs, laufende und archivierte Changes
tests/                 pytest
```
