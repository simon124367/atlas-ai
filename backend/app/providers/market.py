"""Licensed market data vendors. Each function returns (parsed value, Fetched)."""
import csv
import io
from datetime import date, timedelta
from ..http import Fetched, SourceError, fetch, now, utc
from ..registry import PROVIDERS


# ---- Finnhub ----------------------------------------------------------------------------------------
async def finnhub(path: str, ttl: float = 300, **params) -> Fetched:
    def check(d):
        if isinstance(d, dict) and d.get("error"):
            raise SourceError("finnhub", "Finnhub: " + str(d["error"])[:160])
    return await fetch("finnhub", f"https://finnhub.io/api/v1/{path}", params | {"token": PROVIDERS["finnhub"].key},
                       ttl=ttl, validate=check)


async def fh_quote(symbol: str):
    f = await finnhub("quote", ttl=20, symbol=symbol)
    if not f.data.get("c") or not f.data.get("t"):
        raise SourceError("finnhub", f"Finnhub has no quote for {symbol}.")
    return {"price": f.data["c"], "prev": f.data["pc"], "at": utc(f.data["t"])}, f


# ---- Financial Modeling Prep ------------------------------------------------------------------------
async def fmp(path: str, ttl: float = 3600, **params) -> Fetched:
    def check(d):
        if isinstance(d, dict) and (m := d.get("Error Message") or d.get("message")):
            raise SourceError("fmp", "FMP: " + str(m)[:160])
    return await fetch("fmp", f"https://financialmodelingprep.com/stable/{path}", params | {"apikey": PROVIDERS["fmp"].key},
                       ttl=ttl, validate=check)


async def fmp_first(path: str, ttl: float = 3600, **params):
    f = await fmp(path, ttl, **params)
    if not isinstance(f.data, list) or not f.data:
        raise SourceError("fmp", "FMP has no data for this symbol.")
    return f.data[0], f


async def fmp_quote(symbol: str):
    d, f = await fmp_first("quote", 60, symbol=symbol)
    return {"price": d["price"], "prev": d.get("previousClose"), "at": utc(d["timestamp"]) if d.get("timestamp") else None}, f


# ---- Alpha Vantage ----------------------------------------------------------------------------------
async def av(function: str, ttl: float = 6 * 3600, **params) -> Fetched:
    def check(d):
        if isinstance(d, dict):
            m = d.get("Note") or d.get("Information") or d.get("Error Message")
            if m:
                raise SourceError("alphavantage", "Alpha Vantage: " + str(m)[:180])
    return await fetch("alphavantage", "https://www.alphavantage.co/query",
                       {"function": function, **params, "apikey": PROVIDERS["alphavantage"].key}, ttl=ttl, validate=check)


async def av_quote(symbol: str):
    f = await av("GLOBAL_QUOTE", 3 * 3600, symbol=symbol)
    q = f.data.get("Global Quote") or {}
    if not q.get("05. price"):
        raise SourceError("alphavantage", f"Alpha Vantage has no quote for {symbol}.")
    return {"price": float(q["05. price"]), "prev": float(q["08. previous close"]), "day": q["07. latest trading day"]}, f


async def av_weekly(symbol: str):
    f = await av("TIME_SERIES_WEEKLY_ADJUSTED", 12 * 3600, symbol=symbol)
    ts = f.data.get("Weekly Adjusted Time Series") or {}
    if not ts:
        raise SourceError("alphavantage", f"Alpha Vantage has no price history for {symbol}.")
    return sorted((d, float(v["5. adjusted close"])) for d, v in ts.items()), f


async def av_metal(symbol: str):
    f = await av("GOLD_SILVER_HISTORY", 8 * 3600, symbol=symbol, interval="daily")
    rows = []
    for r in f.data.get("data") or []:
        try:
            rows.append((r["date"][:10], float(r.get("value") or r.get("price"))))
        except (TypeError, ValueError):
            pass
    if not rows:
        raise SourceError("alphavantage", f"Alpha Vantage has no history for {symbol}.")
    return sorted(rows), f


