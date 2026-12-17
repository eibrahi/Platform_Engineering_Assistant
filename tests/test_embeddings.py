"""Tests für das Embedding-Modell (ohne Aufruf von OpenAI)."""
import pytest

from app.config import settings
from app.llm import get_embedding_model


def test_embedding_model_without_api_key(monkeypatch):
    """Fehlt OPENAI_API_KEY, kommt eine Meldung, die die Variable nennt."""
    # Nur für diesen Test: Key entfernen. monkeypatch stellt ihn danach wieder her.
    monkeypatch.setattr(settings, 'openai_api_key', None)

    with pytest.raises(RuntimeError, match='OPENAI_API_KEY'):
        get_embedding_model()
