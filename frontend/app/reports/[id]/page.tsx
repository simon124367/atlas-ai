"use client";
import { Download } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AgentTrace, AnswerView } from "@/components/answer";
import { Fail, FailOf, Page, Panel, Skel } from "@/components/ui";
import { useApi } from "@/lib/api";
import { when } from "@/lib/fmt";
import type { Answer, Trace } from "@/lib/types";

type R = { id: number; symbol: string; title: string; status: string; progress: Trace[]; error: string | null; created_at: string; content: Answer | null };
export default function ReportPage() {
  const { id } = useParams(), { data: d, error, mutate } = useApi<R>(`/reports/${id}`, { refreshInterval: (x) => (x && (x.status === "queued" || x.status === "running") ? 1500 : 0) });
  if (error) return <Page title="Report"><Panel><FailOf e={error} retry={() => mutate()} /></Panel></Page>;
  if (!d) return <Page title="Report"><Panel><Skel rows={10} /></Panel></Page>;
  return (
    <Page title={d.title} sub={`Created ${when(d.created_at)}`} action={d.status === "ready" && <a className="btn-primary" href={`/api/reports/${d.id}/pdf`} download><Download className="size-3.5" />Export PDF</a>}>
      {d.status === "failed" ? <Panel><Fail error={d.error ?? "The report could not be written."} /><Link className="link" href="/reports">Start another report</Link></Panel> : !d.content ? <Panel title={d.status === "queued" ? "Waiting to start" : "Research in progress"} note="You can leave this page. The report keeps going"><AgentTrace trace={d.progress} live /></Panel> :
        <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_220px]"><Panel className="!p-2 sm:!p-4"><AnswerView a={d.content} report /></Panel><nav aria-label="Sections" className="hidden self-start text-[13px] lg:sticky lg:top-20 lg:block"><h2 className="mb-2 font-medium">In this report</h2><ul className="space-y-1.5 text-soft">{d.content.sections.map((s, i) => <li key={i}><button className="text-left hover:text-ink" onClick={() => [...document.querySelectorAll("article h3")].find((h) => h.textContent === s.heading)?.scrollIntoView({ block: "center", behavior: "smooth" })}>{s.heading}</button></li>)}</ul></nav></div>}
    </Page>
  );
}
