"""Everything about one company: identity, financials, valuation, peers, filings text and earnings."""
import asyncio
import re
from ..db import ScreenerRow, Session
from ..http import SourceError, gather, now, ok
from ..models import DataPoint, Unavailable
from ..providers import market, sec
from ..registry import LINK_ONLY, PROVIDERS
from . import quotes
from .fundamentals import Fundamentals
from .reconcile import reconcile
from .sectors import sector_for

_fund_cache: dict[int, tuple] = {}
# Editorial starting points for peers, used only when no data source supplies them. Shown as such.
CURATED_PEERS = {"NVDA": "AMD AVGO INTC QCOM", "AMD": "NVDA INTC QCOM AVGO", "AAPL": "MSFT GOOGL DELL HPQ", "MSFT": "GOOGL AMZN ORCL CRM",
                 "GOOGL": "META MSFT AMZN AAPL", "GOOG": "META MSFT AMZN AAPL", "AMZN": "WMT MSFT GOOGL COST", "META": "GOOGL PINS SNAP RDDT",
                 "TSLA": "GM F RIVN LCID", "JPM": "BAC C WFC GS", "BAC": "JPM C WFC USB", "XOM": "CVX COP OXY EOG", "CVX": "XOM COP OXY EOG",
                 "WMT": "COST TGT AMZN KR", "KO": "PEP KDP MNST", "PEP": "KO KDP MNST", "PFE": "MRK LLY JNJ BMY", "LLY": "PFE MRK ABBV BMY",
                 "JNJ": "PFE MRK ABBV ABT", "V": "MA AXP PYPL", "MA": "V AXP PYPL", "NFLX": "DIS WBD ROKU", "DIS": "NFLX CMCSA WBD",
                 "INTC": "AMD NVDA QCOM TXN", "ORCL": "MSFT CRM IBM SNOW", "CRM": "MSFT ORCL NOW ADBE", "F": "GM TSLA RIVN", "GM": "F TSLA RIVN",
                 "HD": "LOW WMT TGT", "BA": "LMT RTX GD", "UNH": "CVS CI ELV HUM", "CAT": "DE CMI", "NKE": "LULU DECK SKX"}


_FUND = re.compile(r"\bETFs?\b|\bSPDR\b|\bINDEX FUND\b|\bQQQ\b|\bEXCHANGE[- ]TRADED\b", re.I)


async def fund_symbols() -> set[str]:
    """Tickers that are funds: everything in the SEC's fund directory, plus unit trusts such as SPY that sit in the company one."""
    funds, d = await gather(sec.fund_directory(), sec.directory())
    return ({r["symbol"] for r in funds.data} if ok(funds) else set()) | ({r["ticker"] for r in d.data if _FUND.search(r["name"] or "")} if ok(d) else set())


async def resolve(symbol: str) -> dict:
    s = symbol.upper().strip().replace(".", "-")
    d = await sec.directory()
    for r in d.data:
        if r["ticker"] == s:
            return r
    raise SourceError("sec", f"No SEC-registered company uses the ticker {s}.", status=404)


async def search(q: str, limit: int = 10) -> list[dict]:
    q = q.strip()
    if not q:
        return []
    d, funds = await gather(sec.directory(), sec.fund_directory())
    if not ok(d):
        raise d
    u, words = q.upper(), q.lower().split()
    scored, seen = [], set()
    for i, r in enumerate(d.data):
        t, n = r["ticker"] or "", (r["name"] or "").lower()
        if t == u: sc = 0
        elif t.startswith(u) and len(u) >= 2: sc = 2
        elif n.startswith(q.lower()): sc = 1
        elif all(re.search(r"\b" + re.escape(w), n) for w in words): sc = 3
        else: continue
        scored.append((sc, i, {"symbol": t, "name": r["name"], "exchange": r["exchange"], "type": "company"}))
    fund = {r["symbol"]: r for r in funds.data} if ok(funds) else {}
    scored.sort(key=lambda x: x[:2])
    out = []
    for _, _, r in scored:
        if r["symbol"] in fund or _FUND.search(r["name"] or ""):
            r["type"] = "fund"
        if r["symbol"] not in seen:
            seen.add(r["symbol"]); out.append(r)
    if u in fund and u not in seen:
        out.insert(0, {"symbol": u, "name": f"Fund, SEC series {fund[u]['seriesId']}", "exchange": None, "type": "fund"})
    return out[:limit]


