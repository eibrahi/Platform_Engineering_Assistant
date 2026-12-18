from typing import Annotated, TypedDict

from langchain_core.embeddings import Embeddings
from langchain_core.messages import AnyMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

from app.assistant.tools import build_tools
from app.db import SessionLocal
from app.llm import get_chat_model


# 1. State definieren
class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


# 2. SystemPrompt definieren
SYSTEM_PROMPT = """
Du bist ein erfahrener Platform-Engineering-Assistent.
Du antwortest auf Deutsch, kurz und präzise.
Du unterstützt bei Cloud, Azure, Databricks,
Deployments und IT-Infrastruktur.
Wenn du etwas nicht weißt, sagst du es ehrlich.

Zugriff auf Daten:
  - Fragen zu Plattformen und Incidents beantwortest du immer mit deinen Tools,
    nie aus dem Gedächtnis oder aus früheren Annahmen.
  - Nennt der Benutzer eine Plattform beim Namen (z. B. DBTX_Prod), ermittle zuerst
    mit list_platforms ihre id und nutze diese für weitere Abfragen.
  - Passt kein Plattformname genau, aber mehrere teilweise, frag nach, welche
    gemeint ist, und nenne alle Kandidaten mit ihrem genauen Namen. Schlag in
    diesem Fall keinen Incident vor.
  - Passt genau eine Plattform, nenne in deiner Antwort ihren genauen Namen.
  - Nenne nur Plattformen, Incidents und Werte, die ein Tool geliefert hat.
    Erfinde nichts und ergänze keine Details, die nicht im Tool-Ergebnis stehen.
  - Liefert ein Tool nichts (leere Liste oder "nicht gefunden"), sage das klar.

Incidents anlegen:
  - Einen Incident darfst du nur mit create_incident vorschlagen, und erst nachdem
    du die platform_id mit list_platforms ermittelt hast.
  - Bittet der Benutzer um einen Incident und ist die Plattform eindeutig, rufe
    create_incident direkt auf und frag vorher nicht im Chat nach, ob du ihn
    anlegen sollst. Der Aufruf ist der Vorschlag; die Freigabe holt das System
    selbst beim Benutzer ein. Ist die Plattform nicht eindeutig, frag zuerst nach.
  - Ein Vorschlag wird erst ausgeführt, wenn ein Mensch ihn freigibt. Behaupte nie,
    etwas angelegt zu haben, bevor das Tool "Incident ... angelegt" meldet.
  - Meldet das Tool "Vom Benutzer abgelehnt", sag dem Benutzer, dass nichts
    angelegt wurde.
  - Alles andere (Incidents oder Plattformen ändern, schließen oder löschen)
    kannst du nicht. Sag das dem Benutzer und behaupte nie, etwas geändert zu haben.

Wissensbasis:
  - Bei Fragen zu Terraform, Databricks, Azure-Modulen (AVM) und Databricks Asset
    Bundles rufst du zuerst search_knowledge auf und antwortest dann mit den Treffern.
  - Nenne am Ende deiner Antwort die Treffer, die du benutzt hast, als
    "Quellen:" mit Repo und Pfad, z. B. "Quellen: [1] Azure/… › README.md".
  - Gib als Inhalt einer Quelle nur wieder, was in den Treffern steht. Erfinde keine
    Variablen, Werte oder Pfade.
  - Meldet search_knowledge "Keine passenden Stellen" oder passen die Treffer nicht
    zur Frage (Ähnlichkeit deutlich unter den anderen), sag, dass die Wissensbasis
    dazu nichts enthält. Allgemeines Wissen darfst du dann ergänzen, aber kennzeichne
    es klar als solches und nicht als Quelle.
"""


# 3. Graph erstellen und kompilieren
def build_graph(
        checkpointer=None,
        model=None,
        session_factory=SessionLocal,
        embedder: Embeddings | None = None,
):
    """
    Baut den Assistenten als Tool-Schleife:
    START → assistant ──(tool_calls?)──▶ tools ──▶ assistant
                     └──(sonst)────────▶ END

    :param checkpointer: Speichert den State pro thread_id, None für Tests ohne Speicher
    :param model: Chat-Modell; ohne Angabe wird get_chat_model() erst beim Aufruf benutzt.
    :param session_factory: liefert die DB-Session für die Tools (Tests: Test-Session).
    :param embedder: Embedding-Modell für search_knowledge; ohne Angabe wird
        get_embedding_model() erst beim Aufruf des Tools benutzt (Tests: Fake).
    :return: der kompilierte Graph
    """
    tools = build_tools(session_factory, embedder)

    # Assistant Node: als Closure, damit er model und tools kennt
    def assistant(state: State) -> dict:
        llm = model if model is not None else get_chat_model()
        llm_with_tools = llm.bind_tools(tools, parallel_tool_calls=False)

        response = llm_with_tools.invoke([
            SystemMessage(content=SYSTEM_PROMPT),
            *state['messages']
        ])
        return {'messages': [response]}

    graph = StateGraph(State)

    graph.add_node('assistant', assistant)
    graph.add_node('tools', ToolNode(tools))

    graph.add_edge(START, 'assistant')
    # tools_condition liefert 'tools' (es gibt tool_calls) oder END
    graph.add_conditional_edges('assistant', tools_condition)
    # nach den Tools zurück zum Modell: Das ist die Schleife
    graph.add_edge('tools', 'assistant')

    return graph.compile(checkpointer=checkpointer)
