"""Tests del flow completo contra PostgreSQL real (Supabase local, base de test).

Solo se ejecutan si existen ``REPORTING_TEST_PIPELINE_DSN`` (login miembro de
``telemetry_reader`` y ``reporting_writer``) y ``REPORTING_TEST_ADMIN_DSN``
(rol con BYPASSRLS para sembrar ``telemetry_events``), sobre una base
``telemetry_test`` con las migraciones aplicadas. Prefect corre en un servidor
temporal (``prefect_test_harness``).

``telemetry_events`` no admite borrados, así que cada test usa una semana
pasada al azar y clientes con un prefijo propio: las filas de cada cliente
son solo suyas aunque otra ejecución haya usado la misma semana.
"""
import os
import random
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest
from prefect.client.orchestration import get_client
from prefect.client.schemas.filters import FlowRunFilter, FlowRunFilterId, FlowRunFilterParentFlowRunId
from prefect.testing.utilities import prefect_test_harness
from psycopg.rows import dict_row

from data.pipelines import pipeline
from data.pipelines.business_performance import config, storage, synthetic
from data.process import weekly_performance

PIPELINE_DSN = os.environ.get("REPORTING_TEST_PIPELINE_DSN")
ADMIN_DSN = os.environ.get("REPORTING_TEST_ADMIN_DSN")

pytestmark = pytest.mark.skipif(
    not (PIPELINE_DSN and ADMIN_DSN), reason="sin base de test de reporting (REPORTING_TEST_*_DSN)"
)


@pytest.fixture(scope="module", autouse=True)
def prefect_server():
    with prefect_test_harness():
        yield


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv(config.SOURCE_DSN_ENV, PIPELINE_DSN)
    monkeypatch.setenv(config.REPORTING_DSN_ENV, PIPELINE_DSN)
    monkeypatch.setenv(config.EVAL_DIR_ENV, str(tmp_path / "runs"))
    return tmp_path


class Seeded:
    """Semana sembrada: ventana [start, end), eventos y prefijo de cliente."""

    def __init__(self):
        self.start = date(1800, 1, 6) + timedelta(weeks=random.randrange(0, 11_000))
        assert self.start.weekday() == 0
        self.end = self.start + timedelta(weeks=1)
        self.prefix = "t" + uuid.uuid4().hex[:8]
        events = synthetic.generate_events(self.start - timedelta(days=3), self.end, seed=random.randrange(1, 9_000))
        for event in events:
            if "client_id" in event["tags"]:
                event["tags"]["client_id"] = f"{self.prefix}-{event['tags']['client_id']}"
        self.events = events
        insert(events)

    def expected(self) -> dict[tuple[str, str], dict[str, int]]:
        """Recuentos por (almacén, cliente) de la semana calculados aquí, sin el
        código del pipeline: cada pedido una vez (el primero), cada quiebre y
        discrepancia una vez, y fuera los eventos sin cliente."""
        seen, counts = set(), {}
        for event in sorted(self.events, key=lambda e: (e["timestamp"], e["event_id"])):
            tags = event["tags"]
            if "client_id" not in tags:
                continue
            fact = tags.get("order_id") or f"{tags['warehouse']}|{tags['client_id']}|{event['timestamp']}"
            key = (event["event_type"], fact,
                   tags["product_id"] if event["event_type"] != "outbound_order_created" else "")
            if key in seen:
                continue
            seen.add(key)
            if not self.start.isoformat() <= event["timestamp"][:10] < self.end.isoformat():
                continue
            warehouse = tags["warehouse"].replace("-", "_")
            row = counts.setdefault((warehouse, tags["client_id"]), Counter())
            if event["event_type"] == "inbound_order_created":
                row["inbound_units_count"] += tags["quantity"]
            else:
                row[{"outbound_order_created": "outbound_orders_count",
                     "stock_threshold_triggered": "stockout_events_count",
                     "inventory_discrepancy_detected": "discrepancy_events_count"}[event["event_type"]]] += 1
        return {key: dict(value) for key, value in counts.items()}


