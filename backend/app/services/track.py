"""The track record of simulated trades. ATLAS itself never trades or recommends trades, so there is nothing else to score."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median
from ..db import PaperHolding, PaperTrade, Session, aware, now
from ..http import gather, ok
from ..providers import macro
from ..registry import PROVIDERS
from . import quotes

ENOUGH = 30   # below this, a win rate says very little


def day_of(d: datetime) -> str:
    return d.astimezone(macro.ET).date().isoformat()


def today() -> str:
    return day_of(now())


def is_hindsight(opened: str, entered: datetime) -> bool:
    """Entered well after the purchase date, when the outcome was already partly known. A long weekend is fine."""
    return (date.fromisoformat(day_of(entered)) - date.fromisoformat(opened)).days > 4


def wilson(k: int, n: int) -> tuple[float, float]:
    """95% range for a success rate, in percent. Behaves sensibly for small samples."""
    z, p = 1.96, k / n
    mid, half = p + z * z / (2 * n), z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5
    return max(0.0, (mid - half) / (1 + z * z / n) * 100), min(100.0, (mid + half) / (1 + z * z / n) * 100)


def stats(ts: list[dict]) -> dict:
    n = len(ts)
    if not n:
        return {"count": 0}
    win, loss = [t for t in ts if t["gain"] > 0], [t for t in ts if t["gain"] < 0]
    up, dn = sum(t["gain"] for t in win), -sum(t["gain"] for t in loss)
    bm = [t for t in ts if t["market_pct"] is not None]
    lo, hi = wilson(len(win), n)
    avg = lambda l: sum(t["gain_pct"] for t in l) / len(l) if l else None
    return {"count": n, "wins": len(win), "losses": len(loss), "flat": n - len(win) - len(loss), "win_rate": len(win) / n * 100, "range": [lo, hi], "enough": n >= ENOUGH,
            "avg_gain_pct": avg(win), "avg_loss_pct": avg(loss), "avg_pct": avg(ts), "total": up - dn, "profit_factor": up / dn if dn else None, "median_days": median(t["days"] for t in ts),
            "beat_market": sum(t["gain_pct"] > t["market_pct"] for t in bm), "market_compared": len(bm),
            "market_avg_pct": sum(t["market_pct"] for t in bm) / len(bm) if bm else None, "own_avg_pct_compared": avg(bm)}


def _notes(s: dict) -> list[str]:
    if not s["count"]:
        return []
    out = []
    if not s["enough"]:
        out.append(f"{s['count']} finished trade{'s are' if s['count'] != 1 else ' is'} too few to judge skill. With this many, the true success rate could plausibly be anywhere from {s['range'][0]:.0f}% to {s['range'][1]:.0f}%.")
    if s["win_rate"] >= 50 and s["total"] < 0:
        out.append("Most trades won, yet the total is a loss, because the losing trades were bigger. A high success rate alone does not mean making money.")
    elif s["win_rate"] < 50 and s["total"] > 0:
        out.append("Most trades lost, yet the total is a gain, because the winning trades were bigger.")
    if s["market_compared"]:
        d = s["own_avg_pct_compared"] - s["market_avg_pct"]
        out.append(f"On average these trades did {abs(d):.1f} percentage points {'better' if d >= 0 else 'worse'} than the S&P 500 over the same dates, before dividends." if abs(d) >= .05 else "On average these trades matched the S&P 500 over the same dates, before dividends.")
    return out


async def record(scenario: str | None = None) -> dict:
    with Session() as s:
        every = list(s.query(PaperTrade).order_by(PaperTrade.closed_on, PaperTrade.id))
        held = list(s.query(PaperHolding))
    names = sorted({t.scenario for t in every} | {h.scenario for h in held})
    if scenario:
        every, held = [t for t in every if t.scenario == scenario], [h for h in held if h.scenario == scenario]
    done = [t for t in every if t.status == "closed"]
    idx, bench = [], None
    if done:
        start = (date.fromisoformat(min(t.opened_on for t in done)) - timedelta(days=10)).isoformat()
        r = (await gather(macro.fred_series("SP500", start, 3600)))[0]
        if ok(r):
            idx, f = r
            bench = {"source": PROVIDERS["fred"].name, "url": macro.fred_url("SP500"), "retrieved_at": f.retrieved_at.isoformat(), "stale": f.stale, "through": idx[-1][0], "error": None}
        else:
            bench = {"error": r.reason}

    def level(day: str) -> float | None:
        """Last close on or before the day, unless the nearest one is too old to stand in for it."""
        b = [p for p in idx if p[0] <= day]
        return b[-1][1] if b and (date.fromisoformat(day) - date.fromisoformat(b[-1][0])).days <= 5 else None
    rows = []
    for t in done:
        a, b = level(t.opened_on), level(t.closed_on)
        days = (date.fromisoformat(t.closed_on) - date.fromisoformat(t.opened_on)).days
        rows.append({"id": t.id, "symbol": t.symbol, "name": t.name, "sector": t.sector, "scenario": t.scenario, "quantity": t.quantity, "open_price": t.open_price, "close_price": t.close_price, "opened_on": t.opened_on, "closed_on": t.closed_on, "days": days,
                     "gain": (t.close_price - t.open_price) * t.quantity, "gain_pct": (t.close_price / t.open_price - 1) * 100, "market_pct": (b / a - 1) * 100 if a and b and days else None,
                     "hindsight": t.hindsight, "price_source": t.price_source, "price_as_of": t.price_as_of, "recorded_at": aware(t.created_at).isoformat()})
    views = {}
    for key, sel in (("fair", [t for t in rows if not t["hindsight"]]), ("all", rows)):
        st, tot, curve, groups = stats(sel), 0.0, {}, defaultdict(list)
        for t in sel:
            tot += t["gain"]
            curve[t["closed_on"]] = tot   # one point a day
            groups[t["sector"]].append(t)
        views[key] = {"stats": st, "notes": _notes(st), "curve": [{"t": d, "v": round(v, 2)} for d, v in curve.items()],
                      "sectors": sorted(({"name": k, "count": len(v), "wins": sum(t["gain"] > 0 for t in v), "total": sum(t["gain"] for t in v)} for k, v in groups.items()), key=lambda g: -g["count"])}
    syms = sorted({h.symbol for h in held})
    q = dict(zip(syms, await gather(*[quotes.quote(x) for x in syms])))
    priced = [(h, q[h.symbol]["price"].value) for h in held if ok(q[h.symbol])]
    return {"views": views, "trades": rows[::-1], "scenarios": names, "scenario": scenario, "removed": sum(t.status == "removed" for t in every), "hindsight": sum(t["hindsight"] for t in rows), "benchmark": bench,
            "open": {"count": len(held), "priced": len(priced), "up": sum(p > h.price for h, p in priced), "gain": sum((p - h.price) * h.quantity for h, p in priced)}, "retrieved_at": now().isoformat()}
