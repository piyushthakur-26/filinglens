import { Calculator, FileCheck2, ListChecks, Quote, ShieldCheck, TableProperties } from "lucide-react";

import { AnswerPreview } from "@/components/home/answer-preview";
import { CorpusSection } from "@/components/home/corpus-section";
import { EvalHighlights } from "@/components/home/eval-highlights";
import { HeroAsk } from "@/components/home/hero-ask";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";

const STEPS = [
  {
    icon: ListChecks,
    title: "Plan",
    body: "Understands the company, years and metrics you mean, and splits the question into sub-questions.",
  },
  {
    icon: TableProperties,
    title: "Search & verify",
    body: "Queries a structured financials table and searches the reports (hybrid vector + keyword, reranked). Maths runs in a calculator, and every number is checked against its page.",
  },
  {
    icon: Quote,
    title: "Cited answer",
    body: "Each figure links to the exact report page. If it can't verify a number, or the data isn't there, it says so.",
  },
];

const TRUST = [
  { icon: FileCheck2, text: "Page-level citations" },
  { icon: ShieldCheck, text: "Numbers verified in code" },
  { icon: Calculator, text: "No LLM arithmetic" },
];

function SectionHeading({
  eyebrow,
  title,
  children,
}: {
  eyebrow: string;
  title: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="mb-8 max-w-2xl">
      <p className="text-primary text-xs font-medium tracking-wide uppercase">{eyebrow}</p>
      <h2 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">{title}</h2>
      {children ? <p className="text-muted-foreground mt-3">{children}</p> : null}
    </div>
  );
}

export default function HomePage() {
  return (
    <>
      <SiteHeader />
      <main id="main">
        <section className="relative overflow-hidden border-b">
          <div className="bg-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse_at_top,black_30%,transparent_70%)] opacity-60" />
          <div className="relative mx-auto grid max-w-7xl gap-12 px-4 pt-16 pb-20 sm:px-6 lg:grid-cols-[1.15fr_1fr] lg:items-center lg:pt-24">
            <div className="text-center lg:text-left">
              <p className="bg-card/60 text-muted-foreground inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs">
                <span className="bg-primary size-1.5 rounded-full" aria-hidden /> Agentic research analyst for
                Indian listed companies
              </p>
              <h1 className="mt-5 text-4xl font-semibold tracking-tight text-balance sm:text-5xl lg:text-[3.4rem] lg:leading-[1.05]">
                Ask annual reports.
                <br />
                <span className="text-primary">Get answers you can check.</span>
              </h1>
              <p className="text-muted-foreground mx-auto mt-5 max-w-xl text-lg text-pretty lg:mx-0">
                FilingLens reads NSE/BSE annual reports, does the maths in code, verifies every number against
                the page it cites — and tells you when it doesn&apos;t know.
              </p>
              <div className="mt-8">
                <HeroAsk />
              </div>
              <ul className="text-muted-foreground mt-6 flex flex-wrap justify-center gap-x-6 gap-y-2 text-sm lg:justify-start">
                {TRUST.map(({ icon: Icon, text }) => (
                  <li key={text} className="inline-flex items-center gap-2">
                    <Icon className="text-primary size-4" aria-hidden /> {text}
                  </li>
                ))}
              </ul>
            </div>
            <div className="mx-auto w-full max-w-lg">
              <AnswerPreview />
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-7xl px-4 py-20 sm:px-6" aria-labelledby="how">
          <SectionHeading eyebrow="How it works" title="An agent, not a chatbot">
            A LangGraph state machine with explicit steps you can watch live while it works.
          </SectionHeading>
          <ol className="grid gap-4 md:grid-cols-3" id="how">
            {STEPS.map((s, i) => (
              <li key={s.title} className="bg-card rounded-xl border p-6">
                <div className="flex items-center gap-3">
                  <span className="bg-accent text-accent-foreground grid size-9 place-items-center rounded-lg">
                    <s.icon className="size-4" />
                  </span>
                  <span className="num text-muted-foreground text-xs">0{i + 1}</span>
                </div>
                <h3 className="mt-4 font-semibold">{s.title}</h3>
                <p className="text-muted-foreground mt-2 text-sm leading-6">{s.body}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="bg-muted/30 border-y">
          <div className="mx-auto max-w-7xl px-4 py-20 sm:px-6">
            <SectionHeading eyebrow="Measured, not claimed" title="Evaluated on every change">
              A golden question set runs in CI; a pull request that drops accuracy by more than 5 points
              fails.
            </SectionHeading>
            <EvalHighlights />
          </div>
        </section>

        <section className="mx-auto max-w-7xl px-4 py-20 sm:px-6">
          <SectionHeading eyebrow="Coverage" title="Companies covered">
            Annual reports ingested so far. Ask about anything else and it will tell you it doesn&apos;t have
            the data.
          </SectionHeading>
          <CorpusSection />
        </section>
      </main>
      <SiteFooter />
    </>
  );
}
