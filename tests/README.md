# `tests/` — cross-cutting tests

Tests that live at the root of the monorepo instead of next to a single app or service.

## `tests/pipelines/`

Tests of the business performance pipeline (`data/pipelines/pipeline.py` and `data/process/weekly_performance.py`) and of the sales forecast features and cross-validation folds (`data/process/sales_forecast_features.py`). They run with the pipeline environment, from the repository root:

```sh
uv sync --project data/pipelines --frozen --extra dev
uv run --project data/pipelines python -m pytest tests/pipelines/test_pipeline.py   # task unit tests
uv run --project data/pipelines python -m pytest tests/pipelines                    # all pipeline tests
```

| File | What it covers | Needs a database |
|---|---|---|
| `test_pipeline.py` | Transformation tasks called directly (`task.fn`) with in-memory events: the four BRIEFING KPIs worked out by hand, resent orders, invalid inputs (missing client, bad warehouse or quantity), warehouse code normalization, coverage, cache key | No |
| `test_weekly_performance.py` | Pure functions: fingerprint, week summary, recompute window in whole ISO weeks, quality signals | No |
| `test_subflows.py` | Subflows run on their own on a temporary Prefect server | No |
| `test_pipeline_flow.py` | Full flow against `telemetry_test` (skipped without `REPORTING_TEST_*_DSN`) | Yes |
| `test_sales_forecast_cv.py` | Time-series cross-validation of the sales forecast: chronological order inside and across folds, one calendar year per fold, no lag/rolling leakage across fold boundaries | No |
| `test_sales_forecast.py` | Sales forecast: 8-year / 2-year split with no leakage between sets, causal lag and rolling features, dataset checks against the BRIEFING | No |

`inventory_events.py` builds the in-memory events: rows shaped like `public.telemetry_events` whose `tags` carry the minimum inventory fields of the telemetry BRIEFING (`warehouse`, `client_id`, `product_id`, `product_category`, `quantity`) plus `order_id`. Details: `data/pipelines/PIPELINE_DESIGN.md` §9.

## `tests/jobs/`

Tests of the nightly job (`scripts/nightly_export.py`) and of `services/job_runner`. The script is launched as a separate process, as cron does, with a stand-in pipeline command and the CSV in a temporary folder:

```sh
uv run --project data/pipelines --frozen --extra dev python -m pytest tests/jobs
```

Without a database only the pure checks run (target date in UTC, `TARGET_DATE`, CSV path, pipeline command, no FastAPI import, unreachable database, invalid `TARGET_DATE`). With `JOB_RUNNER_TEST_DSN` (login role granted `job_runner_writer` and `telemetry_reader`) and `JOB_RUNNER_TEST_ADMIN_DSN` (role with BYPASSRLS) on `telemetry_test`, they also cover the full state machine, the CSV contents, same-day duplicates, an existing CSV, a failing pipeline, `SIGTERM`, the `processing` lock, two simultaneous instances and stale rows.

## `tests/pipelines/test_rag.py`

Unit tests of the sales knowledge assistant (`data/process/rag.py` and `data/pipelines/rag.py`), with no live services: Qdrant runs in the client's in-memory mode (`QdrantClient(":memory:")`) and the 4Geeks LLM gateway is a fake that records what it receives.

```sh
uv run --project data/pipelines python -m pytest tests/pipelines/test_rag.py
```

They cover `retrieve()` (results below `min_score` are dropped, fewer than `k` or none can come back, plain payload dicts, `RAG_MIN_SCORE`, Qdrant down → `KnowledgeBaseUnavailable`), `query()` / `generate_answer()` (returns the model output and never raw chunk text, is `retrieve()` + `generate_answer()`, prompt with context, sources and the sales voice, empty context still goes through the model, generation and embedding models are different), chunking (at least 3 chunks per BRIEFING document, no paragraph or list item split, deterministic IDs), `setup()` (idempotent, removes stale chunks, recreates the collection when the dimension changes) and the consistency of `data/eval/test-queries.json`.

## `tests/pipelines/test_agent_evals.py`

Evals of the LangGraph support agent (`services/agent`), in a single command:

```sh
uv run --project data/pipelines python -m pytest tests/pipelines/test_agent_evals.py
```

The first group checks the traces of real runs saved in `data/eval/agent/traces/` (exported with `scripts/export_agent_traces.py`, cases in `data/eval/agent/cases.json`) without calling the model. It covers node order (`retrieve` before `generate_answer`), routing, saved routes that are still paths of the current graph, one checkpoint per transition, and answers that stay grounded in the knowledge base and the BRIEFING: expected sources, no SLA promise on peak dates, international returns handled manually, discounts approved by Miguel Torres, and no figure outside the retrieved chunks. The second group runs the graph with `retrieve()` and `generate_answer()` replaced and `query()` forbidden. It covers compile-time failures (orphan node, node with no way to `END`, edge to an unknown node, conditional edge without a path map), empty questions, an unavailable knowledge base, no context, independent runs, and inspecting and resuming a run from its checkpoint. They add to `test_rag.py`; they do not replace it.
