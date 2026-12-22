"""Agents 1-6: they gather and check. None of them writes prose for the reader; they only add evidence."""
import asyncio
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Awaitable, Callable
from ..http import SourceError, gather, now, ok
from ..services import company, economy, etf, markets, news, quotes, retrieval
from ..services.company import money
from .ledger import Ledger, fmt

Emit = Callable[[dict], Awaitable[None]]


@dataclass
class Ctx:
    question: str
    depth: str                       # quick | detailed | deep
    symbols: list[str]
    topics: set[str]
    category: str | None = None
    led: Ledger = field(default_factory=Ledger)
    data: dict[str, Any] = field(default_factory=dict)
    emit: Emit = None  # type: ignore[assignment]
    funds: set[str] = field(default_factory=set)
    news_n: int = 6


def _err(ctx: Ctx, what: str, e) -> None:
    ctx.led.gap(f"{what}: {e.reason}" + (f" {e.fix}" if e.fix else ""))


ORDER = ["market_cap", "revenue", "revenue_growth_annual", "revenue_growth_quarter", "net_income", "gross_margin", "operating_margin", "net_margin", "free_cash_flow",
         "cash", "total_debt", "roe", "roic", "debt_to_equity", "pe", "forward_pe", "ps", "pb", "ev", "ev_ebitda", "dividend_yield"]


