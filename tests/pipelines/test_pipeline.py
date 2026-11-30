"""Tests unitarios de las tasks de transformación de ``data/pipelines/pipeline.py``.

Cada test llama a la función de la task (``task.fn``) con eventos en memoria
con la forma de ``telemetry_events`` y los campos de inventario del BRIEFING
(``inventory_events.py``): sin base de datos ni Prefect. Los valores esperados
están calculados a mano con las definiciones de la sección «KPIs a medir» del
BRIEFING de data pipelines.

    python -m pytest tests/pipelines/test_pipeline.py
"""
from datetime import timedelta

import pandas as pd
import pytest

from data.pipelines import pipeline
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

TUESDAY, FRIDAY = WEEK + timedelta(days=1), WEEK + timedelta(days=4)


def prepare(events: list[dict], start=WEEK, end=NEXT_WEEK) -> pd.DataFrame:
    return pipeline.prepare_events.fn(frame(events), start, end)["events"]


def weekly_rows(events: list[dict]) -> list[dict]:
    prepared = prepare(events)
    return pipeline.build_weekly_rows.fn(
        pipeline.compute_inbound_units.fn(prepared),
        pipeline.compute_outbound_orders.fn(prepared),
        pipeline.compute_stockout_events.fn(prepared),
        pipeline.compute_discrepancies.fn(prepared),
    )


# --- Volumen de entrada -------------------------------------------------------------


def test_inbound_volume_sums_units_per_warehouse_and_client():
    # Zaragoza/fashion-co: 100 + 250 = 350 unidades; Los Ángeles/fashion-co: 40;
    # Zaragoza/electrobrand: 60. Cada combinación por separado, nunca sumadas.
    events = [
        inbound(at(TUESDAY), quantity=100, order_id="IN-1"),
        inbound(at(FRIDAY), quantity=250, order_id="IN-2"),
        inbound(at(FRIDAY), warehouse="los_angeles", quantity=40, order_id="IN-3"),
        inbound(at(FRIDAY), client_id="electrobrand", product_id="EB-EARBUDS-01", quantity=60, order_id="IN-4"),
    ]
    result = pipeline.compute_inbound_units.fn(prepare(events))
    assert result == {
        ("zaragoza", "fashion-co", WEEK): 350,
        ("los_angeles", "fashion-co", WEEK): 40,
        ("zaragoza", "electrobrand", WEEK): 60,
    }


def test_inbound_order_resent_with_another_event_id_counts_once():
    first = inbound(at(TUESDAY), quantity=100, order_id="IN-9")
    resent = inbound(at(TUESDAY, minute=1), quantity=100, order_id="IN-9")
    assert pipeline.compute_inbound_units.fn(prepare([first, resent])) == {("zaragoza", "fashion-co", WEEK): 100}


# --- Throughput de salida -----------------------------------------------------------


def test_outbound_throughput_counts_distinct_orders():
    # Cuatro eventos, pero ORD-2 se reenvió: tres pedidos.
    events = [
        outbound(at(TUESDAY), order_id="ORD-1"),
        outbound(at(TUESDAY, 11), order_id="ORD-2"),
        outbound(at(TUESDAY, 11, 1), order_id="ORD-2"),
        outbound(at(FRIDAY), order_id="ORD-3"),
    ]
    assert pipeline.compute_outbound_orders.fn(prepare(events)) == {("zaragoza", "fashion-co", WEEK): 3}


def test_outbound_without_order_id_counts_each_event():
    # Sin order_id se aplica la definición literal del BRIEFING: un evento, un pedido.
    events = [outbound(at(TUESDAY)), outbound(at(TUESDAY, 12))]
    assert pipeline.compute_outbound_orders.fn(prepare(events)) == {("zaragoza", "fashion-co", WEEK): 2}


