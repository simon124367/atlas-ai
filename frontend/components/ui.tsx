"use client";
import { AlertTriangle, ArrowDown, ArrowUp, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { ApiError } from "@/lib/api";
import { FRESH, dp as show, pct, value, when } from "@/lib/fmt";
import type { DataPoint, Freshness } from "@/lib/types";

export const cx = (...a: (string | false | null | undefined)[]) => a.filter(Boolean).join(" ");

/** A titled region. Hairlines separate regions; there are no floating cards. */
export function Panel({ title, note, action, children, className, flush }: { title?: ReactNode; note?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={cx("min-w-0 rounded-lg border border-line bg-surface", className)}>
      {title && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line px-4 py-2.5">
          <div className="min-w-0"><h2 className="text-[15px] font-semibold">{title}</h2>{note && <p className="text-xs text-faint">{note}</p>}</div>
          {action}
        </div>
      )}
      <div className={flush ? "" : "p-4"}>{children}</div>
    </section>
  );
}

export function Page({ title, sub, action, children }: { title: ReactNode; sub?: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-[1440px] space-y-4 px-4 pb-28 pt-5 lg:px-6 lg:pb-10">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0"><h1 className="text-2xl font-semibold">{title}</h1>{sub && <p className="mt-0.5 max-w-[75ch] text-soft">{sub}</p>}</div>
        {action}
      </div>
      {children}
    </div>
  );
}

export const Skel = ({ rows = 4, h = 18 }: { rows?: number; h?: number }) => (
  <div className="space-y-3" role="status" aria-label="Loading">{Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton" style={{ height: h, width: `${[100, 86, 94, 72][i % 4]}%` }} />)}</div>
);

export function Fail({ error, fix, retry, compact }: { error: string; fix?: string | null; retry?: () => void; compact?: boolean }) {
  const setup = !!fix && /\.env/.test(fix);
  return (
    <div role="alert" className={cx("flex gap-3 text-[13px]", !compact && "py-1")}>
      <AlertTriangle aria-hidden className={cx("mt-0.5 size-4 shrink-0", setup ? "text-faint" : "text-warn")} />
      <div className="min-w-0"><p>{error}</p>{fix && <p className="break-words text-soft">{fix}</p>}
        <div className="flex gap-3">{setup && <Link href="/settings" className="link text-soft">See setup</Link>}{retry && <button onClick={retry} className="link text-soft">Try again</button>}</div>
      </div>
    </div>
  );
}
export const FailOf = ({ e, retry }: { e: ApiError; retry?: () => void }) => <Fail error={e.message} fix={e.fix} retry={retry} />;

export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => <div className="px-2 py-10 text-center"><p className="font-medium">{title}</p><div className="mx-auto mt-1 max-w-[52ch] text-soft">{children}</div></div>;

export function Tabs<T extends string>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: readonly (readonly [T, string])[]; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="flex max-w-full gap-0.5 overflow-x-auto">
      {items.map(([k, l]) => <button key={k} role="tab" aria-selected={value === k} onClick={() => onChange(k)} className={cx("whitespace-nowrap rounded-md px-2.5 py-1 text-[13px] font-medium transition-colors", value === k ? "bg-raised text-ink" : "text-soft hover:text-ink")}>{l}</button>)}
    </div>
  );
}

export function Delta({ v, unit = "%", d = 2, className }: { v: number | null | undefined; unit?: string; d?: number; className?: string }) {
  if (v === null || v === undefined) return <span className="text-faint">n/a</span>;
  const I = v >= 0 ? ArrowUp : ArrowDown;
  return <span className={cx("num inline-flex items-center gap-0.5 whitespace-nowrap", v > 0 ? "text-up" : v < 0 ? "text-down" : "text-soft", className)}>{v !== 0 && <I aria-hidden className="size-3" strokeWidth={2.5} />}{v < 0 && <span className="sr-only">down </span>}{unit === "%" ? pct(Math.abs(v), d) : `${Math.abs(v).toFixed(d)} ${unit}`}</span>;
}

/* ---- provenance: every figure can say where it came from ---- */
export function FreshMark({ f, conflict }: { f: Freshness; conflict?: boolean }) {
  if (conflict) return <svg viewBox="0 0 10 10" className="size-2.5 text-warn" aria-label="Sources disagree"><path d="M1 3.4h8M1 6.6h8M7.2 1 2.8 9" stroke="currentColor" strokeWidth="1.3" fill="none" /></svg>;
  const p = { live: <circle cx="5" cy="5" r="3.4" fill="currentColor" />, delayed: <><circle cx="5" cy="5" r="3" fill="none" stroke="currentColor" strokeWidth="1.2" /><path d="M5 2a3 3 0 0 0 0 6z" fill="currentColor" /></>, eod: <circle cx="5" cy="5" r="3" fill="none" stroke="currentColor" strokeWidth="1.2" />, periodic: <rect x="2.2" y="2.2" width="5.6" height="5.6" fill="none" stroke="currentColor" strokeWidth="1.2" />, stale: <path d="M5 1.2 9.2 8.8H.8z" fill="none" stroke="currentColor" strokeWidth="1.2" /> }[f];
  return <svg viewBox="0 0 10 10" className={cx("size-2.5", f === "live" ? "text-up" : f === "stale" ? "text-warn" : "text-faint")} aria-label={FRESH[f]}>{p}</svg>;
}
const Row = ({ k, children }: { k: string; children: ReactNode }) => <div className="grid grid-cols-[84px_1fr] gap-2"><dt className="text-faint">{k}</dt><dd className="min-w-0 break-words">{children}</dd></div>;

