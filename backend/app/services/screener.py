"""Stock screener over every SEC filer, built from two bulk sources:

  SEC XBRL "frames"      one request returns one reported figure for every company
  Massive grouped daily  one request returns every U.S. stock's closing price for a day

Jobs run in the background and store normalized rows, so a screen itself is instant.
"""
import asyncio
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from sqlalchemy import delete, func, select
from ..config import settings
from ..db import DailyClose, ScreenerRow, Session, aware, now
from ..http import SourceError, gather, ok
from ..providers import market, sec
from ..registry import PROVIDERS
from .fundamentals import METRICS
from .quotes import volatility
from .sectors import sector_for

log = logging.getLogger("atlas.screener")
state = {"running": False, "step": None, "progress": 0.0, "error": None, "finished_at": None, "warnings": []}

FIELDS = [  # id, label, unit, source, what it is
    ("market_cap", "Market capitalization", "USD", "price"), ("revenue_growth", "Revenue growth", "pct", "sec"), ("earnings_growth", "Earnings growth", "pct", "sec"),
    ("pe", "P/E ratio", "ratio", "price"), ("forward_pe", "Forward P/E", "ratio", "estimate"), ("ps", "Price to sales", "ratio", "price"),
    ("dividend_yield", "Dividend yield", "pct", "price"), ("debt_to_equity", "Debt to equity", "ratio", "sec"), ("net_margin", "Profit margin", "pct", "sec"),
    ("roe", "Return on equity", "pct", "sec"), ("free_cash_flow", "Free cash flow", "USD", "sec"), ("revenue", "Revenue", "USD", "sec"),
    ("return_1m", "1-month return", "pct", "price"), ("return_3m", "3-month return", "pct", "price"), ("return_1y", "1-year return", "pct", "price"), ("volatility", "Volatility (30 days, annualized)", "pct", "price"),
]
_FLOW = ["revenue", "net_income", "operating_cash_flow", "capex", "dividends_paid", "diluted_shares"]
_INST = ["equity", "debt_noncurrent", "debt_current", "debt_total_tag"]


def _years() -> int:
    """Latest calendar year most companies have filed annual reports for."""
    n = now().date()
    return n.year - 1 if n >= date(n.year, 3, 20) else n.year - 2


async def _frame(metric: str, period: str) -> dict[int, dict]:
    kind, ptype, tags = METRICS[metric][1], METRICS[metric][2], METRICS[metric][3][:4]
    unit = {"money": "USD", "shares": "shares"}[kind]
    out: dict[int, dict] = {}
    res = await gather(*[sec.frame(t, unit, period) for t in tags])
    good = 0
    for tag, f in zip(tags, res):
        if not ok(f):
            continue   # many tags are simply unused in a period
        good += 1
        for d in f.data["data"]:
            out.setdefault(d["cik"], {"value": d["val"], "end": d["end"], "accn": d["accn"], "tag": tag, "retrieved": f.retrieved_at.isoformat()})
    if not good:
        raise next(r for r in res if not ok(r))
    return out


