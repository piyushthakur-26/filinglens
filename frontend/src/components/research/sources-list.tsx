"use client";

import { ChevronDown, ShieldAlert } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { Citation, EvidenceItem } from "@/lib/types";

/** The exact passages the agent read, with what it cited first. */
export function SourcesList({
  citations,
  evidence,
  onOpenCitation,
}: {
  citations: Citation[];
  evidence: EvidenceItem[];
  onOpenCitation: (c: Citation) => void;
}) {
  const [open, setOpen] = useState(false);
  const sorted = [...evidence].sort((a, b) => Number(b.used) - Number(a.used));
  const total = citations.length + evidence.filter((e) => !e.used).length;
  if (!total) return null;
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <CollapsibleTrigger className="group text-muted-foreground hover:text-foreground flex w-full items-center gap-2 rounded-md text-sm">
        <ChevronDown className="size-4 transition-transform group-data-[state=open]:rotate-180" aria-hidden />
        Sources & passages
        <span className="num text-xs">
          ({citations.length} cited · {evidence.length} read)
        </span>
      </CollapsibleTrigger>
      <CollapsibleContent className="mt-3 space-y-2">
        {citations.map((c) => (
          <button
            key={`c-${c.n}`}
            type="button"
            onClick={() => onOpenCitation(c)}
            className="bg-background/40 hover:border-primary/40 flex w-full items-start gap-3 rounded-lg border p-3 text-left text-sm"
          >
            <span className="num bg-accent text-accent-foreground mt-0.5 grid size-5 shrink-0 place-items-center rounded text-[11px]">
              {c.n}
            </span>
            <span className="min-w-0">
              <span className="font-medium">{c.label}</span>
              {c.snippet ? (
                <span className="num text-muted-foreground mt-1 line-clamp-3 block text-xs">{c.snippet}</span>
              ) : null}
            </span>
          </button>
        ))}
        {sorted
          .filter((e) => !e.used)
          .map((e) => (
            <div key={e.id} className="rounded-lg border border-dashed p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-muted-foreground text-xs font-medium">{e.label}</span>
                <Badge variant="outline">read, not cited</Badge>
                {e.injection_flagged ? (
                  <Badge variant="warning">
                    <ShieldAlert /> instruction-like text removed
                  </Badge>
                ) : null}
              </div>
              <p className="num text-muted-foreground mt-1.5 line-clamp-4 text-xs whitespace-pre-line">
                {e.content}
              </p>
            </div>
          ))}
      </CollapsibleContent>
    </Collapsible>
  );
}