# ---- Massive (formerly Polygon.io) ------------------------------------------------------------------
async def massive(path: str, ttl: float = 3600, max_wait: float = 20, reserve: int = 0, **params) -> Fetched:
    return await fetch("massive", f"https://api.massive.com{path}", params, ttl=ttl, max_wait=max_wait, reserve=reserve,
                       headers={"Authorization": f"Bearer {PROVIDERS['massive'].key}"})


async def massive_daily(symbol: str, days: int = 729, max_wait: float = 20, reserve: int = 0):
    end = now().date()
    f = await massive(f"/v2/aggs/ticker/{symbol.replace('-', '.')}/range/1/day/{end - timedelta(days=days)}/{end}", 3600,
                      max_wait=max_wait, reserve=reserve, adjusted="true", sort="asc", limit=50000)
    rows = f.data.get("results") or []
    if not rows:
        raise SourceError("massive", f"Massive has no price history for {symbol}.")
    return [{"t": utc(r["t"] / 1000).date().isoformat(), "o": r["o"], "h": r["h"], "l": r["l"], "c": r["c"],
             "v": r.get("v")} for r in rows], f


async def massive_grouped(day: date, max_wait: float = 120):
    """Closing price of every U.S. stock on one day, in a single call."""
    f = await massive(f"/v2/aggs/grouped/locale/us/market/stocks/{day}", 86400 if day < now().date() else 1800,
                      max_wait=max_wait, reserve=2, adjusted="true")
    return {r["T"].replace(".", "-"): r["c"] for r in f.data.get("results") or []}, f


# ---- CoinGecko --------------------------------------------------------------------------------------
def _cg() -> dict:
    k = PROVIDERS["coingecko"].key
    return {"x-cg-demo-api-key": k} if k else {}


async def crypto_markets():
    f = await fetch("coingecko", "https://api.coingecko.com/api/v3/coins/markets",
                    {"vs_currency": "usd", "ids": "bitcoin,ethereum,solana,ripple,binancecoin,cardano,dogecoin",
                     "sparkline": "true", "price_change_percentage": "7d,30d,1y"}, headers=_cg(), ttl=90)
    return f.data, f


async def crypto_history(coin: str, days: int = 365):
    f = await fetch("coingecko", f"https://api.coingecko.com/api/v3/coins/{coin}/market_chart",
                    {"vs_currency": "usd", "days": days, "interval": "daily"}, headers=_cg(), ttl=3600)
    daily = {utc(t / 1000).date().isoformat(): v for t, v in f.data["prices"]}
    return sorted(daily.items()), f


# ---- earnings calendar ------------------------------------------------------------------------------
async def earnings_calendar(start: date, end: date, symbol: str | None = None):
    try:
        f = await finnhub("calendar/earnings", 6 * 3600, **{"from": start.isoformat(), "to": end.isoformat(), "symbol": symbol})
        return [{"symbol": r["symbol"], "date": r["date"], "hour": r.get("hour"), "eps_estimate": r.get("epsEstimate"),
                 "eps_actual": r.get("epsActual"), "revenue_estimate": r.get("revenueEstimate"),
                 "revenue_actual": r.get("revenueActual"), "quarter": r.get("quarter"), "year": r.get("year")}
                for r in f.data.get("earningsCalendar") or []], f, "finnhub"
    except SourceError as first:
        if PROVIDERS["alphavantage"].configured and symbol:
            f = await fetch("alphavantage", "https://www.alphavantage.co/query",
                            {"function": "EARNINGS_CALENDAR", "symbol": symbol, "horizon": "12month",
                             "apikey": PROVIDERS["alphavantage"].key}, kind="text", ttl=12 * 3600)
            rows = [r for r in csv.DictReader(io.StringIO(f.data)) if r.get("symbol") == symbol]
            return [{"symbol": r["symbol"], "date": r["reportDate"], "hour": None,
                     "eps_estimate": float(r["estimate"]) if r.get("estimate") else None, "eps_actual": None,
                     "revenue_estimate": None, "revenue_actual": None, "quarter": None, "year": None} for r in rows], f, "alphavantage"
        raise first
