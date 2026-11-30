"""Transformaciones puras del pipeline de desempeño de negocio.

Calculan el «Reporte Semanal de Desempeño por Almacén y Cliente» del BRIEFING
de data pipelines de TrackFlow: una fila por ``warehouse`` × ``client_id`` ×
semana ISO (``week_start`` = lunes, UTC) con sus cuatro KPIs.

| KPI del BRIEFING               | Columna                    | Evento fuente                    |
|--------------------------------|----------------------------|----------------------------------|
| Volumen de entrada             | ``inbound_units_count``     | ``inbound_order_created``        |
| Throughput de salida           | ``outbound_orders_count``   | ``outbound_order_created``       |
| Frecuencia de quiebre de stock | ``stockout_events_count``   | ``stock_threshold_triggered``    |
| (apoyo)                        | ``discrepancy_events_count``| ``inventory_discrepancy_detected``|
| Tasa de discrepancia           | ``discrepancy_rate``        | las dos anteriores               |

Cada task de transformación de ``data/pipelines/pipeline.py`` envuelve una
función de este módulo. No leen ni escriben en ninguna base de datos: la misma
entrada da siempre la misma salida, por eso ``prepare_events`` se puede
cachear por contenido. Diseño: ``data/pipelines/PIPELINE_DESIGN.md`` §2.2
(KPIs), §2.5 (eventos repetidos y tardíos) y §6.4 (cobertura).
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta

import pandas as pd

INBOUND = "inbound_order_created"
OUTBOUND = "outbound_order_created"
STOCKOUT = "stock_threshold_triggered"
DISCREPANCY = "inventory_discrepancy_detected"
SOURCE_EVENT_TYPES = (INBOUND, OUTBOUND, STOCKOUT, DISCREPANCY)

WAREHOUSES = ("los_angeles", "zaragoza")
# El contrato actual de telemetría y la demo de inventario usan "los-angeles";
# la tabla guarda el código del BRIEFING (PIPELINE_DESIGN.md §2.2 y §8).
WAREHOUSE_ALIASES = {"los-angeles": "los_angeles"}

KPI_COLUMNS = ("inbound_units_count", "outbound_orders_count", "stockout_events_count",
               "discrepancy_events_count", "discrepancy_rate")
COVERAGE_STATUSES = ("ok", "no_activity", "capture_gap", "not_instrumented")
REQUIRED_COLUMNS = ("event_id", "event_type", "timestamp", "tags")
MAX_ID_LENGTH = 64
EMPTY_CHECKSUM = hashlib.md5(b"").hexdigest()


def checksum(event_ids: Iterable[str]) -> str:
    """md5 de los ``event_id`` ordenados y unidos por comas: la misma huella
    que ``storage.week_fingerprints`` calcula en SQL con
    ``md5(string_agg(event_id::text, ',' order by event_id))``."""
    return hashlib.md5(",".join(sorted(event_ids)).encode()).hexdigest()


def monday(day: date) -> date:
    """Lunes de la semana ISO de ``day``."""
    return day - timedelta(days=day.weekday())


def weeks_between(start: date, end: date) -> list[date]:
    """Lunes de las semanas de ``[start, end)``; las dos fechas son lunes."""
    return [start + timedelta(weeks=offset) for offset in range((end - start).days // 7)]


# --- Validación ----------------------------------------------------------------------
#
# Propiedades mínimas de los eventos de inventario del BRIEFING de telemetría:
# warehouse, client_id, product_id, product_category y quantity; más order_id,
# campo aditivo opcional (PIPELINE_DESIGN.md §7). Un evento que no permite
# asignar almacén, cliente o, en las entradas, cantidad, no entra en ningún KPI
# y se cuenta en events_invalid.


def normalize_warehouse(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = WAREHOUSE_ALIASES.get(value.strip(), value.strip())
    return value if value in WAREHOUSES else None


def _identifier(value) -> str | None:
    """Texto no vacío de como mucho 64 caracteres. Un entero también vale
    (``order_id`` puede llegar como número); un booleano no."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        value = str(value)
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if 0 < len(value) <= MAX_ID_LENGTH else None


