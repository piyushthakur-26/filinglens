"use client";

import {
  Ban,
  CircleHelp,
  Hourglass,
  KeyRound,
  RotateCcw,
  ServerCog,
  ShieldAlert,
  Square,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import type { Turn } from "@/lib/history";
import type { Citation } from "@/lib/types";

import { AnswerCard } from "./answer-card";
import { StepSummary, StepTimeline } from "./step-timeline";

function Notice({
  icon: Icon,
  title,
  children,
  tone = "muted",
  action,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  children?: React.ReactNode;
  tone?: "muted" | "warning" | "danger";
  action?: React.ReactNode;
}) {
  const tones = {
    muted: "border-border bg-card",
    warning: "border-warning/30 bg-warning/10",
    danger: "border-danger/30 bg-danger/10",
  };
  return (
    <div role="status" className={`flex items-start gap-3 rounded-xl border p-4 text-sm ${tones[tone]}`}>
      <Icon className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{title}</p>
        {children ? <div className="text-muted-foreground mt-1">{children}</div> : null}
      </div>
      {action}
    </div>
  );
}

export function TurnView({
  turn,
  isLast,
  onOpenCitation,
  onAsk,
  onCancel,
  onOpenKeySettings,
}: {
  turn: Turn;
  isLast: boolean;
  onOpenCitation: (c: Citation) => void;
  onAsk: (q: string) => void;
  onCancel: () => void;
  onOpenKeySettings: () => void;
}) {
  const running = turn.status === "streaming";
  const response = turn.response;
  // "I don't know" without a formal refusal (searched, found nothing usable): shown like a no-data refusal,
  // matching how the evals score it (evals/metrics.py is_refusal).
  const refusal =
    response?.refusal ??
    (response?.insufficient && !response.claims.length
      ? { kind: "no_data" as const, message: response.answer }
      : null);

  return (
    <section
      id={`turn-${turn.id}`}
      className="scroll-mt-4 space-y-4"
      aria-label={`Question: ${turn.question}`}
    >
      <div className="flex justify-end">
        <p className="bg-muted max-w-[85%] rounded-2xl rounded-br-md px-4 py-2.5 text-[15px]">
          {turn.question}
        </p>
      </div>

      {running ? (
        <div className="bg-card rounded-xl border p-5">
          {turn.slow && !turn.steps.length ? (
            <div className="text-muted-foreground mb-4 flex items-center gap-2 text-sm">
              <ServerCog className="text-primary size-4 animate-pulse" />
              Waking up the server… up to a minute (the free tier sleeps when nobody is asking)
            </div>
          ) : null}
          <StepTimeline steps={turn.steps} running />
          <div className="mt-4 flex justify-end">
            <Button variant="ghost" size="sm" onClick={onCancel}>
              <Square /> Stop
            </Button>
          </div>
        </div>
      ) : turn.steps.length ? (
        <details className="group rounded-lg px-1">
          <summary className="text-muted-foreground hover:text-foreground cursor-pointer list-none text-xs">
            <StepSummary steps={turn.steps} />{" "}
            <span className="underline-offset-2 group-open:hidden">· show steps</span>
          </summary>
          <div className="bg-card/60 mt-3 rounded-xl border p-4">
            <StepTimeline steps={turn.steps} running={false} compact />
          </div>
        </details>
      ) : null}

      {turn.status === "done" && response && !refusal ? (
        <AnswerCard
          question={turn.question}
          response={response}
          onOpenCitation={onOpenCitation}
          onFollowUp={onAsk}
          showFollowUps={isLast}
        />
      ) : null}

      {turn.status === "done" && refusal ? (
        refusal.kind === "advice" ? (
          <Notice icon={ShieldAlert} title="Not investment advice" tone="warning">
            {response?.answer.replace(/\*/g, "")}
          </Notice>
        ) : refusal.kind === "no_data" ? (
          <Notice icon={CircleHelp} title="I don't have that in my documents">
            {response?.answer}
          </Notice>
        ) : refusal.kind === "error" ? (
          <Notice
            icon={ServerCog}
            title="Couldn't finish this answer"
            tone="danger"
            action={
              <Button variant="outline" size="sm" onClick={() => onAsk(turn.question)}>
                <RotateCcw /> Retry
              </Button>
            }
          >
            {response?.answer}
          </Notice>
        ) : (
          <Notice icon={Ban} title="Outside what I can help with">
            {response?.answer}
          </Notice>
        )
      ) : null}

      {turn.status === "limit" ? (
        <Notice
          icon={Hourglass}
          title={turn.error?.kind === "rate_limited" ? "Slow down a little" : "Demo limit reached"}
          tone="warning"
          action={
            turn.error?.kind === "rate_limited" ? null : (
              <Button variant="outline" size="sm" onClick={onOpenKeySettings}>
                <KeyRound /> Add key
              </Button>
            )
          }
        >
          {turn.error?.message}
        </Notice>
      ) : null}

      {turn.status === "error" ? (
        <Notice
          icon={ServerCog}
          title={turn.error?.kind === "network" ? "Can't reach the server" : "Something went wrong"}
          tone="danger"
          action={
            <Button variant="outline" size="sm" onClick={() => onAsk(turn.question)}>
              <RotateCcw /> Retry
            </Button>
          }
        >
          {turn.error?.message}
        </Notice>
      ) : null}

      {turn.status === "cancelled" ? (
        <Notice
          icon={Square}
          title="Stopped"
          action={
            <Button variant="ghost" size="sm" onClick={() => onAsk(turn.question)}>
              <RotateCcw /> Ask again
            </Button>
          }
        />
      ) : null}
    </section>
  );
}
