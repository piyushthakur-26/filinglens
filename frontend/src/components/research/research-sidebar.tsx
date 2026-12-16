"use client";

import { Eye, EyeOff, KeyRound, MessageSquare, Plus, Trash2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import type { Filters } from "@/hooks/use-research";
import { relativeTime } from "@/lib/format";
import type { Conversation } from "@/lib/history";
import type { Company } from "@/lib/types";
import { cn } from "@/lib/utils";

function Section({ title, children, id }: { title: string; children: React.ReactNode; id?: string }) {
  return (
    <section aria-labelledby={id} className="space-y-2.5">
      <h2 id={id} className="text-muted-foreground px-1 text-xs font-medium tracking-wide uppercase">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Chip({
  active,
  onClick,
  children,
  label,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  label?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      aria-label={label}
      className={cn(
        "rounded-md border px-2 py-1 text-xs transition-colors",
        active
          ? "border-primary/50 bg-accent text-accent-foreground"
          : "text-muted-foreground hover:text-foreground",
      )}
    >
      {children}
    </button>
  );
}

export function ResearchSidebar({
  conversations,
  activeId,
  onSelect,
  onNew,
  onDelete,
  companies,
  filters,
  onFiltersChange,
  geminiKey,
  onGeminiKeyChange,
  keyInputRef,
}: {
  conversations: Conversation[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string) => void;
  companies: Company[] | null;
  filters: Filters;
  onFiltersChange: (f: Filters) => void;
  geminiKey: string;
  onGeminiKeyChange: (k: string) => void;
  keyInputRef?: React.RefObject<HTMLInputElement | null>;
}) {
  const [draftKey, setDraftKey] = useState(geminiKey);
  const [showKey, setShowKey] = useState(false);
  const years = Array.from(new Set((companies ?? []).flatMap((c) => c.years))).sort((a, b) => b - a);

  const toggle = <T,>(list: T[], item: T) =>
    list.includes(item) ? list.filter((x) => x !== item) : [...list, item];

  return (
    <div className="flex h-full flex-col gap-6 overflow-y-auto p-4">
      <Button onClick={onNew} variant="outline" className="justify-start">
        <Plus /> New research
      </Button>

      <Section title="History" id="history-heading">
        {conversations.length ? (
          <ul className="space-y-0.5">
            {conversations.map((c) => (
              <li key={c.id} className="group relative">
                <button
                  type="button"
                  onClick={() => onSelect(c.id)}
                  aria-current={c.id === activeId ? "true" : undefined}
                  className={cn(
                    "hover:bg-muted flex w-full items-start gap-2 rounded-lg px-2 py-2 pr-8 text-left text-sm",
                    c.id === activeId && "bg-muted",
                  )}
                >
                  <MessageSquare className="text-muted-foreground mt-0.5 size-3.5 shrink-0" aria-hidden />
                  <span className="min-w-0">
                    <span className="line-clamp-2">{c.title}</span>
                    <span className="text-muted-foreground text-xs">
                      {c.turns.length} question{c.turns.length === 1 ? "" : "s"} · {relativeTime(c.updatedAt)}
                    </span>
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => onDelete(c.id)}
                  aria-label={`Delete conversation: ${c.title}`}
                  className="text-muted-foreground hover:text-danger absolute top-2 right-1.5 rounded p-1 opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                >
                  <Trash2 className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground px-1 text-sm">Your questions stay in this browser.</p>
        )}
      </Section>

      <Section title="Companies" id="companies-heading">
        {companies ? (
          <div className="flex flex-wrap gap-1.5">
            {companies.map((c) => (
              <Chip
                key={c.ticker}
                active={filters.tickers.includes(c.ticker)}
                onClick={() => onFiltersChange({ ...filters, tickers: toggle(filters.tickers, c.ticker) })}
                label={`Filter by ${c.name}`}
              >
                {c.name.replace(/ (Ltd|Limited)\.?$/, "")}
              </Chip>
            ))}
          </div>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-6 w-16" />
            ))}
          </div>
        )}
      </Section>

      {years.length ? (
        <Section title="Fiscal year" id="years-heading">
          <div className="flex flex-wrap gap-1.5">
            {years.map((y) => (
              <Chip
                key={y}
                active={filters.fiscalYears.includes(y)}
                onClick={() => onFiltersChange({ ...filters, fiscalYears: toggle(filters.fiscalYears, y) })}
              >
                <span className="num">FY{String(y % 100).padStart(2, "0")}</span>
              </Chip>
            ))}
          </div>
          {filters.tickers.length || filters.fiscalYears.length ? (
            <button
              type="button"
              className="text-muted-foreground hover:text-foreground px-1 text-xs underline underline-offset-2"
              onClick={() => onFiltersChange({ tickers: [], fiscalYears: [] })}
            >
              Clear filters
            </button>
          ) : null}
        </Section>
      ) : null}

      <Section title="Your Gemini key (optional)" id="key-heading">
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            onGeminiKeyChange(draftKey);
          }}
        >
          <div className="relative">
            <KeyRound
              className="text-muted-foreground pointer-events-none absolute top-2.5 left-2.5 size-4"
              aria-hidden
            />
            <Input
              ref={keyInputRef}
              type={showKey ? "text" : "password"}
              autoComplete="off"
              spellCheck={false}
              value={draftKey}
              onChange={(e) => setDraftKey(e.target.value)}
              placeholder="AIza…"
              aria-label="Gemini API key"
              className="pr-9 pl-8"
            />
            <button
              type="button"
              onClick={() => setShowKey((s) => !s)}
              aria-label={showKey ? "Hide key" : "Show key"}
              className="text-muted-foreground hover:text-foreground absolute top-1.5 right-1.5 grid size-6 place-items-center rounded"
            >
              {showKey ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
            </button>
          </div>
          <div className="flex gap-2">
            <Button type="submit" size="sm" variant="secondary" disabled={draftKey === geminiKey}>
              Save
            </Button>
            {geminiKey ? (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => {
                  setDraftKey("");
                  onGeminiKeyChange("");
                }}
              >
                Remove
              </Button>
            ) : null}
          </div>
          <p className="text-muted-foreground px-1 text-xs leading-5">
            Skips the shared demo limit. Kept only in this browser and sent with your questions; never stored
            on the server. Get one free at aistudio.google.com.
          </p>
        </form>
      </Section>
    </div>
  );
}
