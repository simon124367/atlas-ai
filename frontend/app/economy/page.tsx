"use client";
import { useState } from "react";
import { Lines, PriceChart, Spark } from "@/components/charts";
import { EventList } from "@/components/events";
import { Fail, FailOf, Fig, Page, Panel, Skel, Src, Tabs, cx } from "@/components/ui";
import { useApi } from "@/lib/api";
import { dp, pct, when } from "@/lib/fmt";
import type { DataPoint, Event, Series } from "@/lib/types";

type Ind = { id: string; label: string; group: string; what: string; origin: string; unit: string; latest?: DataPoint; previous?: DataPoint | null; spark?: number[]; error?: string; fix?: string | null };
type Curve = { now: { date: string; yields: Record<string, number> }; year_ago: { date: string; yields: Record<string, number> } | null; source: string; url: string; retrieved_at: string; stale: boolean };

export default function Economy() {
  const d = useApi<{ indicators: Ind[]; effects: Record<string, Record<string, string>>; caveat: string }>("/economy"), [sel, setSel] = useState("cpi");
  const cal = useApi<{ events: Event[]; errors: { source: string; reason: string }[] }>("/calendar?days=60"), curve = useApi<Curve>("/economy/curve"), [kind, setKind] = useState("major");
  const cur = d.data?.indicators.find((i) => i.id === sel), ser = useApi<{ series: Series }>(`/economy/series/${sel}`), groups = [...new Set(d.data?.indicators.map((i) => i.group))];
  const ev = cal.data?.events.filter((e) => (kind === "major" ? e.importance > 1 : kind === "all" ? true : e.kind === kind));
  return (
    <Page title="Economic data" sub="Official statistics, checked directly against the agencies that publish them where possible.">
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
        <Panel title="Indicators" note="Select a name to see its history and what it affects" flush>{d.error ? <div className="p-4"><FailOf e={d.error} retry={() => d.mutate()} /></div> : !d.data ? <div className="p-4"><Skel rows={18} /></div> : <table className="tbl"><thead><tr><th>Indicator</th><th className="r">Latest</th><th className="r hidden sm:table-cell">Previous</th><th className="hidden md:table-cell">Period</th><th className="hidden w-24 sm:table-cell"><span className="sr-only">Trend</span></th></tr></thead>{groups.map((g) => <tbody key={g}><tr><th colSpan={5} scope="rowgroup" className="!border-line/60 !pb-1 !pt-3 !font-semibold !text-ink">{g}</th></tr>{d.data!.indicators.filter((i) => i.group === g).map((i) => <tr key={i.id} className={cx("transition-colors hover:bg-raised/60", sel === i.id && "bg-raised")}><td><button onClick={() => setSel(i.id)} aria-pressed={sel === i.id} className="text-left font-medium hover:text-accent">{i.label}</button></td>{i.latest ? <><td className="r"><Fig p={i.latest} /></td><td className="num r hidden text-soft sm:table-cell">{i.previous ? dp(i.previous) : "n/a"}</td><td className="hidden whitespace-nowrap text-soft md:table-cell">{i.latest.period}</td><td className="hidden sm:table-cell"><Spark data={i.spark ?? []} /></td></> : <td colSpan={4}><Fail compact error={i.error!} fix={i.fix} /></td>}</tr>)}</tbody>)}</table>}</Panel>
        <div className="min-w-0 space-y-4">
          <Panel title={cur?.label ?? "History"} note={cur && `Produced by ${cur.origin}`}>{cur && <p className="mb-3 max-w-[70ch] text-soft">{cur.what}</p>}{ser.error ? <FailOf e={ser.error} retry={() => ser.mutate()} /> : !ser.data ? <div className="skeleton h-60" /> : <><PriceChart series={ser.data.series} unit={ser.data.series.unit.startsWith("pct") ? "pct" : ser.data.series.unit} height={230} /><Src name={ser.data.series.source} url={ser.data.series.source_url} at={ser.data.series.retrieved_at} /></>}</Panel>
          {cur && d.data && <Panel title={`How ${cur.group.toLowerCase()} can affect other things`}><dl className="grid gap-x-8 gap-y-3 sm:grid-cols-2">{Object.entries(d.data.effects[cur.group] ?? {}).map(([k, v]) => <div key={k}><dt className="font-medium">{k}</dt><dd className="text-soft">{v}</dd></div>)}</dl><p className="mt-4 border-t border-line pt-3 text-[13px] text-soft">{d.data.caveat}</p></Panel>}
          <Panel title="Treasury yield curve" note="Interest rate by length of loan">{curve.error ? <FailOf e={curve.error} /> : !curve.data ? <div className="skeleton h-52" /> : <><Lines dots x="t" height={200} fmt={(v) => pct(v, 1)} rows={Object.keys(curve.data.now.yields).map((t) => ({ t, a: curve.data!.now.yields[t], b: curve.data!.year_ago?.yields[t] ?? null }))} keys={[{ key: "a", label: when(curve.data.now.date) }, ...(curve.data.year_ago ? [{ key: "b", label: when(curve.data.year_ago.date) }] : [])]} /><Src name={curve.data.source} url={curve.data.url} at={curve.data.retrieved_at} fresh={curve.data.stale ? "stale" : "eod"} /></>}</Panel>
        </div>
      </div>
      <Panel title="Calendar" note="All times are US Eastern" action={<Tabs label="Event type" value={kind} onChange={setKind} items={[["major", "Major"], ["fomc", "Fed"], ["cpi", "CPI"], ["pce", "PCE"], ["jobs", "Jobs"], ["gdp", "GDP"], ["earnings", "Earnings"], ["auction", "Auctions"], ["all", "All"]]} />}>{cal.error ? <FailOf e={cal.error} retry={() => cal.mutate()} /> : !ev ? <Skel rows={6} /> : <EventList events={ev} errors={cal.data?.errors} />}</Panel>
    </Page>
  );
}
