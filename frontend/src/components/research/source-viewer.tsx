"use client";

import { ExternalLink, FileText, ScrollText } from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { absoluteApiUrl, api } from "@/lib/api";
import type { Citation, PageResponse } from "@/lib/types";

const PdfView = dynamic(() => import("./pdf-view"), {
  ssr: false,
  loading: () => <Skeleton className="m-4 aspect-[1/1.41]" />,
});

function escapeRegex(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function HighlightedText({ text, highlights }: { text: string; highlights: string[] }) {
  const parts = useMemo(() => {
    if (!highlights.length) return [text];
    const re = new RegExp(`(?<![\\d,.])(${highlights.map(escapeRegex).join("|")})(?![\\d])`, "g");
    return text.split(re);
  }, [text, highlights]);
  return (
    <pre className="num px-5 py-4 text-[13px] leading-6 whitespace-pre-wrap">
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <mark key={i} className="bg-warning/30 text-foreground rounded px-0.5">
            {part}
          </mark>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </pre>
  );
}

/** Right drawer (full screen on mobile): the cited page as text and, when available, the PDF itself. */
export function SourceViewer({ citation, onClose }: { citation: Citation | null; onClose: () => void }) {
  const [page, setPage] = useState<PageResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pdfFailed, setPdfFailed] = useState(false);
  const [tab, setTab] = useState("text");

  useEffect(() => {
    if (!citation) return;
    let cancelled = false;
    /* eslint-disable react-hooks/set-state-in-effect -- reset when a different citation is opened */
    setPage(null);
    setError(null);
    setPdfFailed(false);
    /* eslint-enable react-hooks/set-state-in-effect */
    api
      .page(citation.document_id, citation.page)
      .then((p) => {
        if (cancelled) return;
        setPage(p);
        setTab(p.pdf_url ? "pdf" : "text");
      })
      .catch(() => !cancelled && setError("Could not load this page."));
    return () => {
      cancelled = true;
    };
  }, [citation]);

  const original = page?.document.source_url?.startsWith("http")
    ? `${page.document.source_url}#page=${citation?.page ?? 1}`
    : null;
  const pdfUrl = page?.pdf_url ? absoluteApiUrl(page.pdf_url.split("#")[0]!) : null;

  return (
    <Sheet
      open={!!citation}
      onOpenChange={(open) => !open && onClose()}
      title={citation?.label ?? ""}
      description={
        page
          ? `${page.document.title} · page ${page.page_no} of ${page.document.num_pages}`
          : "Loading source…"
      }
    >
      {error ? <p className="text-danger p-5 text-sm">{error}</p> : null}
      {!page && !error ? (
        <div className="space-y-2 p-5">
          {Array.from({ length: 12 }).map((_, i) => (
            <Skeleton key={i} className="h-4" style={{ width: `${60 + ((i * 37) % 40)}%` }} />
          ))}
        </div>
      ) : null}
      {page ? (
        <Tabs value={tab} onValueChange={setTab} className="flex h-full flex-col">
          <div className="flex flex-wrap items-center gap-2 border-b px-5 py-2.5">
            <TabsList>
              <TabsTrigger value="text">
                <ScrollText /> Page text
              </TabsTrigger>
              {pdfUrl && !pdfFailed ? (
                <TabsTrigger value="pdf">
                  <FileText /> PDF
                </TabsTrigger>
              ) : null}
            </TabsList>
            {citation?.highlights?.length ? (
              <span className="num text-muted-foreground text-xs">
                Highlighted: {citation.highlights.join(", ")}
              </span>
            ) : null}
            {original ? (
              <Button variant="outline" size="sm" asChild className="ml-auto">
                <a href={original} target="_blank" rel="noreferrer">
                  Open original <ExternalLink />
                </a>
              </Button>
            ) : null}
          </div>
          <TabsContent value="text" className="min-h-0 flex-1 overflow-auto">
            <HighlightedText text={page.text} highlights={citation?.highlights ?? []} />
          </TabsContent>
          {pdfUrl && !pdfFailed ? (
            <TabsContent value="pdf" className="min-h-0 flex-1">
              <PdfView
                url={pdfUrl}
                initialPage={page.page_no}
                highlights={citation?.highlights ?? []}
                onError={() => {
                  setPdfFailed(true);
                  setTab("text");
                }}
              />
            </TabsContent>
          ) : null}
        </Tabs>
      ) : null}
    </Sheet>
  );
}
