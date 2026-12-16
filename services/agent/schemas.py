"""Contrato de /agent: pregunta → respuesta + id del trace, y el trace."""
from pydantic import BaseModel, ConfigDict, Field


class AgentQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Sin longitud mínima: la valida el nodo receive_question, para que la
    # corrida (y su trace) también exista cuando la pregunta está vacía.
    question: str = Field(max_length=1000, description="Pregunta en lenguaje natural.")


class AgentAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str
    trace_id: str = Field(description="Id de la corrida: GET /agent/traces/{trace_id}.")


class AgentFailure(BaseModel):
    detail: str
    trace_id: str | None


class TraceSource(BaseModel):
    source_document: str | None
    chunk_index: int | None
    section: str | None
    text: str | None


class TraceStepOut(BaseModel):
    order: int
    node: str
    status: str
    duration_ms: float
    output: dict


class TraceError(BaseModel):
    node: str
    code: str
    message: str


class CheckpointOut(BaseModel):
    checkpoint_id: str
    step: int | None
    source: str | None
    next: list[str]


class AgentTrace(BaseModel):
    trace_id: str
    status: str
    question: str | None
    answer: str | None
    error: TraceError | None
    steps: list[TraceStepOut]
    context: list[TraceSource]
    checkpoints: list[CheckpointOut]