def insert(events: list[dict]) -> None:
    with psycopg.connect(ADMIN_DSN) as connection:
        connection.execute(synthetic.INSERT, (psycopg.types.json.Jsonb(events),))


@pytest.fixture
def seeded(env):
    return Seeded()


def run(seeded: Seeded, **kwargs):
    return pipeline.business_performance_flow(
        window_start=seeded.start, window_end=seeded.end, trigger="manual", return_state=True, **kwargs
    )


def query(sql: str, params=None) -> list[dict]:
    with psycopg.connect(ADMIN_DSN, row_factory=dict_row) as connection:
        return connection.execute(sql, params or {}).fetchall()


def run_row(state) -> dict:
    [row] = query("select * from reporting.pipeline_runs where run_id = %s", (state.state_details.flow_run_id,))
    return row


def client_rows(seeded: Seeded) -> dict[tuple[str, str], dict]:
    rows = query("select * from reporting.weekly_warehouse_client_performance where client_id like %s",
                 (f"{seeded.prefix}-%",))
    return {(row["warehouse"], row["client_id"]): row for row in rows}


def counts(rows: dict[tuple[str, str], dict]) -> dict[tuple[str, str], dict[str, int]]:
    names = ("inbound_units_count", "outbound_orders_count", "stockout_events_count", "discrepancy_events_count")
    return {key: {name: row[name] for name in names if row[name]} for key, row in rows.items()}


def run_tree(state) -> tuple[dict[str, str], dict[str, str]]:
    """Estado final de cada subflow (por nombre de flow) y de cada task de la
    corrida, también las que se ejecutan dentro de los subflows."""
    root = state.state_details.flow_run_id
    with get_client(sync_client=True) as client:
        children = client.read_flow_runs(
            flow_run_filter=FlowRunFilter(parent_flow_run_id=FlowRunFilterParentFlowRunId(any_=[root]))
        )
        subflows = {client.read_flow(child.flow_id).name: child.state_name for child in children}
        task_runs = client.read_task_runs(
            flow_run_filter=FlowRunFilter(id=FlowRunFilterId(any_=[root, *(child.id for child in children)]))
        )
    return subflows, {task_run.name.rsplit("-", 1)[0]: task_run.state_name for task_run in task_runs}


def task_states(state) -> dict[str, str]:
    return run_tree(state)[1]


def test_run_loads_the_weekly_report_and_logs_its_metadata(seeded, env):
    state = run(seeded)
    assert state.is_completed()

    log = run_row(state)
    assert (log["status"], log["trigger"], log["failed_stage"], log["error_class"]) == ("completed", "manual", None, None)
    assert (log["window_start"], log["window_end"]) == (seeded.start, seeded.end)
    assert log["started_at"] <= log["finished_at"]
    assert log["events_extracted"] > 0 and log["rows_inserted"] > 0
    assert log["events_invalid"] >= 1  # el evento sin cliente del miércoles
    assert log["last_completed_week"] == seeded.start

    [week] = query("select * from reporting.pipeline_run_weeks where run_id = %s", (log["run_id"],))
    assert (week["week_start"], week["status"]) == (seeded.start, "loaded")
    assert "events_by_warehouse_day" in week["quality"]
    assert set(week["coverage"]) == {"los_angeles", "zaragoza"}

    rows = client_rows(seeded)
    assert counts(rows) == seeded.expected()
    for row in rows.values():
        expected_rate = round(row["discrepancy_events_count"] / row["outbound_orders_count"], 6) \
            if row["outbound_orders_count"] else 0
        assert float(row["discrepancy_rate"]) == expected_rate
        assert row["week_start"] == seeded.start

    assert (env / "runs" / f"{log['run_id']}.json").exists()
    subflows, _ = run_tree(state)
    assert subflows == dict.fromkeys([
        "extract-weekly-performance-events", "compute-weekly-performance", "check-weekly-performance-quality",
        "load-weekly-warehouse-client-performance", "export-weekly-performance-snapshot",
    ], "Completed")


