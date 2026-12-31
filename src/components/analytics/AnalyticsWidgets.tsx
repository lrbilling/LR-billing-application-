import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatINR } from '../../utils/currency';
import type { AdminAnalyticsResponse, AnalyticsWidgetId } from '../../services/analyticsApi';

export type AnalyticsCategory = 'revenue' | 'occupancy' | 'guests' | 'expenses';

export interface AnalyticsWidgetMeta {
  id: AnalyticsWidgetId;
  title: string;
  description: string;
  category: AnalyticsCategory;
}

export const ANALYTICS_CATEGORIES: Array<{ id: 'all' | AnalyticsCategory; label: string }> = [
  { id: 'all', label: 'All (16)' },
  { id: 'revenue', label: 'Revenue & Profit' },
  { id: 'occupancy', label: 'Occupancy & Rooms' },
  { id: 'guests', label: 'Guests & Bookings' },
  { id: 'expenses', label: 'Expenses & Payments' },
];

export const ANALYTICS_WIDGET_CATALOG: AnalyticsWidgetMeta[] = [
  {
    id: 'revenue_vs_expense',
    title: 'Revenue vs Expense Trend',
    description: 'Monthly billing revenue compared against expenses.',
    category: 'revenue',
  },
  {
    id: 'cumulative_profit',
    title: 'Cumulative Profit',
    description: 'Running net profit across the selected date range.',
    category: 'revenue',
  },
  {
    id: 'room_revenue',
    title: 'Room Revenue',
    description: 'Revenue generated per room number.',
    category: 'revenue',
  },
  {
    id: 'occupancy_trend',
    title: 'Occupancy Trend (%)',
    description: 'Monthly percentage of total room-nights sold.',
    category: 'occupancy',
  },
  {
    id: 'room_status',
    title: 'Room Status (Live)',
    description: 'Current Occupied, Free, and Maintenance snapshot.',
    category: 'occupancy',
  },
  {
    id: 'room_performance',
    title: 'Room Performance',
    description: 'Nights sold, occupancy %, revenue & ADR per room.',
    category: 'occupancy',
  },
  {
    id: 'weekly_occupancy_heatmap',
    title: 'Weekly Occupancy Heatmap',
    description: 'Busiest days of the week (Mon–Sun occupancy %).',
    category: 'occupancy',
  },
  {
    id: 'source_occupancy_trend',
    title: 'Source & Occupancy Trend',
    description: 'Monthly room-nights stacked by booking source.',
    category: 'occupancy',
  },
  {
    id: 'booking_sources',
    title: 'Booking Source Analytics',
    description: 'Where most guests book from (Walk-in, Phone, OTAs).',
    category: 'guests',
  },
  {
    id: 'booking_trend',
    title: 'Booking Trend',
    description: 'Monthly Walk-in vs Reservation booking volume.',
    category: 'guests',
  },
  {
    id: 'new_vs_returning',
    title: 'New vs Returning Customers',
    description: 'Split of first-time guests vs repeat visitors.',
    category: 'guests',
  },
  {
    id: 'customer_growth',
    title: 'Customer Growth Trend',
    description: 'Monthly new guests and cumulative customer base.',
    category: 'guests',
  },
  {
    id: 'stay_length_dist',
    title: 'Stay Length Distribution',
    description: 'How many nights guests typically stay.',
    category: 'guests',
  },
  {
    id: 'booking_outcomes',
    title: 'Cancellation & No-Show Rate',
    description: 'Active/completed stays vs cancelled & no-shows.',
    category: 'guests',
  },
  {
    id: 'payment_modes',
    title: 'Payment Mode Usage',
    description: 'Most-used advance payment methods (Cash, UPI, Card).',
    category: 'expenses',
  },
  {
    id: 'expense_categories',
    title: 'Expense Breakdown by Category',
    description: 'Spending by category (placeholder shown if none recorded).',
    category: 'expenses',
  },
];

