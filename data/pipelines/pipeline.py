"""Pipeline de desempeño de negocio de TrackFlow.

Lee ``public.telemetry_events`` (solo lectura) y carga el «Reporte Semanal de
Desempeño por Almacén y Cliente» del BRIEFING de data pipelines en
``reporting.weekly_warehouse_client_performance``: una fila por almacén,
cliente y semana ISO con el volumen de entrada, el throughput de salida, la
frecuencia de quiebre de stock y la tasa de discrepancia. Diseño en
``data/pipelines/PIPELINE_DESIGN.md``; no toca ``telemetry_events`` ni
``services/api/app/telemetry/analysis.py``.

``business_performance_flow`` coordina cinco subflows (§4.1 del diseño):

    extract_weekly_performance_events          telemetry_events -> PerformanceSourceEvents
    compute_weekly_performance                 -> WeeklyPerformance (una task por KPI)
    check_weekly_performance_quality           opcional, return_state=True
    load_weekly_warehouse_client_performance   -> reporting.weekly_warehouse_client_performance
    export_weekly_performance_snapshot         opcional, return_state=True

Cada subflow recibe y devuelve sus datos de forma explícita y se puede
ejecutar por separado; las transformaciones son funciones puras de
``data/process/weekly_performance.py``.

Ejecución, desde la raíz del repositorio y con las variables de entorno de
``data/pipelines/README.md`` (los DSN también pueden venir de bloques
``Secret`` de Prefect):

    uv run --project data/pipelines python data/pipelines/pipeline.py
        La última semana cerrada más las semanas con eventos tardíos.
    uv run --project data/pipelines python data/pipelines/pipeline.py --start 2026-11-02 --end 2026-11-16
        Las semanas que contienen [start, end), como mucho 13.
    uv run --project data/pipelines python data/pipelines/pipeline.py --serve
        Registra el deployment ``business-performance-weekly`` y ejecuta sus
        corridas: las del cron y las que dispara POST /reporting/pipeline-runs.
        Necesita un servidor de Prefect (PREFECT_API_URL).

Con el entorno ya activado, ``python data/pipelines/pipeline.py`` es lo mismo.

Frecuencia: semanal, los lunes a las 04:00 UTC (``config.DEPLOYMENT_CRON``),
para que el reporte esté fresco el lunes por la mañana.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # ejecutado como script, sys.path[0] es data/pipelines
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import psycopg  # noqa: E402
from prefect import flow, get_run_logger, serve, task  # noqa: E402
from prefect.blocks.system import Secret  # noqa: E402
from prefect.cache_policies import NO_CACHE  # noqa: E402
from prefect.client.schemas.objects import ConcurrencyLimitConfig, ConcurrencyLimitStrategy  # noqa: E402
from prefect.logging import get_logger  # noqa: E402
from prefect.runtime import flow_run  # noqa: E402
from prefect.schedules import Cron  # noqa: E402
from prefect.states import Cancelled  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field, computed_field  # noqa: E402

from data.pipelines.business_performance import config, storage  # noqa: E402
from data.process import weekly_performance  # noqa: E402

FAILED_STAGES = ("extract", "transform", "quality", "load")


# --- Configuración ----------------------------------------------------------------


def _dsn(env_name: str, block_name: str) -> str:
    """Variable de entorno o, si no está, bloque ``Secret`` de Prefect (§4.4)."""
    value = os.environ.get(env_name)
    if value:
        return value
    try:
        return Secret.load(block_name).get()
    except Exception as exc:  # bloque inexistente o sin servidor de Prefect
        raise RuntimeError(f"Set {env_name} or create the Prefect Secret block '{block_name}'") from exc


def source_dsn() -> str:
    """Rol de login miembro de ``telemetry_reader``."""
    return _dsn(config.SOURCE_DSN_ENV, config.SOURCE_DSN_BLOCK)


def reporting_dsn() -> str:
    """Rol de login miembro de ``reporting_writer``."""
    return _dsn(config.REPORTING_DSN_ENV, config.REPORTING_DSN_BLOCK)


def _safe_message(exc: BaseException) -> str:
    """Mensaje para ``pipeline_runs.error_message``. De los errores de
    psycopg solo guardamos clase y SQLSTATE: su texto puede llevar host,
    puerto y usuario de la conexión."""
    if isinstance(exc, psycopg.Error):
        return f"{type(exc).__name__} (sqlstate {exc.sqlstate or 'n/a'})"
    return str(exc)[:500]


# --- Reintentos ------------------------------------------------------------------

# Tasks que hablan con la base de datos (Supabase): 3 reintentos con esperas
# de 10 s, 1 min y 5 min. Cubren un reinicio de Postgres o un corte del pooler
# de unos 6 minutos sin que nadie intervenga. No ponemos más porque, mientras
# espera, la corrida ocupa el único hueco del deployment, y si la caída dura
# más la siguiente corrida (cron o manual) recalcula las mismas semanas sin
# duplicar nada (§3.1).
DB_RETRIES = 3
DB_RETRY_DELAYS = [10, 60, 300]


def is_transient_db_error(task, task_run, state) -> bool:
    """Solo se reintentan los errores de conexión (``OperationalError``). Un
    error de datos, de permisos o de código daría lo mismo en el siguiente
    intento."""
    try:
        state.result()
    except psycopg.OperationalError:
        return True
    except Exception:
        return False
    return False


# Ninguna task con acceso a la base de datos se cachea: una reejecución tiene
# que volver a leer la fuente porque pueden haber llegado eventos tardíos.
DB_TASK = {
    "retries": DB_RETRIES,
    "retry_delay_seconds": DB_RETRY_DELAYS,
    "retry_condition_fn": is_transient_db_error,
    "cache_policy": NO_CACHE,
}


# --- Fronteras entre subflows ------------------------------------------------------
#
# Prefect guarda como JSON los parámetros de cada subflow. Los eventos y las
# filas van en campos excluidos de esa serialización: en la UI de Prefect cada
# subflow muestra la ventana y los recuentos, no los datos de negocio.


class PerformanceSourceEvents(BaseModel):
    """Salida de ``extract_weekly_performance_events`` y entrada de
    ``compute_weekly_performance`` y ``check_weekly_performance_quality``."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    window_start: date
    window_end: date
    late_weeks_detected: int = 0
    instrumented_since: dict[str, str | None]
    loaded_history: dict[str, int] = Field(default_factory=dict)
    """Eventos tras dedupe de cada semana ya cargada (comparación de volumen)."""
    events: pd.DataFrame = Field(exclude=True, repr=False)
    """Eventos fuente desde 7 días antes de la ventana (§2.3)."""
    heartbeat: pd.DataFrame = Field(exclude=True, repr=False)
    """Eventos de cualquier tipo con almacén, por almacén y día, en la ventana."""

    @computed_field
    @property
    def event_count(self) -> int:
        return len(self.events)


