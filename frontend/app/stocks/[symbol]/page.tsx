"use client";
import { FileText, MessageSquare, Star, X } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Bars, Lines, PriceChart, Shares } from "@/components/charts";
import { FeedStatus, StoryRow } from "@/components/news";
import { Lookup } from "@/components/shell";
import { Delta, Empty, FailOf, Fig, Out, Page, Panel, Pop, Skel, Src, Tabs, cx } from "@/components/ui";
import { ApiError, call, useApi } from "@/lib/api";
import { big, money, n, pct, when } from "@/lib/fmt";
import type { Article, Bar, Cell, Compare, DataPoint, Missing, NewsFeed, Period, Quote, Return, Series } from "@/lib/types";

type Filing = { form: string; filed: string; period: string; url: string; description: string; index_url: string };
type Stock = { profile: { symbol: string; name: string; exchange: string; industry: string; sector: string | null; website: string | null; investor_website: string | null; sec_url: string; filings: Filing[]; links: { name: string; why: string; url: string }[]; retrieved_at: string; fiscal_year_end: string };
  valuation: { quote: Quote | null; metrics: Record<string, DataPoint>; summary: Record<string, DataPoint>; missing: Missing[]; errors: { source: string; reason: string; fix: string | null }[] }; currency: string; taxonomy: string };
type Biz = { description: string | null; risks: string[]; segments: Record<string, { name: string; value: number; growth: number | null; period_end: string; days: number }[]>; segments_source?: string; source: { title: string; url: string; filed: string } };
type Fin = { annual: Period[]; quarterly: Period[]; currency: string; retrieved_at: string };
const TABS = [["overview", "Overview"], ["financials", "Financials"], ["earnings", "Earnings"], ["compare", "Competitors"], ["news", "News"], ["filings", "Filings"]] as const;
type Tab = (typeof TABS)[number][0];

export default function StockPage() {
  const s = String(useParams().symbol).toUpperCase(), r = useRouter(), [tab, setTab] = useState<Tab>("overview");
  const { data, error, mutate } = useApi<Stock>(`/stocks/${s}`);
  useEffect(() => { const h = location.hash.slice(1); if (TABS.some(([k]) => k === h)) setTab(h as Tab); }, []);
  const go = (t: Tab) => { setTab(t); history.replaceState(null, "", "#" + t); };
  if (error) return <Page title={s}>{error.status === 404 ? <Empty title={error.message}>Check the ticker, or search by company name above. If it&apos;s a fund, open it under <Link className="link" href={`/etfs?symbols=${s}`}>ETFs</Link>.</Empty> : <Panel><FailOf e={error} retry={() => mutate()} /></Panel>}</Page>;
  const p = data?.profile, q = data?.valuation.quote;
  return (
    <Page title={p ? <>{p.name} <span className="num font-normal text-soft">{p.symbol}</span></> : s} sub={p && `${p.exchange}. ${p.industry ?? "Industry not stated"}${p.sector ? `, ${p.sector.toLowerCase()} sector` : ""}.`}
      action={<div className="flex flex-wrap gap-2"><WatchBtn s={s} /><button className="btn" onClick={() => r.push(`/research?q=${encodeURIComponent(`Research ${s}`)}`)}><MessageSquare className="size-3.5" />Ask about {s}</button><MakeReport s={s} /></div>}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        {!data ? <div className="skeleton h-10 w-56" /> : q ? <p className="flex items-baseline gap-3"><Fig p={q.price} className="text-[34px] font-semibold leading-none" /><Delta v={q.change_pct} className="text-base" /><span className="num text-soft">Previous close {q.prev_close ? money(q.prev_close) : "not available"}</span></p>
          : <div><p className="text-soft">No share price available</p>{data.valuation.errors.slice(0, 2).map((e, i) => <p key={i} className="text-xs text-faint">{e.reason} {e.fix}</p>)}</div>}
        <Tabs label="Company sections" value={tab} onChange={go} items={TABS} />
      </div>
      {tab === "overview" && <Overview s={s} d={data} />}{tab === "financials" && <Financials s={s} />}{tab === "earnings" && <Earnings s={s} />}{tab === "compare" && <Competitors s={s} />}{tab === "news" && <News s={s} />}{tab === "filings" && <Filings d={data} />}
    </Page>
  );
}

