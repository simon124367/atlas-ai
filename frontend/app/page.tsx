"use client";
import { RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Rich } from "@/components/answer";
import { PriceChart, Spark } from "@/components/charts";
import { EventList } from "@/components/events";
import { FeedStatus, StoryRow } from "@/components/news";
import { Delta, Empty, Fail, FailOf, Fig, FreshMark, Out, Page, Panel, Skel, Src, cx } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { FRESH, value, when } from "@/lib/fmt";
import type { Event, MarketRow, NewsFeed, Quote, Return, Series, Source } from "@/lib/types";

type Brief = { day: string; engine: string; generated_at: string; gaps: string[]; removed: number; sections: { heading: string; body: string; sources: Source[] }[] };

export default function Dashboard() {
  const mk = useApi<{ rows: MarketRow[] }>("/market/overview", { refreshInterval: 90000 });
  const [sel, setSel] = useState("sp500");
  return (
    <Page title="Markets" sub="Select any figure to see its source, timing and cross-checks.">
      <Legend />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)]">
        <Board q={mk} sel={sel} onSel={setSel} />
        <div className="min-w-0 space-y-4"><Detail row={mk.data?.rows.find((r) => r.id === sel)} id={sel} /><Sectors /><Watch /><Upcoming /></div>
      </div>
      <Briefing />
      <TopNews />
    </Page>
  );
}

const Legend = () => <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-soft">{(["live", "delayed", "eod", "periodic", "stale"] as const).map((f) => <li key={f} className="flex items-center gap-1.5"><FreshMark f={f} />{FRESH[f]}</li>)}<li className="flex items-center gap-1.5"><FreshMark f="eod" conflict />Sources disagree</li></ul>;

