"use client";

import { ArrowRight } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { AskBox } from "@/components/ask-box";
import { Skeleton } from "@/components/ui/skeleton";
import { useCorpus } from "@/hooks/use-companies";
import { api } from "@/lib/api";

export function HeroAsk() {
  const router = useRouter();
  const { examples, error } = useCorpus();
  const go = (q: string) => router.push(`/research?q=${encodeURIComponent(q)}`);

  useEffect(() => {
    api.health().catch(() => undefined); // wake the backend while the visitor reads
  }, []);

  return (
    <div className="w-full space-y-4">
      <AskBox
        size="lg"
        onSubmit={go}
        placeholder="e.g. What is Infosys's operating margin trend over the last 3 years?"
      />
      <div className="flex flex-wrap justify-center gap-2" aria-label="Example questions">
        {examples
          ? examples.map((e) => (
              <button
                key={e.question}
                type="button"
                onClick={() => go(e.question)}
                className="group bg-card/60 text-muted-foreground hover:border-primary/50 hover:text-foreground inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs transition-colors"
              >
                {e.question}
                <ArrowRight
                  className="size-3 opacity-0 transition-opacity group-hover:opacity-100"
                  aria-hidden
                />
              </button>
            ))
          : error
            ? null
            : Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-7 w-48 rounded-full" />)}
      </div>
    </div>
  );
}
