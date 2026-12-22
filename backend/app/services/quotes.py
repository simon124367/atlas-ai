"""Prices: quotes checked across vendors, and price history stitched from what is configured."""
import statistics
from datetime import date, timedelta
from zoneinfo import ZoneInfo
from ..http import SourceError, gather, now, ok
from ..models import DataPoint, Point, Series
from ..providers import market
from ..registry import PROVIDERS
from .reconcile import reconcile

ET = ZoneInfo("America/New_York")
HOME = {"finnhub": "https://finnhub.io/docs/api/quote", "fmp": "https://site.financialmodelingprep.com/developer/docs/stable",
        "alphavantage": "https://www.alphavantage.co/documentation/", "massive": "https://massive.com/docs"}
NEED_PRICE = SourceError("app", "No stock price source is set up.",
                         "Add FINNHUB_API_KEY to your .env file (free at https://finnhub.io/register).")


def freshness(at, stale=False) -> str:
    if stale:
        return "stale"
    age = (now() - at).total_seconds()
    return "live" if age < 120 else "delayed" if age < 1500 else "eod"


def _qp(pid: str, symbol: str, price, as_of: str, fresh: str, f, prev=None) -> DataPoint:
    return DataPoint(metric="price", label="Price", value=float(price), unit="USD", currency="USD", provider=pid,
                     source=PROVIDERS[pid].name, source_url=HOME[pid], retrieved_at=f.retrieved_at, as_of=as_of,
                     freshness="stale" if f.stale else fresh, note=f.stale_reason)


async def quote(symbol: str, cross_check: bool = False) -> dict:
    """{price: DataPoint, change_pct, prev_close, ...}. Raises SourceError when nothing is available."""
    symbol = symbol.upper()
    avail = [p for p in ("finnhub", "fmp") if PROVIDERS[p].configured]
    errs: list[SourceError] = []
    pts: list[tuple[DataPoint, float | None]] = []

    async def one(pid):
        q, f = await (market.fh_quote if pid == "finnhub" else market.fmp_quote)(symbol)
        at = q["at"] or f.retrieved_at
        return _qp(pid, symbol, q["price"], at.isoformat(), freshness(at), f), q["prev"]
    for r in await gather(*[one(p) for p in (avail if cross_check else avail[:1])]):
        pts.append(r) if ok(r) else errs.append(r)
    if not pts and len(avail) > 1 and not cross_check:
        r = (await gather(one(avail[1])))[0]
        pts.append(r) if ok(r) else errs.append(r)
    if not pts and PROVIDERS["massive"].configured:
        r = (await gather(market.massive_daily(symbol)))[0]
        if ok(r):
            rows, f = r
            pts.append((_qp("massive", symbol, rows[-1]["c"], rows[-1]["t"], "eod", f), rows[-2]["c"] if len(rows) > 1 else None))
        else:
            errs.append(r)
    if not pts and PROVIDERS["alphavantage"].configured:
        r = (await gather(market.av_quote(symbol)))[0]
        if ok(r):
            q, f = r
            pts.append((_qp("alphavantage", symbol, q["price"], q["day"], "eod", f), q["prev"]))
        else:
            errs.append(r)
    if not pts:
        raise errs[0] if errs else NEED_PRICE
    best = reconcile([p for p, _ in pts], tolerance_pct=0.5)
    prev = next(pr for p, pr in pts if p.provider == best.provider)
    return {"symbol": symbol, "price": best, "prev_close": prev,
            "change": best.value - prev if prev else None, "change_pct": (best.value / prev - 1) * 100 if prev else None}


RANGES = {"1W": 8, "1M": 31, "3M": 93, "6M": 186, "1Y": 366, "2Y": 731, "5Y": 1828, "MAX": 40000}


async def history(symbol: str, rng: str = "1Y") -> tuple[Series, list[dict]]:
    """Price history for a range. Returns the series and OHLC bars when the source has them."""
    symbol, days, start = symbol.upper(), RANGES[rng], None
    errs = []
    want_long = days > 731
    order = (["fmp", "alphavantage", "massive"] if want_long else ["massive", "fmp", "alphavantage"])
    if rng == "MAX":
        order = ["alphavantage", "fmp", "massive"]
    for pid in order:
        if not PROVIDERS[pid].configured:
            continue
        try:
            note, bars = None, []
            if pid == "massive":
                bars, f = await market.massive_daily(symbol)
                pts = [(b["t"], b["c"]) for b in bars]
                if want_long:
                    note = "Massive's free plan covers two years, so this is the longest history available."
            elif pid == "fmp":
                f = await market.fmp("historical-price-eod/full", 3600, symbol=symbol,
                                     **({} if rng == "MAX" else {"from": (now().date() - timedelta(days=days + 7)).isoformat()}))
                rows = sorted(f.data if isinstance(f.data, list) else [], key=lambda r: r["date"])
                if not rows:
                    raise SourceError("fmp", f"FMP has no price history for {symbol}.")
                bars = [{"t": r["date"], "o": r["open"], "h": r["high"], "l": r["low"], "c": r["close"], "v": r.get("volume")} for r in rows]
                pts = [(b["t"], b["c"]) for b in bars]
            else:
                pts, f = await market.av_weekly(symbol)
                note = "Weekly prices, adjusted for splits and dividends."
        except SourceError as e:
            errs.append(e)
            continue
        start = (date.fromisoformat(pts[-1][0]) - timedelta(days=days)).isoformat()
        keep = [p for p in pts if p[0] >= start]
        return Series(id=symbol, label=symbol, unit="USD", points=[Point(t=t, v=v) for t, v in keep], provider=pid,
                      source=PROVIDERS[pid].name, source_url=HOME[pid], retrieved_at=f.retrieved_at,
                      freshness="stale" if f.stale else "eod", note=f.stale_reason or note), [b for b in bars if b["t"] >= start]
    raise errs[0] if errs else SourceError("app", "No price history source is set up.",
                                           "Add MASSIVE_API_KEY to your .env file (free at https://massive.com/dashboard/signup).")


def returns(points: list[tuple[str, float]]) -> list[dict]:
    """Trailing returns from a daily or weekly series. A window that isn't fully covered is left empty."""
    if not points:
        return []
    last_d, last = date.fromisoformat(points[-1][0]), points[-1][1]
    out = []
    for label, days in (("1D", 0), ("1W", 7), ("1M", 30), ("3M", 91), ("6M", 182), ("1Y", 365), ("5Y", 1826), ("Max", None)):
        if label == "1D":
            # Only daily data can give a one-day change.
            daily = len(points) > 1 and (last_d - date.fromisoformat(points[-2][0])).days <= 5
            base = points[-2] if daily else None
        elif days is None:
            base = points[0]
        else:
            target = (last_d - timedelta(days=days)).isoformat()
            before = [p for p in points if p[0] <= target]
            base = before[-1] if before and (date.fromisoformat(target) - date.fromisoformat(before[-1][0])).days <= 10 else None
        out.append({"window": label, "pct": (last / base[1] - 1) * 100 if base and base[1] else None, "from": base[0] if base else None})
    return out


def volatility(points: list[tuple[str, float]]) -> float | None:
    """Annualized standard deviation of daily returns, in percent."""
    if len(points) < 15:
        return None
    r = [b[1] / a[1] - 1 for a, b in zip(points, points[1:]) if a[1]]
    return statistics.stdev(r) * 252 ** 0.5 * 100
