/** Number formatting for Indian financial figures: ₹1,53,670 crore, 17.01%, 0.40x. */

const inr = (digits: number) =>
  new Intl.NumberFormat("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export function formatIndian(value: number, digits?: number): string {
  const d = digits ?? (Number.isInteger(value) ? 0 : 2);
  return inr(d).format(value);
}

/** Display a value in a stored unit: ("INR crore", 12450) -> "₹12,450 crore". */
export function formatValue(value: number | null | undefined, unit: string | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  const u = (unit ?? "").trim();
  if (u === "%") return `${value.toFixed(2)}%`;
  if (u === "x") return `${value.toFixed(2)}x`;
  if (u.startsWith("INR")) {
    const scale = u.replace("INR", "").trim();
    return `₹${formatIndian(value)}${scale ? ` ${scale}` : ""}`;
  }
  if (u.startsWith("USD")) {
    const scale = u.replace("USD", "").trim();
    return `$${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value)}${scale ? ` ${scale}` : ""}`;
  }
  return formatIndian(value);
}

/** Compact axis ticks. */
export function formatAxis(value: number, unit: string): string {
  if (unit === "%") return `${value}%`;
  if (unit === "x") return `${value}x`;
  return new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 }).format(value);
}

export function pct(value: number | null | undefined, digits = 1): string {
  return value === null || value === undefined ? "–" : `${(value * 100).toFixed(digits)}%`;
}

export function seconds(ms: number | null | undefined): string {
  return ms === null || ms === undefined ? "–" : `${(ms / 1000).toFixed(1)}s`;
}

export function usd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "–";
  return value === 0 ? "$0" : value < 0.01 ? `$${value.toFixed(4)}` : `$${value.toFixed(3)}`;
}

export function relativeTime(iso: string): string {
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}