async def company_analyst(ctx: Ctx) -> str:
    who, led = "Company Analyst", ctx.led

    async def one(sym: str):
        r = await company.resolve(sym)
        prof, fu = await gather(company.profile(sym), company.fundamentals(r["cik"]))
        d = ctx.data.setdefault("companies", {}).setdefault(sym, {"name": r["name"], "ev": {}})
        if ok(prof):
            d["profile"], d["name"] = prof, prof["name"]
            d["ev"]["profile"] = led.add("filing", f"{sym} is {prof['name']}, listed on {prof['exchange']}. The SEC classes its industry as {prof['industry']}.", "SEC EDGAR", prof["sec_url"], prof["retrieved_at"], who, quality=100).n
        if ok(fu):
            val = await company.valuation(sym, fu)
            m = {**val["summary"], **val["metrics"]}
            d["metrics"], d["fu"], d["missing"] = m, fu, val["missing"]
            if val["quote"]:
                d["ev"]["price"] = led.point(val["quote"]["price"], sym, who).n
            for k in ORDER if ctx.depth != "quick" else ORDER[:13] + ["pe"]:
                if k in m:
                    d["ev"][k] = led.point(m[k], sym, who).n
            for x in val["missing"]:
                led.gap(f"{sym} {x.label}: {x.reason}" + (f" {x.fix}" if x.fix else ""))
            if ctx.depth != "quick":
                rows = fu.annual[-(5 if ctx.depth == "detailed" else 8):]
                d["trend"] = []
                for row in rows:
                    c = row["cells"]
                    bits = [f"{l} {money(c[k]['value'], fu.currency) if u else format(c[k]['value'], '.1f') + '%'}" for k, l, u in
                            (("revenue", "revenue", 1), ("net_income", "net income", 1), ("operating_margin", "operating margin", 0), ("free_cash_flow", "free cash flow", 1)) if c.get(k)]
                    src = c.get("revenue") or c.get("net_income")
                    if bits and src:
                        e = led.add("filing", f"{sym} {row['period']} (year ended {row['end']}): {', '.join(bits)}.", "SEC EDGAR", src["url"], fu.retrieved_at, who, src["filed"], 100)
                        d["trend"].append((row, e.n))
                ctx.data.setdefault("tables", []).append(_trend_table(sym, fu, rows, d["trend"]))
        else:
            _err(ctx, f"{sym} financials", fu)
        jobs = {"business": company.business(sym)}
        if ctx.depth != "quick" or "earnings" in ctx.topics:
            jobs["earnings"] = company.earnings(sym)
        if ctx.depth != "quick" or "performance" in ctx.topics:
            jobs["history"] = quotes.history(sym, "5Y" if ctx.depth == "deep" else "2Y")
        for kind, x in zip(jobs, await gather(*jobs.values())):
            if not ok(x):
                _err(ctx, f"{sym} {'annual report text' if kind == 'business' else 'earnings' if kind == 'earnings' else 'price history'}", x)
            elif kind == "business":
                d["business"], s = x, x["source"]
                if x["description"]:
                    d["ev"]["business"] = led.add("filing", f"{sym} describes its business: {x['description'][:900]}", f"SEC EDGAR, {s['title']}", s["url"], fu.retrieved_at if ok(fu) else now(), who, s["filed"], 100).n
                for k, rows in x["segments"].items():
                    tot = sum(r["value"] for r in rows if r["value"] > 0)
                    if rows and tot:
                        cur = d["fu"].currency if "fu" in d else "USD"
                        txt = "; ".join(f"{r['name']} {money(r['value'], cur)}" + (f" ({r['growth']:+.1f}% from a year earlier)" if r["growth"] is not None else "") for r in rows[:7])
                        d["ev"]["seg_" + k] = led.add("filing", f"{sym} revenue by {k}, period ended {rows[0]['period_end']}: {txt}.", f"SEC EDGAR, {s['title']}", s["url"], now(), who, s["filed"], 100).n
                if x["risks"]:
                    d["risk_ev"] = [(t, led.add("filing", f"{sym} risk factor, in the company's words: {t}", f"SEC EDGAR, {s['title']}", s["url"], now(), who, s["filed"], 100).n) for t in x["risks"][:4 if ctx.depth == "quick" else 8]]
            elif kind == "earnings":
                d["earnings"] = x
                a = x["analysis"]
                if a and x["quarters"]:
                    c = x["quarters"][-1]["cells"]
                    src = c.get("revenue") or c.get("net_income")
                    d["ev"]["quarter"] = led.add("filing", f"{sym} latest reported quarter, {a['period']}: " + " ".join(a["summary"] + a["positive"] + a["negative"]), "SEC EDGAR", src["url"], x["retrieved_at"], who, src["filed"], 100).n
                if x["release"]:
                    rel = x["release"]
                    add = lambda label, t: led.add("filing", f"{sym} {label}: {t}", "Company earnings release (SEC EDGAR)", rel["url"], x["retrieved_at"], who, rel["filed"], 90).n
                    d["guidance_ev"] = [(t, add("guidance, a company projection", t)) for t in rel["guidance"][:3]]
                    d["commentary_ev"] = [(t, add("management comment", t)) for t in rel["commentary"][:2]]
                if x["next"]:
                    d["ev"]["next"] = led.add("market", f"{sym} next earnings are expected on {x['next']['date']}.", x["next"]["source"], None, x["next"]["retrieved_at"], who, quality=70).n
            else:
                s, _ = x
                d["returns"] = quotes.returns([(p.t, p.v) for p in s.points])
                txt = "; ".join(f"{r['window']} {r['pct']:+.1f}%" for r in d["returns"] if r["pct"] is not None and r["window"] != "Max")
                if txt:
                    d["ev"]["returns"] = led.add("market", f"{sym} share price change to {s.points[-1].t}: {txt}.", s.source, s.source_url, s.retrieved_at, who, quality=78, freshness=s.freshness).n
        return sym
    companies = [s for s in ctx.symbols if s not in ctx.funds]
    res = await gather(*[one(s) for s in companies])
    for s, r in zip(companies, res):
        if not ok(r):
            _err(ctx, s, r)
    fres = await gather(*[etf.fund(s) for s in ctx.symbols if s in ctx.funds])
    for s, f in zip([s for s in ctx.symbols if s in ctx.funds], fres):
        if not ok(f):
            _err(ctx, s, f)
            continue
        ctx.data.setdefault("fund_data", {})[s] = f
        evs = f["ev"] = {}
        for k, p in f["facts"].items():
            evs[k] = led.point(p, s, who).n
        if "error" not in f["portfolio"]:
            p = f["portfolio"]
            evs["portfolio"] = led.add("filing", f"{s} ({p['series']}) held {p['count']:,} positions on {p['as_of']}. Its ten largest were {p['top10_weight']:.1f}% of assets: " + ", ".join(f"{h['name']} {h['weight']:.1f}%" for h in p["top"][:10]) + ".", "SEC EDGAR, Form N-PORT", p["index_url"], p["retrieved_at"], who, p["as_of"], 100).n
            evs["countries"] = led.add("filing", f"{s} by country of issuer: " + ", ".join(f"{c['name']} {c['weight']:.1f}%" for c in p["countries"][:5]) + ".", "SEC EDGAR, Form N-PORT", p["index_url"], p["retrieved_at"], who, p["as_of"], 100).n
        else:
            led.gap(f"{s} holdings: {f['portfolio']['error']}")
        if f["needs"]:
            led.gap(f"{s}: {f['needs']}")
    return f"Read filings and figures for {', '.join(ctx.symbols)}"


