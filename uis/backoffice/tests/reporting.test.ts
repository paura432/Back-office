// Unit tests for src/services/reporting.ts (Weekly Warehouse & Client Performance Report).
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  type LatestRuns,
  type RunWeek,
  type WeeklyEntry,
  KPIS,
  cellFor,
  clientName,
  coverageFor,
  formatUpdated,
  formatWeek,
  kpiTable,
  mondayOf,
  shiftWeek,
  untrackedSources,
} from '../src/services/reporting.ts';

const entry = (overrides: Partial<WeeklyEntry>): WeeklyEntry => ({
  warehouse: 'los_angeles',
  client_id: 'fashion-co',
  inbound_units_count: 4200,
  outbound_orders_count: 980,
  stockout_events_count: 3,
  discrepancy_events_count: 2,
  discrepancy_rate: 0.002,
  ...overrides,
});

test('KPI labels are the names of the BRIEFING', () => {
  assert.deepEqual(
    KPIS.map((kpi) => kpi.label),
    ['Inbound Volume', 'Outbound Throughput', 'Stockout Frequency', 'Discrepancy Rate'],
  );
});

test('weeks start on Monday (UTC) and move in whole weeks', () => {
  assert.equal(mondayOf(new Date('2026-11-13T22:30:00Z')), '2026-11-09');
  assert.equal(mondayOf(new Date('2026-11-09T00:00:00Z')), '2026-11-09');
  assert.equal(mondayOf(new Date('2026-11-15T23:59:00Z')), '2026-11-09');
  assert.equal(shiftWeek('2026-11-02', -1), '2026-10-26');
  assert.equal(shiftWeek('2026-12-28', 1), '2027-01-04');
});

test('week labels show Monday to Sunday', () => {
  assert.equal(formatWeek('2026-11-02'), '2 – 8 Nov 2026');
  assert.equal(formatWeek('2026-09-28'), '28 Sep – 4 Oct 2026');
  assert.equal(formatWeek('2025-12-29'), '29 Dec 2025 – 4 Jan 2026');
  assert.equal(formatUpdated('2026-11-30T04:02:11Z'), '30 Nov 2026, 04:02 UTC');
});

test('client ids read as brand names', () => {
  assert.equal(clientName('fashion-co'), 'Fashion Co');
  assert.equal(clientName('electrobrand'), 'Electrobrand');
});

test('counts and the discrepancy rate are formatted for a business reader', () => {
  assert.equal(cellFor('inbound_units_count', entry({}), 'ok').text, '4,200');
  const rate = cellFor('discrepancy_rate', entry({}), 'ok');
  assert.equal(rate.text, '0.2 %');
  assert.equal(rate.note, '2 discrepancies for 980 outbound orders.');
});

test('a rate without outbound orders says so instead of showing 0 %', () => {
  const cell = cellFor('discrepancy_rate', entry({ outbound_orders_count: 0, discrepancy_events_count: 1, discrepancy_rate: 0 }), 'ok');
  assert.equal(cell.text, 'No orders');
  assert.equal(cell.kind, 'empty');
});

test('missing figures are explained, never shown as 0', () => {
  assert.equal(cellFor('stockout_events_count', undefined, 'not_instrumented').text, 'Not tracked yet');
  assert.equal(cellFor('stockout_events_count', entry({ stockout_events_count: 0 }), 'not_instrumented').text, 'Not tracked yet');
  assert.equal(cellFor('outbound_orders_count', undefined, 'capture_gap').text, 'No data received');
  assert.equal(cellFor('outbound_orders_count', undefined, 'no_activity').text, '—');
  assert.equal(cellFor('outbound_orders_count', undefined, undefined).text, '—');
  // With figures, a capture gap at another moment does not hide them.
  assert.equal(cellFor('outbound_orders_count', entry({ outbound_orders_count: 5 }), 'capture_gap').text, '5');
});

test('each KPI is a table with one row per client and one column per warehouse', () => {
  const entries = [
    entry({ client_id: 'fashion-co', warehouse: 'zaragoza', outbound_orders_count: 12 }),
    entry({ client_id: 'beautylab', warehouse: 'los_angeles', outbound_orders_count: 7 }),
    entry({ client_id: 'fashion-co', warehouse: 'los_angeles', outbound_orders_count: 30 }),
  ];
  const table = kpiTable(entries, 'outbound_orders_count');
  assert.deepEqual(table.clients, ['beautylab', 'fashion-co']);
  assert.deepEqual(
    table.rows.map((row) => [row.name, row.cells.los_angeles.text, row.cells.zaragoza.text]),
    [
      ['Beautylab', '7', '—'],
      ['Fashion Co', '30', '12'],
    ],
  );
});

test('coverage of the week comes from the latest completed run', () => {
  const week: RunWeek = {
    week_start: '2026-11-23',
    coverage: {
      los_angeles: { stock_threshold_triggered: 'not_instrumented', outbound_order_created: 'ok' },
      zaragoza: { stock_threshold_triggered: 'not_instrumented', outbound_order_created: 'capture_gap' },
    },
  };
  const latest: LatestRuns = {
    last_run: { status: 'completed', started_at: '2026-11-30T04:00:00Z', finished_at: '2026-11-30T04:00:05Z' },
    last_completed_run: { status: 'completed', started_at: '', finished_at: '2026-11-30T04:00:05Z', weeks: [week] },
    latest_week_start: '2026-11-23',
    data_freshness_hours: 1,
  };
  assert.equal(coverageFor(latest, '2026-11-23'), week);
  assert.equal(coverageFor(latest, '2026-11-16'), undefined);
  assert.deepEqual(untrackedSources(week), ['stock_threshold_triggered']);
  const table = kpiTable([entry({ client_id: 'fashion-co' })], 'stockout_events_count', week);
  assert.equal(table.rows[0].cells.los_angeles.text, 'Not tracked yet');
  assert.equal(kpiTable([entry({})], 'outbound_orders_count', week).rows[0].cells.zaragoza.text, 'No data received');
});
