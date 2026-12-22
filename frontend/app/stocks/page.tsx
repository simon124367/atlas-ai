"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Lookup } from "@/components/shell";
import { Page, Panel } from "@/components/ui";

const START = [["NVDA", "NVIDIA", "Chips for AI and graphics"], ["AAPL", "Apple", "Phones, computers and services"], ["MSFT", "Microsoft", "Software and cloud"], ["AMZN", "Amazon", "Retail and cloud"], ["GOOGL", "Alphabet", "Search, ads and cloud"], ["TSLA", "Tesla", "Electric vehicles and energy"], ["AMD", "AMD", "Processors"], ["JPM", "JPMorgan Chase", "Banking"], ["LLY", "Eli Lilly", "Medicines"], ["WMT", "Walmart", "Retail"], ["XOM", "Exxon Mobil", "Oil and gas"], ["CAT", "Caterpillar", "Heavy machinery"]];
export default function Stocks() {
  const r = useRouter();
  return (
    <Page title="Stocks" sub="Look up any company registered with the SEC, by name or ticker.">
      <Lookup id="stock" autoFocus placeholder="Company name or ticker" onPick={(h) => r.push(h.type === "fund" ? `/etfs?symbols=${h.symbol}` : `/stocks/${h.symbol}`)} />
      <Panel title="Examples from different industries" note="A place to start, not a recommendation" flush><ul className="grid sm:grid-cols-2 lg:grid-cols-3">{START.map(([s, n, w]) => <li key={s} className="border-b border-line/60"><Link href={`/stocks/${s}`} className="flex items-baseline gap-3 px-4 py-3 transition-colors hover:bg-raised"><span className="num w-14 font-semibold">{s}</span><span className="min-w-0"><span className="block">{n}</span><span className="block text-[13px] text-faint">{w}</span></span></Link></li>)}</ul></Panel>
    </Page>
  );
}