async def fundamentals(cik: int) -> Fundamentals:
    f = await sec.company_facts(cik)
    hit = _fund_cache.get(cik)
    if hit and hit[0] == (f.retrieved_at, f.stale):
        return hit[1]
    fu = await asyncio.to_thread(Fundamentals, f.data, cik, f.retrieved_at, f.stale)
    if len(_fund_cache) > 60:
        _fund_cache.pop(next(iter(_fund_cache)))
    _fund_cache[cik] = ((f.retrieved_at, f.stale), fu)
    return fu


def _vendor(pid, metric, label, value, unit, f, note=None, basis="actual", as_of=None) -> DataPoint | None:
    if value in (None, "", "None", "-", 0):
        return None
    return DataPoint(metric=metric, label=label, value=float(value), unit=unit, currency="USD" if unit == "USD" else None, provider=pid,
                     source=PROVIDERS[pid].name, source_url=quotes.HOME.get(pid), retrieved_at=f.retrieved_at, basis=basis,
                     freshness="stale" if f.stale else "eod", note=note, as_of=as_of)


async def vendor_metrics(symbol: str) -> tuple[dict[str, list[DataPoint]], list[SourceError]]:
    """Valuation figures as vendors publish them, for cross-checking ours and for estimates we can't compute."""
    out: dict[str, list[DataPoint]] = {}
    errs = []

    def add(p):
        if p:
            out.setdefault(p.metric, []).append(p)

    async def fh():
        f = await market.finnhub("stock/metric", 3600, symbol=symbol, metric="all")
        m = f.data.get("metric") or {}
        cap = m.get("marketCapitalization")
        add(_vendor("finnhub", "market_cap", "Market capitalization", cap * 1e6 if cap else None, "USD", f))
        for k, n, l, u in (("peTTM", "pe", "Price to earnings", "ratio"), ("psTTM", "ps", "Price to sales", "ratio"), ("pbQuarterly", "pb", "Price to book", "ratio"),
                           ("forwardPE", "forward_pe", "Forward price to earnings", "ratio"), ("currentEv/freeCashFlowTTM", "ev_fcf", "EV to free cash flow", "ratio"),
                           ("evEbitdaTTM", "ev_ebitda", "EV to EBITDA", "ratio"), ("dividendYieldIndicatedAnnual", "dividend_yield", "Dividend yield", "pct"), ("beta", "beta", "Beta", "ratio")):
            add(_vendor("finnhub", n, l, m.get(k), u, f, basis="estimated" if n == "forward_pe" else "calculated"))

    async def av():
        f = await market.av("OVERVIEW", 24 * 3600, symbol=symbol)
        o = f.data
        add(_vendor("alphavantage", "market_cap", "Market capitalization", o.get("MarketCapitalization"), "USD", f))
        add(_vendor("alphavantage", "forward_pe", "Forward price to earnings", o.get("ForwardPE"), "ratio", f, "Uses analyst estimates of future earnings.", "estimated"))
        add(_vendor("alphavantage", "revenue_ttm", "Revenue, last 12 months", o.get("RevenueTTM"), "USD", f, as_of=o.get("LatestQuarter")))
        for k, n, l in (("PERatio", "pe", "Price to earnings"), ("PriceToSalesRatioTTM", "ps", "Price to sales"), ("PriceToBookRatio", "pb", "Price to book"), ("EVToEBITDA", "ev_ebitda", "EV to EBITDA")):
            add(_vendor("alphavantage", n, l, o.get(k), "ratio", f, basis="calculated"))

    async def fmp():
        d, f = await market.fmp_first("profile", 6 * 3600, symbol=symbol)
        add(_vendor("fmp", "market_cap", "Market capitalization", d.get("marketCap"), "USD", f))
    for pid, fn in (("finnhub", fh), ("alphavantage", av), ("fmp", fmp)):
        if PROVIDERS[pid].configured:
            r = (await gather(fn()))[0]
            if isinstance(r, SourceError):
                errs.append(r)
    return out, errs


