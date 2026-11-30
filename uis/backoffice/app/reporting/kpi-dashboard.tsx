'use client';

import { useEffect, useState } from 'react';
import {
  type Cell,
  type LatestRuns,
  type WeeklyPerformance,
  KPIS,
  WAREHOUSES,
  coverageFor,
  formatUpdated,
  formatWeek,
  kpiTable,
  mondayOf,
  shiftWeek,
  untrackedSources,
} from '../../src/services/reporting';

const STALE_AFTER_HOURS = 8 * 24; // weekly run on Mondays at 04:00 UTC, plus a day of margin

type State =
  | { status: 'loading' }
  | { status: 'error'; detail: string }
  | { status: 'missing'; weekStart: string | null; latest: LatestRuns | null }
  | { status: 'ready'; report: WeeklyPerformance; latest: LatestRuns | null };

class NotFound extends Error {}

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (response.status === 404) throw new NotFound();
  if (!response.ok) throw new Error(`The API answered ${response.status}`);
  return (await response.json()) as T;
}

function Value({ cell }: { cell: Cell }) {
  return (
    <td className={`wr-num wr-cell--${cell.kind}`} title={cell.note}>
      {cell.text}
    </td>
  );
}

function Freshness({ latest }: { latest: LatestRuns | null }) {
  const finished = latest?.last_completed_run?.finished_at;
  if (!finished) return null;
  const stale = (latest.data_freshness_hours ?? 0) > STALE_AFTER_HOURS;
  const failed = latest.last_run.status === 'failed';
  return (
    <p className={`wr-updated${stale || failed ? ' wr-updated--warn' : ''}`}>
      Figures updated {formatUpdated(finished)}.
      {failed && ' The latest update failed, so these are the figures from the previous one.'}
      {!failed && stale && ' The weekly update has not run for more than a week; figures may be out of date.'}
    </p>
  );
}

function weekFromUrl(): string | null {
  const value = new URLSearchParams(window.location.search).get('week');
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
}

export default function KpiDashboard() {
  const [state, setState] = useState<State>({ status: 'loading' });
  const [week, setWeek] = useState<string | null | undefined>(undefined);
  const [currentWeek] = useState(() => mondayOf(new Date()));

  useEffect(() => setWeek(weekFromUrl()), []);

  useEffect(() => {
    if (week === undefined) return;
    let cancelled = false;
    const query = week ? `?week_start=${week}` : '';
    const latest = getJson<LatestRuns>('/api/reporting/pipeline-runs/latest').catch(() => null);
    getJson<WeeklyPerformance>(`/api/reporting/weekly-warehouse-client-performance${query}`)
      .then(async (report) => !cancelled && setState({ status: 'ready', report, latest: await latest }))
      .catch(async (error: Error) => {
        if (cancelled) return;
        if (error instanceof NotFound) setState({ status: 'missing', weekStart: week, latest: await latest });
        else setState({ status: 'error', detail: error.message });
      });
    return () => {
      cancelled = true;
    };
  }, [week]);

  const go = (target: string) => {
    window.history.replaceState(null, '', `?week=${target}`);
    setState({ status: 'loading' });
    setWeek(target);
  };

  const shown = state.status === 'ready' ? state.report.week_start : state.status === 'missing' ? state.weekStart : null;
  const latest = state.status === 'ready' || state.status === 'missing' ? state.latest : null;
  const runWeek = shown ? coverageFor(latest, shown) : undefined;
  const untracked = untrackedSources(runWeek);

  return (
    <main className="wr-page">
      <header className="wr-header">
        <a className="wr-back" href="/">← Operations Backoffice</a>
        <h1>Weekly Warehouse &amp; Client Performance Report</h1>
        <p>
          How each warehouse is performing for each client: goods received, orders dispatched, stockouts and inventory
          accuracy. Weeks run Monday to Sunday (UTC).
        </p>
        {shown && (
          <nav className="wr-weeknav" aria-label="Choose week">
            <button type="button" onClick={() => go(shiftWeek(shown, -1))}>← Previous week</button>
            <strong>
              Week of {formatWeek(shown)}
              {shown === currentWeek && <span className="wr-muted"> · in progress</span>}
            </strong>
            {shown < currentWeek && <button type="button" onClick={() => go(shiftWeek(shown, 1))}>Next week →</button>}
          </nav>
        )}
        <Freshness latest={latest} />
      </header>

      {state.status === 'loading' && <p className="wr-status">Loading the weekly report…</p>}
      {state.status === 'error' && (
        <p className="wr-status wr-status--error" title={state.detail}>
          The weekly report is not available right now. Please try again in a few minutes.
        </p>
      )}
      {state.status === 'missing' && (
        <p className="wr-status">
          {state.weekStart ? 'This week has not been calculated yet.' : 'No week has been calculated yet.'}
        </p>
      )}

      {state.status === 'ready' && (
        <>
          {untracked.length === KPIS.length && (
            <p className="wr-status">
              TrackFlow does not record warehouse orders, stock alerts or inventory counts yet, so this week has no
              figures.
            </p>
          )}
          {state.report.entries.length === 0 && untracked.length < KPIS.length && (
            <p className="wr-status">There was no warehouse activity for any client this week.</p>
          )}
          {state.report.entries.length > 0 && (
            <div className="wr-grid">
              {KPIS.map(({ key, label, question }) => {
                const table = kpiTable(state.report.entries, key, runWeek);
                return (
                  <section className="wr-card" key={key} aria-labelledby={`wr-${key}`}>
                    <h2 id={`wr-${key}`}>{label}</h2>
                    <p className="wr-question">{question}</p>
                    <table>
                      <thead>
                        <tr>
                          <th>Client</th>
                          {WAREHOUSES.map(({ code, name }) => (
                            <th key={code} className="wr-num">{name}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {table.rows.map((row) => (
                          <tr key={row.clientId}>
                            <td>{row.name}</td>
                            {WAREHOUSES.map(({ code }) => (
                              <Value key={code} cell={row.cells[code]} />
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </section>
                );
              })}
            </div>
          )}
          <section className="wr-legend" aria-label="How to read this page">
            <p>Each figure belongs to one client at one warehouse; clients are never added together.</p>
            <p>
              <b>Discrepancy Rate</b> divides the inventory discrepancies found during the week by the outbound orders of
              the same week; <b>No orders</b> means there were no outbound orders to compare with.
            </p>
            <p><b>—</b>: no activity for that client at that warehouse. <b>Not tracked yet</b>: TrackFlow does not record
              this activity yet. <b>No data received</b>: nothing arrived from the warehouse that week.</p>
            <p>The report is recalculated every Monday at 04:00 UTC; hover over a figure for details.</p>
          </section>
        </>
      )}
    </main>
  );
}