def _positive_int(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return int(value) if float(value).is_integer() and value >= 1 else None


def _flatten(events: pd.DataFrame) -> pd.DataFrame:
    missing = [column for column in REQUIRED_COLUMNS if column not in events.columns]
    if missing:
        # Filas sin las columnas de telemetry_events: error de código, no de datos.
        raise ValueError(f"events is missing columns: {missing}")
    df = events.loc[:, list(REQUIRED_COLUMNS)].copy()
    df["event_id"] = df["event_id"].astype(str)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    tags = df["tags"].map(lambda value: value if isinstance(value, dict) else None)
    df["warehouse"] = tags.map(lambda t: normalize_warehouse(t.get("warehouse")) if t else None)
    df["client_id"] = tags.map(lambda t: _identifier(t.get("client_id")) if t else None)
    df["product_id"] = tags.map(lambda t: _identifier(t.get("product_id")) if t else None)
    df["order_id"] = tags.map(lambda t: _identifier(t.get("order_id")) if t else None)
    df["quantity"] = tags.map(lambda t: _positive_int(t.get("quantity")) if t else None)
    df["valid"] = (
        df["timestamp"].notna() & tags.notna() & df["warehouse"].notna() & df["client_id"].notna()
        & df["event_type"].isin(SOURCE_EVENT_TYPES)
        & (df["event_type"].ne(INBOUND) | df["quantity"].notna())
    )
    df["week_start"] = df["timestamp"].map(lambda ts: monday(ts.date()) if pd.notna(ts) else None)
    return df


def _natural_key(row) -> str:
    """Clave de negocio del hecho (§2.2): el mismo hecho reenviado con otro
    ``eventId`` tiene la misma clave."""
    if row.event_type == INBOUND and row.order_id:
        return f"{INBOUND}|{row.order_id}|{row.product_id or ''}"
    if row.event_type == OUTBOUND and row.order_id:
        return f"{OUTBOUND}|{row.order_id}"
    if row.event_type in (STOCKOUT, DISCREPANCY):
        return f"{row.event_type}|{row.warehouse}|{row.client_id}|{row.product_id or ''}|{row.timestamp.isoformat()}"
    return f"event|{row.event_id}"


def prepare_events(events: pd.DataFrame, window_start: date, window_end: date) -> dict:
    """Valida, normaliza y deduplica los eventos fuente.

    ``events`` incluye los 7 días anteriores a la ventana solo para
    deduplicar: un pedido reenviado no cuenta en dos semanas. Devuelve los
    eventos válidos y únicos de ``[window_start, window_end)``, el resumen de
    cada semana (eventos leídos, tras dedupe, inválidos y huella) y los totales
    de la corrida."""
    df = _flatten(events)
    in_window = df["week_start"].map(lambda week: week is not None and window_start <= week < window_end).astype(bool)

    valid = df[df["valid"]].sort_values(["timestamp", "event_id"]).copy()
    valid["natural_key"] = [_natural_key(row) for row in valid.itertuples()] if len(valid) else []
    unique = valid[~valid["natural_key"].duplicated(keep="first")]
    clean = unique[unique["week_start"].map(lambda week: window_start <= week < window_end).astype(bool)]
    clean = clean.drop(columns=["tags", "valid"]).reset_index(drop=True)

    window_rows = df[in_window]
    weeks = []
    for week in weeks_between(window_start, window_end):
        of_week = window_rows[window_rows["week_start"].eq(week)]
        invalid = int((~of_week["valid"]).sum())
        after = int(clean["week_start"].eq(week).sum())
        weeks.append({
            "week_start": week.isoformat(),
            "events_extracted": len(of_week),
            "events_invalid": invalid,
            "events_deduplicated": len(of_week) - invalid - after,
            "events_after_dedupe": after,
            "source_checksum": checksum(of_week["event_id"]),
        })
    max_ts = window_rows["timestamp"].max() if len(window_rows) else None
    totals = {
        "events_extracted": sum(w["events_extracted"] for w in weeks),
        "events_invalid": sum(w["events_invalid"] for w in weeks),
        "events_deduplicated": sum(w["events_deduplicated"] for w in weeks),
        "source_max_timestamp": max_ts.to_pydatetime() if max_ts is not None and pd.notna(max_ts) else None,
    }
    return {"events": clean, "weeks": weeks, "totals": totals}


# --- KPIs ----------------------------------------------------------------------------
#
# Cada función devuelve {(warehouse, client_id, week_start): valor}. Nunca se
# suman clientes distintos en la misma clave.

Key = tuple[str, str, date]


def _of_type(events: pd.DataFrame, event_type: str) -> pd.DataFrame:
    return events[events["event_type"].eq(event_type)]


def _count(events: pd.DataFrame, event_type: str) -> dict[Key, int]:
    of_type = _of_type(events, event_type)
    return {key: int(n) for key, n in of_type.groupby(["warehouse", "client_id", "week_start"]).size().items()}


def inbound_units_count(events: pd.DataFrame) -> dict[Key, int]:
    """Volumen de entrada: suma de ``quantity`` de ``inbound_order_created``."""
    inbound = _of_type(events, INBOUND)
    sums = inbound.groupby(["warehouse", "client_id", "week_start"])["quantity"].sum()
    return {key: int(total) for key, total in sums.items()}


def outbound_orders_count(events: pd.DataFrame) -> dict[Key, int]:
    """Throughput de salida: pedidos de ``outbound_order_created``. Con
    ``order_id`` ya deduplicado, cada fila es un pedido distinto."""
    return _count(events, OUTBOUND)


def stockout_events_count(events: pd.DataFrame) -> dict[Key, int]:
    """Frecuencia de quiebre de stock: eventos ``stock_threshold_triggered``.
    Un SKU que cae dos veces bajo el mínimo en la semana cuenta dos."""
    return _count(events, STOCKOUT)


def discrepancy_events_count(events: pd.DataFrame) -> dict[Key, int]:
    """Conteo de apoyo: eventos ``inventory_discrepancy_detected``."""
    return _count(events, DISCREPANCY)


def discrepancy_rate(discrepancies: int, outbound_orders: int) -> float:
    """Tasa de discrepancia del BRIEFING: discrepancias / pedidos de salida de
    la semana, 0 si no hubo pedidos. Es una razón de recuentos y puede pasar
    de 1."""
    return round(discrepancies / outbound_orders, 6) if outbound_orders else 0.0


def build_rows(
    inbound: dict[Key, int],
    outbound: dict[Key, int],
    stockouts: dict[Key, int],
    discrepancies: dict[Key, int],
) -> list[dict]:
    """Filas de ``reporting.weekly_warehouse_client_performance``: una por
    almacén, cliente y semana con al menos un evento."""
    keys = sorted(set(inbound) | set(outbound) | set(stockouts) | set(discrepancies))
    rows = []
    for warehouse, client_id, week in keys:
        key = (warehouse, client_id, week)
        orders, found = outbound.get(key, 0), discrepancies.get(key, 0)
        rows.append({
            "warehouse": warehouse,
            "client_id": client_id,
            "week_start": week.isoformat(),
            "inbound_units_count": inbound.get(key, 0),
            "outbound_orders_count": orders,
            "stockout_events_count": stockouts.get(key, 0),
            "discrepancy_events_count": found,
            "discrepancy_rate": discrepancy_rate(found, orders),
        })
    return rows


# --- Cobertura (§6.4) -----------------------------------------------------------------


def heartbeat_weeks(heartbeat: pd.DataFrame) -> set[tuple[date, str]]:
    """(semana, almacén) con algún evento que lleve ese almacén."""
    if heartbeat.empty:
        return set()
    days = pd.to_datetime(heartbeat["day"]).dt.date
    found = set()
    for day, warehouse, count in zip(days, heartbeat["warehouse"], heartbeat["events"]):
        code = normalize_warehouse(warehouse)
        if code and count:
            found.add((monday(day), code))
    return found


def coverage_status(*, instrumented: bool, has_events: bool, producer_alive: bool) -> str:
    if not instrumented:
        return "not_instrumented"
    if has_events:
        return "ok"
    return "no_activity" if producer_alive else "capture_gap"


def assign_coverage(
    events: pd.DataFrame,
    heartbeat: pd.DataFrame,
    instrumented_since: dict[str, str | None],
    window_start: date,
    window_end: date,
) -> dict[str, dict[str, dict[str, str]]]:
    """{semana: {almacén: {event_type: estado}}}: distingue una semana sin
    actividad de una semana sin datos, y ambas de un evento aún no
    instrumentado (no se ha visto nunca antes del fin de la semana)."""
    alive = heartbeat_weeks(heartbeat)
    present = set(zip(events["week_start"], events["warehouse"], events["event_type"])) if len(events) else set()
    coverage: dict[str, dict[str, dict[str, str]]] = {}
    for week in weeks_between(window_start, window_end):
        week_end = datetime.combine(week + timedelta(days=7), datetime.min.time())
        per_warehouse = {}
        for warehouse in WAREHOUSES:
            per_type = {}
            for event_type in SOURCE_EVENT_TYPES:
                first_seen = instrumented_since.get(event_type)
                instrumented = first_seen is not None and pd.Timestamp(first_seen).tz_convert(None) < week_end
                per_type[event_type] = coverage_status(
                    instrumented=instrumented,
                    has_events=(week, warehouse, event_type) in present,
                    producer_alive=(week, warehouse) in alive,
                )
            per_warehouse[warehouse] = per_type
        coverage[week.isoformat()] = per_warehouse
    return coverage


def coverage_counts(coverage: dict) -> dict[str, int]:
    counts = Counter(status for warehouses in coverage.values() for types in warehouses.values()
                     for status in types.values())
    return dict(sorted(counts.items()))


# --- Ventana y calidad ------------------------------------------------------------------


def plan_window(current: dict[date, str], stored: dict[date, str], this_monday: date, audit_weeks: int) -> dict:
    """Ventana de la corrida automática (§2.5): como mínimo la última semana
    cerrada y, si la huella de alguna de las ``audit_weeks`` anteriores ya no
    coincide con la que se cargó, desde esa semana hasta la última cerrada.
    Una semana sin eventos tiene la huella vacía."""
    base_start = this_monday - timedelta(weeks=1)
    changed = [
        week for week in weeks_between(this_monday - timedelta(weeks=audit_weeks), this_monday)
        if current.get(week, EMPTY_CHECKSUM) != stored.get(week, EMPTY_CHECKSUM)
    ]
    late = [week for week in changed if week < base_start and week in stored]
    return {
        "window_start": min([base_start, *changed]),
        "window_end": this_monday,
        "late_weeks": len(late),
        "changed_weeks": [week.isoformat() for week in changed],
    }


def quality_by_week(
    events: pd.DataFrame,
    heartbeat: pd.DataFrame,
    weeks: list[dict],
    run_started_at: datetime,
    history: dict[str, int] | None = None,
) -> dict[str, dict]:
    """Señales de calidad por semana (§6.5 y §6.6): latido por almacén y día
    (huecos y ráfagas), duplicados, inválidos, eventos con fecha posterior a
    la corrida y volumen frente a la mediana de las 4 semanas anteriores
    (``history``: eventos tras dedupe por semana ya cargada)."""
    history = history or {}
    days = pd.to_datetime(heartbeat["day"]).dt.date if not heartbeat.empty else pd.Series(dtype=object)
    quality = {}
    for summary in weeks:
        week = date.fromisoformat(summary["week_start"])
        by_warehouse: dict[str, dict[str, int]] = defaultdict(dict)
        if not heartbeat.empty:
            for day, warehouse, count in zip(days, heartbeat["warehouse"], heartbeat["events"]):
                code = normalize_warehouse(warehouse)
                if code and monday(day) == week:
                    by_warehouse[code][day.isoformat()] = by_warehouse[code].get(day.isoformat(), 0) + int(count)
        previous = [history.get((week - timedelta(weeks=n)).isoformat()) for n in range(1, 5)]
        previous = [value for value in previous if value is not None]
        median = float(pd.Series(previous).median()) if previous else None
        after = summary["events_after_dedupe"]
        of_week = events[events["week_start"].eq(week)] if len(events) else events
        quality[summary["week_start"]] = {
            "events_by_warehouse_day": dict(sorted(by_warehouse.items())),
            "duplicates": summary["events_deduplicated"],
            "duplicate_rate": round(summary["events_deduplicated"] / summary["events_extracted"], 4)
            if summary["events_extracted"] else None,
            "invalid": summary["events_invalid"],
            "future_timestamps": int(of_week["timestamp"].gt(pd.Timestamp(run_started_at)).sum()) if len(of_week) else 0,
            "median_events_prev_4w": median,
            "volume_ratio_vs_median": round(after / median, 4) if median else None,
        }
    return quality
