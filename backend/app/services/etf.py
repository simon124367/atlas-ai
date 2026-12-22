"""Fund research. Holdings and countries come from the fund's own SEC portfolio report (Form N-PORT)."""
from collections import defaultdict
from ..http import SourceError, gather, now, ok
from ..models import DataPoint
from ..providers import macro, market, sec
from ..registry import PROVIDERS
from . import quotes
from .reconcile import reconcile

EXAMPLES = ["SPY", "VOO", "QQQ", "VTI", "SCHD", "IWM"]
# Price indexes we can legitimately read for free. Used for the tracking comparison.
BENCH = {"SPY": ("SP500", "S&P 500"), "VOO": ("SP500", "S&P 500"), "IVV": ("SP500", "S&P 500"), "SPLG": ("SP500", "S&P 500"), "DIA": ("DJIA", "Dow Jones Industrial Average"),
         "QQQ": ("NASDAQ100", "Nasdaq-100"), "QQQM": ("NASDAQ100", "Nasdaq-100"), "ONEQ": ("NASDAQCOM", "Nasdaq Composite")}
COUNTRY = {"US": "United States", "CA": "Canada", "GB": "United Kingdom", "IE": "Ireland", "CH": "Switzerland", "NL": "Netherlands", "BM": "Bermuda", "KY": "Cayman Islands", "JP": "Japan", "CN": "China",
           "TW": "Taiwan", "FR": "France", "DE": "Germany", "SG": "Singapore", "IL": "Israel", "JE": "Jersey", "LU": "Luxembourg", "AU": "Australia", "IN": "India", "KR": "South Korea", "UY": "Uruguay", "BR": "Brazil", "PR": "Puerto Rico", "CW": "Curaçao", "PA": "Panama", "LR": "Liberia"}
ASSET = {"EC": "Common stock", "EP": "Preferred stock", "DBT": "Debt", "STIV": "Cash and short-term funds", "RA": "Repurchase agreements", "DE": "Derivatives", "DFE": "Currency forwards", "DIR": "Rate derivatives", "RE": "Real estate"}


async def _fund_id(symbol: str) -> tuple[int, str | None, str | None]:
    funds, comp = await gather(sec.fund_directory(), sec.directory())
    if ok(funds):
        for r in funds.data:
            if r["symbol"] == symbol:
                return r["cik"], r["seriesId"], None
    if ok(comp):
        for r in comp.data:
            if r["ticker"] == symbol:
                return r["cik"], None, r["name"]
    if not ok(funds):
        raise funds
    raise SourceError("sec", f"No SEC-registered fund uses the ticker {symbol}.", status=404)


async def portfolio(symbol: str) -> dict:
    cik, series, name = await _fund_id(symbol)
    d, f = await sec.nport(cik, series)
    h = [x for x in d["holdings"] if x["weight"] is not None]
    country, asset = defaultdict(float), defaultdict(float)
    for x in h:
        country[COUNTRY.get(x["country"] or "", x["country"] or "Not stated")] += x["weight"]
        asset[ASSET.get(x["asset"] or "", "Other")] += x["weight"]
    eq = [x["weight"] / 100 for x in h if x["asset"] == "EC" and x["weight"] > 0]
    hhi = sum(w * w for w in eq)
    rank = lambda m: sorted(({"name": k, "weight": v} for k, v in m.items()), key=lambda x: -x["weight"])
    return {"registrant": d["registrant"], "series": d["series"] if d["series"] not in (None, "N/A") else name, "as_of": d["as_of"], "net_assets": d["net_assets"], "count": len(h), "top": h[:15],
            "top10_weight": sum(x["weight"] for x in h[:10]), "largest_weight": h[0]["weight"] if h else None, "effective_holdings": 1 / hhi if hhi else None,
            "countries": rank(country)[:12], "assets": rank(asset), "url": d["url"], "index_url": d["index_url"], "retrieved_at": f.retrieved_at.isoformat(),
            "note": "From the fund's monthly report to the SEC. These become public with a delay of up to about two months, so recent changes won't show. Country is where each issuer is based, not where it earns its money."}


