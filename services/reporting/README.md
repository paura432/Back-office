# `services/reporting`

Endpoints of the business performance pipeline (TrackFlow data pipelines BRIEFING and `data/pipelines/PIPELINE_DESIGN.md`, section 5.2), kept apart from `/telemetry`. The router only validates requests and maps errors to HTTP; SQL, KPI rules and the Prefect trigger live in `data/pipelines/business_performance/entrypoints.py`. `services/` imports from `data/`, never the other way round.

It is mounted by `services/api/main.py`, so it shares the API conventions: Pydantic `response_model` on every route, errors as `{"detail": ...}`, 422 for invalid parameters and 503 when storage is unavailable. There is no authentication yet (auth routes are 501 stubs); the manual trigger is only enabled with `APP_ENV` `development` or `test`, like the inventory demo.

| Endpoint | Response |
|---|---|
| `GET /reporting/weekly-warehouse-client-performance?week_start=YYYY-MM-DD` | The BRIEFING contract: `{"week_start", "entries": [...]}`, one entry per warehouse and client with `inbound_units_count`, `outbound_orders_count`, `stockout_events_count`, `discrepancy_events_count` and `discrepancy_rate`. Without `week_start`, the latest computed week. 422 if the date is not a Monday; 404 if that week has not been computed |
| `GET /reporting/pipeline-runs/latest` | Latest run (status, start and end time, records processed, rows written, sanitized error), latest completed run with the coverage of each of its weeks (`ok`, `no_activity`, `capture_gap`, `not_instrumented` per warehouse and source event), active run and data freshness. 404 before the first run |
| `POST /reporting/pipeline-runs` | Body `{"window_start", "window_end", "requested_by"}`, all optional. Schedules a run of the `business-performance-weekly` deployment with `run_deployment(timeout=0)`: `202 {"run_id", "status": "scheduled"}`. 409 with the active `run_id` if a run is pending, running or waiting for its slot; 422 for an invalid window (both dates or none, at most 13 weeks); 404 outside development/test; 503 if Prefect or the deployment are unavailable |

Configuration: `REPORTING_READ_DATABASE_DSN` (login role granted `reporting_reader`), `PREFECT_API_URL` and `APP_ENV`. Setup and tests are described in `services/api/README.md`.
