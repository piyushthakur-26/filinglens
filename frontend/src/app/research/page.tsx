import type { Metadata } from "next";

import { SiteHeader } from "@/components/site-header";

import { ResearchApp } from "./research-app";

export const metadata: Metadata = {
  title: "Research",
  description: "Ask questions about Indian listed companies and get verified, page-cited answers.",
};

export default function ResearchPage() {
  return (
    <div className="flex h-dvh flex-col">
      <SiteHeader />
      <ResearchApp />
    </div>
  );
}