async def refresh_fundamentals() -> int:
    y = _years()
    dirr = await sec.directory()
    data: dict[str, dict[int, dict]] = {}
    steps = [(m, f"CY{y}", m) for m in _FLOW] + [(m, f"CY{y}Q4I", m) for m in _INST] + [("revenue", f"CY{y - 1}", "revenue_prev"), ("net_income", f"CY{y - 1}", "net_income_prev")]
    for i, (m, period, name) in enumerate(steps):
        state.update(step=f"Reading {METRICS[m][0].lower()} for every company", progress=i / len(steps) * 0.5)
        r = (await gather(_frame(m, period)))[0]
        if ok(r):
            data[name] = r
        elif m == "revenue":
            raise r
        else:
            state["warnings"].append(f"{METRICS[m][0]}: {r.reason}")
    n, seen = 0, set()
    with Session() as s:
        for r in dirr.data:
            cik = r["cik"]
            if cik in seen or cik not in data.get("revenue", {}) and cik not in data.get("net_income", {}):
                continue
            seen.add(cik)
            g = lambda k: data.get(k, {}).get(cik)
            v = lambda k: (g(k) or {}).get("value")
            facts = {k: g(k) for k in data if g(k)}

            def put(name, val, base):
                if val is not None and g(base):
                    facts[name] = {**g(base), "value": val, "calculated": True}
            rev, ni, eq = v("revenue"), v("net_income"), v("equity")
            grow = lambda a, b: (a / b - 1) * 100 if a is not None and b and b > 0 else None
            put("revenue_growth", grow(rev, v("revenue_prev")), "revenue")
            put("earnings_growth", grow(ni, v("net_income_prev")), "net_income")
            put("net_margin", ni / rev * 100 if ni is not None and rev and rev > 0 else None, "revenue")
            put("roe", ni / eq * 100 if ni is not None and eq and eq > 0 else None, "net_income")
            debt = v("debt_noncurrent") + (v("debt_current") or 0) if v("debt_noncurrent") is not None else v("debt_total_tag")
            put("debt_to_equity", debt / eq if debt is not None and eq and eq > 0 else None, "equity")
            put("free_cash_flow", v("operating_cash_flow") - v("capex") if v("operating_cash_flow") is not None and v("capex") is not None else None, "operating_cash_flow")
            row = s.get(ScreenerRow, cik) or ScreenerRow(cik=cik, facts={})
            old = row.facts or {}
            if "forward_pe" in old:
                facts["forward_pe"] = old["forward_pe"]
            row.symbol, row.name, row.exchange, row.facts, row.retrieved_at = r["ticker"], r["name"], r["exchange"], facts, now()
            s.add(row)
            n += 1
        s.commit()
    return n


async def refresh_industries(limit: int) -> None:
    """Industry codes come one company at a time, so fill in the largest companies first and keep them."""
    with Session() as s:
        rows = [x for x in s.scalars(select(ScreenerRow).where(ScreenerRow.sic.is_(None)))]
    rows.sort(key=lambda x: -((x.facts.get("revenue") or {}).get("value") or 0))
    with Session() as s:
        have = s.scalar(select(func.count()).select_from(ScreenerRow).where(ScreenerRow.sic.is_not(None)))
    todo = rows[: max(0, limit - have)]
    for i in range(0, len(todo), 40):
        batch = todo[i:i + 40]
        res = await gather(*[sec.submissions(r.cik) for r in batch])
        with Session() as s:
            for r, f in zip(batch, res):
                if ok(f):
                    row = s.get(ScreenerRow, r.cik)
                    row.sic, row.industry, row.sector = f.data.get("sic") or "0", f.data.get("sicDescription"), sector_for(f.data.get("sic"))
            s.commit()
        state.update(step="Looking up industries", progress=0.5 + 0.2 * (i + 40) / max(1, len(todo)))
        if sum(1 for f in res if not ok(f)) > 20:
            state["warnings"].append("Industry lookup stopped early because the SEC was not responding.")
            return


async def _store_day(d: date) -> str | None:
    """Close prices on d, or the nearest earlier trading day."""
    for back in range(6):
        x = d - timedelta(days=back)
        if x.weekday() > 4:
            continue
        with Session() as s:
            if s.scalar(select(func.count()).select_from(DailyClose).where(DailyClose.day == x.isoformat())) > 1:
                return x.isoformat()
        closes, f = await market.massive_grouped(x)
        if closes:
            def save():
                with Session() as s:
                    s.execute(delete(DailyClose).where(DailyClose.day == x.isoformat()))
                    s.bulk_insert_mappings(DailyClose, [{"symbol": k[:16], "day": x.isoformat(), "close": c, "provider": "massive", "retrieved_at": f.retrieved_at} for k, c in closes.items() if len(k) <= 16])
                    s.commit()
            await asyncio.to_thread(save)
            return x.isoformat()
    return None


async def refresh_prices() -> None:
    if not PROVIDERS["massive"].configured:
        state["warnings"].append("Price-based filters are off. Add MASSIVE_API_KEY to your .env file (free) to turn them on.")
        return
    today = now().date()
    # The current day is only final after the close, and the free plan serves the previous day.
    last = await _store_day(today - timedelta(days=1))
    if not last:
        raise SourceError("massive", "Massive returned no recent market data.")
    base = date.fromisoformat(last)
    # _store_day steps back from weekends and holidays itself, which the anchor dates need.
    targets = [base - timedelta(days=n) for n in (365, 91, 30)] + [t for n in range(1, 43) if (t := base - timedelta(days=n)).weekday() < 5]
    for i, t in enumerate(targets):
        state.update(step=f"Reading closing prices, day {i + 1} of {len(targets)}", progress=0.7 + 0.3 * i / len(targets))
        await _store_day(t)
    # Prices are stored split-adjusted as of the day they were fetched. Re-base older rows after a split.
    await _apply_splits()
    with Session() as s:
        s.execute(delete(DailyClose).where(DailyClose.day < (base - timedelta(days=380)).isoformat()))
        s.commit()


