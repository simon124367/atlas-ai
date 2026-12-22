"use client";
import { ArrowUp, MessageSquarePlus, PanelLeft, Trash2 } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { AgentTrace, AnswerView } from "@/components/answer";
import { Fail, Skel, cx } from "@/components/ui";
import { call, useApi } from "@/lib/api";
import type { Answer, Trace } from "@/lib/types";

type Msg = { role: "user"; text: string } | { role: "assistant"; a: Answer } | { role: "error"; error: string; fix?: string | null };
type Depth = "quick" | "detailed" | "deep";
const DEPTHS: [Depth, string, string][] = [["quick", "Quick", "Overview, key figures, recent news and main risks"], ["detailed", "Detailed", "Adds competitors, several years of results, valuation and the economy"], ["deep", "Deep", "Reads filings at length, follows up gaps and checks conflicts. Takes longer"]];
const IDEAS = ["Explain how NVIDIA makes money", "What are the biggest risks facing Apple?", "Compare Microsoft and Google", "Explain the latest Federal Reserve announcement", "What happened in the technology sector this week?", "What should I understand before researching an ETF?"];

export default function P() { return <Suspense><Research /></Suspense>; }
function Research() {
  const params = useSearchParams();
  const [msgs, setMsgs] = useState<Msg[]>([]), [sid, setSid] = useState<number | null>(null), [q, setQ] = useState(""), [depth, setDepth] = useState<Depth>("quick");
  const [busy, setBusy] = useState(false), [trace, setTrace] = useState<Trace[]>([]), [status, setStatus] = useState(""), [side, setSide] = useState(false), [loading, setLoading] = useState(false);
  const list = useApi<{ id: number; title: string }[]>("/sessions"), prefs = useApi<{ depth: Depth }>("/prefs"), health = useApi<{ ai: boolean }>("/health");
  const end = useRef<HTMLDivElement>(null), abort = useRef<AbortController | null>(null), box = useRef<HTMLTextAreaElement>(null), sent = useRef(false), cur = useRef<number | null>(null);
  useEffect(() => { if (prefs.data) setDepth(prefs.data.depth); }, [prefs.data]);
  useEffect(() => { const x = params.get("q"); if (x && !sent.current) { sent.current = true; void ask(x); } }, [params]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => abort.current?.abort(), []);
  const scroll = () => setTimeout(() => end.current?.scrollIntoView({ block: "end", behavior: "smooth" }), 40);

  async function ask(text: string) {
    text = text.trim(); if (!text || busy) return;
    setQ(""); setBusy(true); setTrace([]); setStatus("Starting"); setMsgs((m) => [...m, { role: "user", text }]); scroll();
    const ac = new AbortController(); abort.current = ac;
    let finished = false;
    const fail = (error: string, fix?: string | null) => { finished = true; setMsgs((m) => [...m, { role: "error", error, fix }]); };
    try {
      const r = await fetch("/api/research", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ question: text, depth, session_id: cur.current }), signal: ac.signal });
      if (!r.ok || !r.body) { const d = await r.json().catch(() => null); fail(d?.error ?? "The research could not start.", d?.fix); return; }
      const rd = r.body.pipeThrough(new TextDecoderStream()).getReader(); let buf = "";
      for (;;) {
        const { done, value } = await rd.read(); if (done) break;
        buf += value; const parts = buf.split("\n\n"); buf = parts.pop()!;
        for (const p of parts) {
          if (!p.startsWith("data: ")) continue;
          const e = JSON.parse(p.slice(6));
          if (e.type === "session") { cur.current = e.session_id; setSid(e.session_id); void list.mutate(); }
          else if (e.type === "status") setStatus(e.text);
          else if (e.type === "plan") { setStatus(e.symbols.length ? `Researching ${e.symbols.join(", ")}` : "Researching"); setTrace(e.agents.map((name: string) => ({ name, state: "waiting" }))); scroll(); }
          else if (e.type === "agent") setTrace((t) => (t.some((x) => x.name === e.name) ? t.map((x) => (x.name === e.name ? e : x)) : [...t.slice(0, -3), e, ...t.slice(-3)]));
          else if (e.type === "tool") setStatus({ search_filings: `Reading ${e.args.symbol} filings for \u201c${e.args.query}\u201d`, get_news: "Checking more news", get_company_financials: `Reading ${e.args.symbol} financials` }[e.name as string] ?? "Following up on a gap");
          else if (e.type === "answer") { finished = true; setMsgs((m) => [...m, { role: "assistant", a: e.answer }]); setTimeout(() => [...document.querySelectorAll("[data-question]")].at(-1)?.scrollIntoView({ block: "start", behavior: "smooth" }), 60); }
          else if (e.type === "error") fail(e.error, e.fix);
        }
      }
      if (!finished) fail("The connection closed before the answer arrived.", "It may still finish. Reopen this conversation from the list in a minute.");
    } catch (e) { if ((e as Error).name !== "AbortError") fail("The connection was lost.", "The answer may still finish. Reopen this conversation from the list in a minute."); }
    finally { setBusy(false); void list.mutate(); }
  }
  function fresh() { abort.current?.abort(); cur.current = null; setSid(null); setMsgs([]); setBusy(false); setSide(false); box.current?.focus(); }
  async function open(id: number) {
    abort.current?.abort(); setBusy(false); setSide(false); setLoading(true); cur.current = id; setSid(id);
    try { const s = await call<{ messages: { role: string; content: Answer & { text?: string } }[] }>(`/sessions/${id}`); setMsgs(s.messages.map((m) => (m.role === "user" ? { role: "user", text: m.content.text ?? "" } : { role: "assistant", a: m.content }))); }
    catch (e) { setMsgs([{ role: "error", error: (e as Error).message }]); } finally { setLoading(false); }
  }
  async function del(id: number) { await call(`/sessions/${id}`, "DELETE").catch(() => null); void list.mutate(); if (sid === id) fresh(); }
  const last = msgs.at(-1);
  return (
    <div className="lg:grid lg:min-h-[calc(100dvh-55px)] lg:grid-cols-[232px_minmax(0,1fr)]">
      <aside className={cx("border-line p-3 max-lg:border-b lg:sticky lg:top-[55px] lg:block lg:h-[calc(100dvh-55px)] lg:overflow-y-auto lg:border-r", !side && "max-lg:hidden")}>
        <button onClick={fresh} className="btn mb-3 w-full"><MessageSquarePlus className="size-4" />New research</button>
        {!list.data ? <Skel rows={4} /> : <ul className="space-y-px">{list.data.map((s) => <li key={s.id} className="group flex items-center"><button onClick={() => open(s.id)} aria-current={sid === s.id} className={cx("min-w-0 flex-1 truncate rounded-md px-2 py-1.5 text-left text-[13px]", sid === s.id ? "bg-raised" : "text-soft hover:text-ink")}>{s.title}</button><button aria-label={`Delete ${s.title}`} onClick={() => del(s.id)} className="icon-btn size-7 lg:opacity-0 lg:focus-visible:opacity-100 lg:group-hover:opacity-100"><Trash2 className="size-3.5" /></button></li>)}</ul>}
      </aside>
      <div className="mx-auto flex w-full max-w-4xl flex-col px-4 pt-5 lg:px-8">
        <div className="mb-4 flex items-center gap-2"><button className="icon-btn lg:hidden" aria-label="Past research" onClick={() => setSide(!side)}><PanelLeft className="size-4" /></button><h1 className="text-2xl font-semibold">AI Research</h1></div>
        <div className="flex-1 space-y-7 pb-6">
          {loading && <Skel rows={8} />}
          {!msgs.length && !loading && <div><p className="max-w-[65ch] text-soft">Ask about a company, a fund, the economy or how something works. A team of agents gathers evidence from filings, market data and news, and every figure in the answer links to its source.</p>
            {health.data && !health.data.ai && <p className="mt-2 max-w-[65ch] text-soft">No AI model is connected yet, so answers are assembled by fixed rules. They are accurate but limited to the kinds of question ATLAS recognizes.</p>}
            <ul className="mt-5 divide-y divide-line border-y border-line">{IDEAS.map((i) => <li key={i}><button onClick={() => ask(i)} className="w-full py-2.5 text-left hover:text-accent">{i}</button></li>)}</ul></div>}
          {msgs.map((m, i) => m.role === "user" ? <p key={i} data-question className="ml-auto w-fit scroll-mt-20 max-w-[85%] rounded-lg bg-raised px-3.5 py-2">{m.text}</p> : m.role === "error" ? <Fail key={i} error={m.error} fix={m.fix} /> : <AnswerView key={i} a={m.a} />)}
          {busy && <div aria-live="polite" className="space-y-3 rounded-lg border border-line bg-surface p-4"><p className="font-medium">{status}</p>{trace.length > 0 && <AgentTrace trace={trace} live />}</div>}
          {!busy && last?.role === "assistant" && <ul className="flex flex-wrap gap-2">{last.a.follow_ups.map((f) => <li key={f}><button className="btn !whitespace-normal text-left" onClick={() => ask(f)}>{f}</button></li>)}</ul>}
          <div ref={end} className="h-40 lg:h-28" />
        </div>
        <form onSubmit={(e) => { e.preventDefault(); void ask(q); }} className="sticky bottom-[58px] -mx-4 border-t border-line bg-bg px-4 pb-3 pt-3 lg:bottom-0 lg:-mx-8 lg:px-8">
          <div className="flex items-end gap-2"><textarea ref={box} rows={1} value={q} maxLength={2000} aria-label="Your question" placeholder="Ask a research question" onChange={(e) => { setQ(e.target.value); e.target.style.height = "auto"; e.target.style.height = Math.min(e.target.scrollHeight, 160) + "px"; }} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void ask(q); } }} className="field min-h-10 flex-1 resize-none" /><button className="btn-primary h-10 !px-3" disabled={busy || !q.trim()} aria-label="Ask"><ArrowUp className="size-4" /></button></div>
          <fieldset className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1"><legend className="sr-only">Research depth</legend>
            <div className="flex rounded-md border border-line p-0.5">{DEPTHS.map(([k, l]) => <label key={k} className={cx("cursor-pointer rounded-sm px-2.5 py-0.5 text-[13px] has-focus-visible:outline-2 has-focus-visible:outline-accent", depth === k ? "bg-raised font-medium" : "text-soft")}><input type="radio" name="depth" className="sr-only" checked={depth === k} onChange={() => setDepth(k)} />{l}</label>)}</div><span className="text-xs text-faint">{DEPTHS.find((d) => d[0] === depth)![2]}</span></fieldset>
        </form>
      </div>
    </div>
  );
}
