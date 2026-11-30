"""SQL del pipeline de desempeño de negocio.

- Fuente: ``public.telemetry_events``, solo lectura, con un rol miembro de
  ``telemetry_reader``. Siempre se filtra por ventana de ``timestamp`` (y por
  ``event_type`` cuando aplica): nunca se lee la tabla entera.
- Destino: ``reporting.*``, con un rol miembro de ``reporting_writer`` (el
  pipeline) o de ``reporting_reader`` (los endpoints).

Las semanas son semanas ISO en UTC (``week_start`` = lunes). Las fechas se
pasan a SQL como medianoche UTC con zona horaria, para no depender del
``TimeZone`` de la sesión. Ningún error incluye el DSN.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timezone
from decimal import Decimal

import pandas as pd
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from data.pipelines.business_performance import config
from data.process.weekly_performance import SOURCE_EVENT_TYPES

CONNECT_TIMEOUT_SECONDS = 3
EVENT_COLUMNS = ["event_id", "event_type", "timestamp", "service", "tags"]


def connect(dsn: str, **kwargs) -> psycopg.Connection:
    return psycopg.connect(dsn, connect_timeout=CONNECT_TIMEOUT_SECONDS, **kwargs)


def utc_midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


def _range(start: date, end: date) -> dict:
    return {"start": utc_midnight(start), "end": utc_midnight(end)}


# --- Fuente: public.telemetry_events ------------------------------------------

EXTRACT_EVENTS = """
select event_id::text as event_id, event_type, "timestamp", service, tags
from public.telemetry_events
where event_type = any(%(types)s)
  and "timestamp" >= %(start)s and "timestamp" < %(end)s
"""

# Latido por almacén y día: cualquier evento que lleve tags.warehouse.
# Distingue "cero actividad" de "no ha llegado nada" (§6.4).
HEARTBEAT = """
select tags->>'warehouse' as warehouse, ("timestamp" at time zone 'UTC')::date as day, count(*)::int as events
from public.telemetry_events
where tags ? 'warehouse'
  and "timestamp" >= %(start)s and "timestamp" < %(end)s
group by 1, 2
"""

INSTRUMENTED_SINCE = """
select event_type, min("timestamp") as first_seen
from public.telemetry_events
where event_type = any(%(types)s)
group by event_type
"""

# Huella de cada semana: detecta semanas ya cargadas que han cambiado (§2.5).
# date_trunc('week') devuelve el lunes, igual que la semana ISO.
WEEK_FINGERPRINTS = """
select date_trunc('week', "timestamp" at time zone 'UTC')::date as week_start,
       md5(string_agg(event_id::text, ',' order by event_id)) as checksum
from public.telemetry_events
where event_type = any(%(types)s)
  and "timestamp" >= %(start)s and "timestamp" < %(end)s
group by 1
"""


def extract_source_events(dsn: str, start: date, end: date) -> pd.DataFrame:
    """Eventos de los cuatro tipos fuente con ``timestamp`` en ``[start, end)``."""
    with connect(dsn) as connection:
        rows = connection.execute(EXTRACT_EVENTS, {"types": list(SOURCE_EVENT_TYPES), **_range(start, end)}).fetchall()
    return pd.DataFrame(rows, columns=EVENT_COLUMNS)


def warehouse_heartbeat(dsn: str, start: date, end: date) -> pd.DataFrame:
    """Eventos de cualquier tipo con almacén, por almacén y día UTC."""
    with connect(dsn) as connection:
        rows = connection.execute(HEARTBEAT, _range(start, end)).fetchall()
    return pd.DataFrame(rows, columns=["warehouse", "day", "events"]).sort_values(["warehouse", "day"]).reset_index(
        drop=True)


def instrumented_since(dsn: str) -> dict[str, str | None]:
    """Primera aparición de cada tipo fuente (ISO 8601 en UTC) o ``None``."""
    with connect(dsn) as connection:
        found = dict(connection.execute(INSTRUMENTED_SINCE, {"types": list(SOURCE_EVENT_TYPES)}).fetchall())
    return {
        event_type: found[event_type].astimezone(timezone.utc).isoformat() if event_type in found else None
        for event_type in SOURCE_EVENT_TYPES
    }


def week_fingerprints(dsn: str, start: date, end: date) -> dict[date, str]:
    """Huella de los eventos fuente de cada semana de ``[start, end)`` con eventos."""
    with connect(dsn) as connection:
        rows = connection.execute(WEEK_FINGERPRINTS, {"types": list(SOURCE_EVENT_TYPES), **_range(start, end)})
        return dict(rows.fetchall())


# --- Destino: control de corridas -------------------------------------------------

LOADED_WEEKS = """
select distinct on (week_start) week_start, source_checksum, events_after_dedupe
from reporting.pipeline_run_weeks
where status = 'loaded' and week_start >= %(start)s and week_start < %(end)s
order by week_start, finished_at desc
"""

INSERT_RUN = """
insert into reporting.pipeline_runs
  (run_id, flow_name, trigger, requested_by, window_start, window_end, status, pipeline_version, finished_at,
   error_message)
