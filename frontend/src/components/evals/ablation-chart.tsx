"use client";

import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { EvalSummary } from "@/lib/types";

const SHORT: Record<string, string> = {
  naive_rag: "Naive RAG",
  hybrid: "+ Hybrid",
  hybrid_rerank: "+ Rerank",
  agent_loop: "+ Agent",
  agent_sql: "+ SQL tool",
  agent_full: "+ Verifier",
};

export function AblationChart({ rows }: { rows: { config: string; label: string; summary: EvalSummary }[] }) {
  const data = rows.map((r) => ({
    name: SHORT[r.config] ?? r.config,
    Accuracy: Math.round((r.summary.accuracy ?? 0) * 1000) / 10,
    "Confidently wrong": Math.round((r.summary.confidently_wrong ?? 0) * 1000) / 10,
  }));
  const summary = data
    .map((d) => `${d.name}: accuracy ${d.Accuracy}%, confidently wrong ${d["Confidently wrong"]}%`)
    .join("; ");
  return (
    <div className="h-72 w-full" role="img" aria-label={`Ablation chart. ${summary}`}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }} barGap={4}>
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis
            dataKey="name"
            stroke="var(--muted-foreground)"
            fontSize={12}
            tickLine={false}
            axisLine={false}
          />
          <YAxis
            stroke="var(--muted-foreground)"
            fontSize={12}
            tickLine={false}
            axisLine={false}
            unit="%"
            domain={[0, 100]}
          />
          <Tooltip
            cursor={{ fill: "var(--muted)", opacity: 0.5 }}
            contentStyle={{
              background: "var(--popover)",
              border: "1px solid var(--border)",
              borderRadius: 10,
              fontSize: 12,
            }}
            formatter={(v) => `${v}%`}
          />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Bar
            dataKey="Accuracy"
            fill="var(--chart-1)"
            radius={[5, 5, 0, 0]}
            maxBarSize={36}
            isAnimationActive={false}
          />
          <Bar
            dataKey="Confidently wrong"
            fill="var(--danger)"
            radius={[5, 5, 0, 0]}
            maxBarSize={36}
            isAnimationActive={false}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
