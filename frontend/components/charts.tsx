"use client";
import { AreaSeries, CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, createChart } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { Bar as RBar, BarChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Bar, Series } from "@/lib/types";
import { value, when } from "@/lib/fmt";

export const COLORS = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"];
const AXIS = { fill: "#82878f", fontSize: 11 }, GRID = "#24272a";

export function Spark({ data, up, w = 84, h = 24 }: { data: number[]; up?: boolean | null; w?: number; h?: number }) {
  if (data.length < 2) return <span style={{ width: w, height: h }} className="inline-block" />;
  const lo = Math.min(...data), hi = Math.max(...data), k = hi - lo || 1;
  const d = data.map((v, i) => `${i ? "L" : "M"}${((i / (data.length - 1)) * (w - 2) + 1).toFixed(1)} ${(h - 2 - ((v - lo) / k) * (h - 4)).toFixed(1)}`).join("");
  return <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden className="shrink-0"><path d={d} fill="none" stroke={up == null ? "#a3a7ae" : up ? "#45b86c" : "#ef6b69"} strokeWidth="1.4" strokeLinejoin="round" /></svg>;
}

/** Price chart on TradingView's open-source library. */
export function PriceChart({ series, bars, candles, height = 320, unit = "USD" }: { series: Series; bars?: Bar[]; candles?: boolean; height?: number; unit?: string }) {
  const el = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<{ t: string; v: number; b?: Bar } | null>(null);
  useEffect(() => {
    if (!el.current || !series.points.length) return;
    const c = createChart(el.current, {
      height, autoSize: true, layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#82878f", fontFamily: "Archivo Variable, sans-serif", fontSize: 11, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: GRID } }, rightPriceScale: { borderVisible: false }, timeScale: { borderColor: "#2b2e32", fixLeftEdge: true, fixRightEdge: true },
      crosshair: { mode: CrosshairMode.Magnet, vertLine: { color: "#5b6068", labelBackgroundColor: "#2b2e32" }, horzLine: { color: "#5b6068", labelBackgroundColor: "#2b2e32" } }, handleScroll: { vertTouchDrag: false },
    });
    const by = new Map((bars ?? []).map((b) => [b.t, b]));
    const priceFormat = { type: "custom" as const, minMove: 0.0001, formatter: (v: number) => (unit === "pct" ? v.toFixed(2) + "%" : v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: v < 10 ? 4 : 2 })) };
    let s;
    if (candles && bars?.length) {
      s = c.addSeries(CandlestickSeries, { upColor: "#45b86c", downColor: "#ef6b69", wickUpColor: "#45b86c", wickDownColor: "#ef6b69", borderVisible: false, priceFormat });
      s.setData(bars.map((b) => ({ time: b.t, open: b.o, high: b.h, low: b.l, close: b.c })));
      const v = c.addSeries(HistogramSeries, { priceScaleId: "vol", color: "#3a3e44", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
      v.setData(bars.filter((b) => b.v != null).map((b) => ({ time: b.t, value: b.v! })));
      c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    } else if (unit === "pct") {
      s = c.addSeries(LineSeries, { color: COLORS[0], lineWidth: 2, priceLineVisible: false, priceFormat });
      s.setData(series.points.map((p) => ({ time: p.t, value: p.v })));
    } else {
      s = c.addSeries(AreaSeries, { lineColor: COLORS[0], topColor: "#338ced2e", bottomColor: "#338ced03", lineWidth: 2, priceLineVisible: false, priceFormat });
      s.setData(series.points.map((p) => ({ time: p.t, value: p.v })));
    }
    c.timeScale().fitContent();
    const vals = new Map(series.points.map((p) => [p.t, p.v]));
    c.subscribeCrosshairMove((m) => { const t = m.time as string | undefined; setTip(t && vals.has(t) ? { t, v: vals.get(t)!, b: by.get(t) } : null); });
    return () => c.remove();
  }, [series, bars, candles, height, unit]);
  const last = series.points.at(-1), first = series.points[0], x = tip ?? (last ? { t: last.t, v: last.v } : null);
  return (
    <div>
      <p className="num mb-1 h-5 truncate text-[13px] text-soft" aria-live="off">{x && <><span className="text-ink">{value(x.v, unit, "USD")}</span> on {when(x.t)}{tip?.b && candles && `. Open ${tip.b.o.toFixed(2)}, high ${tip.b.h.toFixed(2)}, low ${tip.b.l.toFixed(2)}`}</>}</p>
      <div ref={el} style={{ height }} role="img" aria-label={`${series.label} from ${first?.t} to ${last?.t}. Started at ${first?.v.toFixed(2)}, ended at ${last?.v.toFixed(2)}.`} />
    </div>
  );
}