function WatchBtn({ s }: { s: string }) {
  const { data, mutate } = useApi<string[]>("/watchlist/symbols"), on = !!data?.includes(s), [e, setE] = useState("");
  return <button className="btn" aria-pressed={on} disabled={!data} title={e || undefined} onClick={async () => { try { await (on ? call(`/watchlist/${s}`, "DELETE") : call("/watchlist", "POST", { symbol: s })); setE(""); } catch (x) { setE((x as Error).message); } void mutate(); }}><Star className={cx("size-3.5", on && "fill-accent text-accent")} />{e ? "Couldn\u2019t save" : on ? "On watchlist" : "Add to watchlist"}</button>;
}
function MakeReport({ s }: { s: string }) {
  const r = useRouter(), [b, setB] = useState(false);
  return <button className="btn" disabled={b} onClick={async () => { setB(true); try { const { id } = await call<{ id: number }>("/reports", "POST", { symbol: s }); r.push(`/reports/${id}`); } catch { setB(false); } }}><FileText className="size-3.5" />Create report</button>;
}

const RANGES = [["1W", "1W"], ["1M", "1M"], ["3M", "3M"], ["6M", "6M"], ["1Y", "1Y"], ["5Y", "5Y"], ["MAX", "Max"]] as const;
function PricePanel({ s }: { s: string }) {
  const [rng, setRng] = useState<string>("1Y"), [candles, setC] = useState(false);
  const { data, error, mutate } = useApi<{ series: Series; bars: Bar[] }>(`/stocks/${s}/history?range=${rng}`), perf = useApi<{ rows: Return[] }>(`/stocks/${s}/performance`);
  return (
    <Panel title="Price history" action={<div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1"><Tabs label="Time range" value={rng} onChange={setRng} items={RANGES} /><label className="flex items-center gap-1.5 text-[13px] text-soft"><input type="checkbox" checked={candles} onChange={(e) => setC(e.target.checked)} disabled={!data?.bars.length} className="accent-accent" />Candles</label></div>}>
      {error ? <FailOf e={error} retry={() => mutate()} /> : !data ? <div className="skeleton h-[344px]" /> : <div className="space-y-2"><PriceChart series={data.series} bars={data.bars} candles={candles} /><Src name={data.series.source} url={data.series.source_url} at={data.series.retrieved_at} fresh={data.series.freshness} note={data.series.note} /></div>}
      {perf.data && <dl className="mt-3 grid grid-cols-4 gap-y-2 border-t border-line pt-3 text-[13px] sm:grid-cols-8">{perf.data.rows.map((r) => <div key={r.window} title={r.pct == null ? "No source covers this whole period" : `Since ${r.from}, ${r.source}`}><dt className="text-faint">{r.window}</dt><dd><Delta v={r.pct} d={1} /></dd></div>)}</dl>}
    </Panel>
  );
}
const GROUPS: [string, string[]][] = [["Valuation", ["market_cap", "ev", "pe", "forward_pe", "ps", "pb", "ev_ebitda", "dividend_yield", "fcf_yield"]], ["Income, last 12 months", ["revenue", "revenue_growth_annual", "revenue_growth_quarter", "operating_income", "net_income", "gross_margin", "operating_margin", "net_margin"]], ["Cash and balance sheet", ["operating_cash_flow", "free_cash_flow", "cash", "short_investments", "total_debt", "debt_to_equity", "equity", "shares"]], ["Returns", ["roe", "roic", "fcf_margin"]]];

function Overview({ s, d }: { s: string; d?: Stock }) {
  const biz = useApi<Biz>(`/stocks/${s}/business`), peers = useApi<{ symbols: string[]; method: string }>(`/stocks/${s}/peers`);
  const m = d ? { ...d.valuation.summary, ...d.valuation.metrics } : {}, miss = new Map(d?.valuation.missing.map((x) => [x.metric, x]));
  const seg = biz.data?.segments ?? {}, cur = d?.currency ?? "USD";
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <div className="min-w-0 space-y-4"><PricePanel s={s} />
        <Panel title="What the company does">{biz.error ? <FailOf e={biz.error} retry={() => biz.mutate()} /> : !biz.data ? <Skel rows={6} /> : <div className="space-y-3">{(biz.data.description ?? "The business section of the annual report could not be read. Open the filing below.").split("\n\n").map((x, i) => <p key={i} className="max-w-[78ch] leading-relaxed">{x}</p>)}<Src name={biz.data.source.title} url={biz.data.source.url} note="Text is quoted from the filing." /></div>}</Panel>
        {biz.data && Object.keys(seg).length > 0 && <Panel title="Where revenue comes from" note={`Year or period ended ${when(Object.values(seg)[0][0]?.period_end)}. ${biz.data.segments_source ? `From ${biz.data.segments_source}.` : "From tagged figures in the filing. Overlapping categories can add to more than the total."}`}><div className="grid gap-8 md:grid-cols-2">{([["segment", "By segment"], ["product", "By product or service"], ["geography", "By geography"]] as const).filter(([k]) => seg[k]?.length).map(([k, l], i) => { const by = new Map(seg[k].map((r) => [r.name, r])); return <div key={k}><h3 className="mb-2 font-medium">{l}</h3><Shares color={["#338ced", "#00a888", "#d28e05"][i]} rows={seg[k].slice(0, 8).map((r) => ({ name: r.name, weight: r.value }))} right={(r) => money(r.weight, cur) + (by.get(r.name)?.growth != null ? ` (${pct(by.get(r.name)!.growth!, 0, true)})` : "")} /></div>; })}</div><p className="mt-3 text-xs text-faint">Percentages in brackets are growth from a year earlier.</p></Panel>}
        {!!biz.data?.risks.length && <Panel title="Risks the company reports" note="Headings from the risk section of its annual report"><ul className="list-disc space-y-1.5 pl-5 marker:text-faint">{biz.data.risks.map((x, i) => <li key={i} className="max-w-[85ch]">{x}</li>)}</ul></Panel>}
      </div>
      <div className="min-w-0 space-y-4">
        <Panel title="Key figures" note="Select a figure to see its source" flush>{!d ? <div className="p-4"><Skel rows={14} /></div> : GROUPS.map(([g, ks]) => <div key={g} className="border-b border-line px-4 py-3 last:border-0"><h3 className="mb-1.5 font-medium">{g}</h3><dl className="space-y-1">{ks.filter((k) => m[k] || miss.has(k)).map((k) => <div key={k} className="flex items-baseline justify-between gap-3"><dt className="text-soft">{m[k]?.label ?? miss.get(k)!.label}</dt><dd>{m[k] ? <Fig p={m[k]} /> : <Pop label={`Why ${miss.get(k)!.label} is missing`} className="text-[13px] text-faint underline decoration-dotted underline-offset-4" body={<><p>{miss.get(k)!.reason}</p>{miss.get(k)!.fix && <p className="mt-1 text-soft">{miss.get(k)!.fix}</p>}</>}>Not available</Pop>}</dd></div>)}</dl></div>)}</Panel>
        <Panel title="Competitors" note={peers.data?.method}>{!peers.data ? <Skel rows={2} /> : peers.data.symbols.length ? <ul className="flex flex-wrap gap-2">{peers.data.symbols.map((x) => <li key={x}><Link className="btn num" href={`/stocks/${x}`}>{x}</Link></li>)}</ul> : <p className="text-soft">Use the Competitors tab to choose companies.</p>}</Panel>
        <Sentiment s={s} />
        {d && <Panel title="Look elsewhere" note="Sites ATLAS can't collect from, linked for convenience"><ul className="flex flex-wrap gap-x-4 gap-y-1.5 text-[13px]">{d.profile.investor_website && <li><Out href={d.profile.investor_website}>Investor relations</Out></li>}{d.profile.website && <li><Out href={d.profile.website}>Company website</Out></li>}<li><Out href={d.profile.sec_url}>SEC EDGAR</Out></li>{d.profile.links.map((l) => <li key={l.name} title={l.why}><Out href={l.url}>{l.name}</Out></li>)}</ul></Panel>}
      </div>
    </div>
  );
}
function Sentiment({ s }: { s: string }) {
  const { data, error } = useApi<{ posts: Article[]; sample: number; positive: number; negative: number; neutral: number; method: string; retrieved_at: string }>(`/stocks/${s}/sentiment`);
  return <Panel title="Community mood" note="Opinions from social media, not facts about the company">{error ? <FailOf e={error} /> : !data ? <Skel rows={3} /> : !data.sample ? <p className="text-soft">No recent posts were found.</p> : <><p className="num">{data.positive} positive, {data.negative} negative, {data.neutral} neutral, from {data.sample} posts this week</p><ul className="my-2 space-y-1.5 text-[13px]">{data.posts.slice(0, 4).map((p) => <li key={p.id}><Out href={p.url}>{p.title}</Out> <span className="text-faint">{p.publisher}</span></li>)}</ul><p className="text-xs text-faint">{data.method}</p></>}</Panel>;
}

