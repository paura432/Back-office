-- Control table for nightly background jobs (scripts/nightly_export.py).
-- It records the orchestration layer only: CSV export, pipeline subprocess,
-- lock and per-day idempotency. ETL phases stay in reporting.pipeline_runs.
--
-- State machine: pending -> processing -> completed | failed.
-- The lock is the 'processing' status itself. The partial unique index below
-- makes it atomic: a second instance cannot move its row to 'processing' while
-- another row of the same job is there, even if both checked at the same time.

create table public.job_runs (
  id bigint generated always as identity primary key,
  job_name text not null check (job_name ~ '^[a-z][a-z0-9_]{0,63}$'),
  target_date date not null,
  status text not null default 'pending'
    check (status in ('pending', 'processing', 'completed', 'failed')),
  started_at timestamptz,
  finished_at timestamptz,
  error_message text,
  created_at timestamptz not null default now(),
  check (status <> 'processing' or started_at is not null),
  check (status not in ('completed', 'failed') or finished_at is not null),
  check (status <> 'failed' or error_message is not null)
);

comment on table public.job_runs is
  'One row per execution of a nightly job; status processing is the lock';

create index job_runs_job_name_target_date_idx on public.job_runs (job_name, target_date);
create index job_runs_job_name_status_idx on public.job_runs (job_name, status);
create unique index job_runs_one_processing_per_job on public.job_runs (job_name)
  where status = 'processing';

-- Same access pattern as telemetry_events: no access for the Data API roles,
-- a dedicated group role for the job's login role.
alter table public.job_runs enable row level security;
alter table public.job_runs force row level security;
revoke all on table public.job_runs from public, anon, authenticated, service_role;

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'job_runner_writer') then
    create role job_runner_writer nologin;
  end if;
end;
$$;

grant usage on schema public to job_runner_writer;
grant select, insert, update on table public.job_runs to job_runner_writer;

create policy job_runner_writer_all on public.job_runs
  for all to job_runner_writer
  using (true)
  with check (true);
