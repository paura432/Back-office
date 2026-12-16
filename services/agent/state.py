"""Estado del grafo del agente de soporte comercial.

Solo lo que un nodo necesita para decidir el siguiente paso de una corrida:

- ``question``: la pregunta normalizada (la escribe ``receive_question``).
- ``context``: los chunks que devolvió ``retrieve()`` por encima del umbral;
  ``None`` hasta que corre la recuperación y ``[]`` si no hubo ninguno.
- ``answer``: la respuesta final.
- ``error``: el fallo que corta la corrida (nodo, código y mensaje público).
- ``trace``: un paso por nodo ejecutado, en orden. Es lo único que se acumula
  (reducer ``operator.add``): cada nodo devuelve su paso y LangGraph lo añade.

No hay historial de conversación. Cada pregunta es una corrida independiente
(``thread_id`` propio) porque el RAG responde sobre documentación estándar y
ninguna respuesta depende de turnos anteriores. Pasar el historial a cada nodo
solo agrandaría los checkpoints y el prompt, sin cambiar ninguna decisión.
"""
from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict

ErrorCode = Literal["invalid_question", "knowledge_base_unavailable", "internal_error"]


class AgentError(TypedDict):
    node: str
    code: ErrorCode
    message: str


class TraceStep(TypedDict):
    order: int
    node: str
    status: Literal["ok", "error"]
    duration_ms: float
    output: dict


class AgentState(TypedDict):
    question: str
    context: list[dict] | None
    answer: str | None
    error: AgentError | None
    trace: Annotated[list[TraceStep], operator.add]


def initial_state(question: str) -> AgentState:
    return {"question": question, "context": None, "answer": None, "error": None, "trace": []}
