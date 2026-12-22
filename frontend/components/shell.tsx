"use client";
import { Bot, Briefcase, CandlestickChart, FileText, Filter, Landmark, Layers, LayoutDashboard, Menu, Newspaper, Search as SearchIcon, Settings, Star, Target, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useApi } from "@/lib/api";
import { cx } from "./ui";

const NAV = [["/", "Dashboard", LayoutDashboard], ["/research", "AI Research", Bot], ["/stocks", "Stocks", CandlestickChart], ["/etfs", "ETFs", Layers], ["/news", "Market News", Newspaper], ["/economy", "Economic Data", Landmark], ["/screener", "Stock Screener", Filter], ["/watchlist", "Watchlist", Star], ["/portfolio", "Paper Portfolio", Briefcase], ["/track-record", "Track Record", Target], ["/reports", "Research Reports", FileText], ["/settings", "Settings", Settings]] as const;
const MOBILE = ["/", "/research", "/stocks", "/news"];

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const [menu, setMenu] = useState(false);
  const { data: h } = useApi<{ ai: boolean; sec: boolean; prices: boolean }>(path === "/login" ? null : "/health", { refreshInterval: 60000 });
  useEffect(() => setMenu(false), [path]);
  if (path === "/login") return <>{children}</>;
  const on = (p: string) => (p === "/" ? path === "/" : path.startsWith(p));
  const todo = h && [!h.sec && "company data", !h.prices && "stock prices", !h.ai && "the AI model"].filter(Boolean) as string[];
  return (
    <div className="lg:grid lg:grid-cols-[212px_1fr]">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded focus:bg-accent focus:px-3 focus:py-2 focus:text-black">Skip to content</a>
      <nav aria-label="Main" className={cx("fixed inset-0 z-40 overflow-y-auto border-r border-line bg-bg p-3 lg:sticky lg:top-0 lg:block lg:h-dvh lg:w-[212px]", menu ? "block" : "hidden")}>
        <div className="mb-4 flex items-center justify-between px-2 pt-1.5"><Link href="/" className="flex items-center gap-2 text-[17px] font-semibold tracking-tight [font-stretch:112%]"><Mark />ATLAS AI</Link>
          <button className="icon-btn lg:hidden" onClick={() => setMenu(false)} aria-label="Close menu"><X className="size-5" /></button></div>
        <ul className="space-y-px">{NAV.map(([p, l, I]) => <li key={p}><Link href={p} aria-current={on(p) ? "page" : undefined} className={cx("flex items-center gap-2.5 rounded-md px-2 py-2 transition-colors lg:py-1.5", on(p) ? "bg-raised font-medium text-ink" : "text-soft hover:text-ink")}><I aria-hidden className={cx("size-4", on(p) && "text-accent")} strokeWidth={1.8} />{l}</Link></li>)}</ul>
        {!!todo?.length && <div className="mt-5 border-t border-line px-2 pt-3 text-xs text-soft">Not set up yet: {todo.join(", ").replace(/, ([^,]*)$/, " and $1")}. <Link href="/settings" className="link">Finish setup</Link></div>}
      </nav>
      <div className="min-w-0">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-line bg-bg/95 px-4 py-2.5 lg:px-6"><Link href="/" aria-label="ATLAS AI home" className="lg:hidden"><Mark /></Link><Finder /></header>
        <main id="main">{children}</main>
        <footer className="mx-auto max-w-[1440px] border-t border-line px-4 pb-24 pt-4 text-xs text-faint lg:px-6 lg:pb-6">
          <p className="max-w-[100ch]">ATLAS AI is an educational research tool, not a licensed financial adviser. Nothing here is a recommendation to buy or sell. Investing can lose money, past results don&apos;t predict future ones, and data can be delayed or wrong. Check the linked sources and consider professional advice before making decisions.</p>
          <p className="mt-1.5">This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis. Use of that data is subject to the <a className="link" href="https://fred.stlouisfed.org/docs/api/terms_of_use.html" target="_blank" rel="noreferrer">FRED terms of use</a>. Crypto prices from <a className="link" href="https://www.coingecko.com" target="_blank" rel="noreferrer">CoinGecko</a>.</p>
        </footer>
      </div>
      <nav aria-label="Quick" className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-bg pb-[env(safe-area-inset-bottom)] lg:hidden">
        {NAV.filter(([p]) => MOBILE.includes(p)).map(([p, l, I]) => <Link key={p} href={p} aria-current={on(p) ? "page" : undefined} className={cx("flex flex-col items-center gap-0.5 py-2 text-[11px]", on(p) ? "text-ink" : "text-faint")}><I aria-hidden className={cx("size-5", on(p) && "text-accent")} strokeWidth={1.7} />{l.replace("AI ", "").replace("Market ", "")}</Link>)}
        <button onClick={() => setMenu(true)} className="flex flex-col items-center gap-0.5 py-2 text-[11px] text-faint"><Menu aria-hidden className="size-5" strokeWidth={1.7} />More</button>
      </nav>
    </div>
  );
}
const Mark = () => <svg viewBox="0 0 24 24" className="size-6" aria-hidden><path d="M3.5 20 12 4l8.5 16" fill="none" stroke="#e0a458" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /><path d="M8 14.5h8" stroke="#ecebe6" strokeWidth="2" strokeLinecap="round" /></svg>;

