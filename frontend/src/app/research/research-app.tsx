"use client";

import { PanelLeft, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { AskBox } from "@/components/ask-box";
import { ResearchSidebar } from "@/components/research/research-sidebar";
import { SourceViewer } from "@/components/research/source-viewer";
import { TurnView } from "@/components/research/turn-view";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useCorpus } from "@/hooks/use-companies";
import { useResearch } from "@/hooks/use-research";
import { api } from "@/lib/api";
import { DISCLAIMER } from "@/lib/config";
import type { Citation } from "@/lib/types";

export function ResearchApp() {
  const research = useResearch();
  const { companies, examples } = useCorpus();
  const [citation, setCitation] = useState<Citation | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const keyInputRef = useRef<HTMLInputElement | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const router = useRouter();
  const started = useRef(false);

  // Warm the backend as soon as the page opens (the free-tier API sleeps when idle).
  useEffect(() => {
    api.health().catch(() => undefined);
  }, []);

  // /research?q=... from the landing page: ask once, then clean the URL. Read from `window.location` (not
  // useSearchParams) so the page is server-rendered instead of waiting for hydration behind a Suspense boundary.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("q");
    if (!q || !research.loaded || started.current) return;
    started.current = true;
    research.newConversation();
    setTimeout(() => research.ask(q), 0);
    router.replace("/research");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [research.loaded]);

  const turns = research.active?.turns ?? [];
  const lastTurn = turns[turns.length - 1];
  // Follow the steps while a turn runs; when it finishes, show the start of the answer (badge + first lines),
  // not its end — long answers would otherwise hide the verification badge above the fold.
  useEffect(() => {
    if (lastTurn?.status === "done") {
      document.getElementById(`turn-${lastTurn.id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    } else {
      bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [turns.length, lastTurn?.id, lastTurn?.steps.length, lastTurn?.status]);

  const openKeySettings = () => {
    setSidebarOpen(true);
    setTimeout(() => keyInputRef.current?.focus(), 150);
  };

  const sidebar = (
    <ResearchSidebar
      conversations={research.conversations}
      activeId={research.activeId}
      onSelect={(id) => {
        research.setActiveId(id);
        setSidebarOpen(false);
      }}
      onNew={() => {
        research.newConversation();
        setSidebarOpen(false);
      }}
      onDelete={research.removeConversation}
      companies={companies}
      filters={research.filters}
      onFiltersChange={research.setFilters}
      geminiKey={research.geminiKey}
      onGeminiKeyChange={research.setGeminiKey}
      keyInputRef={keyInputRef}
    />
  );

  return (
    <div className="flex min-h-0 flex-1">
      <aside className="hidden w-72 shrink-0 border-r lg:block" aria-label="Research settings and history">
        {sidebar}
      </aside>
      <Sheet open={sidebarOpen} onOpenChange={setSidebarOpen} title="History & filters" side="left">
        {sidebar}
      </Sheet>

      <main id="main" className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center gap-2 border-b px-4 py-2 lg:hidden">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setSidebarOpen(true)}
            aria-label="Open history and filters"
          >
            <PanelLeft /> History & filters
          </Button>
          {research.filters.tickers.length || research.filters.fiscalYears.length ? (
            <span className="text-muted-foreground text-xs">
              Filters on:{" "}
              {[...research.filters.tickers, ...research.filters.fiscalYears.map((y) => `FY${y % 100}`)].join(
                ", ",
              )}
            </span>
          ) : null}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl space-y-8 px-4 py-8 sm:px-6">
            {turns.length === 0 ? (
              <EmptyState examples={examples?.map((e) => e.question) ?? null} onAsk={research.ask} />
            ) : (
              turns.map((turn, i) => (
                <TurnView
                  key={turn.id}
                  turn={turn}
                  isLast={i === turns.length - 1}
                  onOpenCitation={setCitation}
                  onAsk={research.ask}
                  onCancel={research.cancel}
                  onOpenKeySettings={openKeySettings}
                />
              ))
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        <div className="bg-background/80 border-t backdrop-blur">
          <div className="mx-auto max-w-3xl px-4 pt-3 pb-4 sm:px-6">
            <AskBox
              onSubmit={research.ask}
              busy={research.busy}
              autoFocus
              placeholder={turns.length ? "Ask a follow-up… (context is kept)" : undefined}
            />
            <p className="text-muted-foreground mt-2 text-center text-xs">
              {DISCLAIMER} Numbers are checked against the cited pages; always confirm in the source.
            </p>
          </div>
        </div>
      </main>

      <SourceViewer citation={citation} onClose={() => setCitation(null)} />
    </div>
  );
}

function EmptyState({ examples, onAsk }: { examples: string[] | null; onAsk: (q: string) => void }) {
  return (
    <div className="pt-6 text-center sm:pt-14">
      <span className="bg-accent text-accent-foreground mx-auto grid size-11 place-items-center rounded-xl">
        <Sparkles className="size-5" />
      </span>
      <h1 className="mt-4 text-xl font-semibold tracking-tight">What do you want to know?</h1>
      <p className="text-muted-foreground mx-auto mt-2 max-w-md text-sm">
        Ask about a company&apos;s financials, ratios, trends or management commentary. Every number comes
        with the page it was read from.
      </p>
      <div className="mx-auto mt-8 grid max-w-2xl gap-2 sm:grid-cols-2">
        {examples
          ? examples.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => onAsk(q)}
                className="bg-card text-muted-foreground hover:border-primary/50 hover:text-foreground rounded-xl border px-4 py-3 text-left text-sm transition-colors"
              >
                {q}
              </button>
            ))
          : Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-12 rounded-xl" />)}
      </div>
    </div>
  );
}
