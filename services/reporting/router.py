"""Endpoints del pipeline de desempeño de negocio (BRIEFING de data pipelines,
PIPELINE_DESIGN.md §5.2).

Separados de ``/telemetry``: aquí solo se valida la petición y se traducen los
errores a HTTP. El SQL y el disparo del flow están en
``data/pipelines/business_performance/entrypoints.py``.
"""
import logging
import os
from datetime import date

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse

from data.pipelines.business_performance import entrypoints

from .schemas import LatestRuns, RunAccepted, RunConflict, RunRequest, WeeklyPerformance

router = APIRouter(prefix="/reporting", tags=["reporting"])
logger = logging.getLogger("trackflow.reporting")

UNAVAILABLE = {503: {"description": "Reporting storage or Prefect unavailable."}}
MANUAL_RUN_ENVIRONMENTS = {"development", "test"}


def _unavailable(exc: entrypoints.ReportingUnavailable) -> HTTPException:
    logger.error("reporting_unavailable reason=%s", exc)
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Reporting unavailable")


@router.get(
    "/weekly-warehouse-client-performance",
    response_model=WeeklyPerformance,
    responses={
        404: {"description": "That week (or any week) has not been computed yet."},
        422: {"description": "week_start is not a Monday."},
        **UNAVAILABLE,
    },
)
def weekly_warehouse_client_performance(
    week_start: date | None = Query(None, description="Monday of the ISO week. Default: latest computed week."),
) -> dict:
    """Weekly Warehouse and Client Performance Report: every warehouse/client
    combination of the week with inbound volume, outbound throughput, stockout
    frequency and discrepancy rate."""
    try:
        return entrypoints.get_weekly_performance(week_start)
    except entrypoints.InvalidRequest as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except entrypoints.NotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except entrypoints.ReportingUnavailable as exc:
        raise _unavailable(exc) from exc


@router.get(
    "/pipeline-runs/latest",
    response_model=LatestRuns,
    responses={404: {"description": "The pipeline has never run."}, **UNAVAILABLE},
)
def latest_pipeline_run() -> dict:
    """Status and metadata of the latest run (start, end, records processed,
    status, sanitized error), the latest completed run with the coverage of
    its weeks, and the active run if any."""
    try:
        return entrypoints.get_latest_run()
    except entrypoints.NotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except entrypoints.ReportingUnavailable as exc:
        raise _unavailable(exc) from exc


@router.post(
    "/pipeline-runs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=RunAccepted,
    responses={
        404: {"description": "Manual runs are only enabled in development and test."},
        409: {"model": RunConflict, "description": "A run is already running or waiting for its slot."},
        422: {"description": "Invalid window (both dates or none, start before end, at most 13 weeks)."},
        **UNAVAILABLE,
    },
)
def trigger_pipeline_run(body: RunRequest | None = None):
    """Schedule a manual run of the business-performance-weekly deployment
    and return its run_id without waiting for it. There is no
    authentication yet (auth routes are 501 stubs), so, like the inventory
    demo, it is only enabled with APP_ENV development or test."""
    if os.getenv("APP_ENV", "").strip().lower() not in MANUAL_RUN_ENVIRONMENTS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Manual pipeline runs are not enabled")
    body = body or RunRequest()
    try:
        return entrypoints.trigger_run(body.window_start, body.window_end, body.requested_by)
    except entrypoints.InvalidRequest as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except entrypoints.RunAlreadyActive as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "A pipeline run is already active", "run_id": exc.run_id},
        )
    except entrypoints.ReportingUnavailable as exc:
        raise _unavailable(exc) from exc