async def valuation(symbol: str, fu: Fundamentals) -> dict:
    """Quote plus valuation ratios computed from price and filings, each checked against vendors."""
    s = fu.summary()
    q, vm = await gather(quotes.quote(symbol, cross_check=True), vendor_metrics(symbol))
    vend, errs = vm if ok(vm) else ({}, [])
    out: dict[str, DataPoint] = {}
    missing: list[Unavailable] = []
    usd = fu.currency == "USD" and fu.taxonomy == "us-gaap"
    price = q["price"] if ok(q) else None
    if price is None:
        errs.append(q)

    def calc(name, label, val, unit, note, basis="calculated"):
        return DataPoint(metric=name, label=label, value=val, unit=unit, currency="USD" if unit == "USD" else None, provider="sec",
                         source=f"Calculated from {price.source} price and SEC filings", source_url=price.source_url, retrieved_at=price.retrieved_at,
                         as_of=price.as_of, basis=basis, freshness=price.freshness, note=note)
    own: dict[str, DataPoint] = {}
    v = lambda k: s[k].value if k in s else None
    if price and usd and v("shares"):
        cap = price.value * v("shares")
        own["market_cap"] = calc("market_cap", "Market capitalization", cap, "USD", f"Price times shares outstanding. {s['shares'].note}")
        if v("net_income") and v("net_income") > 0:
            own["pe"] = calc("pe", "Price to earnings", cap / v("net_income"), "ratio", f"Market value divided by net income, {s['net_income'].period}.")
        if v("revenue"):
            own["ps"] = calc("ps", "Price to sales", cap / v("revenue"), "ratio", f"Market value divided by revenue, {s['revenue'].period}.")
        if v("equity") and v("equity") > 0:
            own["pb"] = calc("pb", "Price to book", cap / v("equity"), "ratio", f"Market value divided by shareholders' equity, {s['equity'].period}.")
        ev = cap + (v("total_debt") or 0) - (v("cash") or 0) - (v("short_investments") or 0)
        own["ev"] = calc("ev", "Enterprise value", ev, "USD", "Market value plus debt, minus cash and short-term investments."
                         + ("" if "total_debt" in s else " No debt figure is tagged in the filings, so debt is counted as zero."))
        if v("operating_income") is not None and v("depreciation") is not None and (e := v("operating_income") + v("depreciation")) > 0:
            own["ev_ebitda"] = calc("ev_ebitda", "EV to EBITDA", ev / e, "ratio", "Enterprise value divided by operating income plus depreciation and amortization.")
        if v("dividends_paid"):
            own["dividend_yield"] = calc("dividend_yield", "Dividend yield", v("dividends_paid") / cap * 100, "pct", "Dividends paid over the last twelve months divided by market value.")
        if v("free_cash_flow") and v("free_cash_flow") > 0:
            own["fcf_yield"] = calc("fcf_yield", "Free cash flow yield", v("free_cash_flow") / cap * 100, "pct", "Free cash flow divided by market value.")
    labels = {"market_cap": "Market capitalization", "pe": "Price to earnings", "forward_pe": "Forward price to earnings", "ps": "Price to sales",
              "pb": "Price to book", "ev": "Enterprise value", "ev_ebitda": "EV to EBITDA", "dividend_yield": "Dividend yield"}
    for k in [*labels, "fcf_yield", "beta"]:
        cands = ([own[k]] if k in own else []) + (vend.get(k, []) if k != "dividend_yield" or k not in own else [])
        # Ratio definitions differ slightly between vendors, so only a wide gap is worth raising.
        tol = {"market_cap": 3, "forward_pe": 10}.get(k, 12)
        if cands:
            for c in cands:
                c.as_of = None if len(cands) > 1 else c.as_of
            out[k] = reconcile(cands, tol)
        elif k in labels:
            if k == "forward_pe":
                why, fix = "Needs analyst estimates from a licensed source.", "Add ALPHAVANTAGE_API_KEY to your .env file."
            elif k == "pe" and price and (v("net_income") or 0) <= 0:
                why, fix = "Not meaningful, because the company lost money over the last twelve months.", None
            elif k == "dividend_yield" and price:
                why, fix = "The filings don't show common dividends paid in the last twelve months.", None
            elif price is None:
                why, fix = "Needs a stock price.", quotes.NEED_PRICE.fix
            else:
                why, fix = "The filings don't contain the figures this needs.", None
            missing.append(Unavailable(metric=k, label=labels[k], reason=why, fix=fix))
    if "revenue_ttm" in vend and "revenue" in s:
        s["revenue"] = reconcile([s["revenue"], *vend["revenue_ttm"]], 1.0, max_gap_days=7)
    return {"quote": q if ok(q) else None, "metrics": out, "summary": s, "missing": missing,
            "errors": [{"source": PROVIDERS[e.provider].name if e.provider in PROVIDERS else "", "reason": e.reason, "fix": e.fix} for e in errs]}


