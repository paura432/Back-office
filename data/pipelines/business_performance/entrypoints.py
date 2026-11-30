"""Funciones del pipeline que usa ``services/reporting/`` (PIPELINE_DESIGN.md §5).

``services/`` importa de aquí y nunca al revés: el SQL, las reglas de cálculo
y el disparo del flow viven en ``data/``; el router solo valida la petición y
traduce estas excepciones a HTTP.

Lectura con ``REPORTING_READ_DATABASE_DSN`` (rol de login miembro de
``reporting_reader``, solo SELECT en ``reporting.*``). El disparo manual usa
el servidor de Prefect configurado en ``PREFECT_API_URL``; aquí no se ejecuta
el ETL: lo ejecuta el proceso que sirve el deployment.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timezone

import httpx
import psycopg
from prefect.client.orchestration import get_client
from prefect.client.schemas.filters import (
    DeploymentFilter,
    DeploymentFilterId,
    FlowRunFilter,
    FlowRunFilterState,
    FlowRunFilterStateType,
)
from prefect.client.schemas.objects import StateType
from prefect.deployments import run_deployment
from prefect.exceptions import ObjectNotFound, PrefectException
from prefect.settings import PREFECT_API_URL

from data.pipelines.business_performance import config, storage

# Estados en los que una corrida está en marcha o esperando turno. Las
# programadas por el cron para más adelante (Scheduled en el futuro) no cuentan.
WAITING_STATE_NAMES = {"AwaitingConcurrencySlot", "Late", "AwaitingRetry"}


class ReportingUnavailable(Exception):
    """La base de datos de reporting o Prefect no responden."""


class InvalidRequest(ValueError):
    """Parámetros no válidos (422)."""


class NotFound(LookupError):
    """La semana o la corrida pedida no existe (404)."""


class RunAlreadyActive(Exception):
    """Ya hay una corrida en marcha o esperando turno (409)."""

    def __init__(self, run_id: str):
        super().__init__(f"Run {run_id} is already active")
        self.run_id = run_id


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _read_dsn() -> str:
    dsn = os.environ.get(config.READ_DSN_ENV)
    if not dsn:
        raise ReportingUnavailable("reporting storage is not configured")
    return dsn


def _with_duration(run: dict | None) -> dict | None:
    if run is not None:
        finished = run["finished_at"]
        run["duration_seconds"] = round((finished - run["started_at"]).total_seconds(), 3) if finished else None
        run["records_processed"] = run["events_extracted"]
    return run


def get_weekly_performance(week_start: date | None = None) -> dict:
    """Contrato del BRIEFING: ``{"week_start", "entries": [...]}`` con una
    entrada por almacén y cliente. Sin ``week_start``, la semana calculada más
    reciente."""
    if week_start is not None and week_start.weekday() != 0:
        raise InvalidRequest("week_start must be a Monday (ISO week, UTC)")
    try:
        week, rows = storage.read_week(_read_dsn(), week_start)
    except psycopg.Error as exc:
        raise ReportingUnavailable("reporting storage read failed") from exc
    if rows is None:
        raise NotFound("No computed week yet" if week is None else f"Week {week} has not been computed")
    return {"week_start": week, "entries": rows}


def get_latest_run() -> dict:
    """Estado y metadata de la última corrida, la última completada (con la
    cobertura de sus semanas) y la corrida activa si la hay."""
    try:
        runs = storage.read_latest_runs(_read_dsn())
    except psycopg.Error as exc:
        raise ReportingUnavailable("reporting storage read failed") from exc
    if runs["last_run"] is None:
        raise NotFound("The pipeline has never run")
    last_completed = _with_duration(runs["last_completed_run"])
    freshness = None
    if last_completed:
        freshness = round((datetime.now(timezone.utc) - last_completed["finished_at"]).total_seconds() / 3600, 2)
    return {
        "last_run": _with_duration(runs["last_run"]),
        "last_completed_run": last_completed,
        "active_run": _with_duration(runs["active_run"]),
        "latest_week_start": runs["latest_week_start"],
        "data_freshness_hours": freshness,
    }


def _active_run_id(client, deployment_id) -> str | None:
    runs = client.read_flow_runs(
        deployment_filter=DeploymentFilter(id=DeploymentFilterId(any_=[deployment_id])),
        flow_run_filter=FlowRunFilter(state=FlowRunFilterState(type=FlowRunFilterStateType(
            any_=[StateType.SCHEDULED, StateType.PENDING, StateType.RUNNING]
        ))),
        limit=50,
    )
    now = datetime.now(timezone.utc)
    for run in runs:
        if run.state_type in (StateType.PENDING, StateType.RUNNING):
            return str(run.id)
        if run.state_name in WAITING_STATE_NAMES or (run.expected_start_time and run.expected_start_time <= now):
            return str(run.id)
    return None


def trigger_run(
    window_start: date | None = None,
    window_end: date | None = None,
    requested_by: str | None = None,
) -> dict:
    """Programa una corrida manual del deployment ``business-performance-weekly``
    con ``run_deployment(timeout=0)`` y devuelve su ``run_id`` sin esperar.
    El ``run_id`` es el id del flow run de Prefect, el mismo que tendrá la
    fila de ``reporting.pipeline_runs``."""
    try:
        config.resolve_window(window_start, window_end, _today())
    except config.InvalidWindow as exc:
        raise InvalidRequest(str(exc)) from exc
    if not PREFECT_API_URL.value():
        # Sin servidor configurado, Prefect intentaría arrancar uno temporal
        # dentro de la API.
        raise ReportingUnavailable("Prefect API is not configured (PREFECT_API_URL)")
    parameters = {
        "window_start": window_start.isoformat() if window_start else None,
        "window_end": window_end.isoformat() if window_end else None,
        "trigger": "manual",
        "requested_by": requested_by,
    }
    try:
        with get_client(sync_client=True) as client:
            deployment = client.read_deployment_by_name(config.DEPLOYMENT_PATH)
            active = _active_run_id(client, deployment.id)
        if active:
            raise RunAlreadyActive(active)
        flow_run = run_deployment(name=deployment.id, parameters=parameters, timeout=0, as_subflow=False,
                                  tags=["manual"])
    except ObjectNotFound as exc:
        raise ReportingUnavailable(f"Deployment {config.DEPLOYMENT_NAME} is not registered") from exc
    except (httpx.HTTPError, PrefectException, OSError) as exc:
        raise ReportingUnavailable("Prefect API unavailable") from exc
    return {"run_id": str(flow_run.id), "status": "scheduled"}