export function Pop({ label, children, body, className }: { label: string; children: ReactNode; body: ReactNode; className?: string }) {
  const [at, setAt] = useState<{ x: number; y: number; up: boolean } | null>(null);
  const btn = useRef<HTMLButtonElement>(null), box = useRef<HTMLDivElement>(null), id = useId();
  const open = () => { const r = btn.current!.getBoundingClientRect(); const up = r.bottom > innerHeight - 320 && r.top > 320; setAt({ x: Math.max(8, Math.min(r.left, innerWidth - 328)), y: up ? innerHeight - r.top + 6 : r.bottom + 6, up }); };
  useEffect(() => {
    if (!at) return;
    const off = (e: globalThis.Event) => { if (!box.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) setAt(null); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { setAt(null); btn.current?.focus(); } };
    document.addEventListener("pointerdown", off); document.addEventListener("keydown", key); document.addEventListener("scroll", off, true);
    return () => { document.removeEventListener("pointerdown", off); document.removeEventListener("keydown", key); document.removeEventListener("scroll", off, true); };
  }, [at]);
  useLayoutEffect(() => { if (at) box.current?.focus({ preventScroll: true }); }, [at]);
  return (<>
    <button ref={btn} type="button" aria-label={label} aria-expanded={!!at} aria-controls={at ? id : undefined} onClick={(e) => { e.stopPropagation(); e.preventDefault(); if (at) setAt(null); else open(); }} className={className}>{children}</button>
    {at && createPortal(<div ref={box} id={id} tabIndex={-1} role="dialog" aria-label={label} onClick={(e) => e.stopPropagation()} style={{ left: at.x, [at.up ? "bottom" : "top"]: at.y }} className="fixed z-50 max-h-[310px] w-80 overflow-y-auto rounded-lg border border-line bg-raised p-3.5 text-left text-[12.5px] leading-snug shadow-2xl outline-none">{body}</div>, document.body)}
  </>);
}

export function Fig({ p, className, text }: { p: DataPoint; className?: string; text?: string }) {
  const c = p.conflict, t = text ?? show(p);
  return (
    <Pop label={`${p.label}: ${t}. Show source`} className={cx("num group inline-flex items-center gap-1 whitespace-nowrap rounded-sm decoration-faint decoration-dotted underline-offset-4 hover:underline", className)} body={
      <dl className="space-y-1.5">
        <div className="mb-2 flex items-baseline justify-between gap-3 border-b border-line pb-2"><span className="font-semibold">{p.label}</span><span className="num">{value(p.value, p.unit, p.currency)}</span></div>
        <Row k="Source">{p.source_url ? <a className="link inline-flex items-center gap-1" href={p.source_url} target="_blank" rel="noreferrer">{p.source}<ExternalLink aria-hidden className="size-3" /></a> : p.source}</Row>
        <Row k="Timing"><span className="inline-flex items-center gap-1.5"><FreshMark f={p.freshness} />{FRESH[p.freshness]}</span></Row>
        {p.period && <Row k="Period">{p.period}</Row>}
        {p.as_of && <Row k="As of">{when(p.as_of)}</Row>}
        {p.published_at && <Row k="Published">{when(p.published_at)}</Row>}
        <Row k="Retrieved">{when(p.retrieved_at)}</Row>
        <Row k="Type">{{ actual: "Reported figure", calculated: "Calculated by ATLAS or the vendor", estimated: "Estimate, not a result" }[p.basis]}</Row>
        {p.note && <p className="border-t border-line pt-2 text-soft">{p.note}</p>}
        {c && <div className="border-t border-line pt-2"><p className={cx("mb-1 font-medium", c.has_conflict && "text-warn")}>{c.has_conflict ? "Sources disagree" : "Checked against other sources"}</p>
          <ul className="space-y-1">{c.checked_against.map((o, i) => <li key={i} className="flex justify-between gap-3"><span className="text-soft">{o.source}{o.status === "outdated" && ", older figure"}</span><span className="num whitespace-nowrap">{value(o.value, p.unit, p.currency)} <span className="text-faint">({o.difference_pct.toFixed(1)}% apart)</span></span></li>)}</ul>
          {c.has_conflict && <p className="mt-1.5 text-soft">{c.rule}</p>}</div>}
      </dl>}>
      {t}<FreshMark f={p.freshness} conflict={c?.has_conflict} />
    </Pop>
  );
}

export const Src = ({ name, url, at, fresh, note }: { name: string; url?: string | null; at?: string | null; fresh?: Freshness; note?: string | null }) => (
  <p className="text-xs text-faint">{fresh && <span className="mr-1.5 inline-block align-[-1px]"><FreshMark f={fresh} /></span>}<span>Source: {url ? <a className="link" href={url} target="_blank" rel="noreferrer">{name}</a> : name}{at && `, retrieved ${when(at)}`}.{note && ` ${note}`}</span></p>
);
export const Out = ({ href, children, className }: { href: string; children: ReactNode; className?: string }) => <a href={href} target="_blank" rel="noreferrer" className={cx("link", className)}>{children}</a>;
