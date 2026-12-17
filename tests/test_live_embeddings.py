"""
Live-Tests gegen das echte Embedding-Modell von OpenAI (kosten Geld, aber sehr wenig).

Sie laufen NUR mit:  pytest -m live
Ein normales pytest überspringt sie (addopts = -m "not live" in pytest.ini).

Geprüft werden Struktur und Reihenfolge, nie feste Zahlen: Die Vektoren selbst
können sich mit einer neuen Modellversion ändern, die Abstände in der Bedeutung nicht.
Kosten pro Lauf: wenige Dutzend Token, also weit unter einem Cent.
"""
import numpy as np
import pytest

from app.config import settings
from app.llm import get_embedding_model
from app.models import EMBEDDING_DIMENSIONS

# Alle Tests dieser Datei sind Live-Tests
pytestmark = pytest.mark.live

WORKSPACE_DE = 'Databricks-Workspace in West Europe anlegen'
WORKSPACE_TF = 'azurerm_databricks_workspace mit location westeurope'
UNRELATED = 'Rezept für Apfelkuchen'


@pytest.fixture(scope='module')
def embedder():
    """Das echte Modell; ohne OPENAI_API_KEY wird übersprungen statt rot."""
    if not settings.openai_api_key:
        pytest.skip('OPENAI_API_KEY fehlt in .env')
    return get_embedding_model()


@pytest.fixture(scope='module')
def vectors(embedder) -> dict[str, np.ndarray]:
    """Alle drei Texte mit EINEM Aufruf einbetten (so wie der Service es pro Datei tut)."""
    texts = [WORKSPACE_DE, WORKSPACE_TF, UNRELATED]
    return dict(zip(texts, (np.array(v) for v in embedder.embed_documents(texts)), strict=True))


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    """Kosinus-Ähnlichkeit: 1 = gleiche Richtung, 0 = nichts gemeinsam."""
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))


def test_real_model_returns_1536_values(vectors):
    """Das echte Modell liefert genau so viele Werte, wie die Spalte Vector(1536) erwartet."""
    for vector in vectors.values():
        assert vector.shape == (EMBEDDING_DIMENSIONS,)
        assert np.linalg.norm(vector) > 0


def test_same_meaning_is_closer_than_unrelated_topic(vectors):
    """Gleiche Bedeutung, andere Wörter: näher beieinander als ein fremdes Thema."""
    related = _cosine(vectors[WORKSPACE_DE], vectors[WORKSPACE_TF])
    unrelated_de = _cosine(vectors[WORKSPACE_DE], vectors[UNRELATED])
    unrelated_tf = _cosine(vectors[WORKSPACE_TF], vectors[UNRELATED])

    assert related > unrelated_de
    assert related > unrelated_tf
