"""POST /agent/query y GET /agent/traces/{trace_id}.

El router no tiene lógica del agente: invoca el grafo compilado y traduce
el ``error`` del estado final a HTTP. El grafo se compila al importar este
módulo, es decir, al arrancar la API: un grafo roto impide arrancar.
"""
import logging

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse

from .graph import build_agent_graph, new_trace_id, run_agent
from .schemas import AgentAnswer, AgentFailure, AgentQuery, AgentTrace
from .tracing import export_trace

router = APIRouter(prefix="/agent", tags=["agent"])
logger = logging.getLogger("trackflow.agent")

AGENT_GRAPH = build_agent_graph()

HTTP_STATUS = {
    "invalid_question": status.HTTP_422_UNPROCESSABLE_ENTITY,
    "knowledge_base_unavailable": status.HTTP_503_SERVICE_UNAVAILABLE,
    "internal_error": status.HTTP_500_INTERNAL_SERVER_ERROR,
}


def _failure(status_code: int, detail: str, trace_id: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": detail, "trace_id": trace_id})


@router.post(
    "/query",
    response_model=AgentAnswer,
    responses={
        422: {"model": AgentFailure, "description": "Empty or too short question (or invalid body)."},
        500: {"model": AgentFailure, "description": "Unexpected failure inside the agent."},
        503: {"model": AgentFailure, "description": "Qdrant or the 4Geeks LLM gateway unavailable or not configured."},
    },
)
def agent_query(body: AgentQuery):
    """Respuesta del agente comercial de TrackFlow y el id de su trace."""
    trace_id = new_trace_id()
    try:
        _, state = run_agent(AGENT_GRAPH, body.question, trace_id=trace_id)
    except Exception:
        logger.exception("agent_run_failed trace_id=%s", trace_id)
        return _failure(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Agent failed. Check trace {trace_id}.", trace_id)
    error = state.get("error")
    if error:
        return _failure(
            HTTP_STATUS[error["code"]],
            f"Agent failed at node '{error['node']}': {error['message']} Check trace {trace_id}.",
            trace_id,
        )
    return AgentAnswer(answer=state["answer"], trace_id=trace_id)


@router.get("/traces/{trace_id}", response_model=AgentTrace, responses={404: {"description": "Unknown trace id."}})
def agent_trace(trace_id: str) -> AgentTrace:
    """Trace de una corrida: pasos por nodo, contexto recuperado y checkpoints.

    Se guarda en memoria del proceso de la API: se pierde al reiniciarla.
    """
    trace = export_trace(AGENT_GRAPH, trace_id)
    if trace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trace not found")
    return AgentTrace(**trace)
