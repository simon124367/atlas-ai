import type { DataPoint } from "./types";

const SYM: Record<string, string> = { USD: "$", EUR: "€", GBP: "£", JPY: "¥" };
export const n = (v: number, d = 2) => v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const neg = (v: number, s: string) => (v < 0 ? "\u2212" : "") + s;

export function money(v: number, cur = "USD", compact = true): string {
  const a = Math.abs(v), s = SYM[cur] ?? cur + "\u00a0";
  if (compact) for (const [d, u] of [[1e12, "T"], [1e9, "B"], [1e6, "M"]] as const) if (a >= d) return neg(v, `${s}${n(a / d, a / d >= 100 ? 1 : 2)}${u}`);
  return neg(v, `${s}${n(a, a > 0 && a < 1 ? 4 : 2)}`);
}
export function big(v: number): string {
  const a = Math.abs(v);
  for (const [d, u] of [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]] as const) if (a >= d) return neg(v, `${n(a / d, 2)}${u}`);
  return n(v, 0);
}
export const pct = (v: number, d = 2, sign = false) => (v < 0 ? "\u2212" : sign && v > 0 ? "+" : "") + n(Math.abs(v), d) + "%";

export function value(v: number | string | null | undefined, unit: string, currency?: string | null): string {
  if (v === null || v === undefined) return "Not available";
  if (typeof v === "string") return v;
  if (unit === "pct") return pct(v);
  if (unit === "pct points") return neg(v, `${n(Math.abs(v))} pts`);
  if (unit === "rate") return n(v, v >= 20 ? 2 : 4);
  if (unit === "ratio") return n(v, 1);
  if (unit === "shares") return big(v);
  if (unit === "index") return n(v);
  if (unit === "thousand jobs") return (v > 0 ? "+" : v < 0 ? "\u2212" : "") + n(Math.abs(v), 0) + "K";
  if (unit.startsWith("thousand homes")) return n(v / 1000, 2) + "M";
  if (unit.startsWith("USD/")) return money(v, "USD", unit === "USD/share");
  if (unit.endsWith("/share")) return money(v, currency ?? "USD");
  if (unit === "USD" || unit === currency) return money(v, currency ?? "USD", Math.abs(v) >= 1e6);
  return n(v, Math.abs(v) >= 100 ? 2 : 4);
}
export const dp = (p: DataPoint) => value(p.value, p.unit, p.currency);

export function when(s: string | null | undefined): string {
  if (!s) return "Not stated";
  if (/^\d{4}-\d\d-\d\d$/.test(s)) return new Date(s + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  const d = new Date(s);
  if (isNaN(+d)) return s;
  return d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", ...(d.getFullYear() !== new Date().getFullYear() ? { year: "numeric" } : {}) });
}
export function ago(s: string | null | undefined): string {
  if (!s) return "";
  const m = Math.round((Date.now() - +new Date(s)) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} hr ago` : when(s.slice(0, 10));
}
/** ISO dates inside generated prose, made readable. */
export const dates = (t: string) => t.replace(/\b(20\d\d-[01]\d-[0-3]\d)\b/g, (d) => when(d));
export const FRESH: Record<string, string> = { live: "Live", delayed: "Delayed", eod: "End of day", periodic: "Published periodically", stale: "Saved copy, source not responding" };
