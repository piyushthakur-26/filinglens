"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { Citation } from "@/lib/types";

import { CitationChip } from "./citation-chip";

/** Render the answer markdown; `[n]` citation markers become clickable citation chips. */
export function AnswerMarkdown({
  text,
  citations,
  onOpenCitation,
}: {
  text: string;
  citations: Citation[];
  onOpenCitation: (c: Citation) => void;
}) {
  const byN = new Map(citations.map((c) => [c.n, c]));
  // [3] -> [3](#cite-3) so markdown gives us a link node we can replace with a chip
  const prepared = text.replace(/\[(\d{1,3})\](?!\()/g, (m, n: string) =>
    byN.has(Number(n)) ? `[${n}](#cite-${n})` : m,
  );
  return (
    <div className="prose-answer space-y-3 text-[15px] leading-7">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => {
            const match = href?.match(/^#cite-(\d+)$/);
            const citation = match ? byN.get(Number(match[1])) : undefined;
            if (citation) return <CitationChip citation={citation} onOpen={onOpenCitation} />;
            return (
              <a
                href={href}
                target="_blank"
                rel="noreferrer"
                className="text-primary underline underline-offset-4"
              >
                {children}
              </a>
            );
          },
          p: ({ children }) => <p className="text-pretty">{children}</p>,
          blockquote: ({ children }) => (
            <blockquote className="border-warning/30 bg-warning/10 text-foreground rounded-lg border px-3 py-2 text-sm [&_p]:m-0">
              {children}
            </blockquote>
          ),
          ul: ({ children }) => <ul className="list-disc space-y-1 pl-5">{children}</ul>,
          ol: ({ children }) => <ol className="list-decimal space-y-1 pl-5">{children}</ol>,
          strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
          table: ({ children }) => (
            <div className="overflow-x-auto">
              <table className="num w-full text-sm">{children}</table>
            </div>
          ),
          th: ({ children }) => <th className="border-b px-2 py-1 text-left font-medium">{children}</th>,
          td: ({ children }) => <td className="border-b px-2 py-1">{children}</td>,
        }}
      >
        {prepared}
      </ReactMarkdown>
    </div>
  );
}
