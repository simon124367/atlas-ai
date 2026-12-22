"use client";
import { Check, ChevronDown, ExternalLink, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { dates, when } from "@/lib/fmt";
import type { Answer, Source, Trace } from "@/lib/types";
import { Out, Pop, cx } from "./ui";

const KIND: Record<string, string> = { filing: "Official filing", official: "Official source", macro: "Official statistics", market: "Market data", news: "News report", opinion: "Opinion", sentiment: "Social media" };

export function SourceCard({ s }: { s: Source }) {
  return <div className="space-y-1.5"><p className="font-medium">{s.source}</p><p className="text-soft">{s.claim.length > 340 ? s.claim.slice(0, 340) + "…" : s.claim}</p>
    <p className="text-faint">{KIND[s.kind] ?? s.kind}. {s.published_at && `Published ${when(s.published_at)}. `}Retrieved {when(s.retrieved_at)}. Reliability {s.quality} of 100.{s.flags.length > 0 && <span className="text-warn"> {s.flags.join(", ")}.</span>}</p>
    {s.url && <a className="link inline-flex items-center gap-1" href={s.url} target="_blank" rel="noreferrer">Open source<ExternalLink aria-hidden className="size-3" /></a>}</div>;
}

/** Text with [n] citations turned into clickable markers. */
export function Rich({ text, sources }: { text: string; sources: Source[] }) {
  const by = new Map(sources.map((s) => [s.n, s]));
  const inline = (t: string) => t.split(/(\[\d+(?:\s*,\s*\d+)*\])/g).map((p, i) => {
    const m = /^\[([\d,\s]+)\]$/.exec(p);
    if (!m) return dates(p).replace(/ $/, "\u2009");
    return <span key={i} className="whitespace-nowrap">{m[1].split(",").map((x) => { const s = by.get(+x); return s ? <Pop key={x} label={`Source ${+x}: ${s.source}`} className="num rounded-sm px-0.5 align-[2px] text-[11px] font-medium text-accent hover:bg-raised" body={<SourceCard s={s} />}>{+x}</Pop> : null; })}</span>;
  });
  const out: React.ReactNode[] = [];
  let list: string[] = [];
  const flush = () => { if (list.length) { out.push(<ul key={out.length} className="list-disc space-y-1.5 pl-5 marker:text-faint">{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>); list = []; } };
  for (const ln of text.split("\n")) { if (ln.startsWith("- ")) list.push(ln.slice(2)); else { flush(); if (ln.trim()) out.push(<p key={out.length}>{inline(ln)}</p>); } }
  flush();
  return <div className="max-w-[72ch] space-y-2.5 leading-relaxed">{out}</div>;
}

export function AgentTrace({ trace, live }: { trace: Trace[]; live?: boolean }) {
  return <ol className="grid gap-x-6 gap-y-1.5 text-[13px] sm:grid-cols-2">{trace.map((t) => <li key={t.name} className="flex gap-2">
    <span className="mt-[5px] grid size-2.5 shrink-0 place-items-center">{t.state === "running" ? <span className={cx("size-2 rounded-full bg-accent", live && "animate-pulse")} /> : t.state === "waiting" ? <span className="size-2 rounded-full border border-faint" /> : t.state === "failed" ? <TriangleAlert className="size-3 text-warn" aria-label="Failed" /> : <Check className="size-3 text-up" strokeWidth={3} aria-label="Done" />}</span>
    <span className={t.state === "waiting" ? "text-faint" : ""}>{t.name}{t.note && <span className="text-soft">. {t.note.replace(/\.$/, "")}{t.seconds ? `, ${t.seconds} s` : ""}.</span>}</span></li>)}</ol>;
}

function Fold({ title, children, open: o }: { title: string; children: React.ReactNode; open?: boolean }) {
  const [open, set] = useState(!!o);
  return <div className="border-t border-line"><button onClick={() => set(!open)} aria-expanded={open} className="flex w-full items-center justify-between py-2.5 text-left font-medium hover:text-accent">{title}<ChevronDown aria-hidden className={cx("size-4 text-faint transition-transform", open && "rotate-180")} /></button>{open && <div className="pb-4">{children}</div>}</div>;
}

export function Sources({ sources }: { sources: Source[] }) {
  const cited = sources.filter((s) => s.cited), [all, setAll] = useState(false), list = all ? sources : cited;
  return <div><ol className="space-y-2.5 text-[13px]">{list.map((s) => <li key={s.n} className="grid grid-cols-[28px_1fr] gap-1"><span className="num text-accent">{s.n}</span><div className="min-w-0"><p>{s.url ? <Out href={s.url}>{s.source}</Out> : s.source}<span className="text-faint">. {KIND[s.kind] ?? s.kind}, reliability {s.quality}. {s.published_at && `Published ${when(s.published_at)}. `}Retrieved {when(s.retrieved_at)}.</span>{s.flags.length > 0 && <span className="text-warn"> {s.flags.join(", ")}.</span>}</p><p className="line-clamp-2 text-soft">{s.claim}</p></div></li>)}</ol>
    {sources.length > cited.length && <button className="link mt-3 text-[13px] text-soft" onClick={() => setAll(!all)}>{all ? "Show only cited sources" : `Show all ${sources.length} items gathered`}</button>}</div>;
}

export function AnswerView({ a, report }: { a: Answer; report?: boolean }) {
  const cited = a.sources.filter((s) => s.cited).length, qc = a.qc;
  return (
    <article className="min-w-0 space-y-5">
      {!report && <h2 className="text-lg font-semibold">{a.title}</h2>}
      {a.sections.map((s, i) => <section key={i} className="space-y-2"><h3 className={report ? "text-[17px] font-semibold" : "font-semibold"}>{s.heading}</h3><Rich text={s.body} sources={a.sources} />
        {a.tables.filter((t) => report && ((s.heading === "Historical trends" && t.title.includes("by fiscal year")) || (s.heading === "Competitor analysis" && t.title === "Side by side"))).map((t) => <DataTable key={t.title} t={t} a={a} />)}</section>)}
      {!report && a.tables.map((t) => <DataTable key={t.title} t={t} a={a} />)}
      {a.conflicts.length > 0 && <section className="rounded-md border border-warn/40 p-3 text-[13px]"><h3 className="mb-1.5 flex items-center gap-1.5 font-semibold"><TriangleAlert className="size-4 text-warn" aria-hidden />Sources disagree</h3><ul className="space-y-1.5">{a.conflicts.map((c) => <li key={c.n}>{c.what}: used {c.used} from {c.used_source}. {c.others.map((o) => `${o.source} says ${o.value}, ${o.difference_pct.toFixed(1)}% apart.`).join(" ")}</li>)}</ul></section>}
      <p className="max-w-[72ch] text-soft"><span className="font-medium text-ink">Least certain: </span>{a.uncertainty.replace(/\s*\[[\d,\s]+\]/g, "")}</p>
      <p className="max-w-[80ch] text-xs text-faint">{a.engine === "ai" ? `Written by ${a.model} from the sources below. Software then checked each figure against the source it cites.` : "Assembled by fixed rules from the sources below. No AI model wrote this."} {a.engine_note} Took {a.seconds} s. Educational research, not financial advice.</p>
      <div>
        {a.sources.length > 0 && <Fold title={`Sources (${cited} cited)`} open={report}><Sources sources={a.sources} /></Fold>}
        {a.trace.length > 0 && <Fold title="How this was researched"><AgentTrace trace={a.trace} />
          {a.checks.length > 0 && <><h4 className="mb-1.5 mt-4 font-medium">Data checks</h4><ul className="space-y-1 text-[13px]">{a.checks.map((c, i) => <li key={i} className="flex gap-2">{c.ok ? <Check aria-label="Passed" className="mt-0.5 size-3.5 shrink-0 text-up" strokeWidth={3} /> : <TriangleAlert aria-label="Needs attention" className="mt-0.5 size-3.5 shrink-0 text-warn" />}<span>{c.check}. <span className="text-soft">{c.detail}</span></span></li>)}</ul></>}
          {qc.found.length > 0 && <><h4 className="mb-1.5 mt-4 font-medium">Caught by quality control: {qc.fixed} fixed, {qc.removed} removed</h4><ul className="space-y-1.5 text-[13px] text-soft">{qc.found.map((f, i) => <li key={i}>{f.detail} <q>{f.sentence}</q></li>)}</ul></>}</Fold>}
        {a.gaps.length > 0 && <Fold title={`Not available (${a.gaps.length})`}><ul className="list-disc space-y-1 pl-5 text-[13px] text-soft marker:text-faint">{a.gaps.map((g, i) => <li key={i}>{g}</li>)}</ul></Fold>}
      </div>
    </article>
  );
}

function DataTable({ t, a }: { t: Answer["tables"][number]; a: Answer }) {
  return <figure className="min-w-0"><figcaption className="mb-1 text-[13px] font-medium">{t.title}</figcaption><div className="overflow-x-auto rounded-md border border-line"><table className="tbl num"><thead><tr>{t.columns.map((c, i) => <th key={i} className={i ? "r" : ""}>{c}</th>)}</tr></thead><tbody>{t.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className={cx(j ? "r" : "text-soft", "whitespace-nowrap", c.startsWith("Not ") && "text-faint")}>{c}</td>)}</tr>)}</tbody></table></div><div className="mt-1 text-xs text-faint"><Rich text={`${t.note} ${t.cites.length ? `[${t.cites.join(", ")}]` : ""}`} sources={a.sources} /></div></figure>;
}
