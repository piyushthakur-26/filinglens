"use client";

import "react-pdf/dist/Page/TextLayer.css";

import { ChevronLeft, ChevronRight, Minus, Plus } from "lucide-react";
import { useMemo, useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

function escapeHtml(s: string): string {
  return s.replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!,
  );
}

function escapeRegex(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** PDF page with the cited figures highlighted in the text layer. Loaded only in the browser. */
export default function PdfView({
  url,
  initialPage,
  highlights,
  onError,
}: {
  url: string;
  initialPage: number;
  highlights: string[];
  onError: () => void;
}) {
  const [numPages, setNumPages] = useState(0);
  const [page, setPage] = useState(initialPage);
  const [scale, setScale] = useState(1);
  const [width, setWidth] = useState(600);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) =>
      setWidth(Math.min(900, (entry?.contentRect.width ?? 600) - 2)),
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const highlightKey = highlights.join("\u0000");
  const renderText = useMemo(() => {
    const parts = highlightKey ? highlightKey.split("\u0000") : [];
    const pattern = parts.length
      ? new RegExp(`(?<![\\d,.])(${parts.map(escapeRegex).join("|")})(?![\\d])`, "g")
      : null;
    return ({ str }: { str: string }) => {
      const safe = escapeHtml(str);
      return pattern ? safe.replace(pattern, "<mark>$1</mark>") : safe;
    };
  }, [highlightKey]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b px-4 py-2 text-sm">
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => setPage((p) => Math.max(1, p - 1))}
          disabled={page <= 1}
          aria-label="Previous page"
        >
          <ChevronLeft />
        </Button>
        <span className="num text-muted-foreground text-xs">
          Page {page}
          {numPages ? ` / ${numPages}` : ""}
        </span>
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => setPage((p) => Math.min(numPages || p + 1, p + 1))}
          disabled={!!numPages && page >= numPages}
          aria-label="Next page"
        >
          <ChevronRight />
        </Button>
        <div className="ml-auto flex items-center gap-1">
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => setScale((s) => Math.max(0.6, s - 0.2))}
            aria-label="Zoom out"
          >
            <Minus />
          </Button>
          <span className="num text-muted-foreground w-10 text-center text-xs">
            {Math.round(scale * 100)}%
          </span>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => setScale((s) => Math.min(2.4, s + 0.2))}
            aria-label="Zoom in"
          >
            <Plus />
          </Button>
        </div>
      </div>
      <div ref={ref} className="bg-muted/40 min-h-0 flex-1 overflow-auto p-4">
        <Document
          file={url}
          onLoadSuccess={({ numPages: n }) => setNumPages(n)}
          onLoadError={onError}
          loading={<Skeleton className="mx-auto aspect-[1/1.41] w-full max-w-2xl" />}
          error={<p className="text-muted-foreground text-sm">Could not load the PDF.</p>}
        >
          <Page
            pageNumber={page}
            width={width * scale}
            customTextRenderer={renderText}
            renderAnnotationLayer={false}
            className="mx-auto w-fit overflow-hidden rounded-md shadow-lg"
            loading={<Skeleton className="mx-auto aspect-[1/1.41] w-full max-w-2xl" />}
          />
        </Document>
      </div>
    </div>
  );
}
