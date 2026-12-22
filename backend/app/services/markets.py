"""The dashboard's market indicators. Each one names what it really is, including when it is a stand-in."""
from datetime import timedelta
from ..http import SourceError, gather, now, ok
from ..models import DataPoint, Point, Series
from ..providers import macro, market
from ..registry import PROVIDERS
from . import quotes
from .reconcile import reconcile

F = lambda sid, note=None: ("fred", sid, note)
BOARD: dict[str, dict] = {
    "sp500": dict(label="S&P 500", group="Indexes", unit="index", src=F("SP500", "Official close from S&P Dow Jones Indices, by way of FRED."), proxy="SPY"),
    "nasdaq": dict(label="Nasdaq Composite", group="Indexes", unit="index", src=F("NASDAQCOM", "Official close from Nasdaq, by way of FRED."), proxy="ONEQ"),
    "dow": dict(label="Dow Jones", group="Indexes", unit="index", src=F("DJIA", "Official close from S&P Dow Jones Indices, by way of FRED."), proxy="DIA"),
    "russell": dict(label="Russell 2000 (IWM fund)", group="Indexes", unit="USD", src=("etf", "IWM", "Price of the iShares Russell 2000 fund, not the index level. The index itself needs a license.")),
    "vix": dict(label="VIX volatility", group="Indexes", unit="index", src=F("VIXCLS", "Cboe Volatility Index close, by way of FRED.")),
    "y3m": dict(label="3-month Treasury", group="Treasury yields", unit="pct", src=("curve", "3M", None)),
    "y2": dict(label="2-year Treasury", group="Treasury yields", unit="pct", src=("curve", "2Y", None), check="DGS2"),
    "y10": dict(label="10-year Treasury", group="Treasury yields", unit="pct", src=("curve", "10Y", None), check="DGS10"),
    "y30": dict(label="30-year Treasury", group="Treasury yields", unit="pct", src=("curve", "30Y", None), check="DGS30"),
    "gold": dict(label="Gold", group="Commodities", unit="USD/oz", src=("av", "GOLD", "Price per troy ounce.")),
    "silver": dict(label="Silver", group="Commodities", unit="USD/oz", src=("av", "SILVER", "Price per troy ounce.")),
    "wti": dict(label="WTI crude oil", group="Commodities", unit="USD/barrel", src=F("DCOILWTICO", "Spot price from the U.S. Energy Information Administration. It is published several days late.")),
    "brent": dict(label="Brent crude oil", group="Commodities", unit="USD/barrel", src=F("DCOILBRENTEU", "Spot price from the U.S. Energy Information Administration. It is published several days late.")),
    "eurusd": dict(label="Euro in dollars", group="Currencies", unit="rate", src=("fx", "EUR", "invert")),
    "gbpusd": dict(label="Pound in dollars", group="Currencies", unit="rate", src=("fx", "GBP", "invert")),
    "usdjpy": dict(label="Dollar in yen", group="Currencies", unit="rate", src=("fx", "JPY", None)),
    "usdcad": dict(label="Dollar in Canadian dollars", group="Currencies", unit="rate", src=("fx", "CAD", None)),
    "usdcny": dict(label="Dollar in yuan", group="Currencies", unit="rate", src=("fx", "CNY", None)),
    "btc": dict(label="Bitcoin", group="Crypto", unit="USD", src=("cg", "bitcoin", None)),
    "eth": dict(label="Ethereum", group="Crypto", unit="USD", src=("cg", "ethereum", None)),
    "sol": dict(label="Solana", group="Crypto", unit="USD", src=("cg", "solana", None)),
    "xrp": dict(label="XRP", group="Crypto", unit="USD", src=("cg", "ripple", None)),
}


async def series(iid: str) -> Series:
    """Daily history for one indicator, oldest first."""
    b = BOARD[iid]
    kind, sid, note = b["src"]
    if kind == "fred":
        obs, f = await macro.fred_series(sid, (now().date() - timedelta(days=3700)).isoformat(), ttl=1800)
        pid, url = "fred", macro.fred_url(sid)
    elif kind == "curve":
        cur, f = await macro.treasury_curve()
        prev = (await gather(macro.treasury_curve(now().year - 1)))[0]
        rows = sorted({r["date"]: r for r in (prev[0] if ok(prev) else []) + cur}.values(), key=lambda r: r["date"])
        obs = [(r["date"], r["yields"][sid]) for r in rows if sid in r["yields"]]
        pid, url = "treasury", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve"
    elif kind == "fx":
        rates, f = await macro.fx()
        obs = sorted((d, 1 / r[sid] if note == "invert" else r[sid]) for d, r in rates.items() if r.get(sid))
        pid, url, note = "frankfurter", "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html", "European Central Bank daily reference rate, set around 16:00 Central European Time. Not a trading price."
    elif kind == "cg":
        obs, f = await market.crypto_history(sid)
        pid, url = "coingecko", f"https://www.coingecko.com/en/coins/{sid}"
    elif kind == "av":
        obs, f = await market.av_metal(sid)
        pid, url = "alphavantage", "https://www.alphavantage.co/documentation/#commodities"
    else:
        s, _ = await quotes.history(sid, "2Y")
        return s.model_copy(update={"id": iid, "label": b["label"], "note": note})
    if not obs:
        raise SourceError(pid, f"No data came back for {b['label']}.")
    return Series(id=iid, label=b["label"], unit=b["unit"], points=[Point(t=d, v=v) for d, v in obs], provider=pid, source=PROVIDERS[pid].name, source_url=url,
                  retrieved_at=f.retrieved_at, freshness="stale" if f.stale else "eod", note=(f.stale_reason if f.stale else note))