type Row = Record<string, number | string | null>;
type Key = { key: string; label: string };
function Tip({ active, payload, label, fmt }: { active?: boolean; payload?: readonly { name?: unknown; value?: unknown; color?: string }[]; label?: unknown; fmt: (v: number) => string }) {
  if (!active || !payload?.length) return null;
  return <div className="rounded-md border border-line bg-raised px-3 py-2 text-xs shadow-xl"><p className="mb-1 text-soft">{String(label)}</p>{payload.filter((p) => p.value != null).map((p, i) => <p key={i} className="flex items-center gap-2"><span className="size-2 rounded-[2px]" style={{ background: p.color }} /><span className="text-soft">{String(p.name)}</span><span className="num ml-auto pl-4">{fmt(Number(p.value))}</span></p>)}</div>;
}
export const Legend = ({ keys }: { keys: Key[] }) => keys.length < 2 ? null : <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-soft">{keys.map((k, i) => <li key={k.key} className="flex items-center gap-1.5"><span className="size-2 rounded-[2px]" style={{ background: COLORS[i] }} />{k.label}</li>)}</ul>;

export function Bars({ rows, x, keys, fmt, height = 220 }: { rows: Row[]; x: string; keys: Key[]; fmt: (v: number) => string; height?: number }) {
  return (<div><Legend keys={keys} />
    <ResponsiveContainer width="100%" height={height}><BarChart data={rows} barGap={2} margin={{ top: 6, right: 0, left: 0, bottom: 0 }}>
      <CartesianGrid vertical={false} stroke={GRID} /><XAxis dataKey={x} tick={AXIS} tickLine={false} axisLine={{ stroke: "#2b2e32" }} minTickGap={8} /><YAxis tick={AXIS} tickLine={false} axisLine={false} width={58} tickFormatter={fmt} />
      <ReferenceLine y={0} stroke="#3a3e44" /><Tooltip cursor={{ fill: "#ffffff08" }} content={(p) => <Tip active={p.active} payload={p.payload} label={p.label} fmt={fmt} />} />
      {keys.map((k, i) => <RBar key={k.key} dataKey={k.key} name={k.label} fill={COLORS[i]} radius={[3, 3, 0, 0]} maxBarSize={30} isAnimationActive={false} />)}
    </BarChart></ResponsiveContainer></div>);
}
export function Lines({ rows, x, keys, fmt, height = 220, dots }: { rows: Row[]; x: string; keys: Key[]; fmt: (v: number) => string; height?: number; dots?: boolean }) {
  return (<div><Legend keys={keys} />
    <ResponsiveContainer width="100%" height={height}><LineChart data={rows} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
      <CartesianGrid vertical={false} stroke={GRID} /><XAxis dataKey={x} tick={AXIS} tickLine={false} axisLine={{ stroke: "#2b2e32" }} minTickGap={24} /><YAxis tick={AXIS} tickLine={false} axisLine={false} width={52} tickFormatter={fmt} domain={["auto", "auto"]} />
      <Tooltip cursor={{ stroke: "#5b6068" }} content={(p) => <Tip active={p.active} payload={p.payload} label={p.label} fmt={fmt} />} />
      {keys.map((k, i) => <Line key={k.key} dataKey={k.key} name={k.label} stroke={COLORS[i]} strokeWidth={2} dot={dots ? { r: 3, fill: COLORS[i], strokeWidth: 0 } : false} connectNulls={false} isAnimationActive={false} />)}
    </LineChart></ResponsiveContainer></div>);
}

/** Horizontal shares of a whole, each labelled, so color carries nothing on its own. */
export function Shares({ rows, right, color = COLORS[0] }: { rows: { name: string; weight: number }[]; right?: (r: { name: string; weight: number }) => string; color?: string }) {
  const max = Math.max(...rows.map((r) => r.weight), 1);
  return <ul className="space-y-2">{rows.map((r) => <li key={r.name}><div className="mb-0.5 flex justify-between gap-3 text-[13px]"><span className="truncate">{r.name}</span><span className="num text-soft">{right ? right(r) : `${r.weight.toFixed(1)}%`}</span></div><div className="h-1.5 rounded-r-[3px]" style={{ width: `${Math.max(0.5, (r.weight / max) * 100)}%`, background: color }} /></li>)}</ul>;
}
