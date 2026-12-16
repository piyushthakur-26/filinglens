"use client";

import { FileText } from "lucide-react";

import { Tooltip } from "@/components/ui/tooltip";
import type { Citation } from "@/lib/types";
import { cn } from "@/lib/utils";

/** `[Infosys AR FY25 · p.112]` — opens the source viewer at that page. */
export function CitationChip({
  citation,
  onOpen,
  className,
}: {
  citation: Citation;
  onOpen: (citation: Citation) => void;
  className?: string;
}) {
  return (
    <Tooltip
      content={
        <span className="block">
          <span className="font-medium">{citation.label}</span>
          {citation.snippet ? (
            <span className="text-muted-foreground mt-1 line-clamp-4 block">{citation.snippet}</span>
          ) : null}
        </span>
      }
    >
      <button
        type="button"
        onClick={() => onOpen(citation)}
        aria-label={`Source ${citation.n}: ${citation.label}`}
        className={cn(
          "border-primary/25 bg-accent text-accent-foreground hover:border-primary/60 hover:bg-primary/15 mx-0.5 inline-flex translate-y-[-1px] items-center gap-1 rounded-md border px-1.5 py-px align-baseline text-[11px] leading-4 font-medium transition-colors",
          className,
        )}
      >
        <FileText className="size-3" aria-hidden />
        <span className="num">{citation.label}</span>
      </button>
    </Tooltip>
  );
}
