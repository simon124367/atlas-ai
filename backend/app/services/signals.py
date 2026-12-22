"""Trades called by fixed, published rules, and what following every one of them would have returned.

Two results are kept strictly apart:
  backtest  the rules replayed over past prices. Useful, but the rules and the company list were picked knowing the past.
  live      signals logged before the market opened for their entry. Nobody could have known the outcome.
"""
import asyncio
import logging
from datetime import date, datetime, time as clock, timedelta
from sqlalchemy import delete
from ..db import ModelTrade, Pref, Session, aware, now
from ..http import SourceError, gather, ok
from ..providers import macro, market
from ..registry import PROVIDERS
from . import quotes, track

log = logging.getLogger("atlas.signals")
UNIVERSE = "AAPL MSFT NVDA AMZN GOOGL META TSLA AMD ORCL INTC JPM BAC GS V UNH JNJ LLY PFE XOM CVX WMT COST KO PG HD MCD CAT BA GE DIS NFLX VZ".split()
COST = 0.10       # percent, round trip: a rough allowance for spreads and slippage
STAKE = 1000.0    # the same hypothetical amount in every trade
WARMUP = 150
RULES = {
    "trend": ("Trend following", "Buy when the 20-day average price rises above the 100-day average. Sell when it falls back below."),
    "breakout": ("Breakout", "Buy when a share closes at its highest level in 55 trading days. Sell when it closes at its lowest in 20."),
    "pullback": ("Buy the dip", "Buy when a share that is above its 150-day average drops sharply (2-day RSI below 10). Sell when it closes above its 10-day average, or after 10 trading days."),
}
state = {"running": False, "done": 0, "total": 0, "error": None, "missing": []}


def _sma(c: list[float], n: int) -> list[float | None]:
    out, s = [], 0.0
    for i, x in enumerate(c):
        s += x - (c[i - n] if i >= n else 0)
        out.append(s / n if i >= n - 1 else None)
    return out


