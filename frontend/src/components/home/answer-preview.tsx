import { CircleCheck, FileText } from "lucide-react";

/** A static example of a real, verified answer (FY25 annual reports) showing what a result looks like. */
export function AnswerPreview() {
  const chip = (label: string) => (
    <span className="border-primary/25 bg-accent text-accent-foreground mx-0.5 inline-flex translate-y-[-1px] items-center gap-1 rounded-md border px-1.5 py-px align-baseline text-[11px] leading-4 font-medium">
      <FileText className="size-3" aria-hidden />
      <span className="num">{label}</span>
    </span>
  );
  const bars = [
    { label: "Infosys", v: 16.41 },
    { label: "Maruti Suzuki", v: 9.48 },
  ];
  return (
    <div
      className="bg-card relative rounded-2xl border p-5 text-left shadow-2xl shadow-black/10 sm:p-6"
      aria-label="Example answer"
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <span className="border-success/30 bg-success/10 text-success inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium">
          <CircleCheck className="size-3.5" /> Both numbers verified
        </span>
        <span className="text-muted-foreground text-[11px] tracking-wide uppercase">
          Example · FY25 annual reports
        </span>
      </div>
      <p className="text-muted-foreground text-sm">
        Compare Infosys and Maruti Suzuki net profit margin for FY25
      </p>
      <p className="mt-3 text-[15px] leading-7">
        Infosys&apos;s consolidated net profit margin was <span className="num font-medium">16.41%</span>{" "}
        {chip("INFY AR FY25 · p.276")}, against <span className="num font-medium">9.48%</span> for Maruti
        Suzuki {chip("MARUTI AR FY25 · p.198")}, each computed as profit for the year ÷ revenue from
        operations by the calculator tool.
      </p>
      <div className="border-border/60 mt-5 flex h-24 items-end gap-3 border-b pb-px" aria-hidden>
        {bars.map((b) => (
          <div key={b.label} className="flex flex-1 flex-col items-center gap-1.5">
            <span className="num text-muted-foreground text-[11px]">{b.v.toFixed(1)}%</span>
            <div
              className="bg-primary/80 w-full max-w-14 rounded-t-md"
              style={{ height: `${b.v * 4.5}px` }}
            />
          </div>
        ))}
      </div>
      <div className="text-muted-foreground mt-1.5 flex gap-3 text-[11px]" aria-hidden>
        {bars.map((b) => (
          <span key={b.label} className="flex-1 text-center">
            {b.label}
          </span>
        ))}
      </div>
    </div>
  );
}
