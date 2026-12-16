import { CircleCheck, FileText } from "lucide-react";

/** A static, illustrative answer (fictional fixture company) showing what a result looks like. */
export function AnswerPreview() {
  const chip = (label: string) => (
    <span className="border-primary/25 bg-accent text-accent-foreground mx-0.5 inline-flex translate-y-[-1px] items-center gap-1 rounded-md border px-1.5 py-px align-baseline text-[11px] leading-4 font-medium">
      <FileText className="size-3" aria-hidden />
      <span className="num">{label}</span>
    </span>
  );
  const bars = [
    { fy: "FY23", v: 17.01 },
    { fy: "FY24", v: 19.0 },
    { fy: "FY25", v: 20.0 },
  ];
  return (
    <div
      className="bg-card/80 relative rounded-2xl border p-5 text-left shadow-2xl shadow-black/10 backdrop-blur sm:p-6"
      aria-label="Example answer (illustrative, fictional company)"
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <span className="border-success/30 bg-success/10 text-success inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium">
          <CircleCheck className="size-3.5" /> All 3 numbers verified
        </span>
        <span className="text-muted-foreground text-[11px] tracking-wide uppercase">
          Example · fictional company
        </span>
      </div>
      <p className="text-muted-foreground text-sm">
        What is ACME&apos;s operating margin trend over the last 3 years?
      </p>
      <p className="mt-3 text-[15px] leading-7">
        ACME&apos;s operating margin rose from <span className="num font-medium">17.01%</span> in FY23 to{" "}
        <span className="num font-medium">19.00%</span> in FY24 {chip("ACME AR FY24 · p.4")} and{" "}
        <span className="num font-medium">20.00%</span> in FY25 {chip("ACME AR FY25 · p.4")}, computed as EBIT
        ÷ revenue by the calculator tool.
      </p>
      <div className="border-border/60 mt-5 flex h-24 items-end gap-3 border-b pb-px" aria-hidden>
        {bars.map((b) => (
          <div key={b.fy} className="flex flex-1 flex-col items-center gap-1.5">
            <span className="num text-muted-foreground text-[11px]">{b.v.toFixed(1)}%</span>
            <div
              className="bg-primary/80 w-full max-w-14 rounded-t-md"
              style={{ height: `${(b.v - 12) * 7}px` }}
            />
          </div>
        ))}
      </div>
      <div className="text-muted-foreground mt-1.5 flex gap-3 text-[11px]" aria-hidden>
        {bars.map((b) => (
          <span key={b.fy} className="num flex-1 text-center">
            {b.fy}
          </span>
        ))}
      </div>
    </div>
  );
}