values (%(run_id)s, %(flow_name)s, %(trigger)s, %(requested_by)s, %(window_start)s, %(window_end)s, %(status)s,
        %(pipeline_version)s, case when %(status)s = 'running' then null else now() end, %(error_message)s)
on conflict (run_id) do update
set status = excluded.status, started_at = now(), finished_at = excluded.finished_at,
    window_start = excluded.window_start, window_end = excluded.window_end, error_message = excluded.error_message
"""

# Con el candado en la mano, cualquier otra fila 'running' es de una corrida
# que murió sin cerrarse (su conexión liberó el candado al caer).
MARK_ORPHANS = """
update reporting.pipeline_runs
set status = 'crashed', finished_at = greatest(now(), started_at),
    error_message = 'Orphaned run: the pipeline lock was released without closing the run'
where status = 'running' and run_id <> %(run_id)s
returning run_id::text
"""

LOCK_HOLDER = """
select run_id::text from reporting.pipeline_runs where status = 'running' order by started_at desc limit 1
"""

FINISH_FIELDS = (
    "status", "failed_stage", "window_start", "window_end", "events_extracted", "events_deduplicated",
    "events_invalid", "rows_inserted", "rows_updated", "rows_unchanged", "rows_deleted", "late_weeks_detected",
    "source_max_timestamp", "error_class", "error_message",
)


def loaded_weeks(dsn: str, start: date, end: date) -> dict[date, dict]:
    """Huella y eventos tras dedupe de la última carga de cada semana de
    ``[start, end)``."""
    with connect(dsn, row_factory=dict_row) as connection:
        rows = connection.execute(LOADED_WEEKS, {"start": start, "end": end}).fetchall()
    return {row["week_start"]: row for row in rows}


def try_lock(connection: psycopg.Connection) -> bool:
    """Candado de sesión: se libera al cerrar la conexión, también si el
    proceso muere, así que nunca queda bloqueado."""
    return connection.execute("select pg_try_advisory_lock(%s)", (config.LOCK_KEY,)).fetchone()[0]


def lock_holder(connection: psycopg.Connection) -> str | None:
    row = connection.execute(LOCK_HOLDER).fetchone()
    return row[0] if row else None


def insert_run(connection: psycopg.Connection, **run) -> None:
    connection.execute(INSERT_RUN, {
        "flow_name": config.FLOW_NAME, "pipeline_version": config.PIPELINE_VERSION, "error_message": None, **run,
    })


def mark_orphans_crashed(connection: psycopg.Connection, run_id: str) -> list[str]:
    return [row[0] for row in connection.execute(MARK_ORPHANS, {"run_id": run_id}).fetchall()]


def finish_run(dsn: str, run_id: str, *, only_if_running: bool = False, **fields) -> None:
    """Cierra la fila de la corrida. ``last_completed_week`` sale de las
    semanas confirmadas en ``pipeline_run_weeks``, así que también es correcta
    cuando la carga falla a mitad."""
    unknown = set(fields) - set(FINISH_FIELDS)
    if unknown:
        raise ValueError(f"Unknown pipeline_runs fields: {sorted(unknown)}")
    assignments = [sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder(name)) for name in fields]
    query = sql.SQL("""
        update reporting.pipeline_runs r
        set {assignments}, finished_at = greatest(now(), r.started_at),
            last_completed_week = (select max(w.week_start) from reporting.pipeline_run_weeks w
                                   where w.run_id = r.run_id and w.status = 'loaded')
        where r.run_id = {run_id} {only_if_running}
    """).format(
        assignments=sql.SQL(", ").join(assignments),
        run_id=sql.Placeholder("run_id"),
        only_if_running=sql.SQL("and r.status = 'running'" if only_if_running else ""),
    )
    with connect(dsn) as connection:
        connection.execute(query, {**fields, "run_id": run_id})


# --- Destino: carga de la semana ---------------------------------------------------

# Upsert sobre el unique (warehouse, client_id, week_start) del BRIEFING. Solo
# actualiza si cambia algún recuento: reescribir la misma semana no toca
# ninguna fila ni genera histórico.
UPSERT_ROWS = """
insert into reporting.weekly_warehouse_client_performance as t
  (warehouse, client_id, week_start, inbound_units_count, outbound_orders_count, stockout_events_count,
   discrepancy_events_count, discrepancy_rate, computed_at)
