import type { Metadata } from "next";
import { ExternalLink } from "lucide-react";

import { AgentGraph, ArchitectureDiagram } from "@/components/about/diagrams";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { DISCLAIMER, GITHUB_URL } from "@/lib/config";

export const metadata: Metadata = {
  title: "About",
  description:
    "How FilingLens works: architecture, the agent graph, verification, tech stack and limitations.",
};

const STACK = [
  ["Agent", "LangGraph (explicit state machine), versioned prompt files"],
  ["LLM", "Gemini Flash (free tier) → Groq fallback; offline FakeLLM for tests"],
  ["Retrieval", "Postgres + pgvector (HNSW) + full-text search, RRF fusion, cross-encoder rerank"],
  ["Embeddings", "bge-small-en-v1.5 via FastEmbed (ONNX, CPU)"],
  ["API", "FastAPI, Server-Sent Events, slowapi, LangGraph Postgres checkpointer"],
  ["Evals", "Golden sets, code-scored metrics, LLM judge, ablation, CI gate"],
  ["Observability", "Langfuse traces, JSON logs with request IDs"],
  ["Web", "Next.js, TypeScript, Tailwind, Radix/shadcn, Recharts, react-pdf"],
  ["Hosting", "Vercel · Render (Docker) · Neon — all free tiers"],
];

const LIMITS = [
  "Covers only the annual reports ingested (see the home page); it says so when data is missing.",
  "Figures come from the reports as published — restatements in later years are not reconciled automatically.",
  "Table extraction from PDFs is imperfect; unusual layouts can be missed (the verifier then refuses rather than guesses).",
  "Explanations summarise what management wrote; they are not independent analysis.",
  "The free-tier demo has a daily budget; add your own free Gemini key to keep going.",
];

export default function AboutPage() {
  return (
    <>
      <SiteHeader />
      <main id="main" className="mx-auto max-w-5xl space-y-14 px-4 py-12 sm:px-6">
        <header className="max-w-2xl">
          <p className="text-primary text-xs font-medium tracking-wide uppercase">About</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight">Built to be checked</h1>
          <p className="text-muted-foreground mt-3">
            Financial questions need exact numbers. FilingLens never lets the language model do arithmetic or
            invent a figure: numbers come from a structured table or the report text, maths runs in a
            calculator, and a deterministic verifier checks every figure against the page it cites before you
            see it.
          </p>
        </header>

        <section aria-labelledby="arch" className="space-y-4">
          <h2 id="arch" className="text-xl font-semibold tracking-tight">
            Architecture
          </h2>
          <ArchitectureDiagram />
        </section>

        <section aria-labelledby="agent" className="space-y-4">
          <h2 id="agent" className="text-xl font-semibold tracking-tight">
            How the agent works
          </h2>
          <AgentGraph />
          <div className="text-muted-foreground grid gap-4 text-sm md:grid-cols-3">
            <p>
              <span className="text-foreground font-medium">The LLM cites IDs, not pages.</span> It references
              facts (F1), calculations (C1) or passages (E1); the system maps those to report pages, so a
              citation can&apos;t be made up.
            </p>
            <p>
              <span className="text-foreground font-medium">Verification is code.</span> Each number must
              appear on the cited page (allowing for crore/lakh units and rounding); sums must have every part
              printed.
            </p>
            <p>
              <span className="text-foreground font-medium">Retrieved text is data.</span> Instruction-like
              text inside reports is stripped before the model sees it, and numbers are checked against the
              sanitised page.
            </p>
          </div>
        </section>

        <section aria-labelledby="stack" className="space-y-4">
          <h2 id="stack" className="text-xl font-semibold tracking-tight">
            Tech stack
          </h2>
          <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2">
            {STACK.map(([k, v]) => (
              <div key={k} className="flex gap-3 border-b pb-3">
                <dt className="w-28 shrink-0 font-medium">{k}</dt>
                <dd className="text-muted-foreground">{v}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section aria-labelledby="limits" className="space-y-4">
          <h2 id="limits" className="text-xl font-semibold tracking-tight">
            Limitations
          </h2>
          <ul className="text-muted-foreground list-disc space-y-2 pl-5 text-sm">
            {LIMITS.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
          <p className="border-warning/30 bg-warning/10 rounded-xl border p-4 text-sm">
            <span className="font-medium">{DISCLAIMER}</span> FilingLens does not recommend buying or selling
            securities and refuses questions that ask it to.
          </p>
        </section>

        <a
          href={GITHUB_URL}
          target="_blank"
          rel="noreferrer"
          className="text-primary inline-flex items-center gap-1.5 text-sm underline underline-offset-4"
        >
          Source code, ADRs and eval results on GitHub <ExternalLink className="size-3.5" />
        </a>
      </main>
      <SiteFooter />
    </>
  );
}