function Board({ q, sel, onSel }: { q: ReturnType<typeof useApi<{ rows: MarketRow[] }>>; sel: string; onSel: (s: string) => void }) {
  const groups = [...new Set(q.data?.rows.map((r) => r.group))];
  return (
    <Panel title="Overview" flush action={<button className="icon-btn" aria-label="Refresh market data" onClick={() => q.mutate()}><RefreshCw className={cx("size-4", q.isValidating && "animate-spin")} /></button>}>
      {q.error && !q.data ? <div className="p-4"><FailOf e={q.error} retry={() => q.mutate()} /></div> : !q.data ? <div className="p-4"><Skel rows={14} h={20} /></div> :
        <table className="tbl"><thead><tr><th>Indicator</th><th className="r">Latest</th><th className="r">Change</th><th className="r hidden sm:table-cell">Previous close</th><th className="r hidden md:table-cell">1 month</th><th className="r hidden md:table-cell">1 year</th><th className="hidden w-24 sm:table-cell"><span className="sr-only">Trend</span></th></tr></thead>
          {groups.map((g) => <tbody key={g}><tr><th scope="rowgroup" colSpan={7} className="!border-line/60 !pb-1 !pt-3 !font-semibold !text-ink">{g}</th></tr>
            {q.data!.rows.filter((r) => r.group === g).map((r) => <MRow key={r.id} r={r} on={sel === r.id} pick={() => onSel(r.id)} />)}</tbody>)}
        </table>}
    </Panel>
  );
}
function MRow({ r, on, pick }: { r: MarketRow; on: boolean; pick: () => void }) {
  if (!r.value) return <tr><td className="text-soft">{r.label}</td><td colSpan={6}><Fail compact error={r.error ?? "Not available."} fix={r.fix} /></td></tr>;
  const ret = (w: string) => r.returns?.find((x) => x.window === w)?.pct;
  const pts = r.value.unit === "pct";
  return (
    <tr className={cx("transition-colors hover:bg-raised/60", on && "bg-raised")}>
      <td><button onClick={pick} aria-pressed={on} className="text-left font-medium hover:text-accent">{r.label}</button></td>
      <td className="r"><Fig p={r.value} /></td>
      <td className="r">{pts ? <Delta v={r.change} unit="pts" /> : <Delta v={r.change_pct} />}</td>
      <td className="num r hidden text-soft sm:table-cell">{r.prev_close == null ? "n/a" : value(r.prev_close, r.value.unit, r.value.currency)}</td>
      <td className="r hidden md:table-cell">{pts ? <span className="text-faint">n/a</span> : <Delta v={ret("1M")} d={1} />}</td>
      <td className="r hidden md:table-cell">{pts ? <span className="text-faint">n/a</span> : <Delta v={ret("1Y")} d={1} />}</td>
      <td className="hidden sm:table-cell"><Spark data={r.spark ?? []} up={r.spark?.length ? r.spark.at(-1)! >= r.spark[0] : null} /></td>
    </tr>
  );
}
function Detail({ row, id }: { row?: MarketRow; id: string }) {
  const { data, error, mutate } = useApi<{ series: Series; returns: Return[] }>(`/market/series/${id}`);
  return (
    <Panel title={row?.label ?? "History"} note={row?.value?.note}>
      {error ? <FailOf e={error} retry={() => mutate()} /> : !data ? <div className="skeleton h-[250px]" /> : <div className="space-y-3">
        <PriceChart series={data.series} unit={data.series.unit === "pct" ? "pct" : data.series.unit} height={220} />
        {data.returns.length > 0 && <dl className="flex flex-wrap gap-x-5 gap-y-1 text-[13px]">{data.returns.filter((r) => r.pct != null).map((r) => <div key={r.window} className="flex gap-1.5"><dt className="text-faint">{r.window}</dt><dd><Delta v={r.pct} d={1} /></dd></div>)}</dl>}
        <Src name={data.series.source} url={data.series.source_url} at={data.series.retrieved_at} fresh={data.series.freshness} /></div>}
    </Panel>
  );
}
function Sectors() {
  const { data, error } = useApi<{ rows: { symbol: string; sector: string; change_pct: number; price: Quote["price"] }[]; method: string }>("/market/sectors");
  const max = Math.max(1, ...(data?.rows.map((r) => Math.abs(r.change_pct)) ?? []));
  return (
    <Panel title="Sectors today" note={data?.method}>
      {error ? <FailOf e={error} /> : !data ? <Skel rows={6} /> : <ul className="space-y-1.5 text-[13px]">{data.rows.map((r) => <li key={r.symbol} className="grid grid-cols-[minmax(0,1fr)_1fr_70px] items-center gap-3"><Link href={`/etfs?symbols=${r.symbol}`} className="truncate hover:underline">{r.sector}</Link>
        <span aria-hidden className="grid grid-cols-2"><span className="flex justify-end border-r border-faint">{r.change_pct < 0 && <span className="h-2.5 rounded-l-[3px] bg-down" style={{ width: `${(-r.change_pct / max) * 100}%` }} />}</span><span>{r.change_pct > 0 && <span className="block h-2.5 rounded-r-[3px] bg-up" style={{ width: `${(r.change_pct / max) * 100}%` }} />}</span></span><Delta v={r.change_pct} className="justify-end" /></li>)}</ul>}
    </Panel>
  );
}
function Briefing() {
  const { data, error, mutate } = useApi<Brief>("/market/briefing"), [busy, setBusy] = useState(false);
  const again = async () => { setBusy(true); try { await mutate(call<Brief>("/market/briefing?refresh=true"), { revalidate: false }); } catch { /* shown below */ } finally { setBusy(false); } };
  return (
    <Panel title="Daily briefing" note={data && `Prepared ${when(data.generated_at)}. ${data.engine === "ai" ? "Written by an AI model, with every figure checked against its source." : "Assembled by fixed rules. Add an AI model key for written analysis."}`} action={<button className="btn" onClick={again} disabled={busy || !data}><RefreshCw className={cx("size-3.5", busy && "animate-spin")} />{busy ? "Updating" : "Update briefing"}</button>}>
      {error ? <FailOf e={error} retry={() => mutate()} /> : !data ? <div className="grid gap-8 md:grid-cols-2"><Skel rows={6} /><Skel rows={6} /></div> :
        <div className="gap-x-10 md:columns-2">{data.sections.map((s) => <section key={s.heading} className="mb-6 break-inside-avoid"><h3 className="mb-1.5 font-semibold">{s.heading}</h3><Rich text={s.body} sources={s.sources} />
          {s.sources.length > 0 && <p className="mt-2 text-xs text-faint">Sources: {[...new Map(s.sources.map((x) => [x.source, x])).values()].slice(0, 5).map((x, i) => <span key={x.n}>{i > 0 && ", "}{x.url ? <Out href={x.url}>{x.source}</Out> : x.source}</span>)}</p>}</section>)}</div>}
    </Panel>
  );
}
function TopNews() {
  const { data, error, mutate } = useApi<NewsFeed>("/news", { refreshInterval: 600000 });
  return <Panel title="Market news" action={<Link href="/news" className="link text-[13px] text-soft">All news</Link>}>{error ? <FailOf e={error} retry={() => mutate()} /> : !data ? <Skel rows={8} /> : <><ul className="-mt-3 divide-y divide-line">{[...data.stories].sort((a, b) => Number(b.official) + b.independent_count - Number(a.official) - a.independent_count).slice(0, 8).map((s) => <StoryRow key={s.id} s={s} compact />)}</ul><FeedStatus f={data} /></>}</Panel>;
}
function Watch() {
  const { data: syms } = useApi<string[]>("/watchlist/symbols");
  const { data: q } = useApi<Record<string, Quote & { error?: string }>>(syms?.length ? `/quotes?symbols=${syms.join(",")}` : null);
  return <Panel title="Watchlist" action={<Link href="/watchlist" className="link text-[13px] text-soft">Open</Link>}>{!syms ? <Skel rows={3} /> : !syms.length ? <Empty title="Nothing here yet"><Link href="/watchlist" className="link">Add companies you want to follow</Link></Empty> :
    <ul className="space-y-1.5">{syms.map((s) => <li key={s} className="grid grid-cols-[1fr_auto_76px] items-center gap-3"><Link href={`/stocks/${s}`} className="font-medium hover:underline">{s}</Link>{!q ? <span className="skeleton h-4 w-16" /> : q[s]?.price ? <Fig p={q[s].price} /> : <span className="text-xs text-faint">No price</span>}<Delta v={q?.[s]?.change_pct} className="justify-end" /></li>)}</ul>}</Panel>;
}
function Upcoming() {
  const { data, error } = useApi<{ events: Event[]; errors: { source: string; reason: string }[] }>("/calendar?days=21");
  return <Panel title="Economic calendar" note="Times are US Eastern" action={<Link href="/economy" className="link text-[13px] text-soft">Full calendar</Link>}>{error ? <FailOf e={error} /> : !data ? <Skel rows={5} /> : <EventList events={data.events.filter((e) => !e.occurred && e.importance > 1).slice(0, 7)} errors={data.errors} />}</Panel>;
}