def _trend_table(sym, fu, rows, ev) -> dict:
    cite = {r["period"]: n for r, n in ev}
    out = []
    for k, l, money_ in (("revenue", "Revenue", 1), ("revenue_growth", "Revenue growth", 0), ("gross_margin", "Gross margin", 0), ("operating_margin", "Operating margin", 0), ("net_income", "Net income", 1), ("eps", "Diluted EPS", 2), ("free_cash_flow", "Free cash flow", 1)):
        cells = []
        for r in rows:
            c = r["cells"].get(k)
            cells.append("Not reported" if not c else f"{c['value']:.1f}%" if money_ == 0 else f"{c['value']:,.2f}" if money_ == 2 else money(c["value"], fu.currency).replace(" trillion", "T").replace(" billion", "B").replace(" million", "M"))
        if any(c != "Not reported" for c in cells):
            out.append([l, *cells])
    return {"title": f"{sym} by fiscal year", "columns": ["", *[r["period"] for r in rows]], "rows": out, "cites": sorted(set(cite.values())), "note": "Reported to the SEC. Growth, margins and free cash flow are calculated."}


async def news_investigator(ctx: Ctx) -> str:
    who = "News Investigator"
    names = {s: (ctx.data.get("companies", {}).get(s, {}).get("name") or "") for s in ctx.symbols}
    for s in ctx.symbols:
        if not names[s]:
            r = (await gather(company.resolve(s)))[0]
            names[s] = r["name"] if ok(r) else ""
    jobs = [news.stories(s, names[s]) for s in ctx.symbols[:3]] or [news.stories(category=ctx.category)]
    total = 0
    for s, r in zip(ctx.symbols[:3] or [None], await gather(*jobs)):
        if not ok(r):
            _err(ctx, f"{s or 'Market'} news", r)
            continue
        # Best corroborated and most recent first.
        top = sorted(r["stories"], key=lambda c: (c["status"] == "opinion", -(c["independent_count"] > 1 or c["official"]), -_ts(c["published_at"])))[: ctx.news_n]
        ctx.data.setdefault("news", {})[s or "market"] = [(c, ctx.led.news(c, who).n) for c in top]
        total += r["articles"]
        if not top:
            ctx.led.gap(f"{s or 'Market'} news: no recent stories were found in the connected sources.")
        for st in r["sources"]:
            if st["error"]:
                ctx.led.gap(f"News source {st['source']}: {st['error']}")
    return f"Read {total} articles and grouped repeats of the same story"


def _ts(s: str | None) -> float:
    from datetime import datetime
    return datetime.fromisoformat(s).timestamp() if s else 0