export const WIDGET_BY_ID: Record<AnalyticsWidgetId, AnalyticsWidgetMeta> = Object.fromEntries(
  ANALYTICS_WIDGET_CATALOG.map((w) => [w.id, w]),
) as Record<AnalyticsWidgetId, AnalyticsWidgetMeta>;

const PALETTE = ['#0f766e', '#2563eb', '#d97706', '#7c3aed', '#e11d48', '#059669', '#64748b'];

function EmptyChart({ message = 'No data in this date range.' }: { message?: string }) {
  return (
    <div className="flex h-full min-h-48 items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50/50 px-4 text-center text-xs text-slate-400">
      {message}
    </div>
  );
}

function heatColor(pct: number): string {
  if (pct >= 80) return 'bg-teal-700 text-white';
  if (pct >= 60) return 'bg-teal-600 text-white';
  if (pct >= 40) return 'bg-teal-400 text-slate-900';
  if (pct >= 20) return 'bg-teal-200 text-slate-900';
  if (pct > 0) return 'bg-teal-100 text-slate-800';
  return 'bg-slate-100 text-slate-500';
}

export function AnalyticsWidgetChart({
  id,
  data,
  compact = false,
}: {
  id: AnalyticsWidgetId;
  data: AdminAnalyticsResponse;
  compact?: boolean;
}) {
  const heightClass = compact ? 'h-56' : 'h-64';

  switch (id) {
    case 'revenue_vs_expense':
      if (!data.revenueVsExpense.length) return <EmptyChart />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.revenueVsExpense}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="month" tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip formatter={(val) => formatINR(Number(val ?? 0), true)} />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="revenue" name="Revenue" fill="#0f766e" radius={[5, 5, 0, 0]} />
              <Bar dataKey="expense" name="Expense" fill="#e11d48" radius={[5, 5, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      );

    case 'cumulative_profit':
      if (!data.cumulativeProfit.length) return <EmptyChart />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data.cumulativeProfit}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="month" tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip formatter={(val) => formatINR(Number(val ?? 0), true)} />
              <Area
                type="monotone"
                dataKey="cumulativeProfit"
                name="Cumulative Profit"
                stroke="#0f766e"
                fill="#ccfbf1"
                strokeWidth={2}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      );

    case 'occupancy_trend':
      if (!data.occupancyTrend.length) return <EmptyChart />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data.occupancyTrend}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="month" tick={{ fontSize: 11 }} />
              <YAxis unit="%" domain={[0, 100]} tick={{ fontSize: 11 }} />
              <Tooltip formatter={(val) => `${Number(val ?? 0)}%`} />
              <Area
                type="monotone"
                dataKey="occupancyPct"
                name="Occupancy"
                stroke="#2563eb"
                fill="#dbeafe"
                strokeWidth={2}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      );

    case 'booking_sources':
      if (!data.bookingSources.length) return <EmptyChart message="No bookings in this range." />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={data.bookingSources}
                dataKey="bookings"
                nameKey="source"
                cx="50%"
                cy="48%"
                innerRadius={compact ? 42 : 52}
                outerRadius={compact ? 70 : 84}
                paddingAngle={2}
              >
                {data.bookingSources.map((entry, idx) => (
                  <Cell key={entry.source} fill={PALETTE[idx % PALETTE.length]} />
                ))}
              </Pie>
              <Tooltip
                formatter={(val, name, props) => {
                  const rev = (props?.payload as { revenue?: number })?.revenue ?? 0;
                  return [`${val} bookings (${formatINR(rev)})`, String(name)];
                }}
              />
              <Legend wrapperStyle={{ fontSize: 11 }} />
            </PieChart>
          </ResponsiveContainer>
        </div>
      );

    case 'new_vs_returning': {
      const total = data.newVsReturning.reduce((s, x) => s + x.guests, 0);
      if (total === 0) return <EmptyChart message="No guest stays in this range." />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={data.newVsReturning}
                dataKey="guests"
                nameKey="segment"
                cx="50%"
                cy="48%"
                innerRadius={compact ? 42 : 52}
                outerRadius={compact ? 70 : 84}
                paddingAngle={3}
              >
                <Cell fill="#2563eb" />
                <Cell fill="#0f766e" />
              </Pie>
              <Tooltip
                formatter={(val, name, props) => {
                  const rev = (props?.payload as { revenue?: number })?.revenue ?? 0;
                  return [`${val} guests (${formatINR(rev)})`, String(name)];
                }}
              />
              <Legend wrapperStyle={{ fontSize: 11 }} />
            </PieChart>
          </ResponsiveContainer>
        </div>
      );
    }

    case 'customer_growth':
      if (!data.customerGrowth.length) return <EmptyChart />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data.customerGrowth}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="month" tick={{ fontSize: 11 }} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="newGuests" name="New Guests" fill="#7c3aed" radius={[4, 4, 0, 0]} />
              <Line
                type="monotone"
                dataKey="totalGuests"
                name="Total Customers"
                stroke="#0f766e"
                strokeWidth={2}
                dot={{ r: 3 }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      );

    case 'booking_trend':
      if (!data.bookingTrend.length) return <EmptyChart />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data.bookingTrend}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="month" tick={{ fontSize: 11 }} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Line type="monotone" dataKey="walkIns" name="Walk-ins" stroke="#0f766e" strokeWidth={2} />
              <Line type="monotone" dataKey="reservations" name="Reservations" stroke="#d97706" strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      );

    case 'payment_modes':
      if (!data.paymentModes.length) return <EmptyChart message="No advance payments recorded in this range." />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.paymentModes} layout="vertical">
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis type="number" tick={{ fontSize: 11 }} />
              <YAxis type="category" dataKey="mode" width={90} tick={{ fontSize: 11 }} />
              <Tooltip formatter={(val) => formatINR(Number(val ?? 0), true)} />
              <Bar dataKey="amount" name="Amount" fill="#0f766e" radius={[0, 6, 6, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      );

    case 'room_revenue':
      if (!data.roomRevenue.length) return <EmptyChart />;
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.roomRevenue.slice(0, compact ? 8 : 16)}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="roomNumber" tick={{ fontSize: 10 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip formatter={(val) => formatINR(Number(val ?? 0), true)} />
              <Bar dataKey="revenue" name="Revenue" fill="#2563eb" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      );

    case 'room_status': {
      const rs = data.roomStatus;
      return (
        <div className={`${heightClass} flex flex-col justify-between gap-3`}>
          <div className="grid grid-cols-3 gap-2 text-center">
            <div className="rounded-lg bg-rose-50 p-2.5 ring-1 ring-rose-200/70">
              <p className="text-[11px] font-medium text-rose-700">Occupied</p>
              <p className="text-xl font-bold tabular-nums text-rose-800">{rs.occupied}</p>
            </div>
            <div className="rounded-lg bg-emerald-50 p-2.5 ring-1 ring-emerald-200/70">
              <p className="text-[11px] font-medium text-emerald-700">Free</p>
              <p className="text-xl font-bold tabular-nums text-emerald-800">{rs.free}</p>
            </div>
            <div className="rounded-lg bg-amber-50 p-2.5 ring-1 ring-amber-200/70">
              <p className="text-[11px] font-medium text-amber-700">Maintenance</p>
              <p className="text-xl font-bold tabular-nums text-amber-800">{rs.maintenance}</p>
            </div>
          </div>
          <div className="min-h-0 flex-1">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={rs.byType}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="roomType" tick={{ fontSize: 11 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="occupied" name="Occupied" stackId="a" fill="#e11d48" />
                <Bar dataKey="free" name="Free" stackId="a" fill="#059669" />
                <Bar dataKey="maintenance" name="Maint." stackId="a" fill="#d97706" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      );
    }

    case 'room_performance':
      if (!data.roomPerformance.length) return <EmptyChart />;
      return (
        <div className={`${heightClass} overflow-y-auto rounded-lg border border-slate-200`}>
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-50 text-[11px] font-semibold text-slate-500 uppercase">
              <tr>
                <th className="px-3 py-2">Room</th>
                <th className="px-2 py-2">Type</th>
                <th className="px-2 py-2 text-right">Nights</th>
                <th className="px-2 py-2 text-right">Occ %</th>
                <th className="px-3 py-2 text-right">Revenue</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.roomPerformance.map((r) => (
                <tr key={r.roomNumber} className="hover:bg-slate-50/70">
                  <td className="px-3 py-1.5 font-semibold text-slate-900">{r.roomNumber}</td>
                  <td className="px-2 py-1.5 text-slate-600">{r.roomType}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{r.nightsSold}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{r.occupancyPct}%</td>
                  <td className="px-3 py-1.5 text-right font-medium tabular-nums text-teal-800">
                    {formatINR(r.revenue)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );

    case 'weekly_occupancy_heatmap':
      return (
        <div className={`${heightClass} flex flex-col justify-center gap-3`}>
          <div className="grid grid-cols-7 gap-2">
            {data.weeklyOccupancyHeatmap.map((cell) => (
              <div
                key={cell.day}
                title={`${cell.day}: ${cell.roomNightsSold}/${cell.capacity} room-nights (${cell.occupancyPct}%)`}
                className={`flex flex-col items-center justify-center rounded-xl py-4 text-center transition ${heatColor(cell.occupancyPct)}`}
              >
                <span className="text-[11px] font-semibold uppercase">{cell.day}</span>
                <span className="mt-1 text-base font-bold tabular-nums">{cell.occupancyPct}%</span>
                <span className="mt-0.5 text-[10px] opacity-80 tabular-nums">{cell.roomNightsSold}n</span>
              </div>
            ))}
          </div>
          <p className="text-center text-[11px] text-slate-500">
            Darker tiles indicate higher average occupancy across the selected date range.
          </p>
        </div>
      );

    case 'source_occupancy_trend':
      if (!data.sourceOccupancyTrend.length || !data.sourceOccupancyKeys.length) {
        return <EmptyChart message="No occupied room-nights in this range." />;
      }
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.sourceOccupancyTrend}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="month" tick={{ fontSize: 11 }} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              {data.sourceOccupancyKeys.map((key, idx) => (
                <Bar
                  key={key}
                  dataKey={key}
                  name={key}
                  stackId="src"
                  fill={PALETTE[idx % PALETTE.length]}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      );

    case 'expense_categories':
      if (!data.expenseCategories.length) {
        return (
          <EmptyChart message="Placeholder — Expense breakdown by category will populate automatically as you record expenses." />
        );
      }
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.expenseCategories.slice(0, 8)} layout="vertical">
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis type="number" tick={{ fontSize: 11 }} />
              <YAxis type="category" dataKey="category" width={115} tick={{ fontSize: 10 }} />
              <Tooltip formatter={(val) => formatINR(Number(val ?? 0), true)} />
              <Bar dataKey="amount" name="Spent" fill="#d97706" radius={[0, 6, 6, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      );

    case 'stay_length_dist':
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.stayLengthDist}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="bucket" tick={{ fontSize: 11 }} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
              <Tooltip />
              <Bar dataKey="bookings" name="Bookings" fill="#7c3aed" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      );

    case 'booking_outcomes': {
      const total = data.bookingOutcomes.reduce((s, x) => s + x.count, 0);
      if (total === 0) return <EmptyChart message="No bookings in this range." />;
      const colors = ['#059669', '#e11d48', '#64748b'];
      return (
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={data.bookingOutcomes}
                dataKey="count"
                nameKey="outcome"
                cx="50%"
                cy="48%"
                innerRadius={compact ? 42 : 52}
                outerRadius={compact ? 70 : 84}
                paddingAngle={2}
              >
                {data.bookingOutcomes.map((entry, idx) => (
                  <Cell key={entry.outcome} fill={colors[idx % colors.length]} />
                ))}
              </Pie>
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
            </PieChart>
          </ResponsiveContainer>
        </div>
      );
    }
  }
}