def test_second_run_changes_nothing_and_reuses_the_cached_transformation(seeded):
    first = run_row(run(seeded))
    second_state = run(seeded)
    second = run_row(second_state)
    assert (second["rows_inserted"], second["rows_updated"], second["rows_deleted"]) == (0, 0, 0)
    assert second["rows_unchanged"] == first["rows_inserted"]
    assert task_states(second_state)["prepare_events"] == "Cached"
    assert len(client_rows(seeded)) == first["rows_inserted"]
    assert query("select count(*) as n from reporting.weekly_warehouse_client_performance_history "
                 "where client_id like %s", (f"{seeded.prefix}-%",))[0]["n"] == 0


def test_late_event_updates_the_figure_and_keeps_the_published_version(seeded):
    first = run_row(run(seeded))
    key = ("zaragoza", f"{seeded.prefix}-fashion-co")
    before = client_rows(seeded).get(key)
    before_orders = before["outbound_orders_count"] if before else 0

    late = synthetic.generate_events(seeded.start + timedelta(days=2), seeded.start + timedelta(days=3),
                                     seed=random.randrange(9_000, 99_999))
    late = [event for event in late if event["event_type"] == "outbound_order_created"][:1]
    late[0]["tags"] |= {"warehouse": "zaragoza", "client_id": key[1], "order_id": f"LATE-{uuid.uuid4().hex[:8]}"}
    insert(late)
    current = storage.week_fingerprints(PIPELINE_DSN, seeded.start, seeded.end)
    loaded = storage.loaded_weeks(PIPELINE_DSN, seeded.start, seeded.end)
    assert current[seeded.start] != loaded[seeded.start]["source_checksum"]

    second = run_row(run(seeded))
    after = client_rows(seeded)[key]
    assert after["outbound_orders_count"] == before_orders + 1
    assert second["rows_updated" if before else "rows_inserted"] == 1
    if before:
        [old] = query("select * from reporting.weekly_warehouse_client_performance_history "
                      "where client_id = %s and warehouse = 'zaragoza'", (key[1],))
        assert (old["operation"], old["outbound_orders_count"], old["replaced_by_run_id"]) == (
            "UPDATE", before_orders, second["run_id"])
    assert storage.week_fingerprints(PIPELINE_DSN, seeded.start, seeded.end)[seeded.start] == \
        storage.loaded_weeks(PIPELINE_DSN, seeded.start, seeded.end)[seeded.start]["source_checksum"]
    assert first["run_id"] != second["run_id"]


def failing_on(week: date, error: Exception, times: int = 10**6):
    """Sustituto de storage.load_week que falla ``times`` veces al llegar a ``week``."""
    original = storage.load_week
    calls = {"failures": 0}

    def load_week(connection, run_id, summary, rows, coverage, quality):
        if summary["week_start"] == week.isoformat() and calls["failures"] < times:
            calls["failures"] += 1
            raise error
        return original(connection, run_id, summary, rows, coverage, quality)

    return load_week, calls


def test_a_failed_load_is_completed_by_the_next_run_without_duplicates(env, monkeypatch):
    # Dos semanas: la primera se confirma y la segunda falla.
    first = Seeded()
    second_week = first.start + timedelta(weeks=1)
    originals = storage.load_week, pipeline.load_weeks
    load_week, _ = failing_on(second_week, psycopg.OperationalError("connection lost"))
    monkeypatch.setattr(storage, "load_week", load_week)
    monkeypatch.setattr(pipeline, "load_weeks", pipeline.load_weeks.with_options(retries=0))

    window = {"window_start": first.start, "window_end": second_week + timedelta(weeks=1), "trigger": "manual"}
    failed_state = pipeline.business_performance_flow(**window, return_state=True)
    assert failed_state.is_failed()
    failed = run_row(failed_state)
    assert (failed["status"], failed["failed_stage"], failed["error_class"]) == ("failed", "load", "OperationalError")
    assert failed["error_message"] == "OperationalError (sqlstate n/a)"
    assert failed["last_completed_week"] == first.start
    loaded = client_rows(first)

    monkeypatch.setattr(storage, "load_week", originals[0])
    monkeypatch.setattr(pipeline, "load_weeks", originals[1])
    retried = run_row(pipeline.business_performance_flow(**window, return_state=True))
    assert retried["status"] == "completed"
    assert retried["rows_unchanged"] == len(loaded) and retried["rows_updated"] == 0
    assert counts(client_rows(first)) == first.expected()


