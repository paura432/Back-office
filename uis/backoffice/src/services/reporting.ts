// Weekly Warehouse & Client Performance Report: KPI catalogue, weeks and
// formatting for GET /reporting/weekly-warehouse-client-performance and
// GET /reporting/pipeline-runs/latest (services/reporting). Pure functions, no
// React, so they can be unit tested with node:test.

export type Warehouse = 'los_angeles' | 'zaragoza';
export type SourceEvent =
  | 'inbound_order_created'
  | 'outbound_order_created'
  | 'stock_threshold_triggered'
  | 'inventory_discrepancy_detected';
export type Coverage = 'ok' | 'no_activity' | 'capture_gap' | 'not_instrumented';

export type WeeklyEntry = {
  warehouse: Warehouse;
  client_id: string;
  inbound_units_count: number;
  outbound_orders_count: number;
  stockout_events_count: number;
  discrepancy_events_count: number;
  discrepancy_rate: number;
};
export type WeeklyPerformance = { week_start: string; entries: WeeklyEntry[] };

type RunSummary = { status: string; started_at: string; finished_at: string | null };
export type RunWeek = { week_start: string; coverage: Partial<Record<Warehouse, Partial<Record<SourceEvent, Coverage>>>> };
export type LatestRuns = {
  last_run: RunSummary;
  last_completed_run: (RunSummary & { weeks: RunWeek[] }) | null;
  latest_week_start: string | null;
  data_freshness_hours: number | null;
};

export type KpiKey = 'inbound_units_count' | 'outbound_orders_count' | 'stockout_events_count' | 'discrepancy_rate';

// Labels are the KPI names of the TrackFlow data pipelines BRIEFING ("KPIs to Measure").
export const KPIS: ReadonlyArray<{ key: KpiKey; label: string; question: string; source: SourceEvent }> = [
  {
    key: 'inbound_units_count',
    label: 'Inbound Volume',
    question: 'Units of each client’s goods received by the warehouse this week.',
    source: 'inbound_order_created',
  },
  {
    key: 'outbound_orders_count',
    label: 'Outbound Throughput',
    question: 'Orders picked and dispatched for each client this week.',
    source: 'outbound_order_created',
  },
  {
    key: 'stockout_events_count',
    label: 'Stockout Frequency',
    question: 'Times a client’s product fell below its minimum stock this week.',
    source: 'stock_threshold_triggered',
  },
  {
    key: 'discrepancy_rate',
    label: 'Discrepancy Rate',
    question: 'Inventory discrepancies found for every outbound order this week. High values point to an audit.',
    source: 'inventory_discrepancy_detected',
  },
];

export const WAREHOUSES: ReadonlyArray<{ code: Warehouse; name: string }> = [
  { code: 'los_angeles', name: 'Los Angeles' },
  { code: 'zaragoza', name: 'Zaragoza' },
];

const DAY_MS = 86_400_000;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const isoDay = (date: Date) => date.toISOString().slice(0, 10);
const parseDay = (iso: string) => new Date(`${iso}T00:00:00Z`);

/** Monday (UTC) of the week that contains `date`. */
export function mondayOf(date: Date): string {
  const day = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()));
  return isoDay(new Date(day.getTime() - ((day.getUTCDay() + 6) % 7) * DAY_MS));
}

/** The Monday `weeks` weeks after (or before, if negative) `weekStart`. */
export function shiftWeek(weekStart: string, weeks: number): string {
  return isoDay(new Date(parseDay(weekStart).getTime() + weeks * 7 * DAY_MS));
}

/** "2 – 8 Nov 2026", "28 Sep – 4 Oct 2026" or "29 Dec 2025 – 4 Jan 2026". */
export function formatWeek(weekStart: string): string {
  const first = parseDay(weekStart);
  const last = new Date(first.getTime() + 6 * DAY_MS);
  const [d1, m1, y1] = [first.getUTCDate(), MONTHS[first.getUTCMonth()], first.getUTCFullYear()];
  const [d2, m2, y2] = [last.getUTCDate(), MONTHS[last.getUTCMonth()], last.getUTCFullYear()];
  if (y1 !== y2) return `${d1} ${m1} ${y1} – ${d2} ${m2} ${y2}`;
  if (m1 !== m2) return `${d1} ${m1} – ${d2} ${m2} ${y2}`;
  return `${d1} – ${d2} ${m2} ${y2}`;
}

