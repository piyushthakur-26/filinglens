"use client";

import { ExternalLink, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { AblationChart } from "@/components/evals/ablation-chart";
import { pickHeadlineRun } from "@/components/home/eval-highlights";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { GITHUB_URL } from "@/lib/config";
import { pct, seconds, usd } from "@/lib/format";
import type { EvalSummary, EvalsLatest } from "@/lib/types";

const COLUMNS: { metric: keyof EvalSummary; label: string; fmt: (s: EvalSummary) => string }[] = [
  { metric: "accuracy", label: "Accuracy", fmt: (s) => pct(s.accuracy) },
  { metric: "numeric_accuracy", label: "Numeric ±1%", fmt: (s) => pct(s.numeric_accuracy) },
  { metric: "confidently_wrong", label: "Confidently wrong ↓", fmt: (s) => pct(s.confidently_wrong) },
  { metric: "refusal_accuracy", label: "Refusal acc.", fmt: (s) => pct(s.refusal_accuracy) },
  { metric: "citation_precision", label: "Citation prec.", fmt: (s) => pct(s.citation_precision) },
  { metric: "hit_at_5", label: "Hit@5", fmt: (s) => pct(s.hit_at_5) },
  { metric: "faithfulness", label: "Faithfulness", fmt: (s) => pct(s.faithfulness) },
  {
    metric: "latency_p50_ms",
    label: "p50 / p95",
    fmt: (s) => `${seconds(s.latency_p50_ms)} / ${seconds(s.latency_p95_ms)}`,
  },
  { metric: "cost_per_query_usd", label: "Cost / q", fmt: (s) => usd(s.cost_per_query_usd) },
];

function MetricsTable({ rows }: { rows: { name: string; summary: EvalSummary; highlight?: boolean }[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[820px] text-sm">
        <thead>
          <tr className="text-muted-foreground border-b text-left text-xs">
            <th scope="col" className="py-2 pr-4 font-medium">
              Pipeline
            </th>
            <th scope="col" className="py-2 pr-4 text-right font-medium">
              n
            </th>
            {COLUMNS.map((c) => (
              <th key={c.metric} scope="col" className="py-2 pr-4 text-right font-medium whitespace-nowrap">
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name} className={`border-b last:border-0 ${r.highlight ? "bg-accent/40" : ""}`}>
              <th scope="row" className="py-2.5 pr-4 text-left font-medium">
                {r.name}
              </th>
              <td className="num py-2.5 pr-4 text-right">{r.summary.n}</td>
              {COLUMNS.map((c) => (
                <td key={c.metric} className="num py-2.5 pr-4 text-right whitespace-nowrap">
                  {c.fmt(r.summary)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function EvalsView() {
  const [latest, setLatest] = useState<EvalsLatest | null>(null);
  const [error, setError] = useState(false);
  const [suite, setSuite] = useState<string>("");

  const load = useCallback(() => {
    setError(false);
    api
      .evals()
      .then((l) => {
        setLatest(l);
        const keys = Object.keys(l.ablations ?? {});
        setSuite((s) => s || keys.find((k) => !k.includes("_h")) || keys[0] || "");
      })
      .catch(() => setError(true));
  }, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- initial fetch
  useEffect(load, [load]);

  if (error) {
    return (
      <Card>
        <CardContent className="flex items-center justify-between gap-4">
          <p className="text-muted-foreground text-sm">Couldn&apos;t reach the API (it may be waking up).</p>
          <Button variant="outline" size="sm" onClick={load}>
            <RefreshCw /> Retry
          </Button>
        </CardContent>
      </Card>
    );
  }
  if (!latest) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-28 rounded-xl" />
        <Skeleton className="h-80 rounded-xl" />
      </div>
    );
  }
  if (!latest.available) {
    return (
      <p className="text-muted-foreground">
        No eval results yet. Run <code className="num">make eval-smoke</code>.
      </p>
    );
  }

  const headline = pickHeadlineRun(latest);
  const ablation = suite ? latest.ablations?.[suite] : undefined;
  const runs = Object.entries(latest.runs ?? {}).filter(([k]) => !k.includes("_h"));

  return (
    <div className="space-y-8">
      {headline ? (
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {[
            ["Answer accuracy", pct(headline[1].summary.accuracy)],
            ["Confidently wrong", pct(headline[1].summary.confidently_wrong)],
            ["Citation precision", pct(headline[1].summary.citation_precision)],
            ["Retrieval Hit@5", pct(headline[1].summary.hit_at_5)],
          ].map(([label, value]) => (
            <div key={label} className="bg-card rounded-xl border p-4">
              <dt className="text-muted-foreground text-xs">{label}</dt>
              <dd className="num mt-1 text-2xl font-semibold">{value}</dd>
            </div>
          ))}
        </dl>
      ) : null}

      {ablation?.rows ? (
        <Card>
          <Tabs value={suite} onValueChange={setSuite}>
            <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle>Ablation: what each component adds</CardTitle>
                <CardDescription>
                  Same questions, one component added at a time · {ablation.date} · {ablation.llm}
                </CardDescription>
              </div>
              <TabsList>
                {Object.keys(latest.ablations ?? {}).map((k) => (
                  <TabsTrigger key={k} value={k}>
                    {k.includes("_h") ? `${k.split("_h")[0]} + ${k.split("_h")[1]}% injected errors` : k}
                  </TabsTrigger>
                ))}
              </TabsList>
            </CardHeader>
            <TabsContent value={suite}>
              <CardContent className="space-y-6">
                {suite.includes("_h") ? (
                  <p className="border-warning/30 bg-warning/10 rounded-lg border px-3 py-2 text-sm">
                    The answer-writing model was made to state wrong numbers in {suite.split("_h")[1]}% of
                    answers. Watch &ldquo;confidently wrong&rdquo; drop to zero when the verifier is added:
                    bad figures are caught and withheld instead of shown.
                  </p>
                ) : null}
                <AblationChart rows={ablation.rows} />
                <MetricsTable
                  rows={ablation.rows.map((r) => ({
                    name: r.label,
                    summary: r.summary,
                    highlight: r.config === "agent_full",
                  }))}
                />
              </CardContent>
            </TabsContent>
          </Tabs>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Latest runs</CardTitle>
          <CardDescription>
            Updated {latest.updated}. Smoke = fixture reports + offline model (tests the pipeline in CI).
          </CardDescription>
        </CardHeader>
        <CardContent>
          <MetricsTable rows={runs.map(([k, r]) => ({ name: `${k} · ${r.meta.llm}`, summary: r.summary }))} />
          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {runs
              .filter(([k]) => k.endsWith("agent_full"))
              .map(([k, r]) => (
                <div key={k} className="rounded-lg border p-3">
                  <p className="num text-xs font-medium">{k} by question type</p>
                  <ul className="mt-2 space-y-1 text-sm">
                    {Object.entries(r.summary.by_type).map(([t, v]) => (
                      <li key={t} className="flex justify-between gap-2">
                        <span className="text-muted-foreground">{t.replace("_", " ")}</span>
                        <span className="num">
                          {pct(v.accuracy, 0)} <span className="text-muted-foreground">(n={v.n})</span>
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
          </div>
        </CardContent>
      </Card>

      {latest.live ? (
        <Card>
          <CardHeader>
            <CardTitle>Live (this server, since it started)</CardTitle>
          </CardHeader>
          <CardContent>
            <dl className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
              <div>
                <dt className="text-muted-foreground">Answers served</dt>
                <dd className="num text-lg font-semibold">{latest.live.counters.answers ?? 0}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Cache hit rate</dt>
                <dd className="num text-lg font-semibold">{pct(latest.live.cache_hit_rate, 0)}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Latency p50 / p95</dt>
                <dd className="num text-lg font-semibold">
                  {seconds(latest.live.latency_ms.p50)} / {seconds(latest.live.latency_ms.p95)}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Verified answers</dt>
                <dd className="num text-lg font-semibold">{pct(latest.live.verified_rate, 0)}</dd>
              </div>
            </dl>
          </CardContent>
        </Card>
      ) : null}

      <section className="text-muted-foreground grid gap-4 text-sm md:grid-cols-2" aria-label="Methodology">
        <div className="rounded-xl border p-5">
          <h2 className="text-foreground font-medium">How answers are scored</h2>
          <ul className="mt-2 list-disc space-y-1.5 pl-5">
            <li>Numbers: every gold figure within ±1%, unit-normalised (crore/lakh/million).</li>
            <li>Citations: share of cited pages that contain the evidence. Retrieval: Hit@5 and MRR.</li>
            <li>Refusals: advice and missing-data questions must be refused; others must not.</li>
            <li>
              Faithfulness and explanation quality: LLM judge with a rubric, calibrated against human grades.
            </li>
          </ul>
        </div>
        <div className="rounded-xl border p-5">
          <h2 className="text-foreground font-medium">Read more</h2>
          <ul className="mt-2 space-y-1.5">
            {[
              ["Eval design (ADR 0006)", "docs/adr/0006-evals-as-ci-gate.md"],
              ["Judge calibration", "evals/judge_calibration.md"],
              ["Golden dataset schema", "evals/datasets/schema.md"],
              ["What broke and how it was fixed", "docs/lessons.md"],
            ].map(([label, path]) => (
              <li key={path}>
                <a
                  href={`${GITHUB_URL}/blob/main/${path}`}
                  target="_blank"
                  rel="noreferrer"
                  className="text-primary inline-flex items-center gap-1 underline underline-offset-4"
                >
                  {label} <ExternalLink className="size-3" />
                </a>
              </li>
            ))}
          </ul>
        </div>
      </section>
    </div>
  );
}