async def filing_text(sub: dict, forms: set[str]) -> tuple[dict, str, str]:
    """(filing record, markup, plain text) of the latest filing of the given kinds."""
    fl = sec.filings(sub, forms, 1)
    if not fl:
        raise SourceError("sec", "This company has not filed that kind of report.")
    d = await sec.document(fl[0]["url"])
    return fl[0], d.data, await asyncio.to_thread(sec.to_text, d.data)


def first_paragraphs(text: str, n: int = 3, chars: int = 1600) -> str:
    out, total = [], 0
    for p in text.split("\n"):
        if len(p) > 140 and not re.search(r"forward-looking|incorporated by reference|trademark|fiscal year (?:is|ends|ended)|refer to|available (?:free|on our)", p, re.I):
            out.append(p)
            total += len(p)
            if len(out) >= n or total > chars:
                break
    return "\n\n".join(out)


async def profile(symbol: str) -> dict:
    r = await resolve(symbol)
    cik = r["cik"]
    sub = await sec.submissions(cik)
    s = sub.data
    out = {"symbol": r["ticker"], "name": s.get("name") or r["name"], "cik": cik, "exchange": (s.get("exchanges") or [r["exchange"]])[0] or r["exchange"],
           "industry": s.get("sicDescription"), "sic": s.get("sic"), "sector": sector_for(s.get("sic")), "state": s.get("stateOfIncorporationDescription"),
           "fiscal_year_end": s.get("fiscalYearEnd"), "website": s.get("website") or None, "investor_website": s.get("investorWebsite") or None,
           "sec_url": f"https://www.sec.gov/edgar/browse/?CIK={cik}", "retrieved_at": sub.retrieved_at.isoformat(), "stale": sub.stale,
           "filings": sec.filings(s, {"10-K", "10-Q", "8-K", "20-F", "6-K", "40-F", "DEF 14A"}, 25)}
    gx = {"NYSE": "NYSE", "Nasdaq": "NASDAQ"}.get(out["exchange"] or "", "NYSE")
    out["links"] = [{"name": n, "why": w, "url": u.format(s=out["symbol"].replace("-", "."), l=out["symbol"].lower().replace("-", "."), gx=gx)}
                    for n, w, u in LINK_ONLY if "{" in u]
    return out


async def business(symbol: str) -> dict:
    """Business description, risk headings, and revenue by segment, product and geography from the annual report."""
    r = await resolve(symbol)
    sub = (await sec.submissions(r["cik"])).data
    fl, markup, text = await filing_text(sub, {"10-K", "20-F", "40-F"})
    seg = await asyncio.to_thread(sec.revenue_segments, markup)
    biz = await asyncio.to_thread(sec.section, text, "business")
    risks = await asyncio.to_thread(sec.section, text, "risks")
    out = {"description": first_paragraphs(biz) or None, "risks": sec.risk_headings(risks), "segments": seg,
           "source": {"title": f"Form {fl['form']} filed {fl['filed']}", "url": fl["url"], "filed": fl["filed"], "period": fl["period"]}}
    if not seg and PROVIDERS["fmp"].configured:
        got = await gather(market.fmp("revenue-product-segmentation", 86400, symbol=symbol), market.fmp("revenue-geographic-segmentation", 86400, symbol=symbol))
        for kind, f in zip(("product", "geography"), got):
            if ok(f) and f.data:
                d = f.data[0]
                tot = d.get("data") or {}
                out["segments"][kind] = [{"name": k, "value": v, "period_end": d.get("date"), "days": 365, "growth": None} for k, v in sorted(tot.items(), key=lambda x: -(x[1] or 0)) if v]
                out["segments_source"] = "Financial Modeling Prep"
    return out


