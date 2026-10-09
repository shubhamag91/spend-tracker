import { useRef } from 'react';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { format, parseISO } from 'date-fns';
import { formatCompactINR, formatCurrency, formatDate } from '../../utils/formatters';
import { useImportNetWorth, useNetWorth, type NetWorthSnapshot } from '../../hooks/useNetWorth';
import LoadingSpinner from '../shared/LoadingSpinner';

const LINE = '#6366f1';

interface Point extends NetWorthSnapshot {
  ts: number;                  // the snapshot day, for a time-scaled x axis (snapshots are irregular)
  change: number | null;       // vs the snapshot before
  prevDate: string | null;
}

function signedCurrency(v: number) {
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${formatCurrency(Math.abs(v))}`;
}

// 1 Jan of each year inside the range, so the axis reads as years
function yearTicks(first: number, last: number) {
  const ticks: number[] = [];
  for (let y = new Date(first).getFullYear() + 1; y <= new Date(last).getFullYear(); y++) {
    ticks.push(new Date(y, 0, 1).getTime());
  }
  return ticks;
}

// round steps (₹50L, not ₹55L) from 0 up past the highest snapshot
function valueTicks(max: number, count = 5) {
  if (!(max > 0)) return undefined;
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let t = 0; t < max + step; t += step) ticks.push(t);
  return ticks;
}

function errorText(err: unknown) {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : "Couldn't import that file.";
}

interface TooltipProps {
  active?: boolean;
  payload?: { payload: Point }[];
}

const NetWorthTooltip = ({ active, payload }: TooltipProps) => {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  return (
    <div className="bg-white border border-slate-100 rounded-xl px-4 py-3 shadow-lg text-sm">
      <p className="text-slate-400 text-xs mb-1">{formatDate(p.date)}</p>
      <p className="font-bold text-slate-800 text-base">{formatCurrency(p.total)}</p>
      {p.change != null && p.prevDate && (
        <p className={`text-xs mt-0.5 ${p.change < 0 ? 'text-rose-700' : 'text-emerald-700'}`}>
          {signedCurrency(p.change)} since {formatDate(p.prevDate)}
        </p>
      )}
      <p className="text-slate-400 text-xs mt-1">Sheet tab: {p.sheet_tab}</p>
    </div>
  );
};

export default function NetWorthChart() {
  const { data: snapshots, isLoading } = useNetWorth();
  const importSheet = useImportNetWorth();
  const fileInput = useRef<HTMLInputElement>(null);

  const points: Point[] = (snapshots ?? []).map((s, i, all) => ({
    ...s,
    ts: parseISO(s.date).getTime(),
    change: i > 0 ? s.total - all[i - 1].total : null,
    prevDate: i > 0 ? all[i - 1].date : null,
  }));
  const latest = points.at(-1);
  const ticks = points.length > 1 ? yearTicks(points[0].ts, points[points.length - 1].ts) : [];
  const byYear = ticks.length >= 2;
  const yTicks = valueTicks(Math.max(0, ...points.map((p) => p.total)));

  function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (file) importSheet.mutate(file);
    e.target.value = '';   // choosing the same file again should re-import it
  }

  const importButton = (
    <button
      onClick={() => fileInput.current?.click()}
      disabled={importSheet.isPending}
      className="px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-200 text-slate-500 hover:text-slate-700 hover:bg-slate-50 disabled:opacity-50"
    >
      {importSheet.isPending ? 'Importing…' : points.length ? 'Update from sheet' : 'Import sheet'}
    </button>
  );

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-5">
      <input ref={fileInput} type="file" accept=".xlsx" className="hidden" onChange={onFile} />
      <div className="flex items-start justify-between gap-3 flex-wrap mb-3">
        <div>
          <h2 className="font-semibold text-slate-800">Net worth</h2>
          {latest ? (
            <>
              <p className="mt-1 flex items-baseline gap-x-3 gap-y-0.5 flex-wrap">
                <span className="text-2xl font-bold text-slate-800">{formatCurrency(latest.total)}</span>
                {latest.change != null && latest.prevDate && (
                  <span className={`text-sm ${latest.change < 0 ? 'text-rose-700' : 'text-emerald-700'}`}>
                    {signedCurrency(latest.change)} since {formatDate(latest.prevDate)}
                  </span>
                )}
              </p>
              <p className="text-xs text-slate-400 mt-0.5">
                On {formatDate(latest.date)} · the Total row of each tab in your net worth sheet ({points.length} snapshots)
              </p>
            </>
          ) : (
            <p className="text-xs text-slate-400 mt-0.5">The Total row of each dated tab in your net worth sheet.</p>
          )}
        </div>
        {importButton}
      </div>

      {importSheet.isError && <p className="text-xs text-rose-700 mb-2">{errorText(importSheet.error)}</p>}
      {importSheet.isSuccess && (
        <p className="text-xs text-slate-400 mb-2">
          Imported {importSheet.data.imported} snapshots, {formatDate(importSheet.data.first_date)} to {formatDate(importSheet.data.last_date)}.
          {importSheet.data.skipped.length > 0 && ` Skipped tabs: ${importSheet.data.skipped.join(', ')}.`}
        </p>
      )}

      {isLoading ? (
        <div className="flex items-center justify-center h-48"><LoadingSpinner size="lg" /></div>
      ) : points.length === 0 ? (
        <div className="h-48 flex flex-col items-center justify-center gap-1 text-center text-slate-400 text-sm">
          <span>No net worth snapshots yet.</span>
          <span className="text-xs">In Google Sheets choose File → Download → Microsoft Excel, then import the .xlsx here.</span>
        </div>
      ) : (
        <ResponsiveContainer width="100%" height={260}>
          <AreaChart data={points} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="netWorthGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor={LINE} stopOpacity={0.2} />
                <stop offset="95%" stopColor={LINE} stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e2940" vertical={false} />
            <XAxis
              dataKey="ts"
              type="number"
              scale="time"
              domain={['dataMin', 'dataMax']}
              ticks={byYear ? ticks : undefined}
              tickFormatter={(ts: number) => format(ts, byYear ? 'yyyy' : 'MMM yy')}
              tick={{ fontSize: 11, fill: '#94a3b8' }}
              axisLine={false}
              tickLine={false}
            />
            <YAxis
              ticks={yTicks}
              domain={yTicks ? [0, yTicks[yTicks.length - 1]] : [0, 'auto']}
              tickFormatter={formatCompactINR}
              tick={{ fontSize: 11, fill: '#94a3b8' }}
              axisLine={false}
              tickLine={false}
              width={56}
            />
            <Tooltip content={<NetWorthTooltip />} cursor={{ stroke: '#3a4a68' }} />
            {/* straight segments: the sheet has nothing between snapshots, so don't imply a curve */}
            <Area
              type="linear"
              dataKey="total"
              stroke={LINE}
              strokeWidth={2}
              fill="url(#netWorthGradient)"
              dot={false}
              activeDot={{ r: 5, fill: LINE, strokeWidth: 2, stroke: '#161f30' }}
            />
          </AreaChart>
        </ResponsiveContainer>
      )}
    </div>
  );
}