const LINES: [string, string, "money" | "pct" | "ps" | "sh"][] = [["revenue", "Revenue", "money"], ["revenue_growth", "Revenue growth", "pct"], ["gross_profit", "Gross profit", "money"], ["operating_income", "Operating income", "money"], ["net_income", "Net income", "money"], ["eps", "Diluted EPS", "ps"], ["diluted_shares", "Diluted shares", "sh"], ["gross_margin", "Gross margin", "pct"], ["operating_margin", "Operating margin", "pct"], ["net_margin", "Net margin", "pct"], ["operating_cash_flow", "Operating cash flow", "money"], ["capex", "Capital expenditure", "money"], ["free_cash_flow", "Free cash flow", "money"], ["cash", "Cash", "money"], ["total_debt", "Total debt", "money"], ["equity", "Shareholders\u2019 equity", "money"]];
const cellText = (c: Cell, k: string, cur: string) => (!c ? "Not reported" : k === "money" ? money(c.value, cur) : k === "pct" ? pct(c.value, 1) : k === "ps" ? n(c.value) : big(c.value));

function CellFig({ c, label, period, kind, cur, at }: { c: Cell; label: string; period: string; kind: string; cur: string; at: string }) {
  if (!c) return <span className="text-faint" title="Not tagged in the filings">n/a</span>;
  const p: DataPoint = { metric: label, label: `${label}, ${period}`, value: c.value, unit: { money: cur, pct: "pct", ps: `${cur}/share`, sh: "shares" }[kind]!, currency: cur, provider: "sec", source: `SEC EDGAR${c.form ? `, Form ${c.form}` : ""}`, source_url: c.url, retrieved_at: at, period, as_of: null, published_at: c.filed, basis: c.basis, freshness: "periodic", note: c.note, conflict: null };
  return <Fig p={p} text={cellText(c, kind, cur)} className={c.basis === "calculated" ? "italic" : ""} />;
}
function Financials({ s }: { s: string }) {
  const { data, error, mutate } = useApi<Fin>(`/stocks/${s}/financials`), [mode, setMode] = useState<"annual" | "quarterly">("annual");
  const rows = useMemo(() => (data ? data[mode].slice(mode === "annual" ? -8 : -10) : []), [data, mode]);
  if (error) return <Panel><FailOf e={error} retry={() => mutate()} /></Panel>;
  if (!data) return <Panel><Skel rows={12} /></Panel>;
  const cur = data.currency, chart = (ks: string[]) => rows.map((r) => ({ p: r.period, ...Object.fromEntries(ks.map((k) => [k, r.cells[k]?.value ?? null])) })), warn = rows.find((r) => r.split_warning);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><Tabs label="Reporting period" value={mode} onChange={setMode} items={[["annual", "Annual"], ["quarterly", "Quarterly"]]} /><Src name="SEC EDGAR" at={data.retrieved_at} fresh="periodic" /></div>
      {warn && <p className="text-[13px] text-warn">{warn.period}: {warn.split_warning}</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Revenue and net income"><Bars rows={chart(["revenue", "net_income"])} x="p" keys={[{ key: "revenue", label: "Revenue" }, { key: "net_income", label: "Net income" }]} fmt={(v) => money(v, cur)} /></Panel>
        <Panel title="Margins"><Lines dots rows={chart(["gross_margin", "operating_margin", "net_margin"])} x="p" keys={[{ key: "gross_margin", label: "Gross" }, { key: "operating_margin", label: "Operating" }, { key: "net_margin", label: "Net" }]} fmt={(v) => pct(v, 0)} /></Panel>
        <Panel title="Cash flow"><Bars rows={chart(["operating_cash_flow", "free_cash_flow"])} x="p" keys={[{ key: "operating_cash_flow", label: "Operating cash flow" }, { key: "free_cash_flow", label: "Free cash flow" }]} fmt={(v) => money(v, cur)} /></Panel>
        <Panel title="Cash and debt"><Bars rows={chart(["cash", "total_debt"])} x="p" keys={[{ key: "cash", label: "Cash" }, { key: "total_debt", label: "Total debt" }]} fmt={(v) => money(v, cur)} /></Panel>
      </div>
      <Panel title={mode === "annual" ? "Annual results" : "Quarterly results"} note="Italic figures are calculated. The rest are as reported. Select one to open its filing" flush><div className="overflow-x-auto"><table className="tbl num"><thead><tr><th className="sticky left-0 bg-surface">{cur}</th>{rows.map((r) => <th key={r.end} className="r" title={`Ended ${r.end}`}>{r.period}</th>)}</tr></thead><tbody>{LINES.map(([k, l, t]) => <tr key={k}><td className="sticky left-0 whitespace-nowrap bg-surface text-soft">{l}</td>{rows.map((r) => <td key={r.end} className="r"><CellFig c={r.cells[k]} label={l} period={r.period} kind={t} cur={cur} at={data.retrieved_at} /></td>)}</tr>)}</tbody></table></div></Panel>
    </div>
  );
}