select r.warehouse, r.client_id, r.week_start, r.inbound_units_count, r.outbound_orders_count,
       r.stockout_events_count, r.discrepancy_events_count, r.discrepancy_rate, now()
from jsonb_to_recordset(%(rows)s::jsonb) as r(
  warehouse text, client_id text, week_start date, inbound_units_count integer, outbound_orders_count integer,
  stockout_events_count integer, discrepancy_events_count integer, discrepancy_rate numeric
)
on conflict (warehouse, client_id, week_start) do update
set inbound_units_count = excluded.inbound_units_count,
    outbound_orders_count = excluded.outbound_orders_count,
    stockout_events_count = excluded.stockout_events_count,
    discrepancy_events_count = excluded.discrepancy_events_count,
    discrepancy_rate = excluded.discrepancy_rate,
    computed_at = excluded.computed_at
where (t.inbound_units_count, t.outbound_orders_count, t.stockout_events_count, t.discrepancy_events_count)
      is distinct from
      (excluded.inbound_units_count, excluded.outbound_orders_count, excluded.stockout_events_count,
       excluded.discrepancy_events_count)
returning (xmax = 0) as inserted
"""

# Combinaciones de la semana que ya no salen en el cálculo. El trigger de
# historial guarda lo borrado con el run_id de reporting.run_id.
DELETE_OBSOLETE = """
delete from reporting.weekly_warehouse_client_performance t
where t.week_start = %(week)s
  and not exists (
    select 1 from jsonb_to_recordset(%(rows)s::jsonb) as k(warehouse text, client_id text)
    where k.warehouse = t.warehouse and k.client_id = t.client_id
  )
"""

UPSERT_RUN_WEEK = """
insert into reporting.pipeline_run_weeks
  (run_id, week_start, status, events_extracted, events_after_dedupe, rows_written, source_checksum, coverage,
   quality)
values (%(run_id)s, %(week_start)s, %(status)s, %(events_extracted)s, %(events_after_dedupe)s, %(rows_written)s,
        %(source_checksum)s, %(coverage)s::jsonb, %(quality)s::jsonb)
on conflict (run_id, week_start) do update
set status = excluded.status, events_extracted = excluded.events_extracted,
    events_after_dedupe = excluded.events_after_dedupe, rows_written = excluded.rows_written,
    source_checksum = excluded.source_checksum, coverage = excluded.coverage, quality = excluded.quality,
    finished_at = now()
