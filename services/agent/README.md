# `services/agent`

LangGraph support agent for TrackFlow account managers (Agentic Engineering, Support Agent with LangGraph, part 1). It runs the same sales knowledge assistant as `POST /knowledge/query`, but as a compiled graph: each step is a node, the routing is explicit, every transition is checkpointed and every run leaves a trace that can be read afterwards.

It is not a separate service: `services/api/main.py` mounts this router, like `/knowledge`. The RAG logic is not duplicated here. The nodes call `retrieve()` and `generate_answer()` from [`data/pipelines/rag.py`](../../data/pipelines/rag.py) as two separate steps. No node calls the monolithic `query()`.

## Graph

Drawn from the compiled graph (`build_agent_graph().get_graph().draw_mermaid()`); dotted arrows are conditional edges.

```mermaid
flowchart TD
  start([START]) --> receive[receive_question]
  receive -. valid .-> retrieve[retrieve]
  receive -. empty or too short .-> stop([END])
  retrieve -. context .-> generate[generate_answer]
  retrieve -. no context .-> nocontext[answer_without_context]
  retrieve -. error .-> stop
  generate --> stop
  nocontext --> stop
```

| Node | Does | Writes |
|---|---|---|
| `receive_question` | Collapses whitespace; fewer than 3 characters is an `invalid_question` error | `question`, `error` |
| `retrieve` | `rag.retrieve(question)`: chunks above `min_score` | `context` |
| `generate_answer` | `rag.generate_answer(question, context)` | `answer` |
| `answer_without_context` | Fixed honest answer ("No tengo esa información…"), without calling the model | `answer` |

Routing (`graph.py`): `route_after_receive` sends a run with an error to `END`; `route_after_retrieve` sends it to `END` on error, to `answer_without_context` when no chunk passed the threshold, and to `generate_answer` otherwise.

## State

`AgentState` (`state.py`): `question`, `context`, `answer`, `error` and `trace`. There is no conversation history. Every question is its own run with its own `thread_id`, because the assistant answers from standard documentation and no answer depends on previous turns. Passing history to the nodes would only make checkpoints and the prompt bigger without changing any decision. `trace` is the only accumulated field (`operator.add` reducer).

## Compilation

`build_agent_graph()` compiles the graph with an `InMemorySaver` checkpointer. It is called once, when `router.py` is imported, which happens when the API starts. A broken graph stops the API from starting. On top of LangGraph's own `compile()` checks (edge to an unknown node, no entry point, conditional branch to an unknown target), `validate_structure` rejects:

- nodes unreachable from `START`;
- nodes with no declared way to `END` (LangGraph would silently treat them as final);
- conditional edges without a path map.

## Trace and checkpoints

`@traced` (`tracing.py`) wraps every node. It adds a step to `trace` (`order`, `node`, `status`, `duration_ms` and an `output` summary, such as the sources retrieved or the final `Fuente:` line). It also turns any exception into the `error` field, so the run ends through its conditional edge and no stack trace leaves the node. The cause is logged on the server only.

The checkpointer stores the state after every node, so a run can be read when it ends (`export_trace`, `GET /agent/traces/{trace_id}`): steps, retrieved chunks and the list of checkpoints. A run can also be resumed from any checkpoint with `graph.invoke(None, snapshot.config)`. The eval `test_a_run_can_be_inspected_and_resumed_from_the_checkpoint_after_retrieve` resumes from the checkpoint after `retrieve` and only generation runs again. LangSmith is not used: the team has no account and the trace stays in the process.

Limit: `InMemorySaver` keeps traces in the API process memory. They are lost on restart and grow with every run. A durable checkpointer (SQLite or Postgres) is the next step before production.

## Endpoints

| Request | Response |
|---|---|
| `POST /agent/query` `{"question": "..."}` (up to 1000 characters, no other fields) | `200 {"answer": "...", "trace_id": "run-…"}` |
| Empty or too short question | `422 {"detail": "Agent failed at node 'receive_question': … Check trace run-….", "trace_id": "run-…"}` |
| Invalid body (missing `question`, extra fields, over 1000 characters) | `422` from FastAPI, before the graph |
| Qdrant or the 4Geeks LLM gateway unavailable, or `GEEKS_LLM_API_KEY` missing | `503`, same shape, failing node in `detail` |
| Unexpected error in a node or in the graph | `500`, same shape; no exception text or stack trace |
| `GET /agent/traces/{trace_id}` | `200` trace of the run, `404` if unknown (or lost after a restart) |

The router has no agent logic. It invokes the compiled graph and maps the `error` of the final state to HTTP. `POST /knowledge/query` still works unchanged.

Configuration: the same as `/knowledge` (`GEEKS_LLM_API_KEY`, `GEEKS_LLM_BASE_URL`, `RAG_EMBEDDING_MODEL`, `RAG_GENERATION_MODEL`, `RAG_MIN_SCORE`, `QDRANT_URL`; see `.env.example`).

## Evals and tests

- `tests/pipelines/test_agent_evals.py`: agent evals, in a single command:

  ```sh
  uv run --project data/pipelines python -m pytest tests/pipelines/test_agent_evals.py
  ```

  They check the traces of real runs saved in [`data/eval/agent/traces/`](../../data/eval/agent/) and do not call the model. They cover node order, routing, one checkpoint per transition, and answers that stay grounded in the knowledge base and the BRIEFING rules (no SLA on peak dates, international returns handled manually, discounts approved by Miguel Torres, no figure outside the chunks). The other evals run the graph with `retrieve()` and `generate_answer()` replaced: compile-time failures, error routes, independent runs and resuming from a checkpoint. Regenerate the traces with `scripts/export_agent_traces.py` when the graph or the prompt changes.
- `services/api/tests/test_agent.py`: HTTP contract of `/agent`.
- `tests/pipelines/test_rag.py` still covers the RAG pipeline; the agent evals add to it.
