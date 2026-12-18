from langchain_core.embeddings import Embeddings
from langchain_core.tools import tool
from langgraph.types import interrupt

from app.llm import get_embedding_model

from app.schemas.assistant import IncidentProposal
from app.schemas.platform import Environment, PlatformRead
from app.schemas.incident import IncidentStatus, IncidentSeverity, IncidentRead
from app.services import platforms as platform_service
from app.services import incidents as incident_service
from app.services import search as search_service

# Höchstzahl an Incidents pro Tool-Aufruf (spart Token)
MAX_INCIDENTS = 50
# Höchstzahl an Treffern pro Suche: bis zu 800 Token pro Stück, also höchstens ~4000 Token
MAX_SEARCH_HITS = 5
# Antwort des Such-Tools, wenn nichts gefunden wurde
NO_HITS_MESSAGE = 'Keine passenden Stellen in der Wissensbasis gefunden.'


def format_hits(hits: list) -> str:
    """Treffer als Text für das Modell: nummeriert, je Quelle, Ähnlichkeit und Text des Stücks.

    Die Nummern [1], [2], … kann das Modell in seiner Antwort als Verweis benutzen.
    """
    if not hits:
        return NO_HITS_MESSAGE
    return '\n\n'.join(
        f'[{number}] {search_service.hit_label(hit)} (Ähnlichkeit {hit.similarity:.2f})\n'
        f'{hit.content}'
        for number, hit in enumerate(hits, start=1)
    )


