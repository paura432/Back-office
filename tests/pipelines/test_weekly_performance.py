"""Funciones puras de ``data/process/weekly_performance.py`` y de la ventana
de ``data/pipelines/business_performance/config.py`` que no son KPIs: huella,
resumen por semana, ventana de recálculo y señales de calidad."""
from datetime import date, datetime, timedelta, timezone

import pytest

from data.pipelines.business_performance import config
from data.process import weekly_performance as wp
from tests.pipelines.inventory_events import NEXT_WEEK, WEEK, at, frame, heartbeat, outbound

TODAY = date(2026, 11, 30)  # lunes


def test_checksum_matches_the_sql_fingerprint_definition():
    # md5(string_agg(event_id::text, ',' order by event_id)) en Postgres.
    ids = ["b0000000-0000-0000-0000-000000000000", "a0000000-0000-0000-0000-000000000000"]
    assert wp.checksum(ids) == wp.checksum(reversed(ids))
    assert wp.checksum([]) == wp.EMPTY_CHECKSUM


def test_week_summary_counts_extracted_invalid_and_duplicates():
    events = [
        outbound(at(WEEK), order_id="A"),
        outbound(at(WEEK, 11), order_id="A"),
        outbound(at(WEEK), client_id=None, order_id="B"),
        outbound(at(WEEK - timedelta(days=2)), order_id="C"),  # lectura previa: no cuenta en la semana
    ]
    events[2]["tags"].pop("client_id")
    prepared = wp.prepare_events(frame(events), WEEK, NEXT_WEEK)
    [week] = prepared["weeks"]
    assert week == {
        "week_start": WEEK.isoformat(), "events_extracted": 3, "events_invalid": 1, "events_deduplicated": 1,
        "events_after_dedupe": 1, "source_checksum": wp.checksum(e["event_id"] for e in events[:3]),
    }
    assert prepared["totals"]["events_extracted"] == 3


@pytest.mark.parametrize("start, end, expected", [
    (None, None, (date(2026, 11, 23), date(2026, 11, 30))),                       # última semana cerrada
    (date(2026, 11, 29), date(2026, 11, 30), (date(2026, 11, 23), date(2026, 11, 30))),  # un domingo
    (date(2026, 11, 30), date(2026, 12, 1), (date(2026, 11, 30), date(2026, 12, 7))),    # semana en curso
    (date(2026, 11, 4), date(2026, 11, 18), (date(2026, 11, 2), date(2026, 11, 23))),
])
def test_resolve_window_snaps_to_whole_iso_weeks(start, end, expected):
    assert config.resolve_window(start, end, TODAY) == expected


@pytest.mark.parametrize("start, end", [
    (date(2026, 11, 2), None),
    (date(2026, 11, 9), date(2026, 11, 2)),
    (date(2026, 12, 7), date(2026, 12, 8)),     # semana futura
    (date(2026, 1, 5), date(2026, 11, 30)),     # más de 13 semanas
])
def test_resolve_window_rejects_invalid_windows(start, end):
    with pytest.raises(config.InvalidWindow):
        config.resolve_window(start, end, TODAY)


def test_plan_window_extends_to_the_first_changed_week():
    weeks = [TODAY - timedelta(weeks=n) for n in range(5, 0, -1)]
    stored = {week: f"loaded-{week}" for week in weeks}
    current = dict(stored)
    assert wp.plan_window(current, stored, TODAY, 5) == {
        "window_start": TODAY - timedelta(weeks=1), "window_end": TODAY, "late_weeks": 0, "changed_weeks": []}

    current[weeks[1]] = "late event arrived"
    plan = wp.plan_window(current, stored, TODAY, 5)
    assert plan["window_start"] == weeks[1]
    assert plan["late_weeks"] == 1
    assert plan["changed_weeks"] == [weeks[1].isoformat()]


def test_quality_flags_future_timestamps_and_volume_against_history():
    events = [outbound(at(WEEK, 9), order_id="A"), outbound(at(WEEK + timedelta(days=5)), order_id="B")]
    prepared = wp.prepare_events(frame(events), WEEK, NEXT_WEEK)
    run_started = datetime.combine(WEEK + timedelta(days=2), datetime.min.time(), tzinfo=timezone.utc)
    history = {(WEEK - timedelta(weeks=n)).isoformat(): 4 for n in range(1, 5)}
    quality = wp.quality_by_week(prepared["events"], heartbeat(("los-angeles", WEEK, 2)), prepared["weeks"],
                                 run_started, history)[WEEK.isoformat()]
    assert quality["future_timestamps"] == 1
    assert quality["median_events_prev_4w"] == 4
    assert quality["volume_ratio_vs_median"] == 0.5
    assert quality["events_by_warehouse_day"] == {"los_angeles": {WEEK.isoformat(): 2}}