type Earn = { name: string; currency: string; quarters: Period[]; notes: string[]; retrieved_at: string; next: { date: string; hour: string | null; eps_estimate: number | null; revenue_estimate: number | null; source: string; note: string; retrieved_at: string } | null; surprises: { rows: { period: string; actual: number | null; estimate: number | null; surprise_pct: number | null }[]; source: string; note: string; retrieved_at: string } | null;
  release: { filed: string; url: string; guidance: string[]; commentary: string[]; positive: string[]; negative: string[] } | null; analysis: { period: string; end: string; summary: string[]; positive: string[]; negative: string[]; uncertain: string[]; questions: string[]; method: string } | null };
const Bul = ({ items, none }: { items: string[]; none: string }) => items.length ? <ul className="list-disc space-y-1.5 pl-5 marker:text-faint">{items.map((x, i) => <li key={i}>{x}</li>)}</ul> : <p className="text-soft">{none}</p>;
function Earnings({ s }: { s: string }) {
  const { data: d, error, mutate } = useApi<Earn>(`/stocks/${s}/earnings`), r = useRouter();
  if (error) return <Panel><FailOf e={error} retry={() => mutate()} /></Panel>;
  if (!d) return <Panel><Skel rows={12} /></Panel>;
  const q = d.quarters.at(-1), y = q && d.quarters.find((x) => Math.abs(+new Date(q.end) - +new Date(x.end) - 365 * 864e5) < 15 * 864e5), p = d.quarters.at(-2), a = d.analysis, cur = d.currency;
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <div className="min-w-0 space-y-4">
        {a && <Panel title={`${a.period} in brief`} note={`Quarter ended ${when(a.end)}. ${a.method}`} action={<button className="btn" onClick={() => r.push(`/research?q=${encodeURIComponent(`Summarize the latest earnings report from ${s}`)}`)}><MessageSquare className="size-3.5" />Ask about this</button>}><p className="max-w-[78ch] text-[15px] leading-relaxed">{a.summary.join(" ")}</p></Panel>}
        {q && <Panel title="Reported results" note="Figures from SEC filings" flush><div className="overflow-x-auto"><table className="tbl num"><thead><tr><th>{cur}</th><th className="r">{q.period}</th><th className="r">{p?.period ?? "Previous quarter"}</th><th className="r">{y?.period ?? "Year earlier"}</th><th className="r">Change in a year</th></tr></thead><tbody>{LINES.filter(([k]) => !["revenue_growth", "diluted_shares", "equity"].includes(k)).map(([k, l, t]) => { const c = q.cells[k], o = y?.cells[k]; return <tr key={k}><td className="text-soft">{l}</td>{[q, p, y].map((z, i) => <td key={i} className="r">{z ? <CellFig c={z.cells[k]} label={l} period={z.period} kind={t} cur={cur} at={d.retrieved_at} /> : "n/a"}</td>)}<td className="r">{c && o ? t === "pct" ? <Delta v={c.value - o.value} unit="pts" d={1} /> : o.value > 0 ? <Delta v={(c.value / o.value - 1) * 100} d={1} /> : <span className="text-faint">n/a</span> : <span className="text-faint">n/a</span>}</td></tr>; })}</tbody></table></div></Panel>}
        <div className="grid gap-4 md:grid-cols-2"><Panel title="Positive developments"><Bul items={[...(a?.positive ?? []), ...(d.release?.positive ?? []).map((x) => `From the release: ${x}`)]} none="None stood out in the comparison." /></Panel><Panel title="Negative developments"><Bul items={[...(a?.negative ?? []), ...(d.release?.negative ?? []).map((x) => `From the release: ${x}`)]} none="None stood out in the comparison." /></Panel></div>
        {d.release && <Panel title="From the official release" note={`Filed ${when(d.release.filed)}. Quoted word for word`}><h3 className="mb-1 font-medium">Guidance, which is a company projection and not a result</h3><Bul items={d.release.guidance} none="No numeric guidance was found in the release. The company may give it on its call instead." /><h3 className="mb-1 mt-4 font-medium">Management comments</h3><Bul items={d.release.commentary} none="No quoted comments were found." /><div className="mt-3"><Src name="Earnings release on SEC EDGAR" url={d.release.url} /></div></Panel>}
      </div>
      <div className="min-w-0 space-y-4">
        <Panel title="Next report">{d.next ? <><p className="text-lg font-semibold">{when(d.next.date)}</p><p className="text-soft">{{ bmo: "Before the market opens", amc: "After the market closes" }[d.next.hour ?? ""] ?? "Time not given"}</p>{(d.next.eps_estimate != null || d.next.revenue_estimate != null) && <p className="num mt-1 text-soft">Analyst estimates: {[d.next.eps_estimate != null && `EPS ${n(d.next.eps_estimate)}`, d.next.revenue_estimate != null && `revenue ${money(d.next.revenue_estimate)}`].filter(Boolean).join(", ")}</p>}<div className="mt-2"><Src name={d.next.source} at={d.next.retrieved_at} note={d.next.note} /></div></> : <p className="text-soft">No date from a connected source. Finnhub (free) supplies earnings dates.</p>}</Panel>
        <Panel title="Results against estimates">{d.surprises ? <><table className="tbl num"><thead><tr><th>Quarter end</th><th className="r">Actual EPS</th><th className="r">Estimate</th><th className="r">Difference</th></tr></thead><tbody>{d.surprises.rows.map((x) => <tr key={x.period}><td>{x.period}</td><td className="r">{x.actual ?? "n/a"}</td><td className="r">{x.estimate ?? "n/a"}</td><td className="r"><Delta v={x.surprise_pct} d={1} /></td></tr>)}</tbody></table><Src name={d.surprises.source} at={d.surprises.retrieved_at} note={d.surprises.note} /></> : <p className="text-soft">Analyst estimates need a licensed source. Add a Finnhub key to see them.</p>}</Panel>
        {a && <><Panel title="Uncertainties"><Bul items={[...a.uncertain, ...d.notes]} none="No data problems were found for this quarter." /></Panel><Panel title="Worth researching further"><Bul items={a.questions} none="" /></Panel></>}
      </div>
    </div>
  );
}

