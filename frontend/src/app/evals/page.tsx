import type { Metadata } from "next";

import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";

import { EvalsView } from "./evals-view";

export const metadata: Metadata = {
  title: "Evals",
  description:
    "How accurate FilingLens is, measured on golden questions with code-scored metrics and an ablation.",
};

export default function EvalsPage() {
  return (
    <>
      <SiteHeader />
      <main id="main" className="mx-auto max-w-7xl px-4 py-12 sm:px-6">
        <div className="mb-8 max-w-2xl">
          <p className="text-primary text-xs font-medium tracking-wide uppercase">Evaluation</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight">Measured on every change</h1>
          <p className="text-muted-foreground mt-3">
            Golden questions with known answers and pages, scored mostly by code. CI fails a pull request that
            drops any key metric by more than 5 points.
          </p>
        </div>
        <EvalsView />
      </main>
      <SiteFooter />
    </>
  );
}