async def competitor_analyst(ctx: Ctx) -> str:
    who = "Competitor Analyst"
    cos = [s for s in ctx.symbols if s not in ctx.funds]
    if not cos:
        return "No companies to compare"
    if len(cos) == 1:
        p = await company.peers(cos[0], 3 if ctx.depth == "detailed" else 5)
        syms, ctx.data["peer_method"] = [cos[0], *p["symbols"]], p["method"]
        if not p["symbols"]:
            ctx.led.gap("Competitors: " + p["method"] + ".")
            return "No peer list available"
    else:
        syms, ctx.data["peer_method"] = cos, "Companies you named"
    cmp = await company.compare(syms[:6])
    ctx.data["compare"] = cmp
    for c in cmp["columns"]:
        for k in ("revenue", "revenue_growth_annual", "gross_margin", "operating_margin", "net_margin", "debt_to_equity", "market_cap", "pe"):
            if k in c["metrics"]:
                ctx.led.point(c["metrics"][k], c["symbol"], who)
    for e in cmp["errors"]:
        ctx.led.gap(f"{e['symbol']}: {e['reason']}")
    keys = [k for k in company.COMPARE if any(k in c["metrics"] for c in cmp["columns"])]
    lab = {k: next(c["metrics"][k].label for c in cmp["columns"] if k in c["metrics"]) for k in keys}
    short = lambda p: fmt(p).replace(" trillion", "T").replace(" billion", "B").replace(" million", "M")
    cites = sorted({ctx.led.point(c["metrics"][k], c["symbol"], who).n for c in cmp["columns"] for k in ("revenue", "market_cap") if k in c["metrics"]})
    ctx.data.setdefault("tables", []).append({"title": "Side by side", "columns": ["", *[c["symbol"] for c in cmp["columns"]]],
        "rows": [[lab[k], *[short(c["metrics"][k]) if k in c["metrics"] else "Not available" for c in cmp["columns"]]] for k in keys], "cites": cites, "note": ctx.data["peer_method"] + ". Flow figures cover the last twelve months where quarterly data allows."})
    return f"Compared {', '.join(c['symbol'] for c in cmp['columns'])}"


async def economic_analyst(ctx: Ctx) -> str:
    who = "Economic Analyst"
    ids = ["core_pce", "cpi", "unemployment", "fed_upper", "y10", "gdp"] if ctx.depth != "deep" and "economy" not in ctx.topics else ["cpi", "core_cpi", "pce", "core_pce", "unemployment", "payrolls", "fed_upper", "y2", "y10", "curve", "gdp", "retail", "manufacturing", "sentiment"]
    checks, *res = await gather(economy.cross_checks(), *[economy.indicator(i) for i in ids])
    ctx.data["econ"] = {}
    for i, r in zip(ids, res):
        if not ok(r):
            _err(ctx, economy.INDICATORS[i]["label"], r)
            continue
        latest, prev, _ = r
        if ok(checks) and i in checks:
            latest = economy.reconcile([latest, checks[i]], 2 if i == "cpi" else 0.5)
        ctx.data["econ"][i] = (latest, prev, ctx.led.point(latest, "", who).n, ctx.led.point(prev, "", who).n if prev else None)
    if "fed" in ctx.topics or "economy" in ctx.topics or ctx.depth == "deep":
        items = (await gather(news.feeds.rss("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", "official")))[0]
        if ok(items):
            pol = [i for i in items if re.search(r"fomc|federal funds|monetary policy|minutes|economic projections|discount rate", i.title, re.I)][:3] or items[:2]
            ctx.data["fed"] = [(i, ctx.led.add("official", f"Federal Reserve press release: {i.title}. {i.summary}", "Federal Reserve", i.url, i.retrieved_at, who, i.published_at, 98).n) for i in pol]
        else:
            _err(ctx, "Federal Reserve announcements", items)
        for s, e, dec in economy.FOMC:
            if e >= now().date().isoformat() and dec:
                ctx.data["next_fomc"] = ctx.led.add("official", f"The next scheduled Fed interest rate decision is on {e}. Dates are tentative until confirmed.", "Federal Reserve meeting calendar", economy.FOMC_URL, economy.FOMC_CHECKED, who, quality=98).n
                ctx.data["next_fomc_date"] = e
                break
    return f"Read {len(ctx.data['econ'])} economic indicators"