async def vendor(symbol: str) -> dict:
    """Expense ratio, assets, sector mix. Not available from structured official data."""
    pts, sectors, extra, errs = defaultdict(list), None, {}, []

    def dp(pid, metric, label, v, unit, f):
        if v in (None, "", "n/a", "None"):
            return
        pts[metric].append(DataPoint(metric=metric, label=label, value=float(v), unit=unit, currency="USD" if unit == "USD" else None, provider=pid, source=PROVIDERS[pid].name, source_url=quotes.HOME[pid], retrieved_at=f.retrieved_at, freshness="stale" if f.stale else "periodic"))
    if PROVIDERS["alphavantage"].configured:
        r = (await gather(market.av("ETF_PROFILE", 24 * 3600, symbol=symbol)))[0]
        if ok(r) and r.data.get("net_expense_ratio"):
            d = r.data
            dp("alphavantage", "expense_ratio", "Expense ratio", float(d["net_expense_ratio"]) * 100, "pct", r)
            dp("alphavantage", "aum", "Assets under management", d.get("net_assets"), "USD", r)
            dp("alphavantage", "dividend_yield", "Dividend yield", float(d["dividend_yield"]) * 100 if d.get("dividend_yield") not in (None, "n/a", "None") else None, "pct", r)
            dp("alphavantage", "turnover", "Portfolio turnover", float(d["portfolio_turnover"]) * 100 if d.get("portfolio_turnover") not in (None, "n/a", "None") else None, "pct", r)
            sectors = {"rows": [{"name": s["sector"].title(), "weight": float(s["weight"]) * 100} for s in d.get("sectors") or []], "source": "Alpha Vantage", "retrieved_at": r.retrieved_at.isoformat()}
            extra = {"inception": d.get("inception_date"), "leveraged": d.get("leveraged")}
        elif not ok(r):
            errs.append(r)
    if PROVIDERS["fmp"].configured:
        r, s = await gather(market.fmp_first("etf/info", 86400, symbol=symbol), market.fmp("etf/sector-weightings", 86400, symbol=symbol))
        if ok(r):
            d, f = r
            dp("fmp", "expense_ratio", "Expense ratio", d.get("expenseRatio"), "pct", f)
            dp("fmp", "aum", "Assets under management", d.get("assetsUnderManagement"), "USD", f)
            extra = {"inception": d.get("inceptionDate"), "issuer": d.get("etfCompany"), "domicile": d.get("domicile"), **{k: v for k, v in extra.items() if v}}
        else:
            errs.append(r)
        if not sectors and ok(s) and s.data:
            sectors = {"rows": [{"name": x["sector"], "weight": float(str(x["weightPercentage"]).strip("%"))} for x in s.data], "source": "Financial Modeling Prep", "retrieved_at": s.retrieved_at.isoformat()}
    return {"points": {k: reconcile(v, 5) for k, v in pts.items()}, "sectors": sectors, "extra": extra, "errors": [{"source": PROVIDERS[e.provider].name, "reason": e.reason} for e in errs]}


async def distributions(symbol: str) -> dict:
    if PROVIDERS["massive"].configured:
        f = await market.massive("/v3/reference/dividends", 86400, ticker=symbol, limit=12, order="desc", sort="ex_dividend_date")
        rows = [{"ex_date": r["ex_dividend_date"], "amount": r["cash_amount"]} for r in f.data.get("results") or []]
        src = "Massive (formerly Polygon.io)"
    elif PROVIDERS["fmp"].configured:
        f = await market.fmp("dividends", 86400, symbol=symbol)
        rows, src = [{"ex_date": r["date"], "amount": r["dividend"]} for r in f.data[:12]], "Financial Modeling Prep"
    else:
        raise SourceError("app", "Dividend history needs a market data source.", "Add MASSIVE_API_KEY to your .env file (free).")
    return {"rows": rows, "source": src, "retrieved_at": f.retrieved_at.isoformat()}


async def tracking(symbol: str, pts: list[tuple[str, float]]) -> dict | None:
    if symbol not in BENCH or len(pts) < 200:
        return None
    sid, name = BENCH[symbol]
    obs, f = await macro.fred_series(sid, pts[0][0], 3600)
    idx = dict(obs)
    both = [(d, v, idx[d]) for d, v in pts if d in idx]
    if len(both) < 200:
        return None
    both = both[-252:]
    fund, bench = (both[-1][1] / both[0][1] - 1) * 100, (both[-1][2] / both[0][2] - 1) * 100
    return {"benchmark": name, "from": both[0][0], "to": both[-1][0], "fund_return": fund, "benchmark_return": bench, "difference": fund - bench,
            "note": "Price changes only. Neither side includes dividends, so a gap here partly reflects payouts and trading prices, not just how well the fund tracks.",
            "source": PROVIDERS["fred"].name, "url": macro.fred_url(sid), "retrieved_at": f.retrieved_at.isoformat()}


