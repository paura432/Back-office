"""Tests de los endpoints /reporting (services/reporting/router.py).

Los primeros sustituyen las funciones de data/pipelines o el cliente de
Prefect. Los de la base de datos solo se ejecutan si existen
``REPORTING_TEST_PIPELINE_DSN`` (login con ``reporting_writer``, para preparar
filas) y ``REPORTING_TEST_READER_DSN`` (login con ``reporting_reader``, el
que usa la API), sobre una base de test con las migraciones aplicadas.
"""
import os
import random
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import psycopg
import pytest
from httpx import ASGITransport, AsyncClient
from prefect.client.schemas.objects import StateType

from data.pipelines.business_performance import config, entrypoints
from main import app

RUN_ID = "5c3d985c-feee-4bdb-9f31-0278286ffcfd"
NOW = datetime(2026, 11, 30, 4, 0, tzinfo=timezone.utc)
WEEK = date(2026, 11, 23)


async def call(method: str, url: str, **kwargs):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, url, **kwargs)


def run_row(**overrides) -> dict:
    return {
        "run_id": RUN_ID, "flow_name": "business-performance", "trigger": "schedule", "requested_by": None,
        "window_start": WEEK, "window_end": WEEK + timedelta(weeks=1), "started_at": NOW,
        "finished_at": NOW + timedelta(seconds=2), "duration_seconds": 2.0, "status": "completed",
        "failed_stage": None, "last_completed_week": WEEK, "records_processed": 248, "events_extracted": 248,
        "events_deduplicated": 12, "events_invalid": 4, "rows_inserted": 6, "rows_updated": 0,
        "rows_unchanged": 0, "rows_deleted": 0, "late_weeks_detected": 0, "source_max_timestamp": NOW,
        "pipeline_version": "2.0.0", "error_class": None, "error_message": None, **overrides,
    }


ENTRY = {"warehouse": "los_angeles", "client_id": "fashion-co", "inbound_units_count": 4200,
         "outbound_orders_count": 980, "stockout_events_count": 3, "discrepancy_events_count": 2,
         "discrepancy_rate": 0.002}


