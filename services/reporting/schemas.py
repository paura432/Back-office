"""Contratos de respuesta de /reporting (BRIEFING de data pipelines y
PIPELINE_DESIGN.md §5.2)."""
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

RunStatusName = Literal["running", "completed", "failed", "crashed", "cancelled", "skipped"]
CoverageStatus = Literal["ok", "no_activity", "capture_gap", "not_instrumented"]
SourceEventType = Literal[
    "inbound_order_created", "outbound_order_created", "stock_threshold_triggered", "inventory_discrepancy_detected"
]


class WeeklyEntry(BaseModel):
    """Una fila de ``reporting.weekly_warehouse_client_performance``."""

    warehouse: Literal["los_angeles", "zaragoza"]
    client_id: str
    inbound_units_count: int = Field(description="Volumen de entrada: unidades recibidas en la semana.")
    outbound_orders_count: int = Field(description="Throughput de salida: pedidos preparados y despachados.")
    stockout_events_count: int = Field(description="Frecuencia de quiebre de stock: veces bajo el mínimo.")
    discrepancy_events_count: int = Field(description="Discrepancias de inventario detectadas.")
    discrepancy_rate: float = Field(
        description="Tasa de discrepancia: discrepancy_events_count / outbound_orders_count (0 sin pedidos)."
    )


class WeeklyPerformance(BaseModel):
    """Contrato del BRIEFING para el reporte semanal."""

    week_start: date = Field(description="Monday of the ISO week (UTC).")
    entries: list[WeeklyEntry]


class PipelineRun(BaseModel):
    """Fila de ``reporting.pipeline_runs``. ``records_processed`` son los
    eventos leídos; ``error_message`` nunca lleva DSN ni credenciales."""

    model_config = ConfigDict(extra="ignore")

    run_id: UUID
    flow_name: str
    trigger: Literal["schedule", "manual", "backfill"]
    requested_by: str | None
    window_start: date = Field(description="First week_start recomputed.")
    window_end: date = Field(description="Exclusive: Monday after the last week recomputed.")
    started_at: datetime
    finished_at: datetime | None
    duration_seconds: float | None
    status: RunStatusName
    failed_stage: Literal["extract", "transform", "quality", "load"] | None
    last_completed_week: date | None
    records_processed: int
    events_extracted: int
    events_deduplicated: int
    events_invalid: int
    rows_inserted: int
    rows_updated: int
    rows_unchanged: int
    rows_deleted: int
    late_weeks_detected: int
    source_max_timestamp: datetime | None
    pipeline_version: str
    error_class: str | None
    error_message: str | None


class RunWeek(BaseModel):
    week_start: date
    status: Literal["loaded", "failed"]
    events_extracted: int
    events_after_dedupe: int
    rows_written: int
    coverage: dict[str, dict[SourceEventType, CoverageStatus]] = Field(
        description="Per warehouse and source event: ok, no_activity, capture_gap or not_instrumented."
    )
    finished_at: datetime


class CompletedRun(PipelineRun):
    weeks: list[RunWeek]


class LatestRuns(BaseModel):
    last_run: PipelineRun
    last_completed_run: CompletedRun | None
    active_run: PipelineRun | None = Field(description="Run still marked as running, if any.")
    latest_week_start: date | None = Field(description="Most recent week loaded.")
    data_freshness_hours: float | None = Field(description="Hours since the last completed run finished.")


class RunRequest(BaseModel):
    """Sin fechas, la última semana cerrada más las semanas con eventos
    tardíos. Con fechas, las semanas que contienen ``[window_start, window_end)``."""

    model_config = ConfigDict(extra="forbid")

    window_start: date | None = None
    window_end: date | None = None
    requested_by: str | None = Field(None, pattern=r"^usr_[0-9a-f]{32}$")


class RunAccepted(BaseModel):
    run_id: UUID
    status: Literal["scheduled"]


class RunConflict(BaseModel):
    detail: str
    run_id: UUID