async def fund(symbol: str) -> dict:
    symbol = symbol.upper().strip()
    port, vend, q, hist, div = await gather(portfolio(symbol), vendor(symbol), quotes.quote(symbol), quotes.history(symbol, "2Y"), distributions(symbol))
    if not ok(port) and getattr(port, "status", None) == 404 and not ok(q):
        raise port
    e = lambda r: {"error": r.reason, "fix": r.fix}
    pts = [(p.t, p.v) for p in hist[0].points] if ok(hist) else []
    tr = (await gather(tracking(symbol, pts)))[0] if pts else None
    v = vend if ok(vend) else {"points": {}, "sectors": None, "extra": {}, "errors": []}
    name = (port["series"] if ok(port) else None) or symbol
    return {"symbol": symbol, "name": name, "portfolio": port if ok(port) else e(port), "facts": v["points"], "sectors": v["sectors"], "extra": v["extra"], "errors": v["errors"],
            "needs": None if v["points"] else "Expense ratio, sectors and yield need Alpha Vantage or FMP. Add ALPHAVANTAGE_API_KEY to your .env file (free).",
            "quote": q if ok(q) else e(q), "returns": quotes.returns(pts), "volatility": quotes.volatility(pts), "history": hist[0] if ok(hist) else e(hist),
            "distributions": div if ok(div) else e(div), "tracking": tr if tr and ok(tr) else None, "structure": _structure(port if ok(port) else None, v["extra"])}


def _structure(p: dict | None, x: dict) -> list[dict]:
    out = []
    if p:
        der = next((a["weight"] for a in p["assets"] if a["name"] == "Derivatives"), 0)
        out += [{"label": "Legal registrant", "value": p["registrant"]}, {"label": "Holds derivatives", "value": f"Yes, {der:.2f}% of assets" if der else "None reported"}]
    if x.get("inception"): out.append({"label": "Started", "value": x["inception"]})
    if x.get("leveraged"): out.append({"label": "Leveraged", "value": str(x["leveraged"]).capitalize()})
    if x.get("domicile"): out.append({"label": "Domicile", "value": x["domicile"]})
    return out


async def compare(symbols: list[str]) -> dict:
    res = await gather(*[fund(s) for s in symbols])
    funds = [r for r in res if ok(r)]
    notes, overlap = [], []
    P = [f for f in funds if "error" not in f["portfolio"]]
    for i, a in enumerate(P):
        for b in P[i + 1:]:
            key = lambda h: h["cusip"] or h["name"]
            wa = {key(h): h["weight"] for h in a["portfolio"]["top"]}
            wb = {key(h): h["weight"] for h in b["portfolio"]["top"]}
            shared = [k for k in wa if k in wb]
            overlap.append({"a": a["symbol"], "b": b["symbol"], "shared_top": len(shared), "of": min(len(wa), len(wb))})
    if len(funds) > 1:
        fees = sorted((f["facts"]["expense_ratio"].value, f["symbol"]) for f in funds if "expense_ratio" in f["facts"])
        if len(fees) > 1:
            lo, hi = fees[0], fees[-1]
            notes.append(f"{lo[1]} charges the least at {lo[0]:.2f}% a year. {hi[1]} charges {hi[0]:.2f}%. On $10,000 that is ${lo[0] * 100:.0f} versus ${hi[0] * 100:.0f} a year.")
        if P:
            c = sorted(P, key=lambda f: -f["portfolio"]["top10_weight"])
            notes.append(f"{c[0]['symbol']} is the most concentrated: its ten largest holdings are {c[0]['portfolio']['top10_weight']:.0f}% of the fund" + (f", compared with {c[-1]['portfolio']['top10_weight']:.0f}% for {c[-1]['symbol']}. A more concentrated fund depends more on a few companies." if len(c) > 1 else "."))
            n = sorted(P, key=lambda f: f["portfolio"]["count"])
            if len(n) > 1:
                notes.append(f"{n[-1]['symbol']} holds {n[-1]['portfolio']['count']:,} positions and {n[0]['symbol']} holds {n[0]['portfolio']['count']:,}. More holdings spread risk only if no few of them dominate.")
        for o in overlap:
            if o["of"] and o["shared_top"] / o["of"] >= 0.6:
                notes.append(f"{o['a']} and {o['b']} share {o['shared_top']} of their {o['of']} largest holdings, so owning both adds little diversification.")
    return {"funds": funds, "overlap": overlap, "notes": notes, "errors": [{"symbol": s, "reason": r.reason, "fix": r.fix} for s, r in zip(symbols, res) if not ok(r)], "retrieved_at": now().isoformat()}