@pytest.fixture
def development(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")


# --- Reporte semanal y última corrida --------------------------------------------------


async def test_weekly_report_follows_the_briefing_contract(monkeypatch):
    received = {}

    def get_weekly_performance(week_start):
        received["week_start"] = week_start
        return {"week_start": WEEK, "entries": [ENTRY]}

    monkeypatch.setattr(entrypoints, "get_weekly_performance", get_weekly_performance)
    response = await call("GET", f"/reporting/weekly-warehouse-client-performance?week_start={WEEK}")
    assert response.status_code == 200
    assert response.json() == {"week_start": WEEK.isoformat(), "entries": [ENTRY]}
    assert received == {"week_start": WEEK}

    await call("GET", "/reporting/weekly-warehouse-client-performance")
    assert received == {"week_start": None}


async def test_weekly_report_rejects_a_week_that_does_not_start_on_monday(monkeypatch):
    monkeypatch.setenv(config.READ_DSN_ENV, "postgresql://unused")
    response = await call("GET", "/reporting/weekly-warehouse-client-performance?week_start=2026-11-25")
    assert response.status_code == 422
    assert (await call("GET", "/reporting/weekly-warehouse-client-performance?week_start=soon")).status_code == 422


async def test_unknown_week_is_404(monkeypatch):
    def not_found(week_start):
        raise entrypoints.NotFound(f"Week {week_start} has not been computed")

    monkeypatch.setattr(entrypoints, "get_weekly_performance", not_found)
    response = await call("GET", f"/reporting/weekly-warehouse-client-performance?week_start={WEEK}")
    assert response.status_code == 404


async def test_latest_run_returns_status_times_and_records(monkeypatch):
    completed = {**run_row(), "weeks": [{
        "week_start": WEEK, "status": "loaded", "events_extracted": 67, "events_after_dedupe": 63,
        "rows_written": 6, "finished_at": NOW,
        "coverage": {"zaragoza": {"inbound_order_created": "ok", "outbound_order_created": "ok",
                                  "stock_threshold_triggered": "no_activity",
                                  "inventory_discrepancy_detected": "not_instrumented"}},
    }]}
    monkeypatch.setattr(entrypoints, "get_latest_run", lambda: {
        "last_run": run_row(), "last_completed_run": completed, "active_run": None,
        "latest_week_start": WEEK, "data_freshness_hours": 3.5,
    })
    response = await call("GET", "/reporting/pipeline-runs/latest")
    assert response.status_code == 200
    body = response.json()
    last = body["last_run"]
    assert (last["status"], last["started_at"], last["finished_at"], last["records_processed"]) == (
        "completed", "2026-11-30T04:00:00Z", "2026-11-30T04:00:02Z", 248)
    assert body["last_completed_run"]["weeks"][0]["coverage"]["zaragoza"]["stock_threshold_triggered"] == \
        "no_activity"


async def test_latest_run_is_404_before_the_first_run(monkeypatch):
    def never():
        raise entrypoints.NotFound("The pipeline has never run")

    monkeypatch.setattr(entrypoints, "get_latest_run", never)
    assert (await call("GET", "/reporting/pipeline-runs/latest")).status_code == 404


@pytest.mark.parametrize("url", ["/reporting/pipeline-runs/latest", "/reporting/weekly-warehouse-client-performance"])
async def test_reads_answer_503_without_reporting_storage(monkeypatch, url):
    monkeypatch.delenv(config.READ_DSN_ENV, raising=False)
    response = await call("GET", url)
    assert response.status_code == 503
    assert response.json() == {"detail": "Reporting unavailable"}


# --- Disparo manual ---------------------------------------------------------------


async def test_manual_runs_are_disabled_outside_development_and_test(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(entrypoints, "trigger_run", lambda *args: pytest.fail("must not trigger"))
    response = await call("POST", "/reporting/pipeline-runs")
    assert response.status_code == 404


async def test_manual_run_is_scheduled_and_returns_its_run_id(development, monkeypatch):
    received = {}

    def trigger_run(window_start, window_end, requested_by):
        received.update(window_start=window_start, window_end=window_end, requested_by=requested_by)
        return {"run_id": RUN_ID, "status": "scheduled"}

    monkeypatch.setattr(entrypoints, "trigger_run", trigger_run)
    user = "usr_" + "a" * 32
    response = await call("POST", "/reporting/pipeline-runs",
                          json={"window_start": "2026-11-02", "window_end": "2026-11-16", "requested_by": user})
    assert response.status_code == 202
    assert response.json() == {"run_id": RUN_ID, "status": "scheduled"}
    assert received == {"window_start": date(2026, 11, 2), "window_end": date(2026, 11, 16), "requested_by": user}

    assert (await call("POST", "/reporting/pipeline-runs")).status_code == 202
    assert received == {"window_start": None, "window_end": None, "requested_by": None}


async def test_manual_run_is_409_with_the_active_run_id(development, monkeypatch):
    def trigger_run(*args):
        raise entrypoints.RunAlreadyActive(RUN_ID)

    monkeypatch.setattr(entrypoints, "trigger_run", trigger_run)
    response = await call("POST", "/reporting/pipeline-runs")
    assert response.status_code == 409
    assert response.json() == {"detail": "A pipeline run is already active", "run_id": RUN_ID}


@pytest.mark.parametrize("body", [
    {"window_start": "2026-10-01"},
    {"window_start": "2026-10-08", "window_end": "2026-10-01"},
    {"window_start": "2026-01-05", "window_end": "2026-11-01"},
    {"window_start": "2026-11-01", "window_end": "2099-01-01"},
    {"requested_by": "alice@example.com"},
    {"unexpected": True},
])
async def test_invalid_manual_runs_are_422(development, body):
    response = await call("POST", "/reporting/pipeline-runs", json=body)
    assert response.status_code == 422


async def test_manual_run_is_503_without_a_prefect_api(development, monkeypatch):
    monkeypatch.setattr(entrypoints, "PREFECT_API_URL", SimpleNamespace(value=lambda: None))
    response = await call("POST", "/reporting/pipeline-runs")
    assert response.status_code == 503


class FakeClient:
    def __init__(self, runs):
        self.runs = runs

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read_deployment_by_name(self, name):
        assert name == "business-performance/business-performance-weekly"
        return SimpleNamespace(id=uuid.UUID(int=1))

    def read_flow_runs(self, **kwargs):
        return self.runs


def flow_run(state_type, state_name, expected_start_time=None):
    return SimpleNamespace(id=uuid.uuid4(), state_type=state_type, state_name=state_name,
                           expected_start_time=expected_start_time)


def with_prefect(monkeypatch, runs):
    monkeypatch.setattr(entrypoints, "PREFECT_API_URL", SimpleNamespace(value=lambda: "http://prefect.test/api"))
    monkeypatch.setattr(entrypoints, "get_client", lambda sync_client: FakeClient(runs))
    calls = []

    def run_deployment(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(id=uuid.UUID(RUN_ID))

    monkeypatch.setattr(entrypoints, "run_deployment", run_deployment)
    return calls


def test_trigger_run_uses_run_deployment_without_waiting(monkeypatch):
    future = datetime.now(timezone.utc) + timedelta(hours=6)
    calls = with_prefect(monkeypatch, [flow_run(StateType.SCHEDULED, "Scheduled", future)])
    assert entrypoints.trigger_run() == {"run_id": RUN_ID, "status": "scheduled"}
    [kwargs] = calls
    assert (kwargs["timeout"], kwargs["as_subflow"]) == (0, False)
    assert kwargs["parameters"] == {"window_start": None, "window_end": None, "trigger": "manual",
                                    "requested_by": None}


@pytest.mark.parametrize("active", [
    flow_run(StateType.RUNNING, "Running"),
    flow_run(StateType.PENDING, "Pending"),
    flow_run(StateType.SCHEDULED, "AwaitingConcurrencySlot"),
    flow_run(StateType.SCHEDULED, "Scheduled", datetime.now(timezone.utc) - timedelta(seconds=5)),
])
def test_trigger_run_refuses_while_a_run_is_active_or_waiting(monkeypatch, active):
    calls = with_prefect(monkeypatch, [active])
    with pytest.raises(entrypoints.RunAlreadyActive) as error:
        entrypoints.trigger_run()
    assert error.value.run_id == str(active.id)
    assert calls == []


# --- Contra la base de datos de test ------------------------------------------------

PIPELINE_DSN = os.environ.get("REPORTING_TEST_PIPELINE_DSN")
READER_DSN = os.environ.get("REPORTING_TEST_READER_DSN")
needs_db = pytest.mark.skipif(
    not (PIPELINE_DSN and READER_DSN), reason="sin base de test de reporting (REPORTING_TEST_*_DSN)"
)


@pytest.fixture
def stored(monkeypatch):
    """Una corrida del futuro (la última para /pipeline-runs/latest) y filas de
    una semana del siglo XVIII con clientes de prueba, que el pipeline nunca
    escribe. Se borran al terminar."""
    monkeypatch.setenv(config.READ_DSN_ENV, READER_DSN)
    run_id = str(uuid.uuid4())
    monday = date(1700, 1, 4) + timedelta(weeks=random.randrange(0, 5_000))  # 4-1-1700 fue lunes
    client = "api-test-" + uuid.uuid4().hex[:8]
    rows = [("los_angeles", 4200, 980, 3, 2, 0.002), ("zaragoza", 100, 0, 1, 1, 0)]
    with psycopg.connect(PIPELINE_DSN) as connection:
        connection.execute(
            "insert into reporting.pipeline_runs (run_id, flow_name, trigger, window_start, window_end, started_at, "
            "finished_at, status, pipeline_version, events_extracted) values (%s, 'business-performance', 'manual', "
            "%s, %s, now() + interval '1 day', now() + interval '1 day 2 seconds', 'completed', '2.0.0', 9)",
            (run_id, monday, monday + timedelta(weeks=1)),
        )
        connection.execute(
            "insert into reporting.pipeline_run_weeks (run_id, week_start, status, events_extracted, "
            "events_after_dedupe, rows_written, source_checksum, coverage) values (%s, %s, 'loaded', 9, 9, 2, 'x', "
            "'{\"zaragoza\": {\"inbound_order_created\": \"ok\"}}')", (run_id, monday),
        )
        for warehouse, inbound, outbound, stockouts, discrepancies, rate in rows:
            connection.execute(
                "insert into reporting.weekly_warehouse_client_performance (warehouse, client_id, week_start, "
                "inbound_units_count, outbound_orders_count, stockout_events_count, discrepancy_events_count, "
                "discrepancy_rate) values (%s, %s, %s, %s, %s, %s, %s, %s)",
                (warehouse, client, monday, inbound, outbound, stockouts, discrepancies, rate),
            )
    yield SimpleNamespace(run_id=run_id, monday=monday, client=client)
    with psycopg.connect(PIPELINE_DSN) as connection:
        connection.execute("delete from reporting.weekly_warehouse_client_performance where client_id = %s", (client,))
        connection.execute("delete from reporting.pipeline_run_weeks where run_id = %s", (run_id,))
        connection.execute("delete from reporting.pipeline_runs where run_id = %s", (run_id,))


@needs_db
async def test_weekly_report_reads_the_destination_table(stored):
    response = await call("GET", f"/reporting/weekly-warehouse-client-performance?week_start={stored.monday}")
    assert response.status_code == 200
    body = response.json()
    assert body["week_start"] == stored.monday.isoformat()
    assert body["entries"] == [
        {"warehouse": "los_angeles", "client_id": stored.client, "inbound_units_count": 4200,
         "outbound_orders_count": 980, "stockout_events_count": 3, "discrepancy_events_count": 2,
         "discrepancy_rate": 0.002},
        {"warehouse": "zaragoza", "client_id": stored.client, "inbound_units_count": 100,
         "outbound_orders_count": 0, "stockout_events_count": 1, "discrepancy_events_count": 1,
         "discrepancy_rate": 0.0},
    ]


@needs_db
async def test_a_week_that_was_never_loaded_is_404(stored):
    never = stored.monday - timedelta(weeks=1)
    response = await call("GET", f"/reporting/weekly-warehouse-client-performance?week_start={never}")
    assert response.status_code == 404


@needs_db
async def test_latest_run_reads_the_execution_log(stored):
    body = (await call("GET", "/reporting/pipeline-runs/latest")).json()
    assert body["last_run"]["run_id"] == stored.run_id
    completed = body["last_completed_run"]
    assert (completed["run_id"], completed["records_processed"], completed["duration_seconds"]) == (
        stored.run_id, 9, 2.0)
    assert completed["weeks"][0]["coverage"] == {"zaragoza": {"inbound_order_created": "ok"}}


@needs_db
async def test_the_api_role_cannot_write_reporting_tables():
    with psycopg.connect(READER_DSN) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("delete from reporting.weekly_warehouse_client_performance")