async def _apply_splits() -> None:
    with Session() as s:
        oldest = aware(s.scalar(select(func.min(DailyClose.retrieved_at))))
    if not oldest:
        return
    f = await market.massive("/v3/reference/splits", 6 * 3600, max_wait=120, reserve=2, **{"execution_date.gte": oldest.date().isoformat(), "execution_date.lte": now().date().isoformat(), "limit": 1000})
    with Session() as s:
        for sp in f.data.get("results") or []:
            ex = datetime.fromisoformat(sp["execution_date"] + "T00:00:00+00:00")
            for row in s.scalars(select(DailyClose).where(DailyClose.symbol == sp["ticker"].replace(".", "-"), DailyClose.day < sp["execution_date"])):
                if aware(row.retrieved_at) < ex:
                    row.close *= sp["split_from"] / sp["split_to"]
                    row.retrieved_at = now()
        s.commit()


async def refresh_forward_pe(n: int = 15) -> None:
    """Forward P/E is per company and from estimates, so a small batch of the largest is topped up each run."""
    if not PROVIDERS["alphavantage"].configured:
        return
    rows = sorted((r for r in _rows() if r.get("market_cap") and not r.get("forward_pe")), key=lambda r: -r["market_cap"]["value"])[:n]
    for r in rows:
        f = (await gather(market.av("OVERVIEW", 7 * 86400, symbol=r["symbol"])))[0]
        if not ok(f):
            break
        try:
            v = float(f.data.get("ForwardPE"))
        except (TypeError, ValueError):
            continue
        with Session() as s:
            row = s.get(ScreenerRow, r["cik"])
            row.facts = {**row.facts, "forward_pe": {"value": v, "retrieved": f.retrieved_at.isoformat(), "end": None, "source": "Alpha Vantage", "estimated": True}}
            s.commit()


async def refresh() -> None:
    if state["running"]:
        return
    state.update(running=True, step="Starting", progress=0.0, error=None, warnings=[])
    try:
        await refresh_fundamentals()
        await refresh_industries(settings().screener_sic_companies)
        await refresh_prices()
        _cache.clear()   # the page may have cached rows from before prices arrived
        await refresh_forward_pe()
        state.update(progress=1.0, step=None, finished_at=now().isoformat())
    except SourceError as e:
        state.update(error=e.reason + (" " + e.fix if e.fix else ""))
    except Exception:
        log.exception("screener refresh failed")
        state.update(error="The refresh stopped unexpectedly. The server log has details.")
    finally:
        state["running"] = False
        _cache.clear()


_cache: dict = {}


