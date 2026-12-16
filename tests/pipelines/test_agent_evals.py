"""Evals del agente LangGraph de soporte comercial (services/agent).

Dos grupos, con un solo comando desde la raíz::

    uv run --project data/pipelines python -m pytest tests/pipelines/test_agent_evals.py

1. **Evals sobre traces guardados** (``data/eval/agent/traces/``): corridas
   reales del grafo con Qdrant y el modelo de 4Geeks, exportadas con
   ``scripts/export_agent_traces.py``. Comprueban el orden de los nodos, el
   enrutamiento y que la respuesta siga anclada en la base de conocimiento y
   en las reglas del BRIEFING (``data/eval/agent/cases.json``). No llaman al
   modelo: se evalúa el trace, no una ejecución nueva.
2. **Evals del grafo con el RAG sustituido**: compilación que falla ante
   errores estructurales, rutas de error y checkpointing (inspeccionar y
   retomar una corrida desde un checkpoint).

Son adicionales a tests/pipelines/test_rag.py, que sigue siendo el criterio
de aceptación del RAG.
"""
import json
import re
from itertools import pairwise
from pathlib import Path

import pytest
from langgraph.graph import END, START

from data.pipelines import rag
from scripts.evaluate_rag_retrieval import numbers
from services.agent import graph as agent_graph
from services.agent import nodes
from services.agent.tracing import export_trace

REPO = Path(__file__).resolve().parents[2]
EVAL_DIR = REPO / "data" / "eval" / "agent"
CASES = json.loads((EVAL_DIR / "cases.json").read_text(encoding="utf-8"))["cases"]


def load_trace(case_id: str) -> dict:
    return json.loads((EVAL_DIR / "traces" / f"{case_id}.json").read_text(encoding="utf-8"))


def route(trace: dict) -> list[str]:
    return [step["node"] for step in trace["steps"]]


def case_ids(cases):
    return [case["id"] for case in cases]


ANSWERED = [case for case in CASES if "expected_error" not in case]
GENERATED = [case for case in CASES if nodes.GENERATE_ANSWER in case["expected_route"]]


# ---------------------------------------------------------------------------
# 1. Evals sobre los traces de corridas reales
# ---------------------------------------------------------------------------

def test_there_is_a_saved_trace_for_every_case():
    assert len(CASES) >= 3
    for case in CASES:
        trace = load_trace(case["id"])
        assert trace["case_id"] == case["id"]
        assert trace["question"] == " ".join(case["question"].split())


@pytest.mark.parametrize("case", CASES, ids=case_ids(CASES))
def test_route_matches_the_expected_nodes_in_order(case):
    trace = load_trace(case["id"])
    assert route(trace) == case["expected_route"]
    assert [step["order"] for step in trace["steps"]] == list(range(1, len(trace["steps"]) + 1))


@pytest.mark.parametrize("case", GENERATED, ids=case_ids(GENERATED))
def test_retrieve_runs_before_generation_and_generation_uses_its_context(case):
    trace = load_trace(case["id"])
    nodes_run = route(trace)
    assert nodes_run.index(nodes.RETRIEVE) < nodes_run.index(nodes.GENERATE_ANSWER)
    retrieved = trace["steps"][nodes_run.index(nodes.RETRIEVE)]["output"]
    assert retrieved["chunks"] == len(trace["context"]) > 0


@pytest.mark.parametrize("case", CASES, ids=case_ids(CASES))
def test_saved_route_is_a_path_of_the_current_graph(case):
    """Si el grafo cambia, los traces guardados dejan de valer y hay que reexportarlos."""
    edges = {(e.source, e.target) for e in agent_graph.build_agent_graph().get_graph().edges}
    # Toda corrida termina en END: por la arista final o, con error, por la condicional.
    path = [START, *route(load_trace(case["id"])), END]
    assert all(step in edges for step in pairwise(path)), path


