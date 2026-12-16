"""Tests de /agent (services/agent/router.py): contrato HTTP del agente.

``retrieve()`` y ``generate_answer()`` de data/pipelines/rag.py se sustituyen
por dobles; el grafo es el real, el mismo que compila la API al arrancar.
Los evals del agente están en tests/pipelines/test_agent_evals.py.
"""
import pytest
from httpx import ASGITransport, AsyncClient
from main import app

from data.pipelines import rag
from services.agent import router as agent_router
from services.agent.nodes import NO_CONTEXT_ANSWER

CHUNK = {
    "company": "trackflow",
    "source_document": "returns-policy",
    "section": "Política de Devoluciones › Ventana de devolución",
    "language": "es",
    "chunk_index": 1,
    "text": "La ventana estándar es de 30 días desde la entrega.",
}
ANSWER = "La ventana estándar es de 30 días desde la entrega.\nFuente: Política de Devoluciones › Ventana de devolución"


async def request(method, path, json=None):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, path, json=json)


@pytest.fixture
def rag_calls(monkeypatch):
    calls = {"retrieve": [], "generate": []}

    def fake_retrieve(question, **kwargs):
        calls["retrieve"].append(question)
        return [CHUNK]

    def fake_generate(question, context):
        calls["generate"].append((question, context))
        return ANSWER

    def forbidden_query(question):
        raise AssertionError("el agente no debe llamar al query() monolítico")

    monkeypatch.setattr(rag, "retrieve", fake_retrieve)
    monkeypatch.setattr(rag, "generate_answer", fake_generate)
    monkeypatch.setattr(rag, "query", forbidden_query)
    return calls


async def test_answer_and_trace_id_and_each_rag_step_once(rag_calls):
    response = await request("POST", "/agent/query", {"question": "  ¿Cuál es la ventana   de devolución?  "})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"answer", "trace_id"}
    assert body["answer"] == ANSWER
    assert body["trace_id"].startswith("run-")
    assert rag_calls["retrieve"] == ["¿Cuál es la ventana de devolución?"]
    assert rag_calls["generate"] == [("¿Cuál es la ventana de devolución?", [CHUNK])]


async def test_trace_of_a_run_can_be_read_after_it(rag_calls):
    trace_id = (await request("POST", "/agent/query", {"question": "¿Cuál es la ventana de devolución?"})).json()["trace_id"]
    response = await request("GET", f"/agent/traces/{trace_id}")
    assert response.status_code == 200
    trace = response.json()
    assert trace["trace_id"] == trace_id
    assert trace["status"] == "ok"
    assert [s["node"] for s in trace["steps"]] == ["receive_question", "retrieve", "generate_answer"]
    assert [s["order"] for s in trace["steps"]] == [1, 2, 3]
    assert trace["steps"][1]["output"]["sources"][0]["source_document"] == "returns-policy"
    assert trace["context"][0]["chunk_index"] == 1
    # Un checkpoint por transición: entrada, START y uno por nodo.
    assert len(trace["checkpoints"]) == 5
    assert trace["checkpoints"][-1]["next"] == []


async def test_without_context_answers_honestly_without_calling_the_model(monkeypatch, rag_calls):
    monkeypatch.setattr(rag, "retrieve", lambda question, **kwargs: [])
    response = await request("POST", "/agent/query", {"question": "¿Tenéis almacén en Lisboa?"})
    assert response.status_code == 200
    assert response.json()["answer"] == NO_CONTEXT_ANSWER
    assert rag_calls["generate"] == []


@pytest.mark.parametrize("question", ["", "   ", "ok"])
async def test_empty_question_is_a_422_with_its_trace(rag_calls, question):
    response = await request("POST", "/agent/query", {"question": question})
    assert response.status_code == 422
    body = response.json()
    assert "receive_question" in body["detail"]
    assert body["trace_id"] in body["detail"]
    assert rag_calls == {"retrieve": [], "generate": []}
    trace = (await request("GET", f"/agent/traces/{body['trace_id']}")).json()
    assert [s["node"] for s in trace["steps"]] == ["receive_question"]
    assert trace["error"]["code"] == "invalid_question"


@pytest.mark.parametrize("body", [{}, {"question": "x" * 1001}, {"question": "¿Ventana?", "k": 10}])
async def test_invalid_body_is_rejected_before_the_graph(rag_calls, body):
    response = await request("POST", "/agent/query", body)
    assert response.status_code == 422
    assert rag_calls == {"retrieve": [], "generate": []}


async def test_unavailable_knowledge_base_is_a_503_without_internal_details(monkeypatch, rag_calls):
    def broken(question, **kwargs):
        raise rag.KnowledgeBaseUnavailable("connection refused to http://qdrant:6333")

    monkeypatch.setattr(rag, "retrieve", broken)
    response = await request("POST", "/agent/query", {"question": "¿Cuál es la ventana de devolución?"})
    assert response.status_code == 503
    body = response.json()
    assert "retrieve" in body["detail"]
    assert "qdrant" not in body["detail"]
    assert rag_calls["generate"] == []


async def test_unexpected_node_error_is_a_500_without_stack_trace(monkeypatch, rag_calls):
    def crash(question, context):
        raise KeyError("GEEKS_LLM_API_KEY=sk-secret")

    monkeypatch.setattr(rag, "generate_answer", crash)
    response = await request("POST", "/agent/query", {"question": "¿Cuál es la ventana de devolución?"})
    assert response.status_code == 500
    text = response.text
    assert "generate_answer" in text
    assert "sk-secret" not in text and "Traceback" not in text and "KeyError" not in text


async def test_failure_outside_the_nodes_is_a_500_without_stack_trace(monkeypatch, rag_calls):
    def broken_run(*args, **kwargs):
        raise RuntimeError("checkpointer down: sk-secret")

    monkeypatch.setattr(agent_router, "run_agent", broken_run)
    response = await request("POST", "/agent/query", {"question": "¿Cuál es la ventana de devolución?"})
    assert response.status_code == 500
    assert "sk-secret" not in response.text and "Traceback" not in response.text
    assert response.json()["trace_id"].startswith("run-")


async def test_unknown_trace_is_a_404():
    response = await request("GET", "/agent/traces/run-does-not-exist")
    assert response.status_code == 404


def test_answer_schema_exposes_no_chunks_or_scores():
    schema = app.openapi()["components"]["schemas"]["AgentAnswer"]
    assert set(schema["properties"]) == {"answer", "trace_id"}
