"use client";
import { Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Spark } from "@/components/charts";
import { Lookup } from "@/components/shell";
import { Delta, Empty, FailOf, Fig, Out, Page, Panel, Skel } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { ago, money, n, pct, when } from "@/lib/fmt";
import type { Err, Quote, Return } from "@/lib/types";

type Item = { symbol: string; name: string; note: string; quote: Quote | Err; returns: Return[] | null; spark: number[]; news: { title: string; url: string; publisher: string; published_at: string | null }[]; next_earnings?: { date: string; source: string } | null; results?: { period: string; revenue: number | null; revenue_growth: number | null; net_income: number | null; eps: number | null; currency: string; url: string | null } };
export default function Watchlist() {
  const { data, error, mutate, isValidating } = useApi<{ items: Item[]; retrieved_at: string }>("/watchlist", { refreshInterval: 120000, keepPreviousData: true }), [e, setE] = useState("");
  const add = async (s: string) => { try { await call("/watchlist", "POST", { symbol: s }); setE(""); await mutate(); } catch (x) { setE((x as Error).message); } };
  return (
    <Page title="Watchlist" sub={data && `Retrieved ${when(data.retrieved_at)}`}>
      <Lookup id="watch" placeholder="Add a company or fund" onPick={(h) => add(h.symbol)} />{e && <p role="alert" className="text-down">{e}</p>}
      {error ? <Panel><FailOf e={error} retry={() => mutate()} /></Panel> : !data ? <Panel><Skel rows={8} /></Panel> : !data.items.length ? <Panel><Empty title={isValidating ? "Loading" : "Your watchlist is empty"}>Add a company above to follow its price, results, earnings dates and news in one place.</Empty></Panel> :
        <ul className="space-y-3">{data.items.map((i) => <li key={i.symbol}><Panel><div className="grid gap-x-8 gap-y-4 lg:grid-cols-[1.15fr_1fr_1.5fr_32px]">
          <div><Link href={i.name.endsWith(" fund") ? `/etfs?symbols=${i.symbol}` : `/stocks/${i.symbol}`} className="text-base font-semibold hover:underline">{i.symbol}</Link><p className="truncate text-soft">{i.name}</p><div className="mt-2 flex flex-wrap items-center gap-3">{"price" in i.quote ? <><Fig p={i.quote.price} className="text-xl font-semibold" /><Delta v={i.quote.change_pct} /></> : <span className="text-[13px] text-faint">{i.quote.error} {i.quote.fix}</span>}<Spark data={i.spark} up={i.spark.length ? i.spark.at(-1)! >= i.spark[0] : null} /></div>{i.returns && <p className="mt-1.5 flex gap-4 text-[13px]">{i.returns.map((r) => <span key={r.window}><span className="text-faint">{r.window} </span><Delta v={r.pct} d={1} /></span>)}</p>}</div>
          <div className="text-[13px]"><h3 className="mb-1 font-medium">{i.results ? <>Latest results, {i.results.period}</> : "Latest results"}</h3>{i.results ? <dl className="num space-y-0.5">{i.results.revenue != null && <div className="flex justify-between"><dt className="text-soft">Revenue</dt><dd>{money(i.results.revenue, i.results.currency)}{i.results.revenue_growth != null && ` (${pct(i.results.revenue_growth, 1, true)})`}</dd></div>}{i.results.net_income != null && <div className="flex justify-between"><dt className="text-soft">Net income</dt><dd>{money(i.results.net_income, i.results.currency)}</dd></div>}{i.results.eps != null && <div className="flex justify-between"><dt className="text-soft">EPS</dt><dd>{n(i.results.eps)}</dd></div>}</dl> : <p className="text-soft">No company results for this symbol.</p>}{i.results?.url && <Out href={i.results.url} className="text-soft">SEC filing</Out>}<p className="mt-2"><span className="text-soft">Next earnings: </span>{i.next_earnings ? `${when(i.next_earnings.date)}, per ${i.next_earnings.source}` : "no date available"}</p></div>
          <div className="text-[13px]"><h3 className="mb-1 font-medium">Recent news</h3>{i.news.length ? <ul className="space-y-1.5">{i.news.map((x, j) => <li key={j}><Out href={x.url}>{x.title}</Out> <span className="text-faint">{x.publisher}, {ago(x.published_at)}</span></li>)}</ul> : <p className="text-soft">Nothing recent from the connected sources.</p>}<Note i={i} /></div>
          <button className="icon-btn" aria-label={`Remove ${i.symbol}`} onClick={async () => { await call(`/watchlist/${i.symbol}`, "DELETE").catch(() => null); void mutate(); }}><Trash2 className="size-4" /></button></div></Panel></li>)}</ul>}
    </Page>
  );
}
function Note({ i }: { i: Item }) {
  const [v, setV] = useState(i.note), [s, setS] = useState("");
  return <label className="mt-3 block"><span className="sr-only">Your note on {i.symbol}</span><input className="field w-full py-1.5 text-[13px]" placeholder="Your research note" value={v} maxLength={1000} onChange={(e) => { setV(e.target.value); setS(""); }} onBlur={async () => { if (v !== i.note) { try { await call(`/watchlist/${i.symbol}`, "PATCH", { symbol: i.symbol, note: v }); i.note = v; setS("Saved"); } catch { setS("Couldn\u2019t save this note"); } } }} /><span role="status" className="text-xs text-faint">{s}</span></label>;
}
