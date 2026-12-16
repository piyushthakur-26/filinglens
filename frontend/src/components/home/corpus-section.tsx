"use client";

import { Skeleton } from "@/components/ui/skeleton";
import { useCorpus } from "@/hooks/use-companies";

export function CorpusSection() {
  const { companies, error } = useCorpus();
  if (error) {
    return (
      <p className="text-muted-foreground text-sm">
        The server is waking up — the company list will appear shortly.
      </p>
    );
  }
  return (
    <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {companies
        ? companies.map((c) => (
            <li
              key={c.ticker}
              className="bg-card flex items-center justify-between gap-3 rounded-xl border px-4 py-3"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">{c.name}</p>
                <p className="num text-muted-foreground text-xs">
                  {c.ticker} ·{" "}
                  {c.years.map((y) => `FY${String(y % 100).padStart(2, "0")}`).join(", ") || "no reports yet"}
                </p>
              </div>
              {c.sector ? (
                <span className="bg-muted text-muted-foreground shrink-0 rounded-md px-2 py-0.5 text-xs">
                  {c.sector}
                </span>
              ) : null}
            </li>
          ))
        : Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-[62px] rounded-xl" />)}
    </ul>
  );
}
