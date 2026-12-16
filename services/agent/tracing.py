"""Trace de cada corrida del agente.

Cada nodo se envuelve con ``@traced``: mide su duración, añade un paso al
campo ``trace`` del estado (qué nodo, en qué orden, qué produjo) y convierte
cualquier excepción en un ``error`` del estado, para que el grafo termine por
su arista de error en lugar de propagar un stack trace.

Como el estado se guarda en el checkpointer después de cada nodo, el trace
de una corrida se puede consultar al terminar con ``export_trace(graph,
trace_id)`` (``GET /agent/traces/{trace_id}`` en la API), junto con la lista
de checkpoints de la corrida. No se usa LangSmith: no hay cuenta del equipo,
y el trace propio no sale del proceso.
"""
from __future__ import annotations

import functools
import logging
import time
from collections.abc import Callable
from typing import Any

from data.pipelines import rag

from .state import AgentError, AgentState, ErrorCode, TraceStep

logger = logging.getLogger("trackflow.agent")

NodeBody = Callable[[AgentState], tuple[dict, dict]]

PUBLIC_ERROR_MESSAGES: dict[ErrorCode, str] = {
    "invalid_question": "The question is empty or too short.",
    "knowledge_base_unavailable": "The knowledge base or the LLM gateway is unavailable.",
    "internal_error": "Unexpected error.",
}


def node_error(node: str, code: ErrorCode) -> AgentError:
    return {"node": node, "code": code, "message": PUBLIC_ERROR_MESSAGES[code]}


def traced(name: str) -> Callable[[NodeBody], Callable[[AgentState], dict]]:
    """Convierte ``body(state) -> (update, output)`` en un nodo de LangGraph.

    ``output`` es el resumen de lo que produjo el nodo y solo va al trace;
    ``update`` es lo que el nodo escribe en el estado.
    """

    def decorator(body: NodeBody) -> Callable[[AgentState], dict]:
        @functools.wraps(body)
        def node(state: AgentState) -> dict:
            started = time.perf_counter()
            try:
                update, output = body(state)
            except rag.KnowledgeBaseUnavailable as exc:
                logger.error("agent_node_failed node=%s code=knowledge_base_unavailable reason=%s", name, exc)
                update, output = {"error": node_error(name, "knowledge_base_unavailable")}, {}
            except Exception:
                # El detalle (y el stack trace) solo en el log del servidor.
                logger.exception("agent_node_failed node=%s code=internal_error", name)
                update, output = {"error": node_error(name, "internal_error")}, {}
            error = update.get("error")
            step: TraceStep = {
                "order": len(state.get("trace") or []) + 1,
                "node": name,
                "status": "error" if error else "ok",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "output": {**output, "error": error["code"]} if error else output,
            }
            return {**update, "trace": [step]}

        return node

    return decorator


def _config(trace_id: str) -> dict:
    return {"configurable": {"thread_id": trace_id}}


def export_trace(graph: Any, trace_id: str) -> dict | None:
    """Trace consultable de una corrida, leído del checkpointer.

    ``steps`` es lo que fue escribiendo cada nodo; ``checkpoints`` es la
    secuencia de checkpoints de LangGraph (uno por transición), la que
    permite inspeccionar o retomar la corrida desde cualquier punto.
    ``None`` si el ``trace_id`` no existe.
    """
    snapshot = graph.get_state(_config(trace_id))
    if not snapshot.values:
        return None
    values = snapshot.values
    history = list(graph.get_state_history(_config(trace_id)))
    history.reverse()  # del primero al último
    return {
        "trace_id": trace_id,
        "status": "error" if values.get("error") else "ok",
        "question": values.get("question"),
        "answer": values.get("answer"),
        "error": values.get("error"),
        "steps": values.get("trace") or [],
        "context": [
            {key: chunk.get(key) for key in ("source_document", "chunk_index", "section", "text")}
            for chunk in values.get("context") or []
        ],
        "checkpoints": [
            {
                "checkpoint_id": item.config["configurable"]["checkpoint_id"],
                "step": item.metadata.get("step"),
                "source": item.metadata.get("source"),
                "next": list(item.next),
            }
            for item in history
        ],
    }
