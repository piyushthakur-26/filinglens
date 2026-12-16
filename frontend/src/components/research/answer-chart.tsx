"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatAxis, formatValue } from "@/lib/format";
import type { ChartSpec } from "@/lib/types";

const COLORS = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)"];

const UNIT_LABELS: Record<string, string> = { "%": "per cent", x: "times" };

function unitOf(spec: ChartSpec): string {
  return spec.unit;
}

/** Line chart for a multi-year trend of one company, grouped bars for comparisons. */
export function AnswerChart({ spec }: { spec: ChartSpec }) {
  const data = spec.x.map((label, i) => {
    const row: Record<string, string | number | null> = { label };
    for (const s of spec.series) row[s.name] = s.values[i] ?? null;
    return row;
  });
  const unit = unitOf(spec);
  const axis = { stroke: "var(--muted-foreground)", fontSize: 12, tickLine: false, axisLine: false } as const;
  const tooltip = (
    <Tooltip
      cursor={{ fill: "var(--muted)", opacity: 0.5 }}
      contentStyle={{
        background: "var(--popover)",
        border: "1px solid var(--border)",
        borderRadius: 10,
        fontSize: 12,
        color: "var(--popover-foreground)",
      }}
      formatter={(value) => formatValue(Number(value), unit)}
    />
  );
  const summary = spec.series
    .map((s) => `${s.name}: ${s.values.map((v, i) => `${spec.x[i]} ${formatValue(v, unit)}`).join(", ")}`)
    .join("; ");
  return (
    <figure className="bg-background/40 rounded-xl border p-4">
      <figcaption className="mb-3 flex items-baseline justify-between gap-2 text-sm">
        <span className="font-medium">{spec.title}</span>
        <span className="text-muted-foreground text-xs">{UNIT_LABELS[unit] ?? unit}</span>
      </figcaption>
      <div className="h-56 w-full" role="img" aria-label={`${spec.title}. ${summary}`}>
        <ResponsiveContainer width="100%" height="100%">
          {spec.type === "line" ? (
            <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="label" {...axis} />
              <YAxis
                {...axis}
                tickFormatter={(v: number) => formatAxis(v, unit)}
                width={56}
                domain={["auto", "auto"]}
              />
              {tooltip}
              {spec.series.map((s, i) => (
                <Line
                  key={s.name}
                  dataKey={s.name}
                  type="monotone"
                  stroke={COLORS[i % COLORS.length]}
                  strokeWidth={2.5}
                  dot={{ r: 4, strokeWidth: 0, fill: COLORS[i % COLORS.length] }}
                  isAnimationActive={false}
                />
              ))}
              {spec.series.length > 1 ? <Legend wrapperStyle={{ fontSize: 12 }} /> : null}
            </LineChart>
          ) : (
            <BarChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="label" {...axis} />
              <YAxis {...axis} tickFormatter={(v: number) => formatAxis(v, unit)} width={56} />
              {tooltip}
              {spec.series.map((s, i) => (
                <Bar
                  key={s.name}
                  dataKey={s.name}
                  fill={COLORS[i % COLORS.length]}
                  radius={[6, 6, 0, 0]}
                  maxBarSize={56}
                  isAnimationActive={false}
                />
              ))}
              <Legend wrapperStyle={{ fontSize: 12 }} />
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
