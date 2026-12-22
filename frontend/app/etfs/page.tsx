"use client";
import { X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { PriceChart, Shares } from "@/components/charts";
import { Lookup } from "@/components/shell";
import { Delta, Empty, Fail, FailOf, Fig, Out, Page, Panel, Skel, Src } from "@/components/ui";
import { useApi } from "@/lib/api";
import { money, pct, when } from "@/lib/fmt";
import type { DataPoint, Err, Quote, Return, Series } from "@/lib/types";

type Port = { registrant: string; series: string; as_of: string; net_assets: number; count: number; top: { name: string; weight: number; country: string }[]; top10_weight: number; effective_holdings: number | null; countries: { name: string; weight: number }[]; assets: { name: string; weight: number }[]; index_url: string; retrieved_at: string; note: string };
type Fund = { symbol: string; name: string; portfolio: Port | Err; facts: Record<string, DataPoint>; sectors: { rows: { name: string; weight: number }[]; source: string; retrieved_at: string } | null; needs: string | null; quote: Quote | Err; returns: Return[]; volatility: number | null; history: Series | Err; structure: { label: string; value: string }[];
  distributions: { rows: { ex_date: string; amount: number }[]; source: string; retrieved_at: string } | Err; tracking: { benchmark: string; from: string; to: string; fund_return: number; benchmark_return: number; difference: number; note: string; source: string; url: string } | null };
const bad = (x: object): x is Err => "error" in x;
const SETS: [string, string][] = [["SPY,VOO", "Two S&P 500 funds"], ["VOO,VTI", "Large companies or the whole market"], ["QQQ,VOO", "Nasdaq-100 or S&P 500"], ["SCHD,VTI", "Dividend stocks or the whole market"], ["IWM,VOO", "Small companies or large"]];

export default function P() { return <Suspense><Etfs /></Suspense>; }
function Etfs() {
  const r = useRouter(), syms = (useSearchParams().get("symbols") ?? "").toUpperCase().split(",").filter(Boolean).slice(0, 5), set = (l: string[]) => r.push(l.length ? `/etfs?symbols=${l.join(",")}` : "/etfs");
  const { data, error, mutate } = useApi<{ funds: Fund[]; notes: string[]; errors: { symbol: string; reason: string; fix?: string }[] }>(syms.length ? `/etfs/compare?symbols=${syms.join(",")}` : null, { keepPreviousData: false });
  const F = data?.funds ?? [];
  const row = (l: string, f: (x: Fund) => React.ReactNode) => <tr key={l}><td className="sticky left-0 whitespace-nowrap bg-surface text-soft">{l}</td>{F.map((x) => <td key={x.symbol} className="r">{f(x) ?? <span className="text-faint">n/a</span>}</td>)}</tr>;
  const port = (x: Fund) => (bad(x.portfolio) ? null : x.portfolio), ret = (x: Fund, w: string) => <Delta v={x.returns.find((y) => y.window === w)?.pct} d={1} />;
  return (
    <Page title="ETFs" sub="See what a fund holds, what it costs and how it differs from similar funds.">
      <div className="flex flex-wrap items-center gap-2">{syms.map((s) => <span key={s} className="btn num !cursor-default">{s}<button aria-label={`Remove ${s}`} onClick={() => set(syms.filter((x) => x !== s))}><X className="size-3.5 text-faint hover:text-ink" /></button></span>)}{syms.length < 5 && <div className="w-72"><Lookup id="etf" placeholder={syms.length ? "Add another fund to compare" : "Find a fund by ticker or name"} onPick={(h) => !syms.includes(h.symbol) && set([...syms, h.symbol])} /></div>}</div>
      {!syms.length ? <Panel title="Common comparisons" flush><ul>{SETS.map(([s, l]) => <li key={s} className="border-b border-line/60 last:border-0"><button onClick={() => set(s.split(","))} className="flex w-full items-baseline gap-4 px-4 py-3 text-left transition-colors hover:bg-raised"><span className="num w-28 font-semibold">{s.replace(",", " and ")}</span><span className="text-soft">{l}</span></button></li>)}</ul></Panel>
        : error ? <Panel><FailOf e={error} retry={() => mutate()} /></Panel> : !data ? <Panel><Skel rows={14} /></Panel> : <>
          {data.errors.map((e) => <Panel key={e.symbol}><Fail error={`${e.symbol}: ${e.reason}`} fix={e.fix} /></Panel>)}
          {!F.length && !data.errors.length && <Empty title="No funds to show" />}
          {F.length > 0 && <Panel title={F.length > 1 ? "Side by side" : F[0].name} flush><div className="overflow-x-auto"><table className="tbl num"><thead><tr><th className="sticky left-0 bg-surface">Fund</th>{F.map((f) => <th key={f.symbol} className="r">{f.symbol}</th>)}</tr></thead><tbody>
            {row("Name", (f) => <span className="block min-w-32 whitespace-normal">{f.name}</span>)}{row("Price", (f) => (bad(f.quote) ? null : <Fig p={f.quote.price} />))}{row("Expense ratio", (f) => f.facts.expense_ratio && <Fig p={f.facts.expense_ratio} />)}{row("Yearly cost on $10,000", (f) => f.facts.expense_ratio && money(Number(f.facts.expense_ratio.value) * 100))}
            {row("Assets under management", (f) => f.facts.aum ? <Fig p={f.facts.aum} /> : port(f)?.net_assets ? `${money(port(f)!.net_assets)} at ${when(port(f)!.as_of)}` : null)}{row("Dividend yield", (f) => f.facts.dividend_yield && <Fig p={f.facts.dividend_yield} />)}{row("Holdings", (f) => port(f)?.count.toLocaleString())}{row("Ten largest holdings", (f) => port(f) && pct(port(f)!.top10_weight, 1))}
            {row("Acts like this many equal holdings", (f) => port(f)?.effective_holdings && Math.round(port(f)!.effective_holdings!))}{row("1 month", (f) => ret(f, "1M"))}{row("1 year", (f) => ret(f, "1Y"))}{row("Volatility, yearly", (f) => f.volatility && pct(f.volatility, 1))}
            {row("Compared with its index", (f) => f.tracking && <><Delta v={f.tracking.difference} unit="pts" /> <span className="text-faint">vs {f.tracking.benchmark}</span></>)}{F.some((f) => f.structure.length) && [...new Set(F.flatMap((f) => f.structure.map((s) => s.label)))].map((l) => row(l, (f) => f.structure.find((s) => s.label === l)?.value))}</tbody></table></div></Panel>}
          {F.length > 0 && <Panel title="In plain terms"><ul className="list-disc space-y-1.5 pl-5 marker:text-faint">{data.notes.map((x, i) => <li key={i} className="max-w-[90ch]">{x}</li>)}{F.map((f) => f.tracking && <li key={f.symbol} className="max-w-[90ch]">{f.symbol} returned {pct(f.tracking.fund_return, 1)} while the {f.tracking.benchmark} returned {pct(f.tracking.benchmark_return, 1)} from {when(f.tracking.from)} to {when(f.tracking.to)}. {f.tracking.note} <Out href={f.tracking.url} className="text-soft">{f.tracking.source}</Out></li>)}<li className="max-w-[90ch]">Funds that follow the same index hold nearly the same companies, so cost, size and how each is structured usually matter more than small differences in past returns.</li></ul>{F.find((f) => f.needs) && <p className="mt-3 text-[13px] text-faint">{F.find((f) => f.needs)!.needs}</p>}</Panel>}
          {F.map((f) => <Panel key={f.symbol} title={`${f.symbol} in detail`} note={port(f) && `Holdings on ${when(port(f)!.as_of)}`}><div className="grid gap-x-10 gap-y-8 lg:grid-cols-2">
            <div><h3 className="mb-2 font-medium">Largest holdings</h3>{bad(f.portfolio) ? <Fail error={f.portfolio.error} fix={f.portfolio.fix} /> : <><Shares rows={f.portfolio.top.slice(0, 10)} right={(r) => pct(r.weight)} /><div className="mt-3"><Src name="Form N-PORT, SEC EDGAR" url={f.portfolio.index_url} at={f.portfolio.retrieved_at} note={f.portfolio.note} /></div></>}</div>
            <div className="space-y-7"><div><h3 className="mb-2 font-medium">Sectors</h3>{f.sectors ? <><Shares color="#00a888" rows={f.sectors.rows} /><div className="mt-2"><Src name={f.sectors.source} at={f.sectors.retrieved_at} /></div></> : <p className="text-soft">Sector weights need Alpha Vantage or FMP. See Settings.</p>}</div>{port(f) && <div><h3 className="mb-2 font-medium">Countries</h3><Shares color="#d28e05" rows={port(f)!.countries.slice(0, 6)} right={(r) => pct(r.weight)} /></div>}</div>
            <div><h3 className="mb-2 font-medium">Price, two years</h3>{bad(f.history) ? <Fail error={f.history.error} fix={f.history.fix} /> : <><PriceChart series={f.history} height={200} /><Src name={f.history.source} url={f.history.source_url} at={f.history.retrieved_at} fresh={f.history.freshness} note={f.history.note} /></>}</div>
            <div><h3 className="mb-2 font-medium">Recent distributions</h3>{bad(f.distributions) ? <Fail error={f.distributions.error} fix={f.distributions.fix} /> : f.distributions.rows.length ? <><table className="tbl num"><thead><tr><th className="!pl-0">Ex-dividend date</th><th className="r">Per share</th></tr></thead><tbody>{f.distributions.rows.slice(0, 6).map((d) => <tr key={d.ex_date}><td className="!pl-0">{when(d.ex_date)}</td><td className="r">${d.amount.toFixed(4)}</td></tr>)}</tbody></table><Src name={f.distributions.source} at={f.distributions.retrieved_at} /></> : <p className="text-soft">None reported by the source.</p>}</div>
          </div></Panel>)}</>}
    </Page>
  );
}
