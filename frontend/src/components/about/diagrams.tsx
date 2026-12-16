import { ArrowDown, ArrowRight, Repeat } from "lucide-react";

import { cn } from "@/lib/utils";

function Box({
  title,
  sub,
  tone = "default",
  className,
}: {
  title: string;
  sub?: string;
  tone?: "default" | "accent" | "muted";
  className?: string;
}) {
  return (
    <div
      className={cn(
        "rounded-lg border px-3 py-2.5 text-sm",
        tone === "accent" && "border-primary/40 bg-accent text-accent-foreground",
        tone === "muted" && "bg-muted/40 border-dashed",
        tone === "default" && "bg-card",
        className,
      )}
    >
      <p className="font-medium">{title}</p>
      {sub ? <p className="text-muted-foreground mt-0.5 text-xs">{sub}</p> : null}
    </div>
  );
}

function Down() {
  return <ArrowDown className="text-muted-foreground mx-auto my-1.5 size-4" aria-hidden />;
}

/** System architecture: serving path (left) and offline ingestion (right). */
export function ArchitectureDiagram() {
  return (
    <figure
      aria-label="System architecture"
      className="bg-card/50 grid gap-6 rounded-xl border p-5 lg:grid-cols-[1.4fr_1fr]"
    >
      <div>
        <p className="text-muted-foreground mb-3 text-xs font-medium tracking-wide uppercase">
          Serving (per question)
        </p>
        <Box title="Next.js web app" sub="Vercel · SSE step timeline · citation viewer" />
        <Down />
        <Box title="FastAPI" sub="Cloud Run · rate limits · daily budget · answer cache · request IDs" />
        <Down />
        <Box
          title="LangGraph agent"
          sub="understand → plan → act → grade → answer → verify → repair"
          tone="accent"
        />
        <div className="my-2 grid grid-cols-3 gap-2" aria-label="Agent tools">
          <Box title="query_financials" sub="read-only SQL role, allow-listed" />
          <Box title="search_documents" sub="pgvector + FTS → RRF → rerank" />
          <Box title="calculator" sub="AST-safe, no LLM maths" />
        </div>
        <div className="grid grid-cols-3 gap-2">
          <Box title="Postgres + pgvector" sub="Neon" className="col-span-2" />
          <Box title="Gemini → Groq" sub="fallback chain" />
        </div>
        <p className="text-muted-foreground mt-3 text-xs">
          Every node, tool call and LLM call is traced in Langfuse.
        </p>
      </div>
      <div>
        <p className="text-muted-foreground mb-3 text-xs font-medium tracking-wide uppercase">
          Ingestion (offline, once per report)
        </p>
        <Box title="Annual-report PDFs" sub="downloaded by hand from NSE; never scraped" tone="muted" />
        <Down />
        <Box title="Parse" sub="pdfplumber (Docling optional) · page-aware" />
        <Down />
        <div className="grid grid-cols-2 gap-2">
          <Box title="Chunk + embed" sub="tables kept whole · bge-small" />
          <Box title="Extract financials" sub="statement rows → structured table" />
        </div>
        <Down />
        <Box title="Postgres" sub="pages · chunks · financials · embedder identity" />
      </div>
    </figure>
  );
}

const NODES = [
  ["input_guard", "scope, advice & injection checks"],
  ["understand", "companies, years, metrics"],
  ["plan", "sub-questions"],
  ["act", "SQL · search · calculator"],
  ["grade_evidence", "enough to answer?"],
  ["answer", "claims with source IDs"],
  ["verify", "every number vs its page"],
  ["finalize", "citations, chart, follow-ups"],
];

/** The agent graph with its two loops. */
export function AgentGraph() {
  return (
    <figure aria-label="Agent graph" className="bg-card/50 rounded-xl border p-5">
      <ol className="flex flex-wrap items-center gap-2">
        {NODES.map(([name, sub], i) => (
          <li key={name} className="flex items-center gap-2">
            <div className="bg-card rounded-lg border px-3 py-2">
              <p className="num text-xs font-medium">{name}</p>
              <p className="text-muted-foreground text-[11px]">{sub}</p>
            </div>
            {i < NODES.length - 1 ? (
              <ArrowRight className="text-muted-foreground size-3.5" aria-hidden />
            ) : null}
          </li>
        ))}
      </ol>
      <ul className="text-muted-foreground mt-4 space-y-1.5 text-sm">
        <li className="flex items-start gap-2">
          <Repeat className="text-primary mt-0.5 size-4 shrink-0" aria-hidden />
          <span>
            <span className="num text-foreground">grade_evidence → rewrite_query → act</span>: when evidence
            is thin, rewrite the search and try again (max 2).
          </span>
        </li>
        <li className="flex items-start gap-2">
          <Repeat className="text-primary mt-0.5 size-4 shrink-0" aria-hidden />
          <span>
            <span className="num text-foreground">verify → repair → verify</span>: unverified claims are fixed
            or dropped; if nothing verifies, the figures are withheld.
          </span>
        </li>
      </ul>
    </figure>
  );
}