def _rows() -> list[dict]:
    if _cache.get("at") and (now() - _cache["at"]).total_seconds() < 300:
        return _cache["rows"]
    with Session() as s:
        px = defaultdict(list)
        for sym, d, c, at in s.execute(select(DailyClose.symbol, DailyClose.day, DailyClose.close, DailyClose.retrieved_at).order_by(DailyClose.day)):
            px[sym].append((d, c, at))
        latest = max((p[-1][0] for p in px.values()), default=None)
        out = []
        for r in s.scalars(select(ScreenerRow)):
            f = r.facts or {}
            row = {"cik": r.cik, "symbol": r.symbol, "name": r.name, "exchange": r.exchange, "industry": r.industry, "sector": r.sector, "retrieved_at": aware(r.retrieved_at).isoformat()}
            for k in ("revenue", "revenue_growth", "earnings_growth", "net_margin", "roe", "debt_to_equity", "free_cash_flow", "forward_pe"):
                if k in f:
                    x = f[k]
                    row[k] = {"value": x["value"], "as_of": x.get("end"), "retrieved_at": x.get("retrieved"), "source": x.get("source", "SEC EDGAR"), "url": sec.filing_url(r.cik, x["accn"]) if x.get("accn") else None}
            p = px.get(r.symbol)
            if p and p[-1][0] == latest:
                last, at = p[-1][1], aware(p[-1][2]).isoformat()
                mk = lambda v: {"value": v, "as_of": latest, "retrieved_at": at, "source": "Massive prices, SEC EDGAR figures", "url": None}
                row["price"] = mk(last)
                sh = (f.get("diluted_shares") or {}).get("value")
                if sh:
                    cap = last * sh
                    row["market_cap"] = mk(cap)
                    ni, rev, dv = ((f.get(k) or {}).get("value") for k in ("net_income", "revenue", "dividends_paid"))
                    if ni and ni > 0: row["pe"] = mk(cap / ni)
                    if rev and rev > 0: row["ps"] = mk(cap / rev)
                    if dv is not None: row["dividend_yield"] = mk(dv / cap * 100)
                for k, n in (("return_1m", 30), ("return_3m", 91), ("return_1y", 365)):
                    t = (date.fromisoformat(latest) - timedelta(days=n)).isoformat()
                    b = [x for x in p if x[0] <= t]
                    if b and (date.fromisoformat(t) - date.fromisoformat(b[-1][0])).days <= 7 and b[-1][1]:
                        row[k] = mk((last / b[-1][1] - 1) * 100)
                recent = [(d, c) for d, c, _ in p if d >= (date.fromisoformat(latest) - timedelta(days=43)).isoformat()]
                if (vol := volatility(recent)) is not None:
                    row["volatility"] = mk(vol)
            out.append(row)
    _cache.update(at=now(), rows=out)
    return out


def meta() -> dict:
    rows = _rows()
    cover = {k: sum(1 for r in rows if k in r) for k, *_ in FIELDS}
    why = {"price": "Needs daily prices. Add MASSIVE_API_KEY to your .env file (free), then refresh.", "estimate": "Needs analyst estimates. Add ALPHAVANTAGE_API_KEY to your .env file, then refresh.", "sec": "Not loaded yet. Refresh the screener."}
    return {"fields": [{"id": i, "label": l, "unit": u, "covered": cover[i], "available": cover[i] > 0, "why": None if cover[i] else why[s]} for i, l, u, s in FIELDS],
            "sectors": sorted({r["sector"] for r in rows if r["sector"]}), "industries": sorted({r["industry"] for r in rows if r["industry"]}), "companies": len(rows),
            "with_industry": sum(1 for r in rows if r["industry"]), "year": _years(), "state": state, "updated_at": max((r["retrieved_at"] for r in rows), default=None)}


def run(cfg: dict) -> dict:
    """cfg = {filters: [{field, min, max}], sectors, industries, sort, desc, limit, offset, q}"""
    rows = _rows()
    ids = {f[0] for f in FIELDS} | {"price"}
    fl = [f for f in cfg.get("filters", []) if f.get("field") in ids and (f.get("min") is not None or f.get("max") is not None)]
    nodata = 0
    out = []
    secs, inds, q = set(cfg.get("sectors") or []), set(cfg.get("industries") or []), (cfg.get("q") or "").lower()
    for r in rows:
        if secs and r["sector"] not in secs or inds and r["industry"] not in inds or q and q not in r["symbol"].lower() and q not in r["name"].lower():
            continue
        if any(f["field"] not in r for f in fl):
            nodata += 1   # missing data never passes a filter
            continue
        if all((f.get("min") is None or r[f["field"]]["value"] >= f["min"]) and (f.get("max") is None or r[f["field"]]["value"] <= f["max"]) for f in fl):
            out.append(r)
    key = cfg.get("sort") if cfg.get("sort") in ids else "market_cap" if any("market_cap" in r for r in out) else "revenue"
    desc = cfg.get("desc", True)
    out.sort(key=lambda r: (key not in r, (-1 if desc else 1) * r[key]["value"] if key in r else 0))
    o, n = int(cfg.get("offset") or 0), min(int(cfg.get("limit") or 50), 200)
    return {"total": len(out), "rows": out[o:o + n], "sort": key, "desc": desc, "excluded_missing_data": nodata,
            "note": f"Financials are from annual reports for {_years()}. Companies with missing data for a filter are left out rather than guessed. Results are a starting point for research, not a recommendation."}
