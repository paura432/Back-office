import type { Metadata } from 'next';
import KpiDashboard from './kpi-dashboard';
import './reporting.css';

export const metadata: Metadata = {
  title: 'Weekly Warehouse & Client Performance — TrackFlow',
  description: 'Weekly report per warehouse and client: inbound volume, outbound throughput, stockout frequency and discrepancy rate.',
};

export default function ReportingPage() {
  return <KpiDashboard />;
}
