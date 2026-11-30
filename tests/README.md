# `tests/` — cross-cutting tests

Tests that live at the root of the monorepo instead of next to a single app or service.

## `tests/pipelines/`

Tests of the business performance pipeline (`data/pipelines/pipeline.py` and `data/process/business_kpis.py`) and of the sales forecast features and cross-validation folds (`data/process/sales_forecast_features.py`). They run with the pipeline environment, from the repository root:

```sh
uv sync --project data/pipelines --frozen --extra dev
uv run --project data/pipelines python -m pytest tests/pipelines/test_pipeline.py   # task unit tests
uv run --project data/pipelines python -m pytest tests/pipelines                    # all pipeline tests
```

| File | What it covers | Needs a database |
|---|---|---|
| `test_pipeline.py` | Transformation tasks called directly (`task.fn`) with in-memory events: KPI values worked out by hand, inputs that break the event contract, cache key | No |
| `test_business_kpis.py` | Pure functions: dedupe, currencies, statuses, recompute window, quality signals, weekly aggregate | No |
| `test_subflows.py` | Subflows run on their own on a temporary Prefect server | No |
| `test_pipeline_flow.py` | Full flow against `telemetry_test` (skipped without `REPORTING_TEST_*_DSN`) | Yes |
| `test_sales_forecast_cv.py` | Time-series cross-validation of the sales forecast: chronological order inside and across folds, one calendar year per fold, no lag/rolling leakage across fold boundaries | No |
| `test_sales_forecast.py` | Sales forecast: 8-year / 2-year split with no leakage between sets, causal lag and rolling features, dataset checks against the BRIEFING | No |

`kpi_events.py` builds the in-memory events: rows shaped like `public.telemetry_events` whose `tags` follow `docs/telemetry/event-schemas.json`. Details: `data/pipelines/PIPELINE_DESIGN.md` §10.2.

## `tests/jobs/`

Tests of the nightly job (`scripts/nightly_export.py`) and of `services/job_runner`. The script is launched as a separate process, as cron does, with a stand-in pipeline command and the CSV in a temporary folder:

```sh
uv run --project data/pipelines --frozen --extra dev python -m pytest tests/jobs
```

Without a database only the pure checks run (target date in UTC, `TARGET_DATE`, CSV path, pipeline command, no FastAPI import, unreachable database, invalid `TARGET_DATE`). With `JOB_RUNNER_TEST_DSN` (login role granted `job_runner_writer` and `telemetry_reader`) and `JOB_RUNNER_TEST_ADMIN_DSN` (role with BYPASSRLS) on `telemetry_test`, they also cover the full state machine, the CSV contents, same-day duplicates, an existing CSV, a failing pipeline, `SIGTERM`, the `processing` lock, two simultaneous instances and stale rows.
