# `scripts` folder

This folder contains **helper scripts** for the monorepo: development automation, maintenance utilities, repetitive tasks (setup, lint, migrations, data generation, etc.), and internal tooling.

- **Main purpose**: group support tools that do not belong to a specific app, agent, or pipeline but make the team’s work easier.
- **Recommendation**: document each script (what it does, parameters, requirements, usage examples) and keep them reproducible (and safe) across environments.

> _Spanish version: [README.es.md](./README.es.md)._

## `train_sales_forecast.py`

Trains and evaluates the monthly revenue forecast (Random Forest on 2016-2023, tested on 2024-2025) and writes metrics, predictions and charts to `data/eval/sales_forecast/`. Dependencies are declared inside the script (inline metadata, managed with `uv add --script`) and pinned in `train_sales_forecast.py.lock`, so it needs neither a root `pyproject.toml` nor `pip`. Run from the repository root, no parameters:

```sh
uv run scripts/train_sales_forecast.py
```

The choice of algorithm is justified in the script header; results and metric explanations in `data/eval/sales_forecast/README.md`.

## `evaluate_sales_forecast.py`

Evaluates the same Random Forest (it imports `make_model` from `train_sales_forecast.py`) with time-series cross-validation (`TimeSeriesSplit`, 5 folds of one calendar year on 2017-2023), a learning curve and candidate corrective actions; the 2024-2025 test years are never used. Checks that the folds keep chronological order and that lag/rolling features do not leak across fold boundaries. Writes `data/eval/learning_curve.png` and `data/eval/sales_forecast/evaluation_cv.json`; the diagnosis is in `data/eval/evaluation_report.md`. Dependencies inline, pinned in `evaluate_sales_forecast.py.lock`:

```sh
uv run scripts/evaluate_sales_forecast.py
```

## `nightly_export.py`

Nightly telemetry job (ticket DEV-53). For the target day (`TARGET_DATE=YYYY-MM-DD`, or yesterday in UTC by default) it exports the `public.telemetry_events` rows of that UTC day to `data/raw/telemetry_YYYY-MM-DD.csv` if the file does not exist yet, then runs the business performance pipeline as a subprocess (`data/pipelines/pipeline.py --start D --end D+1`) and records the run in `public.job_runs` through `services/job_runner`. The CSV is an audit backup: the pipeline reads the database, not the file. It is a separate process from the API and imports nothing from FastAPI.

```sh
uv run --project data/pipelines --frozen python scripts/nightly_export.py
TARGET_DATE=2026-11-06 uv run --project data/pipelines --frozen python scripts/nightly_export.py
```

- **State machine:** `pending → processing → completed | failed`. Any exception, including `SIGTERM`, ends the row as `failed` with the message; it is never left `processing`.
- **Lock:** if a `nightly_export` row is `processing`, the new instance logs `status=cancelled reason=processing_lock` and exits 0. A partial unique index makes the `processing` status atomic when two instances start at once.
- **Idempotency:** if `(nightly_export, target_date)` is already `completed`, it logs `status=skipped reason=duplicate` and neither exports nor runs the pipeline. An existing CSV is never rewritten.
- **Exit codes:** 0 completed, skipped or cancelled; 1 failed; 2 invalid configuration (bad `TARGET_DATE`, today or a future date, missing DSN).
- **Logs:** one line per event on stdout with UTC timestamp, level, job name, `status` and `target_date`; the pipeline output goes to stderr.

Variables: `JOB_RUNNER_DATABASE_DSN` (login role granted `job_runner_writer` and `telemetry_reader`), the pipeline's `BUSINESS_PERFORMANCE_SOURCE_DSN` and `BUSINESS_PERFORMANCE_REPORTING_DSN`, optional `TARGET_DATE`, and for tests `NIGHTLY_EXPORT_PIPELINE_CMD` (another pipeline command, with `{target_date}` and `{next_date}`) and `NIGHTLY_EXPORT_RAW_DIR`.

**Trigger:** the OS crontab, every day at 02:00 (`scripts/nightly_export.cron`), through `scripts/nightly_export.sh`, which moves to the repository root, loads `.env.nightly` (ignored by git) and runs the script with `uv`. Tests: `tests/jobs/`.

## `export_agent_traces.py`

Runs every case of `data/eval/agent/cases.json` through the real LangGraph agent (`services/agent`) and saves each run's trace in `data/eval/agent/traces/`. The agent evals (`tests/pipelines/test_agent_evals.py`) check those files instead of calling the model. It needs Qdrant and `GEEKS_LLM_API_KEY`:

```sh
uv run --project data/pipelines python scripts/export_agent_traces.py
```

## `evaluate_rag_retrieval.py`

Retrieval evaluation of the sales knowledge assistant (RAG): Recall@3 of `data/eval/test-queries.json` against the Qdrant collection `trackflow_knowledge`, similarity scores of the out-of-scope questions (used to choose `min_score`) and, with `--answers`, the generated answers with a check that every figure in them appears in the retrieved chunks. It runs with the pipeline environment and needs Qdrant and `GEEKS_LLM_API_KEY`; exits 1 if Recall@3 is below the BRIEFING's 80 %. Output in `data/eval/rag/`:

```sh
uv run --project data/pipelines python scripts/evaluate_rag_retrieval.py --setup --answers
```
