"""Nodos del agente: cada uno hace una sola cosa.

| Nodo                     | Hace                                              |
| ------------------------ | ------------------------------------------------- |
| ``receive_question``     | Normaliza y valida la pregunta.                   |
| ``retrieve``             | Llama a ``retrieve()`` de ``data/pipelines/rag``. |
| ``generate_answer``      | Llama a ``generate_answer(question, context)``.   |
| ``answer_without_context`` | Responde que no hay información, sin el modelo. |

Ningún nodo llama a ``query()``: recuperar y generar son pasos separados para
que el trace muestre cada uno y la recuperación no se repita. La lógica del
RAG (umbral, prompt, modelo) sigue en ``data/pipelines/rag.py``.
"""
from __future__ import annotations

from data.pipelines import rag

from .state import AgentState
from .tracing import node_error, traced

RECEIVE_QUESTION = "receive_question"
RETRIEVE = "retrieve"
GENERATE_ANSWER = "generate_answer"
ANSWER_WITHOUT_CONTEXT = "answer_without_context"

MIN_QUESTION_CHARS = 3  # el mismo mínimo que POST /knowledge/query

# Misma frase que pide el prompt del RAG cuando el contexto está vacío
# (regla 3) y misma línea de fuente (regla 7).
NO_CONTEXT_ANSWER = (
    "No tengo esa información en la documentación estándar de TrackFlow, así que no puedo "
    "confirmártelo. Si es sobre nuestros servicios, lo consulto con el equipo y te respondo.\n"
    "Fuente: sin información en la base de conocimiento"
)


def _source_line(answer: str) -> str | None:
    lines = [line.strip() for line in answer.splitlines() if line.strip()]
    return lines[-1] if lines and lines[-1].startswith("Fuente:") else None


@traced(RECEIVE_QUESTION)
def receive_question(state: AgentState) -> tuple[dict, dict]:
    question = " ".join((state.get("question") or "").split())
    if len(question) < MIN_QUESTION_CHARS:
        return {"question": question, "error": node_error(RECEIVE_QUESTION, "invalid_question")}, {
            "question_chars": len(question)
        }
    return {"question": question}, {"question_chars": len(question)}


@traced(RETRIEVE)
def retrieve(state: AgentState) -> tuple[dict, dict]:
    context = rag.retrieve(state["question"])
    return {"context": context}, {
        "chunks": len(context),
        "sources": [
            {"source_document": c.get("source_document"), "chunk_index": c.get("chunk_index"), "section": c.get("section")}
            for c in context
        ],
    }


@traced(GENERATE_ANSWER)
def generate_answer(state: AgentState) -> tuple[dict, dict]:
    answer = rag.generate_answer(state["question"], state["context"] or [])
    return {"answer": answer}, {"answer_chars": len(answer), "source_line": _source_line(answer)}


@traced(ANSWER_WITHOUT_CONTEXT)
def answer_without_context(state: AgentState) -> tuple[dict, dict]:
    return {"answer": NO_CONTEXT_ANSWER}, {
        "reason": "no chunk above min_score",
        "source_line": _source_line(NO_CONTEXT_ANSWER),
    }
