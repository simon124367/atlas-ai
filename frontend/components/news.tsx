"use client";
import { useState } from "react";
import { call, type ApiError } from "@/lib/api";
import { ago, when } from "@/lib/fmt";
import type { NewsFeed, Source, Story } from "@/lib/types";
import { Rich } from "./answer";
import { FailOf, Out, Skel, cx } from "./ui";

type Analysis = { answers: { id: string; question: string; answer: string }[]; sources: Source[]; engine: string; note: string };
const STATUS: Record<Story["status"], [string, string]> = { official: ["Official source", "text-up"], corroborated: ["", "text-up"], "single source": ["One publisher only, unconfirmed", "text-faint"], opinion: ["Opinion", "text-warn"] };

export function StoryRow({ s, compact }: { s: Story; compact?: boolean }) {
  const [open, setOpen] = useState(false), [d, setD] = useState<Analysis | null>(null), [e, setE] = useState<ApiError | null>(null);
  const load = () => { setE(null); call<Analysis>(`/news/${s.id}/analyze`, "POST").then(setD, setE); };
  const [t, c] = STATUS[s.status];
  return (
    <li className="py-3.5">
      <a href={s.lead.url} target="_blank" rel="noreferrer" className="text-[15px] font-medium leading-snug hover:underline">{s.title}</a>
      {!compact && s.summary && s.summary !== s.title && <p className="mt-1 max-w-[85ch] text-soft">{s.summary}</p>}
      <p className="mt-1 flex flex-wrap gap-x-3 text-xs text-faint"><span>{s.lead.publisher}, <time dateTime={s.published_at ?? undefined} title={when(s.published_at)}>{ago(s.published_at) || "time not given"}</time></span>
        <span className={c}>{s.status === "corroborated" ? `Reported by ${s.independent_count} independent publishers` : t}</span>{!compact && <button className="link text-soft" aria-expanded={open} onClick={() => { setOpen(!open); if (!d && !open) load(); }}>{open ? "Hide analysis" : "Explain this story"}</button>}</p>
      {open && <div className="mt-3 border-l-2 border-line pl-4">
        {e ? <FailOf e={e} retry={load} /> : !d ? <Skel rows={4} /> : <><dl className="grid gap-x-8 gap-y-3 md:grid-cols-2">{d.answers.map((x) => <div key={x.id}><dt className="font-medium">{x.question}</dt><dd className="text-soft"><Rich text={x.answer} sources={d.sources} /></dd></div>)}</dl><p className="mt-3 text-xs text-faint">{d.engine === "ai" ? "Written by an AI model and checked against the sources." : "Written by fixed rules, without an AI model."} {d.note}</p></>}
        <h4 className="mb-1 mt-3 font-medium">Coverage: {s.article_count} {s.article_count === 1 ? "article" : `articles, ${s.independent_count} independent`}</h4>
        <ul className="space-y-1 text-[13px]">{s.articles.map((a) => <li key={a.id}><Out href={a.url}>{a.title}</Out><span className="text-faint"> {a.publisher}. Published {when(a.published_at)}, retrieved {when(a.retrieved_at)}.</span></li>)}</ul></div>}
    </li>
  );
}
export function FeedStatus({ f }: { f: NewsFeed }) {
  const bad = f.sources.filter((s) => !s.ok);
  return <p className="text-xs text-faint">{f.articles} articles in {f.total} stories, from {f.sources.length - bad.length} of {f.sources.length} sources. Retrieved {when(f.retrieved_at)}.{bad.length > 0 && <span className={cx("text-warn")}> Not reachable: {bad.map((b) => b.source).join(", ")}.</span>}</p>;
}