def test_order_resent_the_next_week_is_not_counted_twice():
    # El pedido salió el domingo y el reenvío llegó el lunes siguiente.
    sunday = WEEK + timedelta(days=6)
    original = outbound(at(sunday, 23, 50), order_id="ORD-7")
    resent = outbound(at(NEXT_WEEK, 0, 5), order_id="ORD-7")
    prepared = pipeline.prepare_events.fn(frame([original, resent]), WEEK, NEXT_WEEK + timedelta(weeks=1))["events"]
    assert pipeline.compute_outbound_orders.fn(prepared) == {("zaragoza", "fashion-co", WEEK): 1}


# --- Frecuencia de quiebre de stock -----------------------------------------------------


def test_stockout_frequency_counts_every_drop_below_minimum():
    # El mismo SKU cae dos veces bajo el mínimo: dos quiebres. El reenvío del
    # mismo hecho (mismo timestamp, otro eventId) no cuenta.
    events = [
        stockout(at(TUESDAY)),
        stockout(at(TUESDAY)),
        stockout(at(FRIDAY)),
        stockout(at(FRIDAY), product_id="FC-JEANS-32"),
    ]
    assert pipeline.compute_stockout_events.fn(prepare(events)) == {("zaragoza", "fashion-co", WEEK): 3}


# --- Tasa de discrepancia -------------------------------------------------------------


def test_discrepancy_rate_matches_briefing_definition():
    # Zaragoza/fashion-co: 2 discrepancias / 8 pedidos de salida = 0,25.
    # Los Ángeles/fashion-co: 1 discrepancia y ningún pedido: 0 (BRIEFING).
    events = [outbound(at(TUESDAY, 8 + n), order_id=f"ORD-{n}") for n in range(8)]
    events += [discrepancy(at(TUESDAY)), discrepancy(at(FRIDAY)), discrepancy(at(FRIDAY), warehouse="los_angeles")]
    events += [inbound(at(FRIDAY), quantity=30, order_id="IN-1")]
    rows = {(row["warehouse"], row["client_id"]): row for row in weekly_rows(events)}

    assert rows[("zaragoza", "fashion-co")] == {
        "warehouse": "zaragoza", "client_id": "fashion-co", "week_start": WEEK.isoformat(),
        "inbound_units_count": 30, "outbound_orders_count": 8, "stockout_events_count": 0,
        "discrepancy_events_count": 2, "discrepancy_rate": 0.25,
    }
    assert rows[("los_angeles", "fashion-co")]["outbound_orders_count"] == 0
    assert rows[("los_angeles", "fashion-co")]["discrepancy_rate"] == 0.0


def test_each_row_belongs_to_one_client():
    events = [outbound(at(TUESDAY), order_id="A"), outbound(at(TUESDAY), client_id="beautylab", order_id="B")]
    rows = weekly_rows(events)
    assert sorted((row["client_id"], row["outbound_orders_count"]) for row in rows) == [
        ("beautylab", 1), ("fashion-co", 1)]


# --- Entradas inválidas -----------------------------------------------------------------


@pytest.mark.parametrize("bad", [
    {"client_id": None},
    {"client_id": ""},
    {"client_id": True},
    {"warehouse": "madrid"},
    {"warehouse": None},
    {"quantity": None},
    {"quantity": "100"},
    {"quantity": 0},
    {"quantity": 2.5},
])
def test_invalid_inbound_event_is_discarded_and_counted(bad):
    valid = inbound(at(TUESDAY), quantity=10, order_id="IN-1")
    broken = inbound(at(TUESDAY), quantity=99, order_id="IN-2")
    broken["tags"].update(bad)
    prepared = pipeline.prepare_events.fn(frame([valid, broken]), WEEK, NEXT_WEEK)

    assert pipeline.compute_inbound_units.fn(prepared["events"]) == {("zaragoza", "fashion-co", WEEK): 10}
    assert prepared["totals"]["events_invalid"] == 1
    assert prepared["weeks"][0]["events_invalid"] == 1