def test_transient_errors_are_retried_and_data_errors_are_not(seeded, monkeypatch):
    load_week, calls = failing_on(seeded.start, psycopg.OperationalError("connection lost"), times=1)
    monkeypatch.setattr(storage, "load_week", load_week)
    monkeypatch.setattr(pipeline, "load_weeks", pipeline.load_weeks.with_options(retries=1, retry_delay_seconds=0))
    assert run(seeded).is_completed() and calls["failures"] == 1

    load_week, calls = failing_on(seeded.start, psycopg.errors.DataError("bad value"), times=1)
    monkeypatch.setattr(storage, "load_week", load_week)
    state = run(seeded)
    assert state.is_failed() and calls["failures"] == 1
    log = run_row(state)
    assert (log["failed_stage"], log["error_class"]) == ("load", "DataError")
    [week] = query("select status from reporting.pipeline_run_weeks where run_id = %s", (log["run_id"],))
    assert week["status"] == "failed"


def test_optional_steps_can_fail_without_stopping_the_run(seeded, env, monkeypatch):
    def broken_quality(*args, **kwargs):
        raise RuntimeError("quality check exploded")

    monkeypatch.setattr(weekly_performance, "quality_by_week", broken_quality)
    (env / "not-a-directory").write_text("")
    monkeypatch.setenv(config.EVAL_DIR_ENV, str(env / "not-a-directory" / "runs"))

    state = run(seeded)
    assert state.is_completed()
    subflows, tasks = run_tree(state)
    assert (tasks["check_quality"], tasks["export_eval_snapshot"]) == ("Failed", "Failed")
    assert (subflows["check-weekly-performance-quality"], subflows["export-weekly-performance-snapshot"]) == (
        "Failed", "Failed")
    assert subflows["load-weekly-warehouse-client-performance"] == "Completed"
    log = run_row(state)
    assert log["status"] == "completed"
    [week] = query("select quality from reporting.pipeline_run_weeks where run_id = %s", (log["run_id"],))
    assert "quality check exploded" in week["quality"]["unavailable"]


def test_run_is_skipped_while_another_run_holds_the_lock(seeded):
    with psycopg.connect(PIPELINE_DSN, autocommit=True) as holder:
        holder.execute("select pg_advisory_lock(%s)", (config.LOCK_KEY,))
        state = run(seeded)
        holder.execute("select pg_advisory_unlock(%s)", (config.LOCK_KEY,))
    assert state.is_cancelled()
    log = run_row(state)
    assert log["status"] == "skipped" and "lock held" in log["error_message"]
    assert client_rows(seeded) == {}


def test_orphaned_running_rows_are_marked_as_crashed(seeded):
    orphan = str(uuid.uuid4())
    with psycopg.connect(PIPELINE_DSN) as connection:
        storage.insert_run(connection, run_id=orphan, trigger="manual", requested_by=None,
                           window_start=seeded.start, window_end=seeded.end, status="running")
    assert run(seeded).is_completed()
    [row] = query("select status, finished_at from reporting.pipeline_runs where run_id = %s", (orphan,))
    assert row["status"] == "crashed" and row["finished_at"] is not None


def test_explicit_windows_are_validated_before_registering_the_run(env):
    today = datetime.now(timezone.utc).date()
    with pytest.raises(config.InvalidWindow):
        pipeline.business_performance_flow(window_start=today, window_end=today + timedelta(weeks=3))
