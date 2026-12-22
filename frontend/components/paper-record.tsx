"use client";
import Link from "next/link";
import { useState } from "react";
import { PriceChart } from "@/components/charts";
import { Delta, Empty, Fail, FailOf, Panel, Skel, Src, Tabs } from "@/components/ui";
import { useApi } from "@/lib/api";
import { money, n, pct, when } from "@/lib/fmt";

export type Stats = { count: 0 } | { count: number; wins: number; losses: number; flat: number; win_rate: number; range: [number, number]; enough: boolean; avg_gain_pct: number | null; avg_loss_pct: number | null; avg_pct: number; total: number; profit_factor: number | null; median_days: number; beat_market: number; market_compared: number; market_avg_pct: number | null };
type View = { stats: Stats; notes: string[]; curve: { t: string; v: number }[]; sectors: { name: string; count: number; wins: number; total: number }[] };
type Trade = { id: number; symbol: string; sector: string; scenario: string; quantity: number; open_price: number; close_price: number; opened_on: string; closed_on: string; days: number; gain: number; gain_pct: number; market_pct: number | null; hindsight: boolean; price_source: string };
type Rec = { views: Record<"fair" | "all", View>; trades: Trade[]; scenarios: string[]; removed: number; hindsight: number; open: { count: number; priced: number; up: number; gain: number }; retrieved_at: string; benchmark: { error: string | null; source?: string; url?: string; retrieved_at?: string; through?: string; stale?: boolean } | null };
export const full = (s: Stats): s is Exclude<Stats, { count: 0 }> => s.count > 0;
export const Stat = ({ k, children, sub }: { k: string; children: React.ReactNode; sub?: React.ReactNode }) => <div><dt className="text-[13px] text-soft">{k}</dt><dd className="num text-xl">{children}</dd>{sub && <dd className="text-xs text-faint">{sub}</dd>}</div>;

/** The headline rate, drawn with the range it could plausibly be. */
export const Rate = ({ s, what, mark }: { s: Exclude<Stats, { count: 0 }>; what: string; mark?: { at: number; label: string } | null }) => (
  <div><p className="text-[13px] text-soft">Success rate</p><p className="num text-5xl font-semibold leading-tight">{pct(s.win_rate, 0)}</p><p>{s.wins} of {s.count} {what}</p>
    <div className="relative mt-5 h-2 rounded-full bg-raised" role="img" aria-label={`Plausible range ${s.range[0].toFixed(0)} to ${s.range[1].toFixed(0)} percent${mark ? `. ${mark.label} ${mark.at.toFixed(0)} percent` : ""}`}><div className="absolute h-full rounded-full bg-s1/45" style={{ left: `${s.range[0]}%`, width: `${s.range[1] - s.range[0]}%` }} />{mark && <div className="absolute -top-1 h-4 w-0.5 bg-accent" style={{ left: `calc(${mark.at}% - 1px)` }} />}<div className="absolute -top-1 h-4 w-0.5 bg-ink" style={{ left: `calc(${s.win_rate}% - 1px)` }} /></div>
    <div className="num mt-1 flex justify-between text-xs text-faint"><span>0%</span><span>Plausible range {pct(s.range[0], 0)} to {pct(s.range[1], 0)}</span><span>100%</span></div>{mark && <p className="num mt-1 text-xs text-accent">{mark.label}: {pct(mark.at, 0)}</p>}</div>
);