const CMP = ["market_cap", "revenue", "revenue_growth_annual", "revenue_growth_quarter", "gross_margin", "operating_margin", "net_margin", "roe", "roic", "free_cash_flow", "fcf_margin", "cash", "total_debt", "debt_to_equity", "pe", "forward_pe", "ps", "ev_ebitda", "dividend_yield"];
function Competitors({ s }: { s: string }) {
  const peers = useApi<{ symbols: string[]; method: string }>(`/stocks/${s}/peers`), [own, setOwn] = useState<string[] | null>(null);
  const list = own ?? (peers.data ? [s, ...peers.data.symbols.slice(0, 4)] : null);
  const { data, error, isLoading, mutate } = useApi<Compare>(list ? `/compare?symbols=${list.join(",")}` : null, { keepPreviousData: true });
  const best = (k: string, sym: string) => data?.ranks[k]?.[sym] === 1;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">{list?.map((x) => <span key={x} className="btn num !cursor-default">{x}{x !== s && <button aria-label={`Remove ${x}`} onClick={() => setOwn(list.filter((y) => y !== x))}><X className="size-3.5 text-faint hover:text-ink" /></button>}</span>)}{list && list.length < 6 && <div className="w-64"><Lookup id="peer" placeholder="Add a company" onPick={(h) => !list.includes(h.symbol) && setOwn([...list, h.symbol])} /></div>}</div>
      {!own && peers.data && <p className="text-xs text-faint">{peers.data.method}.</p>}
      {error ? <Panel><FailOf e={error as ApiError} retry={() => mutate()} /></Panel> : !data ? <Panel><Skel rows={12} /></Panel> : <>
        <Panel title="Side by side" note="The strongest figure in a row is marked. Valuation is not ranked, because a higher multiple isn't a better company" flush><div className={cx("overflow-x-auto transition-opacity", isLoading && "opacity-50")}><table className="tbl num"><thead><tr><th className="sticky left-0 bg-surface">Figure</th>{data.columns.map((c) => <th key={c.symbol} className="r"><Link className="hover:underline" href={`/stocks/${c.symbol}`}>{c.symbol}</Link></th>)}</tr></thead><tbody>{CMP.filter((k) => data.columns.some((c) => c.metrics[k])).map((k) => <tr key={k}><td className="sticky left-0 whitespace-nowrap bg-surface text-soft">{data.columns.find((c) => c.metrics[k])!.metrics[k].label}</td>{data.columns.map((c) => <td key={c.symbol} className={cx("r", best(k, c.symbol) && "font-semibold text-accent")}>{c.metrics[k] ? <Fig p={c.metrics[k]} /> : <span className="text-faint">n/a</span>}{best(k, c.symbol) && <span className="sr-only"> strongest</span>}</td>)}</tr>)}</tbody></table></div></Panel>
        <div className="grid gap-4 lg:grid-cols-2"><Panel title="What stands out"><Bul items={data.notes} none="Not enough shared data to compare." />{data.errors.map((e) => <p key={e.symbol} className="mt-2 text-[13px] text-warn">{e.symbol}: {e.reason}</p>)}</Panel>
          <Panel title="Profitability"><Bars rows={data.columns.map((c) => ({ p: c.symbol, g: (c.metrics.gross_margin?.value as number) ?? null, o: (c.metrics.operating_margin?.value as number) ?? null, m: (c.metrics.net_margin?.value as number) ?? null }))} x="p" keys={[{ key: "g", label: "Gross margin" }, { key: "o", label: "Operating margin" }, { key: "m", label: "Net margin" }]} fmt={(v) => pct(v, 0)} /></Panel></div></>}
    </div>
  );
}
function News({ s }: { s: string }) {
  const { data, error, mutate } = useApi<NewsFeed>(`/stocks/${s}/news`);
  return <Panel title="Recent news" note="Articles about the same event are grouped">{error ? <FailOf e={error} retry={() => mutate()} /> : !data ? <Skel rows={8} /> : <>{data.stories.length ? <ul className="-mt-3 divide-y divide-line">{data.stories.map((x) => <StoryRow key={x.id} s={x} />)}</ul> : <Empty title="No recent stories">None of the connected sources mention this company right now. A Finnhub or Massive key adds company-specific news.</Empty>}<FeedStatus f={data} /></>}</Panel>;
}
function Filings({ d }: { d?: Stock }) {
  return <Panel title="Official filings" note={d && `SEC EDGAR, retrieved ${when(d.profile.retrieved_at)}`} flush>{!d ? <div className="p-4"><Skel rows={8} /></div> : <div className="overflow-x-auto"><table className="tbl"><thead><tr><th>Form</th><th>Filed</th><th>Period</th><th>Document</th></tr></thead><tbody>{d.profile.filings.map((f, i) => <tr key={i}><td className="font-medium">{f.form}</td><td className="num whitespace-nowrap">{when(f.filed)}</td><td className="num whitespace-nowrap text-soft">{f.period ? when(f.period) : "n/a"}</td><td><Out href={f.url}>{f.description || f.form}</Out></td></tr>)}</tbody></table></div>}</Panel>;
}