async def peers(symbol: str, limit: int = 5) -> dict:
    symbol = symbol.upper()
    if PROVIDERS["finnhub"].configured:
        f = (await gather(market.finnhub("stock/peers", 86400, symbol=symbol)))[0]
        if ok(f) and (l := [p.replace(".", "-") for p in f.data if p != symbol]):
            return {"symbols": l[:limit], "method": "Peer list from Finnhub"}
    if symbol in CURATED_PEERS:
        return {"symbols": CURATED_PEERS[symbol].split()[:limit], "method": "Starting list chosen by the ATLAS editors. Edit it to suit your question"}
    with Session() as s:
        me = s.query(ScreenerRow).filter_by(symbol=symbol).first()
        if me and me.sic:
            rows = [x for x in s.query(ScreenerRow).filter(ScreenerRow.sic == me.sic, ScreenerRow.symbol != symbol)]
            rev = lambda x: (x.facts.get("revenue") or {}).get("value") or 0
            rows.sort(key=lambda x: -rev(x))
            if rows:
                return {"symbols": [x.symbol for x in rows[:limit]], "method": f"Largest companies by revenue in the same SEC industry ({me.industry})"}
    return {"symbols": [], "method": "No peer source is available. Add companies to compare yourself"}


COMPARE = ["market_cap", "revenue", "revenue_growth_annual", "revenue_growth_quarter", "gross_margin", "operating_margin", "net_margin", "roe", "roic",
           "free_cash_flow", "fcf_margin", "total_debt", "debt_to_equity", "cash", "pe", "forward_pe", "ps", "ev_ebitda", "dividend_yield"]
# Valuation is deliberately not ranked: a higher multiple is not a better company, nor a lower one.
BETTER = {"revenue_growth_annual": 1, "revenue_growth_quarter": 1, "gross_margin": 1, "operating_margin": 1, "net_margin": 1, "roe": 1, "roic": 1, "fcf_margin": 1, "debt_to_equity": -1}


async def snapshot(symbol: str) -> dict:
    r = await resolve(symbol)
    fu = await fundamentals(r["cik"])
    val = await valuation(r["ticker"], fu)
    m = {**val["summary"], **val["metrics"]}
    return {"symbol": r["ticker"], "name": r["name"], "currency": fu.currency, "metrics": {k: m[k] for k in COMPARE if k in m}, "missing": val["missing"]}


async def compare(symbols: list[str]) -> dict:
    res = await gather(*[snapshot(s) for s in symbols])
    cols = [r for r in res if ok(r)]
    errors = [{"symbol": s, "reason": r.reason} for s, r in zip(symbols, res) if not ok(r)]
    ranks, notes = {}, []
    if len(cols) > 1:
        for k, sign in BETTER.items():
            vals = [(c["metrics"][k].value, c["symbol"]) for c in cols if k in c["metrics"]]
            near = max(abs(x) for x, _ in vals) * 0.005 if vals else 0
            if len(vals) > 1 and max(vals)[0] - min(vals)[0] > near:   # figures this close are a tie, not a ranking
                ranks[k] = {sym: 1 + sum((o - v) * sign > near for o, _ in vals) for v, sym in vals}
        me = cols[0]
        strong = [k for k, r in ranks.items() if r.get(me["symbol"]) == 1]
        weak = [k for k, r in ranks.items() if me["symbol"] in r and r[me["symbol"]] > 1 and r[me["symbol"]] == max(r.values())]
        lab = lambda ks: ", ".join(me["metrics"][k].label.lower() for k in ks)
        if strong:
            notes.append(f"{me['symbol']} ranks first in this group for {lab(strong)}.")
        if weak:
            notes.append(f"{me['symbol']} ranks last in this group for {lab(weak)}.")
        notes.append("Valuation multiples are shown but not ranked. A higher multiple can reflect expected growth or optimism; a lower one can reflect value or trouble.")
        if len({c["currency"] for c in cols}) > 1:
            notes.append("These companies report in different currencies, so compare ratios rather than amounts.")
    return {"columns": cols, "ranks": ranks, "notes": notes, "errors": errors}


