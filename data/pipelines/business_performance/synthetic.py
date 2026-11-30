"""Eventos de inventario sintéticos para probar el pipeline (PIPELINE_DESIGN.md §8).

Hoy no se emite ninguno de los cuatro eventos fuente del BRIEFING, así que el
pipeline se prueba con estos. Llevan los campos mínimos que el BRIEFING de
telemetría fija para los eventos de inventario (``warehouse``, ``client_id``,
``product_id``, ``product_category``, ``quantity``) más ``order_id`` en las
órdenes (campo aditivo, §7), y tienen la forma de las filas de
``public.telemetry_events``.

Siguen los datos semilla del BRIEFING de telemetría: 9 SKU de 3 clientes y de
las 3 categorías, los 2 almacenes, órdenes de entrada y de salida repartidas
entre ambos, quiebres de stock y discrepancias. Incluyen además los casos que
el pipeline tiene que resolver: un pedido reenviado con otro ``eventId``, un
evento sin ``client_id`` y el código de almacén ``los-angeles`` del contrato
actual.

Son deterministas: el mismo periodo y la misma semilla dan los mismos
``event_id`` (uuid5), así que volver a insertarlos no duplica nada.

    uv run --project data/pipelines python -m data.pipelines.business_performance.synthetic \\
        --start 2026-11-02 --end 2026-11-30 --dsn-env REPORTING_TEST_ADMIN_DSN \\
        --jsonl data/raw/business_performance/synthetic_events.jsonl

Solo inserta en una base de datos llamada ``telemetry_test``.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import psycopg

NAMESPACE = uuid.UUID("5b0c7a52-0f2e-4f55-9a4b-6a0d3f1c2e71")
SCHEMA_VERSION = "1.0.0"
TEST_DATABASE = "telemetry_test"
WAREHOUSES = ("los_angeles", "zaragoza")
# (product_id, client_id, product_category)
PRODUCTS = (
    ("FC-TSHIRT-M", "fashion-co", "fashion"),
    ("FC-JEANS-32", "fashion-co", "fashion"),
    ("FC-JACKET-L", "fashion-co", "fashion"),
    ("EB-EARBUDS-01", "electrobrand", "electronics"),
    ("EB-CHARGER-65W", "electrobrand", "electronics"),
    ("EB-SPEAKER-02", "electrobrand", "electronics"),
    ("BL-SERUM-30", "beautylab", "cosmetics"),
    ("BL-LIPSTICK-RD", "beautylab", "cosmetics"),
    ("BL-CREAM-50", "beautylab", "cosmetics"),
)
SERVICES = {
    "inbound_order_created": "backend",
    "outbound_order_created": "backend",
    "stock_threshold_triggered": "backend",
    "inventory_discrepancy_detected": "job",
}

INSERT = """
insert into public.telemetry_events
  (event_id, event_type, "timestamp", service, session_id, user_id, request_id, tags)