def test_tags_that_are_not_an_object_and_bad_timestamps_are_invalid():
    broken_tags = outbound(at(TUESDAY), order_id="X")
    broken_tags["tags"] = "not json"
    broken_time = outbound(at(TUESDAY), order_id="Y")
    broken_time["timestamp"] = "yesterday"
    prepared = pipeline.prepare_events.fn(frame([broken_tags, broken_time, outbound(at(FRIDAY), order_id="Z")]),
                                          WEEK, NEXT_WEEK)
    assert pipeline.compute_outbound_orders.fn(prepared["events"]) == {("zaragoza", "fashion-co", WEEK): 1}
    assert prepared["totals"]["events_invalid"] == 1  # el de timestamp ilegible no cae en ninguna semana


def test_missing_columns_raise():
    with pytest.raises(ValueError, match="missing columns"):
        pipeline.prepare_events.fn(pd.DataFrame([{"event_id": "1", "event_type": "inbound_order_created"}]),
                                   WEEK, NEXT_WEEK)


def test_contract_warehouse_code_is_normalized():
    # El contrato actual usa "los-angeles"; la tabla guarda el código del BRIEFING.
    events = [outbound(at(TUESDAY), warehouse="los-angeles", order_id="A"),
              outbound(at(TUESDAY), warehouse="los_angeles", order_id="B")]
    assert pipeline.compute_outbound_orders.fn(prepare(events)) == {("los_angeles", "fashion-co", WEEK): 2}


def test_week_starts_on_monday_utc():
    # Domingo 23:30 UTC es la semana anterior aunque en Madrid ya sea lunes.
    sunday_night = at(WEEK - timedelta(days=1), 23, 30)
    monday_morning = at(WEEK, 0, 30)
    prepared = pipeline.prepare_events.fn(frame([outbound(sunday_night, order_id="A"),
                                                 outbound(monday_morning, order_id="B")]),
                                          WEEK - timedelta(weeks=1), NEXT_WEEK)["events"]
    assert pipeline.compute_outbound_orders.fn(prepared) == {
        ("zaragoza", "fashion-co", WEEK - timedelta(weeks=1)): 1,
        ("zaragoza", "fashion-co", WEEK): 1,
    }


# --- Cobertura ---------------------------------------------------------------------------


def test_coverage_tells_no_activity_from_capture_gap_and_not_instrumented():
    events = prepare([outbound(at(TUESDAY), order_id="A")])
    instrumented = {**ALL_INSTRUMENTED, "inventory_discrepancy_detected": None}
    coverage = pipeline.assign_coverage.fn(
        events, heartbeat(("zaragoza", TUESDAY, 5)), instrumented, WEEK, NEXT_WEEK
    )[WEEK.isoformat()]

    assert coverage["zaragoza"]["outbound_order_created"] == "ok"
    assert coverage["zaragoza"]["inbound_order_created"] == "no_activity"   # Zaragoza sí emitió
    assert coverage["los_angeles"]["inbound_order_created"] == "capture_gap"  # Los Ángeles no emitió nada
    assert coverage["zaragoza"]["inventory_discrepancy_detected"] == "not_instrumented"


# --- Caché ---------------------------------------------------------------------------------


def test_cache_key_changes_with_events_and_window_only():
    events = [outbound(at(TUESDAY), order_id="A", event_id="00000000-0000-0000-0000-000000000001")]

    def key(evs, end=NEXT_WEEK):
        return pipeline.performance_events_cache_key(None, {"events": frame(evs), "window_start": WEEK,
                                                            "window_end": end})

    assert key(events) == key(list(reversed(events)))
    late = outbound(at(FRIDAY), order_id="B", event_id="00000000-0000-0000-0000-000000000002")
    assert key(events) != key(events + [late])
    assert key(events) != key(events, NEXT_WEEK + timedelta(weeks=1))
