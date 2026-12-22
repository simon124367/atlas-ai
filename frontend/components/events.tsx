"use client";
import Link from "next/link";
import { when } from "@/lib/fmt";
import type { Event } from "@/lib/types";
import { Out, cx } from "./ui";

export function EventList({ events, errors }: { events: Event[]; errors?: { source: string; reason: string }[] }) {
  const time = (t: string) => new Date(`2000-01-01T${t}`).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  return (<>
    {!events.length && <p className="text-soft">Nothing scheduled in this period.</p>}
    <ul className="divide-y divide-line/70">{events.map((e, i) => { const d = new Date(e.date + "T12:00"); return (
      <li key={i} className={cx("grid grid-cols-[52px_1fr] gap-3 py-2 first:pt-0", e.occurred && "text-faint")}>
        <time dateTime={e.date} className="text-center leading-tight"><span className="block text-xs text-soft">{d.toLocaleDateString("en-US", { weekday: "short" })}</span><span className="num font-semibold">{d.toLocaleDateString("en-US", { month: "short", day: "numeric" })}</span></time>
        <div className="min-w-0"><p className={e.importance === 3 ? "font-medium" : ""}>{e.symbol ? <Link href={`/stocks/${e.symbol}`} className="hover:underline">{e.title}</Link> : e.title}</p>
          <p className="text-xs text-faint">{e.occurred ? "Already happened. " : ""}{e.time ? `${time(e.time)} ${e.timezone}. ` : "Time not given. "}{e.note} <Out href={e.url}>{e.source}</Out>, retrieved {when(e.retrieved_at)}.</p></div>
      </li>); })}</ul>
    {errors?.map((e, i) => <p key={i} className="mt-2 text-xs text-warn">{e.source}: {e.reason}</p>)}
  </>);
}