export type Hit = { symbol: string; name: string; exchange: string | null; type: string };
/** Company and fund lookup, shared by the header, watchlist and portfolio. */
export function Lookup({ onPick, placeholder, hot, autoFocus, id }: { onPick: (h: Hit) => void; placeholder: string; hot?: boolean; autoFocus?: boolean; id: string }) {
  const [q, setQ] = useState(""), [dq, setDq] = useState(""), [open, setOpen] = useState(false), [i, setI] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { const t = setTimeout(() => setDq(q.trim()), 160); return () => clearTimeout(t); }, [q]);
  const { data, error, isLoading } = useApi<{ results: Hit[] }>(dq ? `/search?q=${encodeURIComponent(dq)}` : null, { keepPreviousData: true });
  const hits = dq ? data?.results ?? [] : [];
  useEffect(() => setI(0), [dq]);
  useEffect(() => {
    if (!hot) return;
    const k = (e: KeyboardEvent) => { if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test((e.target as HTMLElement).tagName))) { e.preventDefault(); input.current?.focus(); } };
    document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k);
  }, [hot]);
  const pick = (h?: Hit) => { if (!h) return; onPick(h); setQ(""); setDq(""); setOpen(false); input.current?.blur(); };
  return (
    <div className="relative w-full max-w-md" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}>
      <SearchIcon aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-faint" />
      <input ref={input} id={id} autoFocus={autoFocus} role="combobox" aria-expanded={open && !!dq} aria-controls={id + "-list"} aria-activedescendant={hits[i] ? `${id}-${i}` : undefined} aria-label={placeholder} autoComplete="off" spellCheck={false} value={q} placeholder={placeholder}
        onFocus={() => setOpen(true)} onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setI((x) => Math.min(x + 1, hits.length - 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setI((x) => Math.max(x - 1, 0)); } else if (e.key === "Enter" && dq === q.trim()) { e.preventDefault(); pick(hits[i]); } else if (e.key === "Escape") { setOpen(false); input.current?.blur(); } }} className="field w-full py-1.5 pl-8.5" />
      {open && dq && <ul id={id + "-list"} role="listbox" className="absolute inset-x-0 top-full z-50 mt-1 max-h-96 overflow-y-auto rounded-lg border border-line bg-raised p-1 shadow-2xl">
        {error ? <li className="px-3 py-2 text-soft">{error.message} {error.fix}</li> : !hits.length ? <li className="px-3 py-2 text-soft">{isLoading ? "Searching" : "No SEC-registered company or fund matches."}</li> : hits.map((h, j) =>
          <li key={h.symbol} id={`${id}-${j}`} role="option" aria-selected={i === j} onMouseEnter={() => setI(j)} onMouseDown={(e) => { e.preventDefault(); pick(h); }} className={cx("flex cursor-pointer items-center gap-3 rounded-md px-2.5 py-1.5", i === j && "bg-line")}><span className="num w-14 shrink-0 font-semibold">{h.symbol}</span><span className="truncate text-soft">{h.name}</span><span className="ml-auto shrink-0 text-xs text-faint">{h.type === "fund" ? "Fund" : h.exchange}</span></li>)}
      </ul>}
    </div>
  );
}
function Finder() {
  const r = useRouter();
  return <Lookup id="find" hot placeholder="Find a company or fund" onPick={(h) => r.push(h.type === "fund" ? `/etfs?symbols=${h.symbol}` : `/stocks/${h.symbol}`)} />;
}