async def market_researcher(ctx: Ctx) -> str:
    who = "Market Researcher"
    ov, sec_ = await gather(markets.overview(), markets.sectors())
    n = 0
    if ok(ov):
        ctx.data["market"] = {}
        for r in ov["rows"]:
            if "value" not in r:
                if r["id"] in ("sp500", "nasdaq", "vix"):
                    ctx.led.gap(f"{r['label']}: {r['error']}")
                continue
            v = r["value"]
            ch = f", {'up' if r['change'] >= 0 else 'down'} {abs(r['change_pct']):.2f}% from the previous close" if r["change_pct"] is not None and r["change"] is not None else f", {'up' if (r['change'] or 0) >= 0 else 'down'} {abs(r['change']):.2f} percentage points" if r["change"] is not None else ""
            e = ctx.led.add("macro" if v.provider in ("fred", "treasury") else "market", f"{r['label']} was {fmt(v)} as of {(v.as_of or '')[:10]}{ch}.", v.source, v.source_url, v.retrieved_at, who, quality=90, freshness=v.freshness, flags=["stale"] if v.freshness == "stale" else [])
            ctx.data["market"][r["id"]] = (r, e.n)
            n += 1
    if ok(sec_):
        rows = sec_["rows"]
        p = rows[0]["price"]
        ctx.data["sectors"] = (rows, ctx.led.add("market", "Sector funds on the day: " + ", ".join(f"{r['sector']} {r['change_pct']:+.2f}%" for r in rows) + ".", p.source, p.source_url, p.retrieved_at, who, quality=78, freshness=p.freshness).n)
    else:
        _err(ctx, "Sector performance", sec_)
    return f"Read {n} market indicators"


async def data_verification(ctx: Ctx) -> str:
    """Agent 5. Runs in code: checks freshness, corroboration and disagreement across everything gathered."""
    led, checks = ctx.led, []
    stale = [e for e in led.items if "stale" in e.flags]
    single = [e for e in led.items if "single source" in e.flags]
    social = [e for e in led.items if e.kind == "sentiment"]
    checks.append({"check": "Sources agree", "ok": not led.conflicts, "detail": f"{len(led.conflicts)} figure{'s' if len(led.conflicts) != 1 else ''} differ between sources." if led.conflicts else "No figure that could be cross-checked was in conflict."})
    checks.append({"check": "Data is current", "ok": not stale, "detail": f"{len(stale)} item{'s come' if len(stale) != 1 else ' comes'} from a saved copy because the source did not respond." if stale else "Every item was read from its source or a fresh copy."})
    for s, d in ctx.data.get("companies", {}).items():
        fu = d.get("fu")
        if fu and (fu.quarterly or fu.annual):
            end = max([r["end"] for r in fu.quarterly[-1:] + fu.annual[-1:]])
            age = (now().date() - date.fromisoformat(end)).days
            checks.append({"check": f"{s} filings are recent", "ok": age < 200, "detail": f"Latest reported period ended {end}, {age} days ago."})
            if age >= 200:
                led.gap(f"{s}: the latest structured financials are {age} days old.")
        # Independent arithmetic check: assets should equal liabilities plus equity.
        if fu and fu.annual:
            c = fu.annual[-1]["cells"]
            a, l, q = (c.get(k) for k in ("assets", "liabilities", "equity"))
            if a and l and q:
                gap = abs(a["value"] - l["value"] - q["value"]) / a["value"] * 100
                checks.append({"check": f"{s} balance sheet adds up", "ok": gap < 5, "detail": f"Assets match liabilities plus equity to within {gap:.1f}%." + (" Minority interests can explain a gap." if gap > 1 else "")})
    if single:
        checks.append({"check": "News is corroborated", "ok": False, "detail": f"{len(single)} news item{'s' if len(single) != 1 else ''} came from a single publisher and {'are' if len(single) != 1 else 'is'} marked that way."})
    if social:
        checks.append({"check": "Social posts kept apart", "ok": True, "detail": "Social posts are used for mood only, never as facts."})
    ctx.data["checks"] = checks
    await asyncio.sleep(0)
    return f"Ran {len(checks)} checks on {len(led.items)} pieces of evidence"