def build_tools(session_factory, embedder: Embeddings | None = None) -> list:
    """
    Baut die Lese-Tools des Assistenten.
    session_factory liefert pro Aufruf eine Datenbank-Session als Kontextmanager
    (in Produktion SessionLocal, im Test lambda: nullcontext(db_session)).
    embedder ist das Embedding-Modell für search_knowledge; ohne Angabe wird
    get_embedding_model() erst beim Aufruf des Tools geholt (wie das Chat-Modell im Graph),
    damit die App auch ohne Key startet und Tests ohne Key auskommen.
    """

    @tool
    def list_platforms(environment: Environment | None = None) -> list[dict]:
        """
        Listet alle Plattformen (z. B. Databricks-Workspaces) aus der Datenbank auf,
        sortiert nach id.

        Benutze dieses Tool, wenn nach Plattformen, Workspaces oder Umgebungen gefragt
        wird, oder wenn du die id einer Plattform brauchst (z. B. um danach ihre
        Incidents abzufragen).
        Args:
            environment: Optionaler Filter auf die Umgebung: 'dev', 'test' oder 'prod'.
            Weglassen, um alle Plattformen zu bekommen.
        """
        with session_factory() as db:
            platforms = platform_service.list_platforms(db, environment)
            return [PlatformRead.model_validate(p).model_dump(mode='json') for p in platforms]

    @tool
    def get_platform(platform_id: int) -> dict | str:
        """
        Liest eine einzelne Plattform (z. B. einen Databricks-Workspace) mit allen Feldern.

        Benutze dieses Tool, wenn du Details zu einer bestimmten Plattform brauchst und
        ihre id schon kennst. Die id bekommst du über list_platforms.
        Gibt es die Plattform nicht, kommt die Meldung "Plattform <id> nicht gefunden" zurück.

        Args:
            platform_id: Die id der Plattform.
        """
        with session_factory() as db:
            platform = platform_service.get_platform(db, platform_id)
            if platform is None:
                return f'Plattform {platform_id} nicht gefunden'
            return PlatformRead.model_validate(platform).model_dump(mode='json')

    @tool
    def list_incidents(
            platform_id: int | None = None,
            status: IncidentStatus | None = None,
            severity: IncidentSeverity | None = None,
    ) -> list[dict]:
        """
        Listet Incidents aus der Datenbank auf, die neuesten zuerst.

        Benutze dieses Tool, wenn nach Incidents, Störungen oder Problemen gefragt wird,
        z. B. "Welche Incidents sind bei DBTX_Prod offen?". Die platform_id bekommst du
        über list_platforms. Es kommen höchstens 50 Incidents zurück; bei vielen Treffern
        enger filtern.

        Args:
            platform_id: Optional, nur Incidents dieser Plattform.
            status: Optional, 'open', 'investigating' oder 'resolved'.
            severity: Optional, 'low', 'medium', 'high' oder 'critical'.
        """
        with session_factory() as db:
            incidents = incident_service.list_incidents(
                db,
                platform_id=platform_id,
                status=status,
                severity=severity,
                limit=MAX_INCIDENTS
            )
            return [IncidentRead.model_validate(i).model_dump(mode='json') for i in incidents]

    @tool
    def create_incident(
            platform_id: int,
            title: str,
            description: str | None = None,
            severity: IncidentSeverity = 'medium',
    ) -> str:
        """
        Schlägt vor, einen neuen Incident für eine Plattform anzulegen.

        Benutze dieses Tool nur, wenn der Benutzer ausdrücklich darum bittet, einen
        Incident anzulegen. Der Incident wird erst angelegt, wenn ein Mensch den
        Vorschlag freigibt. Die platform_id bekommst du über list_platforms.
        Das Ergebnis sagt dir, ob der Incident angelegt oder abgelehnt wurde.

        Args:
            platform_id: Die id der betroffenen Plattform.
            title: Kurzer Titel, z. B. "Job customer_load schlägt fehl".
            description: Optional, eine genauere Beschreibung.
            severity: 'low', 'medium', 'high' oder 'critical'. Standard ist 'medium'.
        """
        # Teil 1: nur lesen. Dieser Teil läuft beim Fortsetzen ein zweites Mal,
        # deshalb darf hier nichts geschrieben werden.
        with session_factory() as db:
            platform = platform_service.get_platform(db, platform_id)
            if platform is None:
                # Kein Vorschlag für eine Plattform, die es nicht gibt
                return f'Plattform {platform_id} nicht gefunden'
            proposal = IncidentProposal(
                platform_id=platform.id,
                platform_name=platform.name,
                title=title,
                description=description,
                severity=severity,
            )

        # Teil 2: anhalten. Beim ersten Durchlauf stoppt der Graph hier, und
        # invoke() liefert den Vorschlag unter '__interrupt__'.
        # Beim Fortsetzen mit Command(resume={'approved': ...}) gibt interrupt()
        # genau diesen Wert zurück.
        decision = interrupt(proposal.model_dump())

        # Teil 3: erst jetzt schreiben, und nur nach Freigabe
        if not decision.get('approved'):
            return 'Vom Benutzer abgelehnt. Es wurde nichts angelegt.'

        with session_factory() as db:
            incident = incident_service.create_incident(
                db,
                platform_id=proposal.platform_id,
                title=proposal.title,
                description=proposal.description,
                severity=proposal.severity,
            )
            if incident is None:
                # Die Plattform wurde gelöscht, während der Vorschlag wartete
                return f'Plattform {platform_id} nicht gefunden'
            db.commit()
            return f'Incident {incident.id} angelegt: {incident.title}'

    @tool(response_format='content_and_artifact')
    def search_knowledge(
            query: str,
            document_type: str | None = None,
    ) -> tuple[str, list[dict]]:
        """
        Sucht in der Wissensbasis nach Textstellen, die zur Frage passen, auch wenn sie
        andere Wörter benutzen. Die Wissensbasis enthält Terraform-Module für Azure
        Databricks (Azure Verified Modules), Beispiele für Databricks Asset Bundles und
        später weitere Doku.

        Benutze dieses Tool bei Fragen zu Terraform, Databricks, Azure-Modulen und Asset
        Bundles, bevor du antwortest. Formuliere query als vollständige Frage oder
        Beschreibung, z. B. "Welche Eingaben verlangt das Workspace-Modul?".
        Es kommen höchstens 5 Treffer, nummeriert [1], [2], …, jeweils mit Quelle
        (Repo › Pfad › Überschrift) und Ähnlichkeit (1 = sehr ähnlich, um 0 = unpassend).

        Args:
            query: Die Frage oder das gesuchte Thema.
            document_type: Optional, nur diese Art. Gültig sind genau: 'terraform_module',
                'terraform_example', 'terraform_provider_docs', 'avm_docs',
                'bundle_example', 'cli_docs', 'mlops_stack'. Nur angeben, wenn die Frage
                eindeutig zu einer Art gehört; im Zweifel weglassen.
        """
        # Bewusst kein Filter auf das Repo (source): Die Repo-Namen kennt das Modell nicht.
        # Im Live-Test hat es 'Azure/terraform-azurerm-databricks' geraten, das Repo heißt
        # '...-avm-res-databricks-workspace', und der Filter schloss alles aus.
        model = embedder if embedder is not None else get_embedding_model()
        with session_factory() as db:
            hits = search_service.search_knowledge(
                db, model, query, limit=MAX_SEARCH_HITS, document_type=document_type,
            )
        # content (Text) liest das Modell; artifact (die Treffer als Dicts) landet in
        # ToolMessage.artifact, das Modell sieht es nicht, die App liest daraus die Quellen.
        return format_hits(hits), [hit.model_dump(mode='json') for hit in hits]

    return [list_platforms, get_platform, list_incidents, create_incident, search_knowledge]