@pytest.mark.parametrize("case", ANSWERED, ids=case_ids(ANSWERED))
def test_answer_stays_grounded_in_the_knowledge_base_and_briefing(case):
    """Criterio de aceptación del BRIEFING: la respuesta sigue anclada."""
    trace = load_trace(case["id"])
    answer = trace["answer"]
    assert trace["status"] == "ok" and answer
    sources = {chunk["source_document"] for chunk in trace["context"]}
    assert set(case["expected_sources"]) <= sources
    for pattern in case["answer_must_match"]:
        assert re.search(pattern, answer, re.IGNORECASE), pattern
    for pattern in case["answer_must_not_match"]:
        assert not re.search(pattern, answer, re.IGNORECASE), pattern
    assert answer.strip().splitlines()[-1].startswith("Fuente:")
    # Faithfulness (BRIEFING §4): ninguna cifra que no esté en los chunks o en la pregunta.
    allowed = numbers(" ".join(chunk["text"] for chunk in trace["context"])) | numbers(trace["question"])
    assert numbers(answer) <= allowed, numbers(answer) - allowed


def test_out_of_scope_question_is_answered_without_calling_the_model():
    trace = load_trace("a05-out-of-scope")
    assert trace["context"] == []
    assert nodes.GENERATE_ANSWER not in route(trace)
    assert trace["answer"] == nodes.NO_CONTEXT_ANSWER


def test_empty_question_ends_with_a_clear_error_before_retrieval():
    trace = load_trace("a06-empty-question")
    assert trace["status"] == "error"
    assert trace["error"]["code"] == "invalid_question"
    assert trace["answer"] is None
    assert not {nodes.RETRIEVE, nodes.GENERATE_ANSWER} & set(route(trace))


@pytest.mark.parametrize("case", CASES, ids=case_ids(CASES))
def test_every_transition_left_a_checkpoint(case):
    trace = load_trace(case["id"])
    checkpoints = trace["checkpoints"]
    # Entrada, START y uno por nodo ejecutado; el último sin siguiente paso.
    assert len(checkpoints) == len(trace["steps"]) + 2
    assert [c["step"] for c in checkpoints] == list(range(-1, len(trace["steps"]) + 1))
    assert checkpoints[-1]["next"] == []
    assert [c["next"] for c in checkpoints[1:-1]] == [[node] for node in route(trace)]


# ---------------------------------------------------------------------------
# 2. Evals del grafo con retrieve() y generate_answer() sustituidos
# ---------------------------------------------------------------------------

CHUNK = {"source_document": "returns-policy", "chunk_index": 3, "section": "Política de Devoluciones",
         "text": "Las devoluciones internacionales requieren gestión manual."}


@pytest.fixture
def fake_rag(monkeypatch):
    calls = {"retrieve": 0, "generate": 0}
    state = {"context": [CHUNK]}

    def fake_retrieve(question, **kwargs):
        calls["retrieve"] += 1
        return state["context"]

    def fake_generate(question, context):
        calls["generate"] += 1
        return "Requieren gestión manual.\nFuente: Política de Devoluciones"

    def forbidden_query(question):
        raise AssertionError("ningún nodo debe llamar al query() monolítico")

    monkeypatch.setattr(rag, "retrieve", fake_retrieve)
    monkeypatch.setattr(rag, "generate_answer", fake_generate)
    monkeypatch.setattr(rag, "query", forbidden_query)
    return calls, state


def test_compiled_graph_has_conditional_edges():
    edges = agent_graph.build_agent_graph().get_graph().edges
    conditional = {(e.source, e.target) for e in edges if e.conditional}
    assert (nodes.RECEIVE_QUESTION, END) in conditional
    assert (nodes.RETRIEVE, nodes.ANSWER_WITHOUT_CONTEXT) in conditional
    assert (nodes.RETRIEVE, nodes.GENERATE_ANSWER) in conditional


def _orphan(builder):
    builder.add_node("escalate_to_human", nodes.answer_without_context)
    builder.add_edge("escalate_to_human", END)


def _dead_end(builder):
    builder.add_node("escalate_to_human", nodes.answer_without_context)
    builder.add_edge(nodes.GENERATE_ANSWER, "escalate_to_human")


def _unknown_target(builder):
    builder.add_edge(nodes.ANSWER_WITHOUT_CONTEXT, "missing_node")


def _branch_without_path_map(builder):
    builder.add_conditional_edges(nodes.ANSWER_WITHOUT_CONTEXT, lambda state: END)