"""


def load_week(connection: psycopg.Connection, run_id: str, week: dict, rows: list[dict], coverage: dict,
              quality: dict) -> dict:
    """Carga una semana en una transacción: upsert de sus filas, borrado de
    las obsoletas y fila ``loaded`` en ``pipeline_run_weeks``. O entra la
    semana entera o no entra nada de ella."""
    payload = json.dumps(rows)
    with connection.transaction():
        connection.execute("select set_config('reporting.run_id', %s, true)", (run_id,))
        written = connection.execute(UPSERT_ROWS, {"rows": payload}).fetchall()
        inserted = sum(1 for (is_insert,) in written if is_insert)
        deleted = connection.execute(DELETE_OBSOLETE, {"week": week["week_start"], "rows": payload}).rowcount
        connection.execute(UPSERT_RUN_WEEK, {
            "run_id": run_id, "week_start": week["week_start"], "status": "loaded",
            "events_extracted": week["events_extracted"], "events_after_dedupe": week["events_after_dedupe"],
            "rows_written": len(written), "source_checksum": week["source_checksum"],
            "coverage": json.dumps(coverage), "quality": json.dumps(quality),
        })
    return {"inserted": inserted, "updated": len(written) - inserted, "unchanged": len(rows) - len(written),
            "deleted": deleted}


def record_failed_week(connection: psycopg.Connection, run_id: str, week: dict) -> None:
    """Deja constancia de la semana cuya transacción falló por un error de
    datos. Los errores de conexión no llegan aquí: no habría con qué escribir."""
    with connection.transaction():
        connection.execute(UPSERT_RUN_WEEK, {
            "run_id": run_id, "week_start": week["week_start"], "status": "failed",
            "events_extracted": week["events_extracted"], "events_after_dedupe": week["events_after_dedupe"],
            "rows_written": 0, "source_checksum": week["source_checksum"], "coverage": "{}", "quality": "{}",
        })


# --- Lecturas para los endpoints ----------------------------------------------------

RUN_COLUMNS = (
    "run_id", "flow_name", "trigger", "requested_by", "window_start", "window_end", "started_at", "finished_at",
    "status", "failed_stage", "last_completed_week", "events_extracted", "events_deduplicated", "events_invalid",
    "rows_inserted", "rows_updated", "rows_unchanged", "rows_deleted", "late_weeks_detected", "source_max_timestamp",
    "pipeline_version", "error_class", "error_message",
)
_RUN_SELECT = sql.SQL("select {} from reporting.pipeline_runs").format(
    sql.SQL(", ").join(sql.Identifier(column) for column in RUN_COLUMNS)
)

RUN_WEEKS = """
select week_start, status, events_extracted, events_after_dedupe, rows_written, coverage, finished_at
from reporting.pipeline_run_weeks where run_id = %(run_id)s order by week_start
"""

LATEST_WEEK = "select max(week_start) as week_start from reporting.pipeline_run_weeks where status = 'loaded'"

WEEK_LOADED = """
select exists (select 1 from reporting.pipeline_run_weeks where status = 'loaded' and week_start = %(week)s) as loaded
"""

WEEK_ROWS = """
select warehouse, client_id, inbound_units_count, outbound_orders_count, stockout_events_count,
       discrepancy_events_count, discrepancy_rate
from reporting.weekly_warehouse_client_performance
where week_start = %(week)s
order by warehouse, client_id
"""


def _plain(row: dict) -> dict:
    """numeric -> float y uuid -> texto, listos para JSON."""
    return {
        key: float(value) if isinstance(value, Decimal) else str(value) if key == "run_id" and value else value
        for key, value in row.items()
    }


def _one_run(connection: psycopg.Connection, where: str, params: dict | None = None) -> dict | None:
    query = _RUN_SELECT + sql.SQL(" " + where + " order by started_at desc limit 1")
    row = connection.execute(query, params or {}).fetchone()
    return _plain(row) if row else None


def read_latest_runs(dsn: str) -> dict:
    """Última corrida, última completada (con sus semanas y cobertura) y
    corrida activa."""
    with connect(dsn, row_factory=dict_row) as connection:
        last_completed = _one_run(connection, "where status = 'completed'")
        if last_completed:
            last_completed["weeks"] = connection.execute(RUN_WEEKS, {"run_id": last_completed["run_id"]}).fetchall()
        return {
            "last_run": _one_run(connection, ""),
            "last_completed_run": last_completed,
            "active_run": _one_run(connection, "where status = 'running'"),
            "latest_week_start": connection.execute(LATEST_WEEK).fetchone()["week_start"],
        }


def read_week(dsn: str, week: date | None) -> tuple[date | None, list[dict] | None]:
    """Filas de una semana calculada. Sin ``week``, la más reciente. Devuelve
    ``(semana, None)`` si esa semana no se ha calculado nunca."""
    with connect(dsn, row_factory=dict_row) as connection:
        if week is None:
            week = connection.execute(LATEST_WEEK).fetchone()["week_start"]
            if week is None:
                return None, None
        elif not connection.execute(WEEK_LOADED, {"week": week}).fetchone()["loaded"]:
            return week, None
        rows = connection.execute(WEEK_ROWS, {"week": week}).fetchall()
    return week, [_plain(row) for row in rows]

