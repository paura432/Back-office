"""Los subflows se ejecutan por separado, con sus entradas y salidas
explícitas, sin base de datos.

Prefect corre en un servidor temporal (``prefect_test_harness``); los eventos
son los de ``inventory_events.py``. La extracción y la carga necesitan
PostgreSQL y se prueban en ``test_pipeline_flow.py``.
"""
from datetime import datetime, timedelta, timezone

import pytest
from prefect.client.orchestration import get_client
from prefect.testing.utilities import prefect_test_harness

from data.pipelines import pipeline
from data.process import weekly_performance
from tests.pipelines.inventory_events import (
    ALL_INSTRUMENTED,
    NEXT_WEEK,
    WEEK,
    at,
    discrepancy,
    frame,
    heartbeat,
    inbound,
    outbound,
    stockout,
)

END = NEXT_WEEK + timedelta(weeks=1)


@pytest.fixture(scope="module", autouse=True)
def prefect_server():
    with prefect_test_harness():
        yield


def inventory_events() -> list[dict]:
    second = NEXT_WEEK + timedelta(days=2)
    return [
        inbound(at(WEEK + timedelta(days=1)), quantity=120, order_id="IN-1"),
        outbound(at(WEEK + timedelta(days=1)), order_id="ORD-1"),
        outbound(at(WEEK + timedelta(days=1), 11), order_id="ORD-1"),  # reenviado
        outbound(at(WEEK + timedelta(days=3)), order_id="ORD-2"),
        stockout(at(WEEK + timedelta(days=3))),
        discrepancy(at(WEEK + timedelta(days=4))),
        outbound(at(second), warehouse="los_angeles", client_id="electrobrand", order_id="ORD-3"),
        inbound(at(second), warehouse="los-angeles", client_id="electrobrand", quantity=40, order_id="IN-2"),
    ]


def source(events: list[dict]) -> pipeline.PerformanceSourceEvents:
    alive = heartbeat(("zaragoza", WEEK, 3), ("los_angeles", NEXT_WEEK, 2))
    return pipeline.PerformanceSourceEvents(window_start=WEEK, window_end=END, instrumented_since=ALL_INSTRUMENTED,
                                            events=frame(events), heartbeat=alive)


def test_transformation_subflow_runs_on_its_own_and_matches_the_pure_functions():
    events = inventory_events()
    performance = pipeline.compute_weekly_performance(source(events))

    prepared = weekly_performance.prepare_events(frame(events), WEEK, END)
    clean = prepared["events"]
    expected = weekly_performance.build_rows(
        weekly_performance.inbound_units_count(clean), weekly_performance.outbound_orders_count(clean),
        weekly_performance.stockout_events_count(clean), weekly_performance.discrepancy_events_count(clean),
    )
    assert performance.rows == expected
    assert performance.weeks == prepared["weeks"]
    assert [(r["week_start"], r["warehouse"], r["client_id"], r["outbound_orders_count"], r["discrepancy_rate"])
            for r in performance.rows] == [
        (NEXT_WEEK.isoformat(), "los_angeles", "electrobrand", 1, 0.0),
        (WEEK.isoformat(), "zaragoza", "fashion-co", 2, 0.5),
    ]
    # 2 semanas x 2 almacenes x 4 eventos: Zaragoza la 1.ª (4 ok), Los Ángeles la 2.ª (entrada y salida ok;
    # quiebre y discrepancia sin actividad, porque el almacén emitió), y el resto sin ningún evento del almacén.
    assert performance.coverage_counts == {"capture_gap": 8, "no_activity": 2, "ok": 6}


def test_subflow_parameters_keep_the_business_events_out_of_prefect():
    events = inventory_events()
    state = pipeline.compute_weekly_performance(source(events), return_state=True)
    with get_client(sync_client=True) as client:
        parameters = client.read_flow_run(state.state_details.flow_run_id).parameters
    assert parameters == {"source": {
        "window_start": WEEK.isoformat(),
        "window_end": END.isoformat(),
        "late_weeks_detected": 0,
        "instrumented_since": ALL_INSTRUMENTED,
        "loaded_history": {},
        "event_count": len(events),
    }}


def test_quality_subflow_runs_on_its_own():
    events = inventory_events()
    performance = pipeline.compute_weekly_performance(source(events))
    quality = pipeline.check_weekly_performance_quality(source(events), performance,
                                                        datetime(2026, 11, 30, tzinfo=timezone.utc))
    assert sorted(quality) == [WEEK.isoformat(), NEXT_WEEK.isoformat()]
    assert quality[WEEK.isoformat()]["duplicates"] == 1
    assert quality[WEEK.isoformat()]["events_by_warehouse_day"] == {"zaragoza": {WEEK.isoformat(): 3}}