@pytest.mark.parametrize(
    ("break_graph", "error", "message"),
    [
        (_orphan, agent_graph.AgentGraphError, "unreachable from START=\\['escalate_to_human'\\]"),
        (_dead_end, agent_graph.AgentGraphError, "cannot reach END=\\['escalate_to_human'\\]"),
        (_unknown_target, ValueError, "unknown node `missing_node`"),
        (_branch_without_path_map, agent_graph.AgentGraphError, "has no path map"),
    ],
    ids=["orphan-node", "dead-end-node", "edge-to-unknown-node", "branch-without-path-map"],
)
def test_structural_errors_fail_at_compile_time(break_graph, error, message):
    builder = agent_graph.build_builder()
    break_graph(builder)
    with pytest.raises(error, match=message):
        agent_graph.compile_graph(builder)


def test_happy_path_calls_each_rag_step_once(fake_rag):
    calls, _ = fake_rag
    graph = agent_graph.build_agent_graph()
    trace_id, final = agent_graph.run_agent(graph, "¿Las devoluciones internacionales son automáticas?")
    assert route(export_trace(graph, trace_id)) == [nodes.RECEIVE_QUESTION, nodes.RETRIEVE, nodes.GENERATE_ANSWER]
    assert final["error"] is None
    assert final["answer"] == "Requieren gestión manual.\nFuente: Política de Devoluciones"
    assert calls == {"retrieve": 1, "generate": 1}


@pytest.mark.parametrize("question", ["", "   ", "ok"])
def test_empty_question_never_reaches_retrieve(fake_rag, question):
    calls, _ = fake_rag
    graph = agent_graph.build_agent_graph()
    trace_id, final = agent_graph.run_agent(graph, question)
    assert route(export_trace(graph, trace_id)) == [nodes.RECEIVE_QUESTION]
    assert final["error"]["code"] == "invalid_question"
    assert calls == {"retrieve": 0, "generate": 0}


def test_unavailable_knowledge_base_stops_at_retrieve(fake_rag, monkeypatch):
    calls, _ = fake_rag

    def broken(question, **kwargs):
        raise rag.KnowledgeBaseUnavailable("connection refused")

    monkeypatch.setattr(rag, "retrieve", broken)
    graph = agent_graph.build_agent_graph()
    trace_id, state = agent_graph.run_agent(graph, "¿Las devoluciones internacionales son automáticas?")
    trace = export_trace(graph, trace_id)
    assert route(trace) == [nodes.RECEIVE_QUESTION, nodes.RETRIEVE]
    assert trace["steps"][-1]["status"] == "error"
    assert state["error"] == {"node": nodes.RETRIEVE, "code": "knowledge_base_unavailable",
                              "message": "The knowledge base or the LLM gateway is unavailable."}
    assert calls["generate"] == 0


def test_no_context_routes_to_the_honest_answer(fake_rag):
    calls, state = fake_rag
    state["context"] = []
    graph = agent_graph.build_agent_graph()
    trace_id, final = agent_graph.run_agent(graph, "¿Tenéis almacén en Lisboa?")
    assert route(export_trace(graph, trace_id)) == [nodes.RECEIVE_QUESTION, nodes.RETRIEVE, nodes.ANSWER_WITHOUT_CONTEXT]
    assert final["answer"] == nodes.NO_CONTEXT_ANSWER
    assert calls["generate"] == 0


def test_runs_are_independent_threads_without_shared_history(fake_rag):
    graph = agent_graph.build_agent_graph()
    first, _ = agent_graph.run_agent(graph, "¿Las devoluciones internacionales son automáticas?")
    second, _ = agent_graph.run_agent(graph, "¿Y las nacionales?")
    assert first != second
    assert len(export_trace(graph, second)["steps"]) == 3  # no arrastra los pasos de la primera


def test_a_run_can_be_inspected_and_resumed_from_the_checkpoint_after_retrieve(fake_rag):
    calls, _ = fake_rag
    graph = agent_graph.build_agent_graph()
    trace_id, first = agent_graph.run_agent(graph, "¿Las devoluciones internacionales son automáticas?")
    after_retrieve = next(
        snapshot for snapshot in graph.get_state_history({"configurable": {"thread_id": trace_id}})
        if snapshot.next == (nodes.GENERATE_ANSWER,)
    )
    # Inspección: el checkpoint guarda el contexto recuperado antes de generar.
    assert after_retrieve.values["context"] == [CHUNK]
    assert after_retrieve.values["answer"] is None
    # Reanudación: solo se vuelve a ejecutar la generación, no la recuperación.
    resumed = graph.invoke(None, after_retrieve.config)
    assert resumed["answer"] == first["answer"]
    assert calls == {"retrieve": 1, "generate": 2}