export function PaperRecord() {
  const [scen, setScen] = useState(""), [view, setView] = useState<"fair" | "all">("fair");
  const { data: d, error, mutate } = useApi<Rec>(`/track-record${scen ? `?scenario=${encodeURIComponent(scen)}` : ""}`, { keepPreviousData: true });
  const v = d?.views[view], s = v?.stats, list = d?.trades.filter((t) => view === "all" || !t.hindsight) ?? [], b = d?.benchmark;
  return (
    <div className="space-y-4"><p className="max-w-[75ch] text-soft">How the simulated trades in your own paper portfolio turned out.</p>
      {error ? <Panel><FailOf e={error} retry={() => mutate()} /></Panel> : !d || !v || !s ? <Panel><Skel rows={10} /></Panel> : <>
        {(d.scenarios.length > 1 || d.hindsight > 0) && <div className="flex flex-wrap items-center gap-x-6 gap-y-2">{d.scenarios.length > 1 && <Tabs label="Portfolio" value={scen} onChange={setScen} items={[["", "All portfolios"], ...d.scenarios.map((x) => [x, x] as const)]} />}
          {d.hindsight > 0 && <label className="flex items-center gap-2 text-[13px] text-soft"><input type="checkbox" className="accent-accent" checked={view === "all"} onChange={(e) => setView(e.target.checked ? "all" : "fair")} />Include {d.hindsight} backdated {d.hindsight === 1 ? "trade" : "trades"}, entered after the outcome was known</label>}</div>}
        {!full(s) ? <Panel><Empty title="No finished trades to score yet">{d.open.count ? `You have ${d.open.count} open ${d.open.count === 1 ? "position" : "positions"}. Close one` : "Add a holding, then close it"} in your <Link href="/portfolio" className="link">paper portfolio</Link> and the result will be counted here.</Empty></Panel> : <>
          <Panel>
            <div className="grid gap-x-12 gap-y-6 lg:grid-cols-[minmax(260px,1fr)_2fr]">
              <Rate s={s} what="finished trades made a simulated gain" />
              <dl className="grid grid-cols-2 content-start gap-x-8 gap-y-5 sm:grid-cols-3">
                <Stat k="Total simulated gain">{money(s.total, "USD", false)}</Stat><Stat k="Average trade"><Delta v={s.avg_pct} /></Stat><Stat k="Beat the S&P 500" sub={s.market_compared ? "Same dates, without dividends" : "Needs trades held for at least a day"}>{s.market_compared ? `${s.beat_market} of ${s.market_compared}` : "n/a"}</Stat>
                <Stat k="Average win"><Delta v={s.avg_gain_pct} /></Stat><Stat k="Average loss"><Delta v={s.avg_loss_pct} /></Stat><Stat k="Won per $1 lost">{s.profit_factor == null ? "No losses yet" : money(s.profit_factor)}</Stat></dl>
            </div>
            {v.notes.length > 0 && <ul className="mt-5 max-w-[95ch] list-disc space-y-1 border-t border-line pl-5 pt-4 marker:text-faint">{v.notes.map((x) => <li key={x}>{x}</li>)}</ul>}
          </Panel>
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
            <Panel title="Running total" note="Simulated gains and losses added up as trades finished">{v.curve.length > 1 ? <PriceChart height={220} unit="USD" series={{ id: "pl", label: "Running total", unit: "USD", points: v.curve, source: "", source_url: null, retrieved_at: d.retrieved_at, freshness: "eod", note: null }} /> : <p className="text-soft">The chart appears once trades have finished on two different days.</p>}</Panel>
            <Panel title="By sector" flush><table className="tbl num"><thead><tr><th>Sector</th><th className="r">Won</th><th className="r">Simulated gain</th></tr></thead><tbody>{v.sectors.map((x) => <tr key={x.name}><td>{x.name}</td><td className="r">{x.wins} of {x.count}</td><td className="r">{money(x.total, "USD", false)}</td></tr>)}</tbody></table></Panel>
          </div>
          <Panel title="Finished trades" flush><div className="overflow-x-auto"><table className="tbl num"><thead><tr><th>Trade</th><th className="r">Shares</th><th className="r">Bought</th><th className="r">Closed</th><th className="r">Days</th><th className="r">Gain</th><th className="r">Result</th><th className="r">S&P 500</th><th>Closing price from</th></tr></thead><tbody>{list.map((t) => <tr key={t.id}><td className="whitespace-nowrap"><Link className="font-semibold hover:underline" href={t.sector === "Fund" ? `/etfs?symbols=${t.symbol}` : `/stocks/${t.symbol}`}>{t.symbol}</Link> <span className="text-soft">{t.scenario}{t.hindsight && ", backdated"}</span></td><td className="r">{n(t.quantity, Number.isInteger(t.quantity) ? 0 : 3)}</td><td className="r whitespace-nowrap">{money(t.open_price)} <span className="text-faint">{when(t.opened_on)}</span></td><td className="r whitespace-nowrap">{money(t.close_price)} <span className="text-faint">{when(t.closed_on)}</span></td><td className="r">{t.days}</td><td className="r">{money(t.gain, "USD", false)}</td><td className="r"><Delta v={t.gain_pct} /></td><td className="r"><Delta v={t.market_pct} /></td><td className="whitespace-nowrap text-soft">{t.price_source}</td></tr>)}</tbody></table></div></Panel></>}
        <Panel title="How this is counted"><ul className="max-w-[95ch] list-disc space-y-1.5 pl-5 marker:text-faint">
          <li>A trade counts once you close it. {d.open.count > 0 && `${d.open.count} open ${d.open.count === 1 ? "position is" : "positions are"} left out: ${d.open.up} of ${d.open.priced} with a current price ${d.open.up === 1 ? "is" : "are"} above cost, for ${money(d.open.gain, "USD", false)} on paper.`}</li>
          <li>{d.removed ? `${d.removed} ${d.removed === 1 ? "holding was" : "holdings were"} removed without being closed. If any were losing, the success rate looks better than it should.` : "Removing a holding instead of closing it is counted here, because dropping losers would flatter the success rate."}</li>
          <li>Purchase prices are the ones you typed and aren't checked against the market.</li>
          <li>Fees, taxes, dividends and the gap between buying and selling prices are left out, so real results would differ. Past simulated results don't predict future ones.</li></ul>
          {b && <div className="mt-3">{b.error ? <Fail compact error={`No S&P 500 comparison. ${b.error}`} /> : <Src name={b.source!} url={b.url} at={b.retrieved_at} fresh={b.stale ? "stale" : "eod"} note={`S&P 500 closes through ${when(b.through)}.`} />}</div>}</Panel></>}
    </div>
  );
}
