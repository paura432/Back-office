"""Eventos de inventario en memoria para los tests sin base de datos.

Cada evento tiene la forma de una fila de ``public.telemetry_events`` y sus
``tags`` llevan los campos mínimos del BRIEFING de telemetría para los eventos
de inventario (``warehouse``, ``client_id``, ``product_id``,
``product_category``, ``quantity``) más ``order_id`` en las órdenes.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone

import pandas as pd

WEEK = date(2026, 11, 2)  # lunes
NEXT_WEEK = WEEK + timedelta(weeks=1)
COLUMNS = ["event_id", "event_type", "timestamp", "service", "tags"]


def at(day: date, hour: int = 10, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=timezone.utc)


def event(event_type: str, moment: datetime, *, event_id: str | None = None, service: str = "backend",
          **tags) -> dict:
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": event_type,
        "timestamp": moment,
        "service": service,
        "tags": {"schemaVersion": "1.0.0", **tags},
    }


def inbound(moment: datetime, *, warehouse="zaragoza", client_id="fashion-co", product_id="FC-TSHIRT-M",
            quantity=100, order_id: str | None = None, **extra) -> dict:
    tags = {"warehouse": warehouse, "client_id": client_id, "product_id": product_id,
            "product_category": "fashion", "quantity": quantity, **extra}
    if order_id is not None:
        tags["order_id"] = order_id
    return event("inbound_order_created", moment, **tags)


def outbound(moment: datetime, *, warehouse="zaragoza", client_id="fashion-co", product_id="FC-TSHIRT-M",
             quantity=1, order_id: str | None = None, event_id: str | None = None) -> dict:
    tags = {"warehouse": warehouse, "client_id": client_id, "product_id": product_id,
            "product_category": "fashion", "quantity": quantity}
    if order_id is not None:
        tags["order_id"] = order_id
    return event("outbound_order_created", moment, event_id=event_id, **tags)


def stockout(moment: datetime, *, warehouse="zaragoza", client_id="fashion-co", product_id="FC-TSHIRT-M",
             event_id: str | None = None) -> dict:
    return event("stock_threshold_triggered", moment, event_id=event_id, warehouse=warehouse, client_id=client_id,
                 product_id=product_id, product_category="fashion", quantity=3)


def discrepancy(moment: datetime, *, warehouse="zaragoza", client_id="fashion-co",
                product_id="FC-TSHIRT-M") -> dict:
    return event("inventory_discrepancy_detected", moment, service="job", warehouse=warehouse, client_id=client_id,
                 product_id=product_id, product_category="fashion", quantity=-2)


def frame(events: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(events, columns=COLUMNS)


def heartbeat(*entries: tuple[str, date, int]) -> pd.DataFrame:
    return pd.DataFrame(list(entries), columns=["warehouse", "day", "events"])


ALL_INSTRUMENTED = {
    event_type: "2026-01-01T00:00:00+00:00"
    for event_type in ("inbound_order_created", "outbound_order_created", "stock_threshold_triggered",
                       "inventory_discrepancy_detected")
}
