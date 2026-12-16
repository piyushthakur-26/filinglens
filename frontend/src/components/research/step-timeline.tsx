"use client";

import {
  Calculator,
  Check,
  Database,
  FileSearch,
  ListChecks,
  Loader2,
  PenLine,
  Search,
  ShieldCheck,
  Sparkles,
  Wand2,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

import type { StepEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  input_guard: ShieldCheck,
  understand: Sparkles,
  plan: ListChecks,
  search: Search,
  sql: Database,
  calculate: Calculator,
  grade_evidence: FileSearch,
  rewrite_query: Wand2,
  answer: PenLine,
  verify: ShieldCheck,
  repair: Wand2,
  cache: Check,
  done: Check,
};

/** Live agent timeline from SSE `step` events: completed steps get a check, the current one a spinner. */
export function StepTimeline({
  steps,
  running,
  compact = false,
}: {
  steps: StepEvent[];
  running: boolean;
  compact?: boolean;
}) {
  const visible = compact ? steps.filter((s) => s.node !== "done") : steps;
  return (
    <ol aria-label="Agent steps" aria-live="polite" className="relative space-y-2 text-sm">
      <AnimatePresence initial={false}>
        {visible.map((step, i) => {
          const Icon = ICONS[step.node] ?? Check;
          return (
            <motion.li
              key={`${step.node}-${i}`}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.18 }}
              className="flex items-start gap-3"
            >
              <span className="bg-accent text-accent-foreground mt-0.5 grid size-5 place-items-center rounded-full">
                <Icon className="size-3" />
              </span>
              <span className="flex min-w-0 flex-wrap items-baseline gap-x-2">
                <span className="font-medium">{step.label}</span>
                {step.detail ? (
                  <span className="num text-muted-foreground truncate text-xs">{step.detail}</span>
                ) : null}
              </span>
            </motion.li>
          );
        })}
        {running ? (
          <motion.li
            key="running"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="text-muted-foreground flex items-center gap-3"
          >
            <span className="grid size-5 place-items-center">
              <Loader2 className="text-primary size-4 animate-spin" />
            </span>
            <span>{steps.length ? "Working…" : "Starting…"}</span>
          </motion.li>
        ) : null}
      </AnimatePresence>
      <span className="sr-only">{running ? "The agent is working" : "Finished"}</span>
    </ol>
  );
}

export function StepSummary({ steps, className }: { steps: StepEvent[]; className?: string }) {
  const done = steps.find((s) => s.node === "done");
  const tools = steps
    .filter((s) => ["search", "sql", "calculate"].includes(s.node))
    .map((s) => s.label.toLowerCase());
  return (
    <span className={cn("text-muted-foreground text-xs", className)}>
      {steps.length} {steps.length === 1 ? "step" : "steps"}
      {tools.length ? ` · ${tools.join(", ")}` : ""}
      {done?.detail ? ` · ${done.detail}` : ""}
    </span>
  );
}