# ---- earnings ---------------------------------------------------------------------------------------
_GUIDE = re.compile(r"\b(outlook|guidance|expects?|expected to be|anticipates?|forecast|for the (?:first|second|third|fourth) quarter of fiscal|full[- ]year 20\d\d)\b", re.I)
_BOIL = re.compile(r"forward-looking|risks and uncertainties|undertakes? no|safe harbor|could differ|differ materially|conference call|webcast|non-gaap (?:financial )?measures?|investors? should|securities and exchange", re.I)


_SPLIT = re.compile(r"(?:(?<=[.!?])|(?<=[.!?][\"\u201d]))\s+(?=[\"\u201cA-Z])")


def sentences(text: str) -> list[str]:
    t = re.sub(r"\n(?=[a-z])", " ", text)
    return [s.strip() for ln in t.split("\n") for s in _SPLIT.split(ln) if len(s.strip()) > 40]


def extract_release(text: str) -> dict:
    ss = sentences(text)
    guide = [s for s in ss if _GUIDE.search(s) and re.search(r"\d", s) and not _BOIL.search(s) and len(s) < 420]
    quotes_ = [m.group(0).strip() for m in re.finditer(r"[\u201c\"][^\u201c\u201d\"]{60,600}[\u201d\"][^\n]{0,40}\bsaid\b[^.\n]{3,140}\.", text)]
    up = [s for s in ss if re.search(r"\b(record|increas|up \d|grew|growth|rose|improv)", s, re.I) and re.search(r"\d", s) and not _BOIL.search(s) and len(s) < 320 and s not in guide]
    down = [s for s in ss if re.search(r"\b(decreas|declin|down \d|fell|lower|loss|impairment|charge|headwind|restructuring)", s, re.I) and re.search(r"\d", s) and not _BOIL.search(s) and len(s) < 320 and s not in guide]
    # Rising costs aren't good news, and a sentence reporting a decline belongs on one list only.
    up = [s for s in up if s not in down and not re.search(r"\b(expenses?|costs?|debt|provisions?|losses)\b[^.]{0,40}\b(increas|grew|rose|up)", s, re.I)]
    uniq = lambda l, n: list(dict.fromkeys(l))[:n]
    return {"guidance": uniq(guide, 6), "commentary": uniq(quotes_, 3), "positive": uniq(up, 6), "negative": uniq(down, 6)}


async def earnings(symbol: str) -> dict:
    r = await resolve(symbol)
    sub, fu = await sec.submissions(r["cik"]), await fundamentals(r["cik"])
    rel, cal, hist = await gather(sec.earnings_release(sub.data),
                                  market.earnings_calendar(now().date(), now().date().replace(year=now().year + 1, day=1), r["ticker"]),
                                  market.finnhub("stock/earnings", 6 * 3600, symbol=r["ticker"]) if PROVIDERS["finnhub"].configured else _none())
    q = fu.quarterly
    out: dict = {"symbol": r["ticker"], "name": r["name"], "currency": fu.currency, "quarters": q[-9:], "release": None, "next": None, "surprises": None,
                 "retrieved_at": fu.retrieved_at.isoformat(), "notes": []}
    if ok(rel) and rel:
        fl, url, doc = rel
        text = await asyncio.to_thread(sec.to_text, doc.data)
        out["release"] = {"filed": fl["filed"], "accepted": fl["accepted"], "period": fl["period"], "url": url, "index_url": fl["index_url"], **extract_release(text)}
        if q and fl["filed"] > q[-1]["cells"].get("revenue", q[-1]["cells"].get("net_income") or {}).get("filed", "") and _gap(q[-1]["end"], fl["filed"]) > 95:
            out["notes"].append("A newer earnings release exists than the latest structured financials. The SEC's structured data usually follows once the 10-Q or 10-K is filed.")
    elif isinstance(rel, SourceError):
        out["notes"].append(rel.reason)
    else:
        out["notes"].append("No earnings press release was found in the company's recent 8-K filings.")
    if ok(cal) and cal[0]:
        nx = min(cal[0], key=lambda x: x["date"])
        out["next"] = {**nx, "source": PROVIDERS[cal[2]].name, "retrieved_at": cal[1].retrieved_at.isoformat(), "note": "Dates from data vendors can be projected until the company confirms them."}
    if hist and ok(hist) and hist.data:
        out["surprises"] = {"rows": [{"period": h["period"], "actual": h.get("actual"), "estimate": h.get("estimate"), "surprise_pct": h.get("surprisePercent")} for h in hist.data[:8]],
                            "source": "Finnhub", "retrieved_at": hist.retrieved_at.isoformat(),
                            "note": "Vendors often adjust earnings to match how analysts estimate them, so 'actual' here can differ from the reported figure in the filing."}
    out["analysis"] = _earnings_analysis(out, q)
    return out


