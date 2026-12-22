"use client";
import { Download, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Lookup } from "@/components/shell";
import { Empty, FailOf, Page, Panel, Skel, cx } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import { when } from "@/lib/fmt";

type R = { id: number; symbol: string; title: string; depth: string; status: string; error: string | null; created_at: string };
export default function Reports() {
  const { data, error, mutate } = useApi<R[]>("/reports", { refreshInterval: (d) => (d?.some((r) => r.status === "queued" || r.status === "running") ? 2500 : 0) }), r = useRouter(), [depth, setDepth] = useState("detailed"), [e, setE] = useState("");
  return (
    <Page title="Research reports" sub="A full written report on one company, with a source list. Export it as a PDF.">
      <Panel title="New report"><div className="flex flex-wrap items-center gap-3"><div className="w-80"><Lookup id="rep" placeholder="Choose a company to start" onPick={async (h) => { if (h.type === "fund") { setE("Reports cover companies. For funds, use the ETFs page."); return; } try { const { id } = await call<{ id: number }>("/reports", "POST", { symbol: h.symbol, depth }); r.push(`/reports/${id}`); } catch (x) { setE((x as Error).message); } }} /></div>
        <fieldset className="flex rounded-md border border-line p-0.5"><legend className="sr-only">Depth</legend>{[["detailed", "Detailed"], ["deep", "Deep"]].map(([k, l]) => <label key={k} className={cx("cursor-pointer rounded-sm px-2.5 py-0.5 text-[13px] has-focus-visible:outline-2 has-focus-visible:outline-accent", depth === k ? "bg-raised font-medium" : "text-soft")}><input type="radio" className="sr-only" name="d" checked={depth === k} onChange={() => setDepth(k)} />{l}</label>)}</fieldset><span className="text-[13px] text-faint">{depth === "deep" ? "Eight years of results, more news, more follow-up. Takes longer." : "Five years of results, competitors, news and the economy."}</span></div>{e && <p role="alert" className="mt-2 text-down">{e}</p>}</Panel>
      <Panel title="Your reports" flush>{error ? <div className="p-4"><FailOf e={error} retry={() => mutate()} /></div> : !data ? <div className="p-4"><Skel /></div> : !data.length ? <Empty title="No reports yet">Choose a company above to create the first one.</Empty> : <ul>{data.map((x) => <li key={x.id} className="flex items-center gap-3 border-b border-line/60 px-4 py-3 last:border-0"><div className="min-w-0 flex-1"><Link href={`/reports/${x.id}`} className="font-medium hover:underline">{x.title}</Link><p className="text-[13px] text-soft">{{ queued: "Waiting to start", running: "Being written", ready: `${x.depth === "deep" ? "Deep" : "Detailed"} report`, failed: x.error ?? "Failed" }[x.status]}. Created {when(x.created_at)}.</p></div>{x.status === "ready" && <a className="btn" href={`/api/reports/${x.id}/pdf`} download><Download className="size-3.5" />PDF</a>}<button className="icon-btn" aria-label={`Delete ${x.title}`} onClick={async () => { await call(`/reports/${x.id}`, "DELETE").catch(() => null); void mutate(); }}><Trash2 className="size-4" /></button></li>)}</ul>}</Panel>
    </Page>
  );
}