class WeeklyPerformance(BaseModel):
    """Salida de ``compute_weekly_performance`` y entrada de
    ``load_weekly_warehouse_client_performance``: las filas de la tabla del
    BRIEFING, el resumen y la cobertura de cada semana y los totales."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    window_start: date
    window_end: date
    weeks: list[dict]
    coverage: dict[str, dict[str, dict[str, str]]]
    totals: dict
    rows: list[dict] = Field(exclude=True, repr=False)
    events: pd.DataFrame = Field(exclude=True, repr=False)
    """Eventos válidos y únicos de la ventana, ya con ``week_start``."""

    @computed_field
    @property
    def row_count(self) -> int:
        return len(self.rows)

    @computed_field
    @property
    def coverage_counts(self) -> dict[str, int]:
        return weekly_performance.coverage_counts(self.coverage)


# --- Extracción ------------------------------------------------------------------


@dataclass
class RunHandle:
    run_id: str
    connection: psycopg.Connection | None  # conexión de control que mantiene el candado
    lock_holder: str | None = None


@task(name="register_run", **DB_TASK)
def register_run(
    run_id: str, trigger: str, requested_by: str | None, window_start: date, window_end: date
) -> RunHandle:
    """Toma el candado del pipeline y registra la corrida como ``running``.
    Si otra corrida lo tiene, registra esta como ``skipped`` y devuelve un
    handle sin conexión."""
    logger = get_run_logger()
    connection = storage.connect(reporting_dsn(), autocommit=True)
    try:
        run = {"run_id": run_id, "trigger": trigger, "requested_by": requested_by,
               "window_start": window_start, "window_end": window_end}
        if not storage.try_lock(connection):
            holder = storage.lock_holder(connection)
            storage.insert_run(connection, **run, status="skipped",
                               error_message=f"Pipeline lock held by run {holder or 'unknown'}")
            connection.close()
            return RunHandle(run_id, None, holder)
        orphans = storage.mark_orphans_crashed(connection, run_id)
        if orphans:
            logger.warning("Marked %d orphaned run(s) as crashed: %s", len(orphans), ", ".join(orphans))
        storage.insert_run(connection, **run, status="running")
        return RunHandle(run_id, connection)
    except BaseException:
        connection.close()  # libera el candado antes de reintentar
        raise


@task(name="detect_changed_weeks", **DB_TASK)
def detect_changed_weeks(this_monday: date) -> dict:
    """Compara la huella de las últimas 5 semanas cerradas con la que se
    cargó y amplía la ventana hasta la primera semana que ha cambiado (§2.5)."""
    audit_start = this_monday - timedelta(weeks=config.AUDIT_WEEKS)
    current = storage.week_fingerprints(source_dsn(), audit_start, this_monday)
    stored = {week: row["source_checksum"]
              for week, row in storage.loaded_weeks(reporting_dsn(), audit_start, this_monday).items()}
    plan = weekly_performance.plan_window(current, stored, this_monday, config.AUDIT_WEEKS)
    get_run_logger().info(
        "Window %s..%s, %d changed week(s), %d late week(s)",
        plan["window_start"], plan["window_end"], len(plan["changed_weeks"]), plan["late_weeks"],
    )
    return plan


@task(name="extract_events", **DB_TASK)
def extract_events(window_start: date, window_end: date) -> dict:
    """Lectura de §2.3: los cuatro eventos fuente desde 7 días antes de la
    ventana (para deduplicar), latido por almacén y día, primera aparición de
    cada tipo y eventos cargados de las 4 semanas anteriores."""
    dsn = source_dsn()
    events = storage.extract_source_events(
        dsn, window_start - timedelta(days=config.DEDUPE_LOOKBACK_DAYS), window_end
    )
    history = storage.loaded_weeks(reporting_dsn(), window_start - timedelta(weeks=4), window_end)
    get_run_logger().info("Extracted %d source event(s) for %s..%s", len(events), window_start, window_end)
    return {
        "events": events,
        "heartbeat": storage.warehouse_heartbeat(dsn, window_start, window_end),
        "instrumented_since": storage.instrumented_since(dsn),
        "loaded_history": {week.isoformat(): row["events_after_dedupe"] for week, row in history.items()},
    }


@flow(name="extract-weekly-performance-events")
def extract_weekly_performance_events(
    today: date, window_start: date | None = None, window_end: date | None = None
) -> PerformanceSourceEvents:
    """Subflow de extracción: lee de ``telemetry_events`` (solo lectura) los
    eventos ``inbound_order_created``, ``outbound_order_created``,
    ``stock_threshold_triggered`` e ``inventory_discrepancy_detected``.

    Sin ventana, la decide ``detect_changed_weeks``: la última semana cerrada
    más las semanas con eventos tardíos. Con ventana, las semanas que la
    contienen."""
    late_weeks = 0
    if window_start is None and window_end is None:
        plan = detect_changed_weeks(config.monday(today))
        window_start, window_end, late_weeks = plan["window_start"], plan["window_end"], plan["late_weeks"]
    else:
        window_start, window_end = config.resolve_window(window_start, window_end, today)
    extracted = extract_events(window_start, window_end)
    return PerformanceSourceEvents(window_start=window_start, window_end=window_end,
                                   late_weeks_detected=late_weeks, **extracted)


# --- Transformación ----------------------------------------------------------------

TRANSFORM_CODE_HASH = hashlib.sha256(Path(weekly_performance.__file__).read_bytes()).hexdigest()


def performance_events_cache_key(context, parameters: dict) -> str:
    """Clave de caché de ``prepare_events``: un hash de todo lo que decide su
    salida, y de nada más.

    - Los eventos de entrada, por sus ``event_id``. ``telemetry_events`` es
      append-only (los triggers bloquean UPDATE y DELETE), así que el mismo
      conjunto de ``event_id`` es siempre el mismo contenido. Un evento tardío
      o un duplicado nuevo cambia la clave y obliga a recalcular.
    - La ventana.
    - El código de ``data/process/weekly_performance.py``: un cambio de
      lógica invalida la caché sin tener que acordarse de subir una versión.
    """
    digest = hashlib.sha256(
        f"{TRANSFORM_CODE_HASH}|{parameters['window_start']}|{parameters['window_end']}|".encode()
    )
    digest.update(",".join(sorted(parameters["events"]["event_id"].astype(str))).encode())
    return f"business-performance-weekly-events-{digest.hexdigest()}"


@task(
    name="prepare_events",
    retries=0,
    cache_key_fn=performance_events_cache_key,
    # Válida 1 hora: si la preparación ya corrió bien en la última hora con
    # exactamente los mismos eventos, no se repite (reintento de una corrida
    # cuya carga falló, disparo manual justo después del cron). Es el paso
    # caro de la transformación: valida, normaliza y deduplica la ventana más
    # los 7 días previos. Pasada la hora se recalcula aunque nada haya
    # cambiado, para no arrastrar un resultado guardado indefinidamente.
    cache_expiration=timedelta(hours=1),
)
def prepare_events(events: pd.DataFrame, window_start: date, window_end: date) -> dict:
    """UTC -> ``week_start``, validación de almacén, cliente y cantidad,
    normalización del código de almacén y dedupe por clave natural (§2.2).
    Sin reintentos, como todas las tasks de transformación: un error
    determinista no se arregla repitiendo."""
    return weekly_performance.prepare_events(events, window_start, window_end)


# Las tasks de cada KPI son baratas y no se cachean: la entrada ya viene de la
# caché de prepare_events y hashear el DataFrame costaría más que calcular.
KPI_TASK = {"retries": 0, "cache_policy": NO_CACHE}


@task(name="compute_inbound_units", **KPI_TASK)
def compute_inbound_units(events: pd.DataFrame) -> dict:
    """Volumen de entrada: unidades recibidas por almacén, cliente y semana."""
    return weekly_performance.inbound_units_count(events)


@task(name="compute_outbound_orders", **KPI_TASK)
def compute_outbound_orders(events: pd.DataFrame) -> dict:
    """Throughput de salida: pedidos preparados y despachados."""
    return weekly_performance.outbound_orders_count(events)


@task(name="compute_stockout_events", **KPI_TASK)
def compute_stockout_events(events: pd.DataFrame) -> dict:
    """Frecuencia de quiebre de stock: veces que un SKU cayó bajo el mínimo."""
    return weekly_performance.stockout_events_count(events)


@task(name="compute_discrepancies", **KPI_TASK)
def compute_discrepancies(events: pd.DataFrame) -> dict:
    """Discrepancias de inventario detectadas (numerador de la tasa)."""
    return weekly_performance.discrepancy_events_count(events)


@task(name="build_weekly_rows", **KPI_TASK)
def build_weekly_rows(inbound: dict, outbound: dict, stockouts: dict, discrepancies: dict) -> list[dict]:
    """Una fila por almacén, cliente y semana, con la tasa de discrepancia
    (discrepancias / pedidos de salida, 0 sin pedidos)."""
    return weekly_performance.build_rows(inbound, outbound, stockouts, discrepancies)


@task(name="assign_coverage", **KPI_TASK)
def assign_coverage(
    events: pd.DataFrame, heartbeat: pd.DataFrame, instrumented_since: dict, window_start: date, window_end: date
) -> dict:
    """Estado de cada semana, almacén y tipo de evento: ``ok``,
    ``no_activity``, ``capture_gap`` o ``not_instrumented`` (§6.4)."""
    return weekly_performance.assign_coverage(events, heartbeat, instrumented_since, window_start, window_end)


@flow(name="compute-weekly-performance")
def compute_weekly_performance(source: PerformanceSourceEvents) -> WeeklyPerformance:
    """Subflow de transformación: los cuatro KPIs del reporte semanal por
    almacén y cliente de la ventana de ``source``. No toca ninguna base de
    datos."""
    prepared = prepare_events(source.events, source.window_start, source.window_end)
    events = prepared["events"]
    rows = build_weekly_rows(
        compute_inbound_units(events),
        compute_outbound_orders(events),
        compute_stockout_events(events),
        compute_discrepancies(events),
    )
    coverage = assign_coverage(events, source.heartbeat, source.instrumented_since,
                               source.window_start, source.window_end)
    return WeeklyPerformance(window_start=source.window_start, window_end=source.window_end,
                             weeks=prepared["weeks"], coverage=coverage, totals=prepared["totals"], rows=rows,
                             events=events)


# --- Calidad (opcional) ------------------------------------------------------------


@task(name="check_quality", retries=0, cache_policy=NO_CACHE)
def check_quality(
    events: pd.DataFrame, heartbeat: pd.DataFrame, weeks: list[dict], run_started_at: datetime,
    history: dict[str, int],
) -> dict:
    """Señales de calidad por semana que se guardan en ``pipeline_run_weeks.quality``."""
    return weekly_performance.quality_by_week(events, heartbeat, weeks, run_started_at, history)


@flow(name="check-weekly-performance-quality")
def check_weekly_performance_quality(
    source: PerformanceSourceEvents, performance: WeeklyPerformance, run_started_at: datetime
) -> dict[str, dict]:
    """Subflow opcional: huecos, ráfagas, duplicados, inválidos, eventos con
    fecha futura y volumen frente a las semanas anteriores (§6.5 y §6.6).
    Las cifras son correctas sin él."""
    return check_quality(performance.events, source.heartbeat, performance.weeks, run_started_at,
                         source.loaded_history)


# --- Carga -----------------------------------------------------------------------


@task(name="load_weeks", **DB_TASK)
def load_weeks(run_id: str, rows: list[dict], weeks: list[dict], coverage: dict, quality: dict) -> dict:
    """Carga semana a semana, cada una en su transacción (§3.1). Un reintento
    vuelve a cargar la ventana entera: las semanas ya confirmadas salen sin
    cambios."""
    rows_by_week = defaultdict(list)
    for row in rows:
        rows_by_week[row["week_start"]].append(row)
    totals = Counter(inserted=0, updated=0, unchanged=0, deleted=0)
    with storage.connect(reporting_dsn(), autocommit=True) as connection:
        for week in weeks:
            key = week["week_start"]
            try:
                totals.update(storage.load_week(connection, run_id, week, rows_by_week[key],
                                                coverage.get(key, {}), quality.get(key, {})))
            except psycopg.OperationalError:
                raise
            except psycopg.Error:
                try:
                    storage.record_failed_week(connection, run_id, week)
                except psycopg.Error:
                    get_run_logger().error("Could not record week %s as failed", key)
                raise
    return dict(totals)


@flow(name="load-weekly-warehouse-client-performance")
def load_weekly_warehouse_client_performance(
    run_id: str, performance: WeeklyPerformance, quality: dict[str, dict]
) -> dict[str, int]:
    """Subflow de carga: upsert idempotente de ``performance`` en
    ``reporting.weekly_warehouse_client_performance`` y checkpoint de cada
    semana en ``pipeline_run_weeks``. ``run_id`` tiene que estar registrado
    en ``pipeline_runs`` (lo hace ``register_run``). Devuelve las filas
    insertadas, actualizadas, sin cambios y borradas."""
    return load_weeks(run_id, performance.rows, performance.weeks, performance.coverage, quality)


# --- Resumen de la corrida (opcional) ----------------------------------------------


@task(name="finish_run", **DB_TASK)
def finish_run(run_id: str, fields: dict) -> None:
    """Cierra la fila de ``pipeline_runs`` con estado y contadores."""
    storage.finish_run(reporting_dsn(), run_id, **fields)


@task(name="export_eval_snapshot", retries=0, cache_policy=NO_CACHE)
def export_eval_snapshot(summary: dict) -> str:
    """Guarda el resumen de la corrida en
    ``data/eval/business_performance/runs/`` para comparar corridas."""
    directory = Path(os.environ.get(config.EVAL_DIR_ENV) or ROOT / "data/eval/business_performance/runs")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{summary['run_id']}.json"
    path.write_text(json.dumps(summary, indent=2, default=str) + "\n")
    return str(path)


@flow(name="export-weekly-performance-snapshot")
def export_weekly_performance_snapshot(summary: dict) -> str:
    """Subflow opcional: si falla, la corrida sigue siendo ``completed``."""
    return export_eval_snapshot(summary)


# --- Flow principal --------------------------------------------------------------


def _close_run_hook(status: str):
    """Hook de Prefect para ``Crashed`` y ``Cancelled``. Solo cierra filas que
    siguen ``running``; si ni siquiera se ejecuta, la siguiente corrida marca
    la fila como ``crashed`` al tomar el candado."""

    def hook(flow, run, state) -> None:
        try:
            storage.finish_run(reporting_dsn(), str(run.id), only_if_running=True, status=status,
                               error_message=(state.message or status)[:500])
        except Exception as exc:  # noqa: BLE001 - un hook no debe fallar
            get_logger("business_performance").warning("Could not close run %s: %s", run.id, type(exc).__name__)

    return hook


def _record_failure(run_id: str, stage: str, exc: BaseException, fields: dict) -> None:
    logger = get_run_logger()
    try:
        # Un solo reintento: la corrida ya ha fallado y no queremos retrasar
        # su estado Failed otros 6 minutos si la base de datos sigue caída.
        finish_run.with_options(retries=1, retry_delay_seconds=10)(run_id, {
            **fields,
            "status": "failed",
            "failed_stage": stage if stage in FAILED_STAGES else None,
            "error_class": type(exc).__name__,
            "error_message": _safe_message(exc),
        })
    except Exception:  # noqa: BLE001
        logger.error("Could not record the failure of run %s; the next run will mark it as crashed", run_id)


def _run_summary(run_id: str, trigger: str, started_at: datetime, fields: dict, performance: WeeklyPerformance,
                 quality_available: bool) -> dict:
    return {
        "run_id": run_id,
        "flow_name": config.FLOW_NAME,
        "trigger": trigger,
        "status": "completed",
        "pipeline_version": config.PIPELINE_VERSION,
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        **{key: value.isoformat() if isinstance(value, (date, datetime)) else value for key, value in fields.items()},
        "rows": performance.row_count,
        "coverage_counts": performance.coverage_counts,
        "quality_available": quality_available,
    }


@flow(
    name=config.FLOW_NAME,
    version=config.PIPELINE_VERSION,
    on_crashed=[_close_run_hook("crashed")],
    on_cancellation=[_close_run_hook("cancelled")],
)
def business_performance_flow(
    window_start: date | None = None,
    window_end: date | None = None,
    trigger: Literal["schedule", "manual"] = "schedule",
    requested_by: str | None = None,
) -> dict:
    """Coordina los subflows: extracción -> transformación -> (calidad) ->
    carga -> (snapshot). La lógica de cada etapa vive en su subflow; aquí solo
    se registra la corrida, se pasan los datos de una etapa a la siguiente y
    se decide qué hacer si algo falla.

    Sin fechas recalcula la última semana cerrada más las semanas con eventos
    tardíos; con fechas, las semanas que contienen ``[window_start, window_end)``.
    """
    logger = get_run_logger()
    run_id = str(flow_run.id)
    started_at = datetime.now(timezone.utc)
    today = started_at.date()
    start, end = config.resolve_window(window_start, window_end, today)

    handle = register_run(run_id, trigger, requested_by, start, end)
    if handle.connection is None:
        message = f"Skipped: the pipeline lock is held by run {handle.lock_holder or 'unknown'}"
        logger.warning(message)
        return Cancelled(message=message)

    stage = "extract"
    fields: dict = {}
    try:
        source = extract_weekly_performance_events(today, window_start, window_end)
        fields.update(window_start=source.window_start, window_end=source.window_end,
                      late_weeks_detected=source.late_weeks_detected)

        stage = "transform"
        performance = compute_weekly_performance(source)
        fields.update(performance.totals)

        # Fallo gestionado de forma explícita: sin las señales de calidad las
        # cifras siguen siendo correctas, así que la carga continúa y cada
        # semana guarda por qué no las tiene.
        quality_state = check_weekly_performance_quality(source, performance, started_at, return_state=True)
        if quality_state.is_completed():
            quality = quality_state.result()
        else:
            logger.warning("check-weekly-performance-quality failed (%s); loading without quality signals",
                           quality_state.message)
            quality = {week["week_start"]: {"unavailable": quality_state.message} for week in performance.weeks}

        stage = "load"
        loaded = load_weekly_warehouse_client_performance(run_id, performance, quality)
        fields.update({f"rows_{name}": count for name, count in loaded.items()})

        stage = "finish"
        finish_run(run_id, {"status": "completed", **fields})
    except Exception as exc:
        _record_failure(run_id, stage, exc, fields)
        raise
    finally:
        handle.connection.close()  # libera el candado

    summary = _run_summary(run_id, trigger, started_at, fields, performance, quality_state.is_completed())
    # Segundo paso no crítico: un fallo al escribir el snapshot no cambia el
    # resultado de la corrida.
    snapshot = export_weekly_performance_snapshot(summary, return_state=True)
    if snapshot.is_completed():
        logger.info("Eval snapshot written to %s", snapshot.result())
    else:
        logger.warning("Eval snapshot not written (%s); the run is still completed", snapshot.message)
    logger.info("pipeline_run %s", json.dumps(summary, default=str))
    return summary


# --- Deployment y línea de comandos ----------------------------------------------------


def serve_deployment() -> None:
    """Deployment semanal (lunes a las 04:00 UTC) con una sola corrida a la
    vez: si coinciden el cron y un disparo manual, la segunda espera en cola
    (``AwaitingConcurrencySlot``) en lugar de correr en paralelo (§6.10)."""
    deployment = business_performance_flow.to_deployment(
        name=config.DEPLOYMENT_NAME,
        schedules=[Cron(config.DEPLOYMENT_CRON, timezone="UTC")],
        concurrency_limit=ConcurrencyLimitConfig(limit=1, collision_strategy=ConcurrencyLimitStrategy.ENQUEUE),
        description="Reporte semanal por almacén y cliente desde telemetry_events (data/pipelines/PIPELINE_DESIGN.md)",
        version=config.PIPELINE_VERSION,
    )
    serve(deployment)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pipeline de desempeño de negocio de TrackFlow")
    parser.add_argument("--start", type=date.fromisoformat,
                        help="Primer día UTC (incluido), YYYY-MM-DD; se recalcula su semana entera")
    parser.add_argument("--end", type=date.fromisoformat,
                        help="Último día UTC (excluido), YYYY-MM-DD; se recalcula hasta el fin de su semana")
    parser.add_argument("--serve", action="store_true", help="Registrar el deployment y esperar corridas")
    args = parser.parse_args(argv)
    if args.serve:
        serve_deployment()
        return 0
    try:
        config.resolve_window(args.start, args.end, datetime.now(timezone.utc).date())
    except config.InvalidWindow as exc:
        parser.error(str(exc))
    state = business_performance_flow(window_start=args.start, window_end=args.end, trigger="manual",
                                      return_state=True)
    if state.is_completed():
        print(json.dumps(state.result(), indent=2))
        return 0
    print(f"Run finished as {state.name}: {state.message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