/** "13 Nov 2026, 04:02 UTC". */
export function formatUpdated(iso: string): string {
  const date = new Date(iso);
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}, ${date.toISOString().slice(11, 16)} UTC`;
}

/** "fashion-co" -> "Fashion Co". Client ids are brand slugs. */
export function clientName(clientId: string): string {
  return clientId
    .split(/[-_\s]+/)
    .filter(Boolean)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(' ');
}

const count = (value: number) => value.toLocaleString('en-US');

export type Cell = { text: string; note?: string; kind: 'value' | 'empty' | 'not_tracked' | 'no_data' };

const NOT_MEASURED: Partial<Record<Coverage, Cell>> = {
  not_instrumented: {
    text: 'Not tracked yet',
    note: 'TrackFlow does not record this activity yet, so there is no figure.',
    kind: 'not_tracked',
  },
  capture_gap: {
    text: 'No data received',
    note: 'Nothing arrived from this warehouse this week, so we cannot tell whether there was activity.',
    kind: 'no_data',
  },
};

/** One KPI for one client at one warehouse: the figure, or why there is none. */
export function cellFor(kpi: KpiKey, entry: WeeklyEntry | undefined, coverage: Coverage | undefined): Cell {
  if (coverage && NOT_MEASURED[coverage] && (!entry || coverage === 'not_instrumented')) return NOT_MEASURED[coverage]!;
  if (!entry) return { text: '—', note: 'No activity for this client at this warehouse this week.', kind: 'empty' };
  if (kpi !== 'discrepancy_rate') return { text: count(entry[kpi]), kind: 'value' };
  if (entry.outbound_orders_count === 0) {
    return {
      text: 'No orders',
      note: `${count(entry.discrepancy_events_count)} discrepancies but no outbound orders, so there is no rate.`,
      kind: 'empty',
    };
  }
  const percent = (entry.discrepancy_rate * 100).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return {
    text: `${percent} %`,
    note: `${count(entry.discrepancy_events_count)} discrepancies for ${count(entry.outbound_orders_count)} outbound orders.`,
    kind: 'value',
  };
}

export type KpiTable = { clients: string[]; rows: { clientId: string; name: string; cells: Record<Warehouse, Cell> }[] };

/** One KPI as a table: one row per client (alphabetical), one column per warehouse. */
export function kpiTable(entries: WeeklyEntry[], kpi: KpiKey, week?: RunWeek): KpiTable {
  const source = KPIS.find((item) => item.key === kpi)!.source;
  const clients = [...new Set(entries.map((entry) => entry.client_id))].sort((a, b) => clientName(a).localeCompare(clientName(b)));
  return {
    clients,
    rows: clients.map((clientId) => ({
      clientId,
      name: clientName(clientId),
      cells: Object.fromEntries(
        WAREHOUSES.map(({ code }) => [
          code,
          cellFor(
            kpi,
            entries.find((entry) => entry.client_id === clientId && entry.warehouse === code),
            week?.coverage[code]?.[source],
          ),
        ]),
      ) as Record<Warehouse, Cell>,
    })),
  };
}

/** Coverage of the week from the latest completed run, if that run recomputed it. */
export function coverageFor(latest: LatestRuns | null, weekStart: string): RunWeek | undefined {
  return latest?.last_completed_run?.weeks.find((week) => week.week_start === weekStart);
}

/** Events that are not tracked at any warehouse this week: shown once above the tables. */
export function untrackedSources(week: RunWeek | undefined): SourceEvent[] {
  if (!week) return [];
  return KPIS.map((kpi) => kpi.source).filter((source) =>
    WAREHOUSES.every(({ code }) => week.coverage[code]?.[source] === 'not_instrumented'),
  );
}