def _row(iid: str, s: Series) -> dict:
    b, p = BOARD[iid], s.points
    last, prev = p[-1], p[-2] if len(p) > 1 else None
    pct_unit = b["unit"] == "pct"
    dp = DataPoint(metric=iid, label=b["label"], value=last.v, unit=b["unit"], provider=s.provider, source=s.source, source_url=s.source_url,
                   retrieved_at=s.retrieved_at, as_of=last.t, freshness=s.freshness, note=s.note)
    return {"id": iid, "label": b["label"], "group": b["group"], "value": dp, "prev_close": prev.v if prev else None, "prev_date": prev.t if prev else None,
            # Yields move in percentage points; a percent change of a percent misleads.
            "change": last.v - prev.v if prev else None, "change_pct": None if pct_unit or not prev or not prev.v else (last.v / prev.v - 1) * 100,
            "spark": [x.v for x in p[-60:]], "returns": [] if pct_unit else quotes.returns([(x.t, x.v) for x in p])}


async def overview() -> dict:
    ids = list(BOARD)
    cg = [i for i in ids if BOARD[i]["src"][0] == "cg"]
    rest = [i for i in ids if i not in cg]
    checks = [i for i in ids if BOARD[i].get("check")]
    res = await gather(market.crypto_markets(), *[series(i) for i in rest], *[macro.fred_series(BOARD[i]["check"], (now().date() - timedelta(days=30)).isoformat(), 1800) for i in checks])
    coins, ser, chk = res[0], res[1:1 + len(rest)], dict(zip(checks, res[1 + len(rest):]))
    rows = {}
    for iid, s in zip(rest, ser):
        if not ok(s) or not s.points:
            rows[iid] = {"id": iid, "label": BOARD[iid]["label"], "group": BOARD[iid]["group"], "error": s.reason, "fix": s.fix}
            continue
        rows[iid] = _row(iid, s)
        if iid in chk and ok(chk[iid]):
            obs, f = chk[iid]
            other = DataPoint(metric=iid, label=BOARD[iid]["label"], value=obs[-1][1], unit="pct", provider="fred", source=PROVIDERS["fred"].name, source_url=macro.fred_url(BOARD[iid]["check"]), retrieved_at=f.retrieved_at, as_of=obs[-1][0], freshness="eod")
            best = reconcile([rows[iid]["value"], other], 0.5)
            if best.provider == rows[iid]["value"].provider:
                rows[iid]["value"] = best
    if ok(coins):
        data, f = coins
        by = {c["id"]: c for c in data}
        for iid in cg:
            if not (c := by.get(BOARD[iid]["src"][1])):
                continue
            ch = c.get("price_change_24h")
            rows[iid] = {"id": iid, "label": BOARD[iid]["label"], "group": "Crypto", "prev_close": c["current_price"] - ch if ch is not None else None, "prev_date": "24 hours earlier",
                         "value": DataPoint(metric=iid, label=BOARD[iid]["label"], value=c["current_price"], unit="USD", currency="USD", provider="coingecko", source="CoinGecko", source_url=f"https://www.coingecko.com/en/coins/{c['id']}",
                                            retrieved_at=f.retrieved_at, as_of=c.get("last_updated"), freshness="stale" if f.stale else "delayed", note="Average across exchanges. Crypto trades around the clock, so the change covers 24 hours."),
                         "change": ch, "change_pct": c.get("price_change_percentage_24h"), "spark": ((c.get("sparkline_in_7d") or {}).get("price") or [])[::4],
                         "returns": [{"window": w, "pct": c.get(k), "from": None} for w, k in (("1W", "price_change_percentage_7d_in_currency"), ("1M", "price_change_percentage_30d_in_currency"), ("1Y", "price_change_percentage_1y_in_currency"))]}
    for iid in cg:
        rows.setdefault(iid, {"id": iid, "label": BOARD[iid]["label"], "group": "Crypto", "error": coins.reason if not ok(coins) else "Not listed by the source.", "fix": None})
    return {"rows": [rows[i] for i in ids], "retrieved_at": now().isoformat()}


SECTORS = {"XLK": "Technology", "XLF": "Financials", "XLV": "Healthcare", "XLE": "Energy", "XLI": "Industrials", "XLY": "Consumer discretionary", "XLP": "Consumer staples",
           "XLU": "Utilities", "XLB": "Materials", "XLRE": "Real estate", "XLC": "Communications"}


async def sectors() -> dict:
    """Sector moves, read from the eleven Select Sector SPDR funds."""
    if not (PROVIDERS["finnhub"].configured or PROVIDERS["fmp"].configured):
        raise SourceError("app", "Sector performance needs a stock price source.", quotes.NEED_PRICE.fix)
    res = await gather(*[quotes.quote(s) for s in SECTORS])
    rows = [{"symbol": s, "sector": SECTORS[s], "change_pct": r["change_pct"], "price": r["price"]} for s, r in zip(SECTORS, res) if ok(r) and r["change_pct"] is not None]
    if not rows:
        raise next(r for r in res if not ok(r))
    rows.sort(key=lambda r: -r["change_pct"])
    return {"rows": rows, "method": "Each sector is represented by its Select Sector SPDR fund."}