select event_id, event_type, "timestamp", service, session_id, user_id, request_id, tags
from jsonb_to_recordset(%s::jsonb) as e(
  event_id uuid, event_type text, "timestamp" timestamptz, service text,
  session_id uuid, user_id text, request_id uuid, tags jsonb
)
on conflict do nothing
"""


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def generate_events(start: date, end: date, seed: int = 7) -> list[dict]:
    """Eventos de ``[start, end)`` con la forma de ``telemetry_events``."""
    rng = random.Random(f"{seed}|{start}|{end}")
    events: list[dict] = []

    def add(event_type: str, moment: datetime, properties: dict, key: str) -> None:
        events.append({
            "event_id": str(uuid.uuid5(NAMESPACE, f"{seed}|{event_type}|{key}")),
            "event_type": event_type,
            "timestamp": _iso(moment),
            "service": SERVICES[event_type],
            "session_id": None,
            "user_id": None,
            "request_id": str(uuid.uuid5(NAMESPACE, f"{seed}|request|{key}")),
            "tags": {**properties, "schemaVersion": SCHEMA_VERSION},
        })

    day = start
    while day < end:
        base = datetime.combine(day, time(6), tzinfo=timezone.utc)
        for warehouse in WAREHOUSES:
            # Mientras el contrato no cambie, parte de Los Ángeles llega con el código antiguo.
            code = "los-angeles" if warehouse == "los_angeles" and day.day % 3 == 0 else warehouse
            for n in range(rng.randint(0, 2)):
                product, client, category = rng.choice(PRODUCTS)
                order = f"IN-{warehouse[:2].upper()}-{day:%Y%m%d}-{n}"
                add("inbound_order_created", base + timedelta(minutes=rng.randint(0, 600)), {
                    "warehouse": code, "client_id": client, "product_id": product,
                    "product_category": category, "quantity": rng.choice((50, 80, 100, 120, 200)),
                    "order_id": order,
                }, order)
            for n in range(rng.randint(1, 4)):
                product, client, category = rng.choice(PRODUCTS)
                order = f"OUT-{warehouse[:2].upper()}-{day:%Y%m%d}-{n}"
                moment = base + timedelta(minutes=rng.randint(0, 720))
                properties = {"warehouse": code, "client_id": client, "product_id": product,
                              "product_category": category, "quantity": rng.randint(1, 5), "order_id": order}
                add("outbound_order_created", moment, properties, order)
                if rng.random() < 0.08:  # el backend reenvía el mismo pedido con otro eventId
                    add("outbound_order_created", moment + timedelta(seconds=3), properties, f"{order}|resent")
            if rng.random() < 0.25:
                product, client, category = rng.choice(PRODUCTS)
                add("stock_threshold_triggered", base + timedelta(hours=rng.randint(1, 12)), {
                    "warehouse": code, "client_id": client, "product_id": product,
                    "product_category": category, "quantity": rng.randint(0, 9),
                }, f"{warehouse}|{day}|stock")
            if rng.random() < 0.12:
                product, client, category = rng.choice(PRODUCTS)
                add("inventory_discrepancy_detected", base + timedelta(hours=14), {
                    "warehouse": code, "client_id": client, "product_id": product,
                    "product_category": category, "quantity": rng.choice((-3, -1, 2, 4)),
                }, f"{warehouse}|{day}|discrepancy")
        if day.weekday() == 2:  # un evento sin cliente: no entra en ningún KPI
            add("outbound_order_created", base + timedelta(hours=3), {
                "warehouse": "zaragoza", "product_id": "FC-TSHIRT-M", "product_category": "fashion",
                "quantity": 1, "order_id": f"OUT-NOCLIENT-{day:%Y%m%d}",
            }, f"noclient|{day}")
        day += timedelta(days=1)
    return events


def insert_events(dsn: str, events: list[dict]) -> int:
    with psycopg.connect(dsn, connect_timeout=5) as connection:
        database = connection.execute("select current_database()").fetchone()[0]
        if database != TEST_DATABASE:
            raise SystemExit(f"Refusing to insert synthetic events into '{database}' (only {TEST_DATABASE})")
        return connection.execute(INSERT, (json.dumps(events),)).rowcount


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Eventos de inventario sintéticos para telemetry_test")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--dsn-env", help="Variable con el DSN (rol con BYPASSRLS) de telemetry_test")
    parser.add_argument("--jsonl", type=Path, help="Guardar también los eventos en este archivo")
    args = parser.parse_args(argv)
    events = generate_events(args.start, args.end, args.seed)
    if args.jsonl:
        args.jsonl.parent.mkdir(parents=True, exist_ok=True)
        args.jsonl.write_text("".join(json.dumps(event) + "\n" for event in events))
    if args.dsn_env:
        print(f"Inserted {insert_events(os.environ[args.dsn_env], events)} of {len(events)} events")
    else:
        print(f"Generated {len(events)} events")
    return 0


if __name__ == "__main__":
    sys.exit(main())
