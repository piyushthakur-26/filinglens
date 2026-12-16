import { cn } from "@/lib/utils";

/** The lens mark: a magnifier whose lens holds three rising bars (a filing, read closely). */
export function LensMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" fill="none" aria-hidden className={cn("size-6", className)}>
      <circle cx="14" cy="14" r="9.5" stroke="currentColor" strokeWidth="2.5" />
      <path d="M21 21l6.5 6.5" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" />
      <rect x="9.5" y="14.5" width="2.4" height="4" rx="0.6" fill="currentColor" />
      <rect x="12.8" y="11.5" width="2.4" height="7" rx="0.6" fill="currentColor" />
      <rect x="16.1" y="9" width="2.4" height="9.5" rx="0.6" fill="currentColor" />
    </svg>
  );
}

export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 font-semibold tracking-tight", className)}>
      <LensMark className="text-primary" />
      <span>
        Filing<span className="text-primary">Lens</span>
      </span>
    </span>
  );
}
