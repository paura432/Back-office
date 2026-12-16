# `data/pipelines` folder

This folder groups **all data pipelines in the monorepo** related to the company: ingestion, ETL/ELT, cleaning, transformation, and loading into analytical or production systems.

Each subfolder or file under `data/pipelines/` should represent **one pipeline or job set** (for example `sales-etl`, `telemetry-stream`, `customer-segmentation`) and include the required configuration (scripts, orchestration, connectors, schemas, etc.).

- **Main purpose**: consolidate in one place the data movement and transformation logic that powers the company’s applications and analytics.
- **Recommendation**: document pipelines as you add them—their goal, data sources and sinks, dependencies, and how to run them in development, testing, and production.

> _Spanish version: [README.es.md](./README.es.md)._

## `rag.py` — sales knowledge assistant (RAG)

Retrieval and generation of the milestone 7 assistant: `retrieve()` (Qdrant top-k filtered by `min_score`), `generate_answer()` (prompt in the voice of a TrackFlow account manager + 4Geeks generation model) and `query()` = `retrieve()` + `generate_answer()`, the only entry point used by `POST /knowledge/query`. The LangGraph agent (`services/agent`) calls `retrieve()` and `generate_answer()` as separate nodes instead. Indexing is in `data/process/rag.py`. Design and evaluation: [`docs/rag/rag-design.md`](../../docs/rag/rag-design.md).

## `business_performance` — business performance pipeline

Builds the "Weekly Warehouse & Client Performance Report" of the TrackFlow data pipelines BRIEFING from `public.telemetry_events` and stores it in `reporting.weekly_warehouse_client_performance`: one row per warehouse, client and ISO week with inbound volume, outbound throughput, stockout frequency and discrepancy rate. Design and implementation notes: [`PIPELINE_DESIGN.md`](PIPELINE_DESIGN.md) (section 9 covers the implementation, the subflows, the tests and the `/reporting` dashboard in the backoffice). The full guide (database roles, variables, synthetic data, tests and versions) is in [README.es.md](./README.es.md).

```sh
uv sync --project data/pipelines --frozen
uv run --project data/pipelines python data/pipelines/pipeline.py                         # last closed week + late weeks
uv run --project data/pipelines python data/pipelines/pipeline.py --start 2026-11-02 --end 2026-11-30
PREFECT_API_URL=http://127.0.0.1:4200/api uv run --project data/pipelines python data/pipelines/pipeline.py --serve
```

`business_performance_flow` coordinates five subflows: `extract_weekly_performance_events`, `compute_weekly_performance` (one task per KPI), `check_weekly_performance_quality` (optional), `load_weekly_warehouse_client_performance` and `export_weekly_performance_snapshot` (optional). Tests live in `tests/pipelines/` at the repository root:

```sh
uv run --project data/pipelines python -m pytest tests/pipelines/test_pipeline.py   # task unit tests, no database
```

Schedule: weekly, Mondays at 04:00 UTC (`business-performance-weekly` deployment, one run at a time). Variables: `BUSINESS_PERFORMANCE_SOURCE_DSN` (login role in `telemetry_reader`), `BUSINESS_PERFORMANCE_REPORTING_DSN` (login role in `reporting_writer`) and, for deployments, `PREFECT_API_URL`.
