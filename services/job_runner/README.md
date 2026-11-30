# `services/job_runner`

State of the nightly background jobs in `public.job_runs` (migration `services/api/supabase/migrations/20261130120000_create_job_runs.sql`). All `job_runs` persistence lives here; `scripts/nightly_export.py` only orchestrates. It is a plain Python module, not an HTTP service: the API does not mount it and the job runs as its own process.

```
pending → processing → completed
                    ↘ failed
```

| Function | Transition / query |
|---|---|
| `create_run(job_name, target_date)` | Inserts a `pending` row and returns its id |
| `mark_processing(run_id)` | `pending` → `processing`, sets `started_at`. Returns `False` if another run of the same job is already `processing` |
| `mark_completed(run_id)` | `processing` → `completed`, sets `finished_at` |
| `mark_failed(run_id, error_message)` | `pending` or `processing` → `failed`, sets `finished_at` and the message (clipped to 2,000 characters) |
| `has_processing_lock(job_name)` | Is any run of the job `processing`? |
| `has_completed_for_date(job_name, target_date)` | Is there a `completed` run for that day? Idempotency key: `(job_name, target_date)` |
| `fail_stale_runs(job_name, older_than)` | Marks `failed` the `pending`/`processing` rows older than `older_than`: rows left behind by a process that died without running its `finally` (`SIGKILL`, machine shutdown) |
| `get_run(run_id)` | Full row |

**The lock is the `processing` status.** There is no lock table or column. The partial unique index `job_runs_one_processing_per_job` (`unique (job_name) where status = 'processing'`) makes it atomic: if two instances check `has_processing_lock` at the same time, only one can move its row to `processing`. Any other transition that does not start from the expected status raises `JobRunError`.

`job_runs` is not `reporting.pipeline_runs`: `job_runs` records the nightly orchestration (CSV export, pipeline subprocess, lock and per-day idempotency); `pipeline_runs` records the ETL phases of each pipeline run, written by the pipeline itself.

Configuration: `JOB_RUNNER_DATABASE_DSN`, a login role granted `job_runner_writer` (select, insert and update on `job_runs`) and `telemetry_reader` (for the CSV export). Each function opens a short autocommit connection, so every transition is committed as soon as it happens. Tests: `tests/jobs/`.

> _Spanish version: [README.es.md](./README.es.md)._
