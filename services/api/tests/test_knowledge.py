"""Tests de POST /knowledge/query (services/knowledge/router.py).

``query()`` de data/pipelines/rag.py se sustituye: aquí solo se comprueba el
contrato HTTP. La recuperación y la generación se prueban en
tests/pipelines/test_rag.py.
"""
import pytest
from httpx import ASGITransport, AsyncClient
from main import app

from data.pipelines import rag


async def post(json):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post("/knowledge/query", json=json)


@pytest.fixture
def calls(monkeypatch):
    received = []

    def fake_query(question: str) -> str:
        received.append(question)
        return "La ventana estándar es de 30 días desde la entrega.\nFuente: Política de Devoluciones"

    monkeypatch.setattr(rag, "query", fake_query)
    return received


async def test_returns_only_the_generated_answer(calls):
    response = await post({"question": "  ¿Cuál es la ventana de devolución estándar?  "})
    assert response.status_code == 200
    assert response.json() == {
        "answer": "La ventana estándar es de 30 días desde la entrega.\nFuente: Política de Devoluciones"
    }
    assert calls == ["¿Cuál es la ventana de devolución estándar?"]


@pytest.mark.parametrize("body", [{}, {"question": ""}, {"question": "  "}, {"question": "x" * 1001},
                                  {"question": "¿Ventana?", "k": 10}])
async def test_invalid_requests_are_rejected_without_calling_the_pipeline(calls, body):
    response = await post(body)
    assert response.status_code == 422
    assert calls == []


async def test_unavailable_knowledge_base_is_a_503_without_internal_details(monkeypatch):
    def broken(question):
        raise rag.KnowledgeBaseUnavailable("connection refused to http://qdrant:6333")

    monkeypatch.setattr(rag, "query", broken)
    response = await post({"question": "¿Cuál es la ventana de devolución estándar?"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Knowledge base unavailable"}


def test_response_schema_exposes_no_chunks_or_scores():
    schema = app.openapi()["components"]["schemas"]["KnowledgeAnswer"]
    assert set(schema["properties"]) == {"answer"}