def _rsi(c: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(c)
    up = dn = 0.0
    for i in range(1, len(c)):
        d = c[i] - c[i - 1]
        k = 1 / min(i, n)
        up, dn = up + (max(d, 0) - up) * k, dn + (max(-d, 0) - dn) * k
        if i >= n:
            out[i] = 100.0 if dn == 0 else 100 - 100 / (1 + up / dn)
    return out


class Rule:
    """Entry and exit tests for one share. Each looks only at closes up to and including day i."""
    def __init__(self, bars: list[dict]):
        self.b, c = bars, [b["c"] for b in bars]
        self.c, self.s = c, {n: _sma(c, n) for n in (10, 20, 100, 150)}
        self.r = _rsi(c, 2)

    def enter(self, rule: str, i: int) -> bool:
        c, s = self.c, self.s
        if i < WARMUP:
            return False
        if rule == "trend":
            return s[20][i] > s[100][i] and s[20][i - 1] <= s[100][i - 1]
        if rule == "breakout":
            return c[i] > max(c[i - 55:i])
        return c[i] > s[150][i] and self.r[i] < 10

    def leave(self, rule: str, i: int, entry: int) -> bool:
        c, s = self.c, self.s
        if rule == "trend":
            return s[20][i] < s[100][i]
        if rule == "breakout":
            return c[i] < min(c[max(0, i - 20):i])
        return c[i] > s[10][i] or i - entry >= 9

    def finish(self, rule: str, entry: int) -> int | None:
        """Index of the exit bar. A decision at one close is carried out at the next open."""
        return next((i + 1 for i in range(entry, len(self.b) - 1) if self.leave(rule, i, entry)), None)

    def trades(self, rule: str) -> list[dict]:
        out, i, n = [], WARMUP, len(self.b)
        while i < n:
            if not self.enter(rule, i):
                i += 1
                continue
            t = {"signal": i, "entry": i + 1 if i + 1 < n else None, "exit": None}
            out.append(t)
            if t["entry"] is None:
                break
            t["exit"] = self.finish(rule, t["entry"])
            if t["exit"] is None:
                break
            i = t["exit"]     # one position at a time per rule and share
        return out


def pct(a: float, b: float) -> float:
    return (b / a - 1) * 100 - COST


def followable(signal_day: str, at: datetime) -> bool:
    """Logged before the next weekday's 9:30 open, so a person could have acted on it."""
    d = date.fromisoformat(signal_day) + timedelta(days=1)
    while d.weekday() > 4:
        d += timedelta(days=1)
    return at < datetime.combine(d, clock(9, 30), macro.ET)


async def _bars(sym: str) -> list[dict]:
    if PROVIDERS["massive"].configured:
        bars, f = await market.massive_daily(sym, max_wait=150, reserve=2)
    else:
        s, bars = await quotes.history(sym, "2Y")
        f = s
        if not bars:
            raise SourceError(s.provider, "Opening prices are needed.")
        if s.freshness == "stale":
            raise SourceError(s.provider, "Only an old saved copy of prices is available.")
    if getattr(f, "stale", False):
        raise SourceError("massive", "Only an old saved copy of prices is available.")
    n = now().astimezone(macro.ET)
    if bars[-1]["t"] == n.date().isoformat() and n.time() < clock(16, 30):
        bars = bars[:-1]      # today's close isn't final yet
    if len(bars) < WARMUP + 20:
        raise SourceError("massive", f"Not enough price history for {sym}.")
    return bars


def _save(sym: str, bars: list[dict], at: datetime) -> None:
    R, last = Rule(bars), bars[-1]
    day = {b["t"]: i for i, b in enumerate(bars)}
    with Session() as s:
        s.execute(delete(ModelTrade).where(ModelTrade.symbol == sym, ModelTrade.live.is_(False)))
        kept = {(t.strategy, t.signal_day): t for t in s.query(ModelTrade).filter_by(symbol=sym)}
        # Live rows move forward from their own logged signal, so revised history can't rewrite them.
        for t in kept.values():
            if t.exit_day or t.signal_day not in day:
                continue
            e = day[t.signal_day] + 1
            if e >= len(bars):
                continue
            t.entry_day = bars[e]["t"]
            t.entry_price = bars[e]["o"]
            x = R.finish(t.strategy, e)
            t.last_day, t.last_price = last["t"], last["c"]
            if x is not None:
                t.exit_day, t.exit_price, t.result_pct = bars[x]["t"], bars[x]["o"], pct(bars[e]["o"], bars[x]["o"])
        for rule in RULES:
            busy = [t for t in kept.values() if t.strategy == rule]
            for x in R.trades(rule):
                b = bars[x["signal"]]
                # A live position already covers this stretch, so don't count it twice.
                if any(t.signal_day <= b["t"] and (t.exit_day is None or b["t"] < t.exit_day) for t in busy):
                    continue
                e, q = (bars[x[k]] if x[k] is not None else None for k in ("entry", "exit"))
                s.add(ModelTrade(strategy=rule, symbol=sym, signal_day=b["t"], signal_price=b["c"], live=e is None and followable(b["t"], at), entry_day=e and e["t"], entry_price=e and e["o"],
                                 exit_day=q and q["t"], exit_price=q and q["o"], last_day=last["t"], last_price=last["c"], result_pct=pct(e["o"], q["o"]) if q else None, logged_at=at))
        s.commit()


def _windows(bars: list[dict]) -> dict[int, list[int]]:
    """How often simply holding this share for h days made money, for the comparison with chance."""
    out = {}
    for h in (3, 5, 10, 20, 40, 60, 90):
        r = [pct(bars[i]["o"], bars[i + h]["o"]) for i in range(WARMUP + 1, len(bars) - h)]
        out[h] = [sum(x > 0 for x in r), len(r)]
    return out


async def refresh() -> None:
    if state["running"]:
        return
    state.update(running=True, done=0, total=len(UNIVERSE), error=None, missing=[])
    base: dict[int, list[int]] = {}
    good = 0
    try:
        if not any(PROVIDERS[p].configured for p in ("massive", "fmp")):
            raise SourceError("massive", "Signals need daily price history.", "Add MASSIVE_API_KEY to your .env file (free at https://massive.com/dashboard/signup).")
        for sym in UNIVERSE:
            try:
                bars = await _bars(sym)
                await asyncio.to_thread(_save, sym, bars, now())
                for h, (k, n) in _windows(bars).items():
                    b = base.setdefault(h, [0, 0])
                    b[0] += k
                    b[1] += n
                good += 1
            except SourceError as e:
                state["missing"].append({"symbol": sym, "reason": e.reason})
            state["done"] += 1
        if not good:
            raise SourceError("massive", state["missing"][0]["reason"])
        with Session() as s:
            old = s.get(Pref, "signals")
            s.merge(Pref(key="signals", value={"since": (old.value if old else {}).get("since") or track.today(), "at": now().isoformat(), "base": {str(k): v for k, v in base.items()}, "covered": good, "missing": state["missing"]}))
            s.commit()
    except SourceError as e:
        state["error"] = {"error": e.reason, "fix": e.fix}
    except Exception:
        log.exception("signals failed")
        state["error"] = {"error": "The signal update stopped unexpectedly. The server log has details.", "fix": None}
    finally:
        state["running"] = False


def due() -> bool:
    with Session() as s:
        p = s.get(Pref, "signals")
    return not p or now() - datetime.fromisoformat(p.value["at"]) > timedelta(hours=6)


async def record(strategy: str | None = None) -> dict:
    with Session() as s:
        rows = [t for t in s.query(ModelTrade).order_by(ModelTrade.signal_day) if not strategy or t.strategy == strategy]
        p = s.get(Pref, "signals")
    info = p.value if p else {}
    done = [t for t in rows if t.exit_day]
    idx, bench = {}, None
    if done:
        r = (await gather(macro.fred_series("SP500", (date.fromisoformat(min(t.entry_day for t in done)) - timedelta(days=10)).isoformat(), 3600)))[0]
        if ok(r):
            idx = dict(r[0])
            bench = {"source": PROVIDERS["fred"].name, "url": macro.fred_url("SP500"), "retrieved_at": r[1].retrieved_at.isoformat(), "stale": r[1].stale, "error": None}
        else:
            bench = {"error": r.reason}

    def level(d: str) -> float | None:   # entries are at the open, so compare from the previous close
        x = date.fromisoformat(d)
        return next((idx[k] for n in range(1, 6) if (k := (x - timedelta(days=n)).isoformat()) in idx), None)

    def row(t: ModelTrade) -> dict:
        a, b = (level(t.entry_day), level(t.exit_day)) if t.exit_day else (None, None)
        res = t.result_pct if t.exit_day else pct(t.entry_price, t.last_price) if t.entry_price else None
        return {"id": t.id, "strategy": t.strategy, "symbol": t.symbol, "signal_day": t.signal_day, "signal_price": t.signal_price, "live": t.live, "opened_on": t.entry_day, "open_price": t.entry_price, "closed_on": t.exit_day, "close_price": t.exit_price,
                "last_day": t.last_day, "last_price": t.last_price, "gain_pct": res, "gain": STAKE * res / 100 if res is not None else None, "days": (date.fromisoformat(t.exit_day or t.last_day) - date.fromisoformat(t.entry_day)).days if t.entry_day else 0,
                "market_pct": (b / a - 1) * 100 if a and b else None, "logged_at": aware(t.logged_at).isoformat()}
    full = [row(t) for t in done]
    views = {}
    for key, sel in (("backtest", [t for t in full if not t["live"]]), ("live", [t for t in full if t["live"]])):
        sel.sort(key=lambda t: t["closed_on"])
        st, tot, curve = track.stats(sel), 0.0, {}
        for t in sel:
            tot += t["gain"]
            curve[t["closed_on"]] = round(tot, 2)
        chance = None
        if sel and info.get("base"):   # the base rate for a similar holding time
            h = min(info["base"], key=lambda k: abs(int(k) * 7 / 5 - st["median_days"]))
            k, n = info["base"][h]
            chance = {"days": int(h), "win_rate": k / n * 100} if n else None
        views[key] = {"stats": st, "chance": chance, "notes": _notes(st, chance, key), "curve": [{"t": d, "v": v} for d, v in curve.items()], "worst_pct": min((t["gain_pct"] for t in sel), default=None),
                      "rules": [{"id": r, **{k: v for k, v in track.stats([t for t in sel if t["strategy"] == r]).items() if k in ("count", "wins", "win_rate", "avg_pct", "total")}} for r in RULES if not strategy or r == strategy]}
    return {"views": views, "open": [row(t) for t in rows if not t.exit_day][::-1], "closed": sorted(full, key=lambda t: t["closed_on"], reverse=True)[:150], "closed_total": len(full), "rules": [{"id": k, "name": n, "text": x} for k, (n, x) in RULES.items()], "universe": UNIVERSE,
            "stake": STAKE, "cost_pct": COST, "since": info.get("since"), "updated_at": info.get("at"), "covered": info.get("covered"), "missing": info.get("missing", []), "state": state, "benchmark": bench, "price_source": PROVIDERS["massive" if PROVIDERS["massive"].configured else "fmp"].name}


def _notes(s: dict, chance: dict | None, key: str) -> list[str]:
    if not s["count"]:
        return []
    out = []
    if chance:
        d = s["win_rate"] - chance["win_rate"]
        out.append(f"Buying any of these shares on a random day and holding for about {chance['days']} trading days made money {chance['win_rate']:.0f}% of the time. The rules "
                   + ("did about the same, so the success rate shows no clear skill." if abs(d) < 5 else f"won {abs(d):.0f} points {'more' if d > 0 else 'less'} often than that."))
    if s["market_compared"]:
        d = s["own_avg_pct_compared"] - s["market_avg_pct"]
        out.append(f"The average trade did {abs(d):.1f} percentage points {'better' if d >= 0 else 'worse'} than the S&P 500 over the same dates, before dividends.")
    if s["win_rate"] >= 50 and s["total"] < 0:
        out.append("Most trades won, yet the total is a loss, because the losing trades were bigger.")
    elif s["win_rate"] < 50 and s["total"] > 0:
        out.append("Most trades lost, yet the total is a gain, because the winning trades were bigger.")
    if not s["enough"]:
        out.append(f"{s['count']} finished trade{'s are' if s['count'] != 1 else ' is'} too few to judge by.")
    if key == "backtest":
        out.append("Treat this as the optimistic case. The company list was chosen today and includes firms already known to have done well, and past patterns often stop working.")
    return out
