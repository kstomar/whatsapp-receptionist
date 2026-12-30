"use client";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { dayOnly } from "@/lib/format";

type Row = { day: string } & Record<string, number | string>;
type Series = { key: string; label: string };
const COLORS = ["var(--series-1)", "var(--series-2)"];
const tick = { fill: "var(--muted)", fontSize: 12 };

/** Daily values: one series as bars, two as lines with a legend. Always with a table for screen readers and exact values. */
export function DailyChart({ rows, series, format = String }: { rows: Row[]; series: Series[]; format?: (value: number) => string }) {
  const tooltip = (
    <Tooltip cursor={{ stroke: "var(--axis)", fill: "var(--sunken)" }} labelFormatter={(day) => dayOnly(String(day))}
      formatter={(value, name) => [format(Number(value)), String(name)]} itemStyle={{ color: "var(--ink)" }}
      contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 6, color: "var(--ink)" }} />
  );
  const axes = [
    <CartesianGrid key="grid" vertical={false} stroke="var(--grid)" />,
    <XAxis key="x" dataKey="day" tickFormatter={dayOnly} tick={tick} tickLine={false} stroke="var(--axis)" minTickGap={28} />,
    <YAxis key="y" tick={tick} tickLine={false} axisLine={false} width={48} allowDecimals={format !== String} tickFormatter={(v) => format(Number(v))} />,
  ];
  return (
    <figure>
      {series.length > 1 && (
        <figcaption className="mb-2 flex gap-4 text-xs text-muted">
          {series.map((s, i) => <span key={s.key} className="flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: COLORS[i] }} />{s.label}</span>)}
        </figcaption>
      )}
      <div className="h-52" aria-hidden>
        <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 400, height: 208 }}>
          {series.length > 1 ? (
            <LineChart data={rows}>{axes}{tooltip}{series.map((s, i) => <Line key={s.key} dataKey={s.key} name={s.label} stroke={COLORS[i]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />)}</LineChart>
          ) : (
            <BarChart data={rows}>{axes}{tooltip}<Bar dataKey={series[0].key} name={series[0].label} fill={COLORS[0]} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} /></BarChart>
          )}
        </ResponsiveContainer>
      </div>
      <details className="mt-2 text-xs">
        <summary className="text-muted">Show as table</summary>
        <div className="mt-2 max-h-48 overflow-auto">
          <table className="w-full text-left">
            <thead><tr><th>Day</th>{series.map((s) => <th key={s.key}>{s.label}</th>)}</tr></thead>
            <tbody>{rows.map((r) => <tr key={r.day}><td>{dayOnly(r.day)}</td>{series.map((s) => <td key={s.key}>{format(Number(r[s.key]))}</td>)}</tr>)}</tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

/** Ranked counts with the value beside every bar. */
export function RankedBars({ rows, name = (v) => v }: { rows: { name: string; count: number }[]; name?: (value: string) => string }) {
  if (!rows.length) return <p className="text-muted">No data in this period.</p>;
  const most = Math.max(...rows.map((r) => r.count));
  return (
    <ul className="space-y-2">
      {rows.slice(0, 10).map((r) => (
        <li key={r.name} className="grid grid-cols-[minmax(0,9rem)_1fr_2.5rem] items-center gap-3">
          <span className="truncate" title={name(r.name)}>{name(r.name)}</span>
          <span className="h-3 rounded-r" style={{ width: `${(100 * r.count) / most}%`, background: COLORS[0] }} />
          <span className="text-right tabular-nums">{r.count}</span>
        </li>
      ))}
    </ul>
  );
}
