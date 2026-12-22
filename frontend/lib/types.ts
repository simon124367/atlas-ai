export type Freshness = "live" | "delayed" | "eod" | "periodic" | "stale";
export type Conflict = { has_conflict: boolean; tolerance_pct: number; rule: string; checked_against: { source: string; value: number; as_of: string | null; url: string | null; difference_pct: number; status: "conflict" | "agrees" | "outdated" }[] };
export type DataPoint = {
  metric: string; label: string; value: number | string | null; unit: string; currency: string | null; provider: string; source: string; source_url: string | null;
  retrieved_at: string | null; period: string | null; as_of: string | null; published_at: string | null; basis: "actual" | "estimated" | "calculated"; freshness: Freshness; note: string | null; conflict: Conflict | null;
};
export type Missing = { metric: string; label: string; reason: string; fix: string | null };
export type Series = { id: string; label: string; unit: string; points: { t: string; v: number }[]; source: string; source_url: string | null; retrieved_at: string; freshness: Freshness; note: string | null };
export type Bar = { t: string; o: number; h: number; l: number; c: number; v: number | null };
export type Err = { error: string; fix?: string | null };
export type Quote = { symbol: string; price: DataPoint; prev_close: number | null; change: number | null; change_pct: number | null };
export type Return = { window: string; pct: number | null; from: string | null; source?: string | null; retrieved_at?: string | null };
export type MarketRow = { id: string; label: string; group: string; value?: DataPoint; prev_close?: number | null; prev_date?: string | null; change?: number | null; change_pct?: number | null; spark?: number[]; returns?: Return[]; error?: string; fix?: string | null };
export type Cell = { value: number; basis: "actual" | "calculated"; filed: string | null; form: string | null; url: string | null; tag: string | null; note: string | null } | null;
export type Period = { period: string; start: string; end: string; cells: Record<string, Cell>; split_warning?: string };
export type Article = { id: string; title: string; url: string; publisher: string; published_at: string | null; retrieved_at: string; summary: string; tickers: string[]; provider: string; kind: string };
export type Story = { id: string; title: string; summary: string; lead: Article; articles: Article[]; article_count: number; independent_count: number; official: boolean; status: "official" | "corroborated" | "single source" | "opinion"; categories: string[]; tickers: string[]; published_at: string | null };
export type NewsFeed = { stories: Story[]; total: number; articles: number; sources: { source: string; ok: boolean; count: number; error: string | null }[]; counts?: Record<string, number>; categories?: Record<string, string>; retrieved_at: string };
export type Source = { n: number; kind: string; claim: string; source: string; url: string | null; retrieved_at: string; published_at: string | null; quality: number; agent: string; freshness: string | null; flags: string[]; cited?: boolean };
export type Trace = { name: string; state: string; note?: string; seconds?: number; evidence?: number };
export type Answer = {
  title: string; sections: { heading: string; body: string }[]; uncertainty: string; follow_ups: string[]; tables: { title: string; columns: string[]; rows: string[][]; cites: number[]; note: string }[];
  sources: Source[]; conflicts: { n: number; what: string; used: string; used_source: string; others: { source: string; value: string; difference_pct: number; url: string | null }[] }[]; gaps: string[];
  checks: { check: string; ok: boolean; detail: string }[]; qc: { checked: number; found: { type: string; detail: string; sentence: string }[]; fixed: number; removed: number }; trace: Trace[];
  engine: "ai" | "rules"; engine_note: string | null; model: string | null; symbols: string[]; depth: string; question: string; generated_at: string; seconds: number;
};
export type Compare = { columns: { symbol: string; name: string; currency: string; metrics: Record<string, DataPoint>; missing: Missing[] }[]; ranks: Record<string, Record<string, number>>; notes: string[]; errors: { symbol: string; reason: string }[] };
export type Event = { kind: string; title: string; date: string; time: string | null; timezone: string | null; source: string; url: string; symbol: string | null; retrieved_at: string; occurred: boolean; note: string | null; importance: number };
