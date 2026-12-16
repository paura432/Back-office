"""Grafo de LangGraph del agente de soporte comercial.

```
START → receive_question ─┬─ pregunta válida ──→ retrieve ─┬─ hay contexto ──→ generate_answer ────────→ END
                          └─ vacía o corta ──→ END          ├─ sin contexto ──→ answer_without_context ─→ END
                                                            └─ error ─────────→ END
```

Las aristas que salen de ``receive_question`` y ``retrieve`` son
condicionales: las deciden ``route_after_receive`` y ``route_after_retrieve``
a partir del estado. El grafo se compila una vez, con checkpointer, y
``compile_graph`` añade una validación estructural que ``compile()`` de
LangGraph no hace: todo nodo debe ser alcanzable desde ``START`` y poder
llegar a ``END``.
"""
from __future__ import annotations

import uuid
from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from . import nodes
from .state import AgentState, initial_state


class AgentGraphError(RuntimeError):
    """El grafo tiene un error estructural: no se puede servir."""


def route_after_receive(state: AgentState) -> Literal["retrieve", "end"]:
    return "end" if state.get("error") else "retrieve"


def route_after_retrieve(state: AgentState) -> Literal["generate", "no_context", "end"]:
    if state.get("error"):
        return "end"
    return "generate" if state.get("context") else "no_context"


def build_builder() -> StateGraph:
    builder = StateGraph(AgentState)
    builder.add_node(nodes.RECEIVE_QUESTION, nodes.receive_question)
    builder.add_node(nodes.RETRIEVE, nodes.retrieve)
    builder.add_node(nodes.GENERATE_ANSWER, nodes.generate_answer)
    builder.add_node(nodes.ANSWER_WITHOUT_CONTEXT, nodes.answer_without_context)

    builder.add_edge(START, nodes.RECEIVE_QUESTION)
    builder.add_conditional_edges(
        nodes.RECEIVE_QUESTION, route_after_receive, {"retrieve": nodes.RETRIEVE, "end": END}
    )
    builder.add_conditional_edges(
        nodes.RETRIEVE,
        route_after_retrieve,
        {"generate": nodes.GENERATE_ANSWER, "no_context": nodes.ANSWER_WITHOUT_CONTEXT, "end": END},
    )
    builder.add_edge(nodes.GENERATE_ANSWER, END)
    builder.add_edge(nodes.ANSWER_WITHOUT_CONTEXT, END)
    return builder


def _reachable(start: str, edges: dict[str, set[str]]) -> set[str]:
    seen, pending = {start}, [start]
    while pending:
        for target in edges.get(pending.pop(), ()):
            if target not in seen:
                seen.add(target)
                pending.append(target)
    return seen


def validate_structure(builder: StateGraph) -> None:
    """Todo nodo alcanzable desde START y con una salida declarada hacia END.

    Se valida sobre las aristas declaradas en el builder: ``get_graph()`` del
    grafo compilado dibuja una arista implícita a END en los nodos sin salida,
    y LangGraph los trata como finales sin avisar.
    """
    forward: dict[str, set[str]] = {}
    for source, target in builder.edges:
        forward.setdefault(source, set()).add(target)
    for sources, target in builder.waiting_edges:
        for source in sources:
            forward.setdefault(source, set()).add(target)
    for source, branches in builder.branches.items():
        for name, branch in branches.items():
            if not branch.ends:
                raise AgentGraphError(f"Conditional edge '{name}' from '{source}' has no path map")
            forward.setdefault(source, set()).update(branch.ends.values())
    backward: dict[str, set[str]] = {}
    for source, targets in forward.items():
        for target in targets:
            backward.setdefault(target, set()).add(source)
    names = set(builder.nodes)
    unreachable = sorted(names - _reachable(START, forward))
    dead_ends = sorted(names - _reachable(END, backward))
    if unreachable or dead_ends:
        raise AgentGraphError(
            f"Agent graph is not servable: unreachable from START={unreachable}, cannot reach END={dead_ends}"
        )


def compile_graph(builder: StateGraph, checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    """``compile()`` de LangGraph más la validación estructural.

    Falla con ``ValueError`` (LangGraph: arista a un nodo inexistente, sin
    entrada, rama condicional a un destino desconocido) o ``AgentGraphError``
    (nodo huérfano, nodo sin salida a ``END`` o rama condicional sin mapa de
    destinos).
    """
    graph = builder.compile(checkpointer=checkpointer if checkpointer is not None else InMemorySaver())
    validate_structure(builder)
    return graph


def build_agent_graph(checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    return compile_graph(build_builder(), checkpointer)


def new_trace_id() -> str:
    return f"run-{uuid.uuid4().hex}"


def run_agent(graph: CompiledStateGraph, question: str, *, trace_id: str | None = None) -> tuple[str, AgentState]:
    """Una corrida del agente. El ``trace_id`` es el ``thread_id`` del checkpointer."""
    trace_id = trace_id or new_trace_id()
    state = graph.invoke(initial_state(question), {"configurable": {"thread_id": trace_id}})
    return trace_id, state