# ---- tools the model can call to close gaps ---------------------------------------------------------
S = {"type": "string"}
TOOLS = [
    {"name": "get_company_financials", "description": "Reported financials, margins, balance sheet and valuation for one US-listed company.", "input_schema": {"type": "object", "properties": {"symbol": S}, "required": ["symbol"]}},
    {"name": "search_filings", "description": "Find passages in a company's latest 10-K, 10-Q and earnings release. Use for strategy, risks, customers, segments, guidance, accounting.", "input_schema": {"type": "object", "properties": {"symbol": S, "query": S}, "required": ["symbol", "query"]}},
    {"name": "get_news", "description": "Recent news grouped into stories. Give a symbol, or a category from: " + ", ".join(news.CATEGORIES), "input_schema": {"type": "object", "properties": {"symbol": S, "category": S}}},
    {"name": "get_economic_indicator", "description": "Latest and previous value of one US economic indicator. ids: " + ", ".join(economy.INDICATORS), "input_schema": {"type": "object", "properties": {"id": S}, "required": ["id"]}},
    {"name": "get_earnings", "description": "Latest quarter against a year earlier, plus guidance and management comments from the official release.", "input_schema": {"type": "object", "properties": {"symbol": S}, "required": ["symbol"]}},
    {"name": "get_fund", "description": "Holdings, cost and concentration of an ETF.", "input_schema": {"type": "object", "properties": {"symbol": S}, "required": ["symbol"]}},
    {"name": "get_price_performance", "description": "Share price returns over standard windows.", "input_schema": {"type": "object", "properties": {"symbol": S}, "required": ["symbol"]}},
]


def tool_runner(ctx: Ctx):
    """Every tool result enters the ledger first, and the model only sees numbered evidence."""
    who = "Research tools"

    async def run(name: str, a: dict) -> str:
        n0 = len(ctx.led.items)
        extra: list[int] = []
        sym = str(a.get("symbol") or "").upper()[:12]
        await ctx.emit({"type": "tool", "name": name, "args": {k: str(v)[:80] for k, v in a.items()}})
        try:
            if name == "search_filings":
                for p in await retrieval.search_filings(sym, str(a.get("query", ""))[:200]):
                    extra.append(ctx.led.add("filing", f"{p['title']}: {p['text'][:1100]}", f"SEC EDGAR, {p['title']}", p["url"], p["retrieved_at"], who, p["filed"], 100).n)
            elif name in ("get_company_financials", "get_earnings", "get_fund", "get_price_performance"):
                sub = Ctx(ctx.question, "quick", [sym], {"earnings"} if name == "get_earnings" else {"performance"} if name == "get_price_performance" else set(), led=ctx.led, emit=ctx.emit, funds={sym} if name == "get_fund" else set())
                await company_analyst(sub)
            elif name == "get_news":
                r = await news.stories(sym or None, (await company.resolve(sym))["name"] if sym else "", a.get("category") if a.get("category") in news.CATEGORIES else None)
                extra += [ctx.led.news(c, who).n for c in r["stories"][:8]]
            elif name == "get_economic_indicator":
                iid = str(a.get("id"))
                if iid not in economy.INDICATORS:
                    return "Unknown indicator id."
                latest, prev, _ = await economy.indicator(iid)
                extra += [ctx.led.point(p, "", who).n for p in (latest, prev) if p]
            else:
                return "Unknown tool."
        except SourceError as e:
            return f"Not available: {e.reason}"
        except Exception:
            import logging
            logging.getLogger("atlas.agents").exception("tool %s failed", name)
            return "This tool failed."
        ns = sorted(set(extra) | set(range(n0 + 1, len(ctx.led.items) + 1)))
        return "\n".join(f"[{e.n}] ({e.kind}; {e.source}) {e.claim}" for n in ns if (e := ctx.led.get(n))) or "Nothing found."
    return run
