from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from app.config import settings


def get_chat_model() -> ChatOpenAI:
    if not settings.openai_chat_model:
        raise RuntimeError('Es wurde kein OPENAI_CHAT_MODEL in der .env Datei gesetzt')
    if not settings.openai_api_key:
        raise RuntimeError('Es wurde kein OPENAI_API_KEY in der .env Datei gesetzt')
    return ChatOpenAI(
        api_key=settings.openai_api_key,
        model=settings.openai_chat_model,
        temperature=0,
    )


def get_embedding_model() -> OpenAIEmbeddings:
    """
    Liefert das Embedding-Modell für RAG (Text → Vektor mit 1536 Zahlen).

    Das Modell hat einen Standardwert in den Settings, nur der Key muss gesetzt sein.
    Die Tests übergeben stattdessen ein Fake-Embedding und rufen diese Funktion nicht auf.
    """
    if not settings.openai_api_key:
        raise RuntimeError('Es wurde kein OPENAI_API_KEY in der .env Datei gesetzt')
    return OpenAIEmbeddings(
        api_key=settings.openai_api_key,
        model=settings.openai_embedding_model,
    )
