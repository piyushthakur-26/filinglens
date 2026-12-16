"use client";

import { Check, Copy, CornerDownRight, ThumbsDown, ThumbsUp, Zap } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { seconds, usd } from "@/lib/format";
import type { AnswerResponse, Citation } from "@/lib/types";

import { AnswerChart } from "./answer-chart";
import { AnswerMarkdown } from "./answer-markdown";
import { SourcesList } from "./sources-list";
import { VerificationBadge } from "./verification-badge";

export function AnswerCard({
  question,
  response,
  onOpenCitation,
  onFollowUp,
  showFollowUps,
}: {
  question: string;
  response: AnswerResponse;
  onOpenCitation: (c: Citation) => void;
  onFollowUp: (q: string) => void;
  showFollowUps: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const [rating, setRating] = useState<1 | -1 | null>(null);

  const copy = async () => {
    const sources = response.citations.map((c) => `[${c.n}] ${c.label}`).join("\n");
    await navigator.clipboard.writeText(`${response.answer}\n\n${sources}\n\n${response.disclaimer}`);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const rate = async (value: 1 | -1) => {
    setRating(value);
    try {
      await api.feedback({
        rating: value,
        request_id: response.request_id,
        thread_id: response.thread_id,
        question,
        answer: response.answer.slice(0, 5000),
      });
      toast.success("Thanks — feedback saved for future evals.");
    } catch {
      toast.error("Couldn't save feedback.");
      setRating(null);
    }
  };

  return (
    <motion.article
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
      className="bg-card rounded-xl border p-5 shadow-xs sm:p-6"
      aria-label="Answer"
    >
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <VerificationBadge verification={response.verification} />
        {response.cached ? (
          <Badge variant="muted">
            <Zap /> Instant (cached)
          </Badge>
        ) : null}
      </div>

      <AnswerMarkdown text={response.answer} citations={response.citations} onOpenCitation={onOpenCitation} />

      {response.chart ? (
        <div className="mt-5">
          <AnswerChart spec={response.chart} />
        </div>
      ) : null}

      <div className="mt-5">
        <SourcesList
          citations={response.citations}
          evidence={response.evidence}
          onOpenCitation={onOpenCitation}
        />
      </div>

      <footer className="text-muted-foreground mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 border-t pt-4 text-xs">
        <span className="num">{response.model?.replace(/^fake:/, "") || "–"}</span>
        <span className="num">{seconds(response.latency_ms)}</span>
        <span className="num">{usd(response.usage?.cost_usd)}</span>
        <span className="hidden sm:inline">{response.disclaimer}</span>
        <div className="ml-auto flex items-center gap-1">
          <Button variant="ghost" size="icon-sm" onClick={copy} aria-label="Copy answer">
            {copied ? <Check className="text-success" /> : <Copy />}
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => rate(1)}
            aria-label="Good answer"
            aria-pressed={rating === 1}
            disabled={rating !== null}
          >
            <ThumbsUp className={rating === 1 ? "text-success" : undefined} />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => rate(-1)}
            aria-label="Bad answer"
            aria-pressed={rating === -1}
            disabled={rating !== null}
          >
            <ThumbsDown className={rating === -1 ? "text-danger" : undefined} />
          </Button>
        </div>
      </footer>

      {showFollowUps && response.follow_ups.length ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {response.follow_ups.map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => onFollowUp(f)}
              className="text-muted-foreground hover:border-primary/50 hover:text-foreground inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-left text-xs transition-colors"
            >
              <CornerDownRight className="text-primary size-3.5" aria-hidden />
              {f}
            </button>
          ))}
        </div>
      ) : null}
    </motion.article>
  );
}
