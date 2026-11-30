-- Destination table of the TrackFlow data pipelines BRIEFING and its support
-- tables (data/pipelines/PIPELINE_DESIGN.md, sections 2.6, 3.2 and 3.3).
--
-- It replaces the provisional design of 20261106193654_create_reporting_schema.sql,
-- made before the BRIEFING was available: reporting.executive_kpis_daily, its
-- history and reporting.pipeline_run_days are dropped. reporting.pipeline_runs
-- is kept (same execution log) with its date columns renamed to weeks.

drop table reporting.executive_kpis_daily_history;
drop table reporting.executive_kpis_daily;
drop function reporting.executive_kpis_daily_keep_history();
drop table reporting.pipeline_run_days;

alter table reporting.pipeline_runs rename column last_completed_date to last_completed_week;
alter table reporting.pipeline_runs rename column late_days_detected to late_weeks_detected;
comment on column reporting.pipeline_runs.window_start is 'First week_start recomputed (Monday, UTC)';
comment on column reporting.pipeline_runs.window_end is 'Exclusive: Monday after the last week recomputed';

-- Exactly as in the BRIEFING ("Destination table"). The upsert relies on
-- unique (warehouse, client_id, week_start).
create table reporting.weekly_warehouse_client_performance (
  id uuid primary key default gen_random_uuid(),
  warehouse text not null,
  client_id text not null,
  week_start date not null,
  inbound_units_count integer not null default 0,
  outbound_orders_count integer not null default 0,
  stockout_events_count integer not null default 0,
  discrepancy_events_count integer not null default 0,
  discrepancy_rate numeric not null default 0,
  computed_at timestamptz not null default now(),
  unique (warehouse, client_id, week_start)
);

create index weekly_warehouse_client_performance_week_idx
  on reporting.weekly_warehouse_client_performance (week_start);

comment on table reporting.weekly_warehouse_client_performance is
  'Weekly Warehouse and Client Performance Report: one row per warehouse, client and ISO week (Monday, UTC)';

-- Previous versions of every row that was updated or deleted. The replacing
-- run comes from the transaction setting reporting.run_id, set by the load.
create table reporting.weekly_warehouse_client_performance_history (
  history_id               bigint      generated always as identity primary key,
  operation                text        not null check (operation in ('UPDATE', 'DELETE')),
  replaced_by_run_id       uuid,
  changed_at               timestamptz not null default now(),
  id                       uuid        not null,
  warehouse                text        not null,
  client_id                text        not null,
  week_start               date        not null,
  inbound_units_count      integer     not null,
  outbound_orders_count    integer     not null,
  stockout_events_count    integer     not null,
  discrepancy_events_count integer     not null,
  discrepancy_rate         numeric     not null,
  computed_at              timestamptz not null
);

create index weekly_warehouse_client_performance_history_key_idx
  on reporting.weekly_warehouse_client_performance_history (warehouse, client_id, week_start);

create function reporting.weekly_warehouse_client_performance_keep_history()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  insert into reporting.weekly_warehouse_client_performance_history (
    operation, replaced_by_run_id, id, warehouse, client_id, week_start, inbound_units_count,
    outbound_orders_count, stockout_events_count, discrepancy_events_count, discrepancy_rate, computed_at
  ) values (
    tg_op, nullif(current_setting('reporting.run_id', true), '')::uuid, old.id, old.warehouse, old.client_id,
    old.week_start, old.inbound_units_count, old.outbound_orders_count, old.stockout_events_count,
    old.discrepancy_events_count, old.discrepancy_rate, old.computed_at
  );
  return null;
end;
$$;

create trigger weekly_warehouse_client_performance_keep_history
  after update or delete on reporting.weekly_warehouse_client_performance
  for each row execute function reporting.weekly_warehouse_client_performance_keep_history();

create trigger weekly_warehouse_client_performance_history_no_update_delete
  before update or delete on reporting.weekly_warehouse_client_performance_history
  for each row execute function reporting.reject_change();

create trigger weekly_warehouse_client_performance_history_no_truncate
  before truncate on reporting.weekly_warehouse_client_performance_history
  for each statement execute function reporting.reject_change();

revoke all on function reporting.weekly_warehouse_client_performance_keep_history()
  from public, anon, authenticated, service_role;

-- Checkpoint, fingerprint, coverage and quality per run and week. A 'loaded'
-- row is written in the same transaction as that week's rows.
create table reporting.pipeline_run_weeks (
  run_id              uuid        not null references reporting.pipeline_runs (run_id),
  week_start          date        not null check (extract(isodow from week_start) = 1),
  status              text        not null check (status in ('loaded', 'failed')),
  events_extracted    integer     not null,
  events_after_dedupe integer     not null,
  rows_written        integer     not null,
  source_checksum     text        not null,
  coverage            jsonb       not null default '{}' check (jsonb_typeof(coverage) = 'object'),
  quality             jsonb       not null default '{}' check (jsonb_typeof(quality) = 'object'),
  finished_at         timestamptz not null default now(),
  primary key (run_id, week_start)
);

create index pipeline_run_weeks_week_idx on reporting.pipeline_run_weeks (week_start, finished_at desc);

alter table reporting.weekly_warehouse_client_performance enable row level security;
alter table reporting.weekly_warehouse_client_performance force row level security;
alter table reporting.weekly_warehouse_client_performance_history enable row level security;
alter table reporting.weekly_warehouse_client_performance_history force row level security;
alter table reporting.pipeline_run_weeks enable row level security;
alter table reporting.pipeline_run_weeks force row level security;

revoke all on reporting.weekly_warehouse_client_performance, reporting.weekly_warehouse_client_performance_history,
  reporting.pipeline_run_weeks from public, anon, authenticated, service_role;
revoke all on all sequences in schema reporting from public, anon, authenticated, service_role;

grant select, insert, update, delete
  on reporting.weekly_warehouse_client_performance, reporting.pipeline_run_weeks
  to reporting_writer;
grant select, insert on reporting.weekly_warehouse_client_performance_history to reporting_writer;
grant select
  on reporting.weekly_warehouse_client_performance, reporting.weekly_warehouse_client_performance_history,
     reporting.pipeline_run_weeks
  to reporting_reader;

create policy reporting_writer_all on reporting.weekly_warehouse_client_performance
  for all to reporting_writer using (true) with check (true);
create policy reporting_writer_all on reporting.weekly_warehouse_client_performance_history
  for all to reporting_writer using (true) with check (true);
create policy reporting_writer_all on reporting.pipeline_run_weeks
  for all to reporting_writer using (true) with check (true);

create policy reporting_reader_select on reporting.weekly_warehouse_client_performance
  for select to reporting_reader using (true);
create policy reporting_reader_select on reporting.weekly_warehouse_client_performance_history
  for select to reporting_reader using (true);
create policy reporting_reader_select on reporting.pipeline_run_weeks
  for select to reporting_reader using (true);