async def _none():
    return None


def _gap(a: str, b: str) -> int:
    from datetime import date
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def money(v: float, cur: str = "USD") -> str:
    a, sg, sym = abs(v), "-" if v < 0 else "", {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}.get(cur, cur + " ")
    for d, u in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if a >= d:
            return f"{sg}{sym}{a / d:,.2f} {u}"
    return f"{sg}{sym}{a:,.2f}"


def _earnings_analysis(e: dict, q: list[dict]) -> dict | None:
    """Plain comparisons computed from reported figures. No opinion and no model involved."""
    if not q:
        return None
    r, c = q[-1], q[-1]["cells"]
    yr = next((x for x in q[:-1] if 350 <= _gap(x["end"], r["end"]) <= 380), None)
    pos, neg, summ = [], [], []
    v = lambda row, m: row["cells"][m]["value"] if row and row["cells"].get(m) else None
    cur = e["currency"]
    if (rev := v(r, "revenue")) is not None:
        g = v(r, "revenue_growth")
        summ.append(f"Revenue for {r['period']} was {money(rev, cur)}" + (f", {'up' if g >= 0 else 'down'} {abs(g):.1f}% from a year earlier." if g is not None else "."))
        if g is not None:
            (pos if g > 0 else neg).append(f"Revenue {'grew' if g > 0 else 'fell'} {abs(g):.1f}% from the same quarter a year earlier.")
    if (ni := v(r, "net_income")) is not None:
        pni = v(yr, "net_income")
        summ.append(f"Net {'income' if ni >= 0 else 'loss'} was {money(abs(ni), cur)}" + (f", compared with {'income' if pni >= 0 else 'a loss'} of {money(abs(pni), cur)} a year earlier." if pni is not None else "."))
        if pni is not None:
            (pos if ni > pni else neg).append(f"Net income {'rose' if ni > pni else 'fell'} from {money(pni, cur)} to {money(ni, cur)}.")
    for m, l in (("gross_margin", "Gross margin"), ("operating_margin", "Operating margin")):
        a, b = v(r, m), v(yr, m)
        if a is not None and b is not None and abs(a - b) >= 0.3:
            (pos if a > b else neg).append(f"{l} {'widened' if a > b else 'narrowed'} from {b:.1f}% to {a:.1f}%.")
    a, b = v(r, "free_cash_flow"), v(yr, "free_cash_flow")
    if a is not None and b is not None:
        (pos if a > b else neg).append(f"Free cash flow {'rose' if a > b else 'fell'} from {money(b, cur)} to {money(a, cur)}.")
    ask = ["How much of the change came from price, volume, acquisitions or one-off items?", "Which segments drove the result, and is that mix changing?"]
    if v(r, "gross_margin") is not None and yr:
        ask.append("Does management expect current margins to hold, and what assumption is that based on?")
    unc = [f"{r['period']} figures marked calculated were derived from year-to-date totals, not reported directly." if any((x or {}).get("basis") == "calculated" and "Year-to-date" in ((x or {}).get("note") or "") for x in c.values()) else None,
           r.get("split_warning")]
    return {"period": r["period"], "end": r["end"], "summary": summ, "positive": pos, "negative": neg, "uncertain": [x for x in unc if x], "questions": ask, "method": "Computed directly from reported figures, without an AI model."}
