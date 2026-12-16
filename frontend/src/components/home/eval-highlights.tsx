"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { pct } from "@/lib/format";
import type { EvalRun, EvalsLatest } from "@/lib/types";

export function pickHeadlineRun(latest: EvalsLatest): [string, EvalRun] | null {
  const runs = latest.runs ?? {};
  for (const key of ["india/agent_full", "financebench/agent_full", "smoke/agent_full"]) {
    if (runs[key]) return [key, runs[key]];
  }
  return null;
}

export function EvalHighlights() {
  const [latest, setLatest] = useState<EvalsLatest | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    api
      .evals()
      .then(setLatest)
      .catch(() => setFailed(true));
  }, []);
  const picked = latest ? pickHeadlineRun(latest) : null;
  if (failed || (latest && !picked)) {
    return (
      <p className="text-muted-foreground text-sm">
        Eval results load from the API.{" "}
        <Link href="/evals" className="text-primary underline-offset-4 hover:underline">
          See the evals page
        </Link>
        .
      </p>
    );
  }
  const s = picked?.[1].summary;
  const stats = s
    ? [
        { label: "Answer accuracy", value: pct(s.accuracy, 0) },
        { label: "Numbers within ±1%", value: pct(s.numeric_accuracy, 0) },
        { label: "Confidently wrong", value: pct(s.confidently_wrong, 0) },
        { label: "Citation precision", value: pct(s.citation_precision, 0) },
      ]
    : null;
  return (
    <div>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats
          ? stats.map((st) => (
              <div key={st.label} className="bg-card rounded-xl border p-4">
                <dt className="text-muted-foreground text-xs">{st.label}</dt>
                <dd className="num mt-1 text-2xl font-semibold tracking-tight">{st.value}</dd>
              </div>
            ))
          : Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[78px] rounded-xl" />)}
      </dl>
      {picked ? (
        <p className="text-muted-foreground mt-3 text-xs">
          Suite <span className="num">{picked[0]}</span> · {picked[1].summary.n} questions ·{" "}
          {picked[1].meta.date} ·{" "}
          {picked[0].startsWith("smoke")
            ? "fixture reports with an offline model (pipeline check)"
            : picked[1].meta.llm}
          .{" "}
          <Link href="/evals" className="text-primary underline-offset-4 hover:underline">
            Full results & ablation →
          </Link>
        </p>
      ) : null}
    </div>
  );
}
