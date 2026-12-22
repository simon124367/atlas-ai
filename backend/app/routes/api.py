import asyncio
import json
import re
import time
from datetime import date
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, text
from .. import http, jobs, llm
from ..agents.orchestrator import research
from ..db import ChatMessage, ChatSession, PaperHolding, PaperTrade, Pref, Report, ScreenerConfig, Session, WatchItem, aware, engine, now
from ..http import SourceError, gather, ok
from ..registry import LINK_ONLY, PROVIDERS
from ..services import briefing, company, economy, etf, markets, news, pdf, quotes, screener, signals, track

r = APIRouter(prefix="/api")
SYM = re.compile(r"^[A-Z0-9]{1,6}(?:[.-][A-Z0-9]{1,3})?$")


def sym(s: str) -> str:
    s = s.strip().upper().replace(".", "-")
    if not SYM.match(s):
        raise HTTPException(422, "That doesn't look like a ticker symbol.")
    return s


def err(e: SourceError) -> dict:
    return {"error": e.reason, "fix": e.fix}


# ---- system -----------------------------------------------------------------------------------------
@r.get("/health")
def health():
    with engine.connect() as c:
        c.execute(text("select 1"))
    return {"ok": True, "ai": llm.available(), "sec": PROVIDERS["sec"].configured, "prices": any(PROVIDERS[p].configured for p in ("finnhub", "fmp", "massive", "alphavantage"))}


@r.get("/providers")
def providers():
    out = []
    for p in PROVIDERS.values():
        h = http.health[p.id]
        st = "not set up" if not p.configured else "paused" if h.open_until > time.monotonic() else "failing" if h.consecutive else "working" if h.ok else "problem" if h.failed else "not used yet"
        out.append({"id": p.id, "name": p.name, "role": p.role, "tier": p.tier, "quality": p.quality, "home": p.home, "env": p.env, "signup": p.signup, "keyless": p.keyless, "configured": p.configured, "has_key": bool(p.key), "unlocks": p.unlocks,
                    "status": st, "used_today": http.usage_today(p.id), "daily_limit": p.per_day, "per_minute": p.per_minute, "last_ok": h.last_ok, "last_error": h.last_error, "last_error_at": h.last_error_at, "latency_ms": h.latency_ms})
    s = http.settings()
    return {"providers": out, "link_only": [{"name": n, "why": w} for n, w, _ in LINK_ONLY], "ai": {"configured": llm.available(), "model": s.atlas_llm_model, "fast_model": s.atlas_llm_fast_model, **llm.usage},
            "storage": {"database": engine.dialect.name, "cache": "redis" if s.redis_url else "memory"}}


class PrefIn(BaseModel):
    depth: Literal["quick", "detailed", "deep"] = "quick"
    start: str = Field("/", max_length=40, pattern=r"^/[a-z-]*$")


@r.get("/prefs")
def prefs():
    with Session() as s:
        p = s.get(Pref, "ui")
        return PrefIn(**(p.value if p else {}))


@r.put("/prefs")
def set_prefs(b: PrefIn):
    with Session() as s:
        s.merge(Pref(key="ui", value=b.model_dump()))
        s.commit()
    return b


@r.delete("/data")
def erase():
    """Remove everything personal: chats, reports, watchlist, paper portfolio, saved screens."""
    with Session() as s:
        for t in (ChatMessage, ChatSession, Report, WatchItem, PaperHolding, PaperTrade, ScreenerConfig):
            s.execute(delete(t))
        s.execute(delete(Pref).where(Pref.key == "ui"))
        s.commit()
    return {"ok": True}


# ---- markets ----------------------------------------------------------------------------------------
@r.get("/market/overview")
async def overview():
    return await markets.overview()


@r.get("/market/sectors")
async def sectors():
    return await markets.sectors()


@r.get("/market/series/{iid}")
async def market_series(iid: str):
    if iid not in markets.BOARD:
        raise HTTPException(404, "Unknown indicator.")
    s = await markets.series(iid)
    return {"series": s, "returns": [] if s.unit == "pct" else quotes.returns([(p.t, p.v) for p in s.points])}


@r.get("/market/briefing")
async def get_briefing(refresh: bool = False):
    return await briefing.today(refresh)


# ---- companies --------------------------------------------------------------------------------------
@r.get("/search")
async def search(q: str = Query("", max_length=80)):
    return {"results": await company.search(q)}


@r.get("/stocks/{s}")
async def stock(s: str):
    s = sym(s)
    prof = await company.profile(s)
    fu = await company.fundamentals(prof["cik"])
    return {"profile": prof, "valuation": await company.valuation(s, fu), "currency": fu.currency, "taxonomy": fu.taxonomy}


@r.get("/stocks/{s}/financials")
async def financials(s: str):
    c = await company.resolve(sym(s))
    fu = await company.fundamentals(c["cik"])
    return {"annual": fu.annual, "quarterly": fu.quarterly, "currency": fu.currency, "retrieved_at": fu.retrieved_at, "stale": fu.stale, "source": "SEC EDGAR"}


@r.get("/stocks/{s}/business")
async def business(s: str):
    return await company.business(sym(s))


@r.get("/stocks/{s}/history")
async def history(s: str, range: Literal["1W", "1M", "3M", "6M", "1Y", "2Y", "5Y", "MAX"] = "1Y"):
    ser, bars = await quotes.history(sym(s), range)
    return {"series": ser, "bars": bars}


@r.get("/stocks/{s}/performance")
async def performance(s: str):
    s = sym(s)
    a, b = await gather(quotes.history(s, "2Y"), quotes.history(s, "MAX"))
    if not ok(a) and not ok(b):
        raise a
    short = {x["window"]: x for x in quotes.returns([(p.t, p.v) for p in a[0].points])} if ok(a) else {}
    long = {x["window"]: x for x in quotes.returns([(p.t, p.v) for p in b[0].points])} if ok(b) else {}
    rows = []
    for w in ("1D", "1W", "1M", "3M", "6M", "1Y", "5Y", "Max"):
        x, src = (long.get(w), b) if w in ("5Y", "Max") else (short.get(w), a)
        if (not x or x["pct"] is None) and w not in ("5Y", "Max"):
            x, src = long.get(w), b
        rows.append({"window": w, "pct": x["pct"] if x else None, "from": x["from"] if x else None, "source": src[0].source if ok(src) and x and x["pct"] is not None else None, "retrieved_at": src[0].retrieved_at if ok(src) else None})
    return {"rows": rows}


@r.get("/stocks/{s}/peers")
async def peers(s: str):
    return await company.peers(sym(s))


@r.get("/compare")
async def compare(symbols: str = Query(..., max_length=80)):
    l = list(dict.fromkeys(sym(x) for x in symbols.split(",") if x.strip()))
    if not 1 <= len(l) <= 6:
        raise HTTPException(422, "Choose between one and six companies.")
    return await company.compare(l)


@r.get("/stocks/{s}/news")
async def stock_news(s: str):
    c = await company.resolve(sym(s))
    return _remember(await news.stories(c["ticker"], c["name"], limit=30))


@r.get("/stocks/{s}/sentiment")
async def stock_sentiment(s: str):
    c = await company.resolve(sym(s))
    return await news.sentiment(c["ticker"], c["name"])


@r.get("/stocks/{s}/earnings")
async def stock_earnings(s: str):
    return await company.earnings(sym(s))


@r.get("/quotes")
async def quote_list(symbols: str = Query(..., max_length=400)):
    l = list(dict.fromkeys(sym(x) for x in symbols.split(",") if x.strip()))[:40]
    res = await gather(*[quotes.quote(s) for s in l])
    return {s: (x if ok(x) else err(x)) for s, x in zip(l, res)}


# ---- funds ------------------------------------------------------------------------------------------
@r.get("/etfs/compare")
async def etf_compare(symbols: str = Query(..., max_length=60)):
    l = list(dict.fromkeys(sym(x) for x in symbols.split(",") if x.strip()))
    if not 1 <= len(l) <= 5:
        raise HTTPException(422, "Choose between one and five funds.")
    return await etf.compare(l)


# ---- news -------------------------------------------------------------------------------------------
_recent: dict[str, dict] = {}


def _remember(res: dict) -> dict:
    for c in res["stories"]:
        _recent.pop(c["id"], None)
        _recent[c["id"]] = c
    while len(_recent) > 1500:
        _recent.pop(next(iter(_recent)))
    return res


@r.get("/news")
async def news_center(category: str | None = None):
    if category and category not in news.CATEGORIES:
        raise HTTPException(422, "Unknown category.")
    return _remember(await news.stories(category=category)) | {"categories": news.CATEGORIES}


@r.post("/news/{cid}/analyze")
async def news_analyze(cid: str):
    if cid not in _recent:
        raise HTTPException(404, "This story has scrolled out of the feed. Refresh the page and try again.")
    return await briefing.analyze(_recent[cid])


# ---- economy ----------------------------------------------------------------------------------------
@r.get("/economy")
async def econ():
    return await economy.dashboard()


@r.get("/economy/series/{iid}")
async def econ_series(iid: str):
    if iid not in economy.INDICATORS:
        raise HTTPException(404, "Unknown indicator.")
    latest, prev, ser = await economy.indicator(iid, 25)
    return {"latest": latest, "previous": prev, "series": ser}


@r.get("/economy/curve")
async def econ_curve():
    rows, f = await economy.macro.treasury_curve()
    year_ago = (await gather(economy.macro.treasury_curve(now().year - 1)))[0]
    old = [x for x in year_ago[0]] if ok(year_ago) else []
    target = f"{int(rows[-1]['date'][:4]) - 1}{rows[-1]['date'][4:]}"
    then = next((x for x in reversed(old) if x["date"] <= target), None)
    return {"now": rows[-1], "year_ago": then, "source": "U.S. Treasury", "url": "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve", "retrieved_at": f.retrieved_at, "stale": f.stale}


@r.get("/calendar")
async def calendar(days: int = Query(45, ge=1, le=120)):
    with Session() as s:
        syms = [w.symbol for w in s.query(WatchItem)]
    return await economy.calendar(ahead=days, symbols=syms)


# ---- screener ---------------------------------------------------------------------------------------
class Filter(BaseModel):
    field: str
    min: float | None = None
    max: float | None = None


class Screen(BaseModel):
    filters: list[Filter] = []
    sectors: list[str] = []
    industries: list[str] = []
    q: str = ""
    sort: str | None = None
    desc: bool = True
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0)


class ScreenSave(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    config: Screen


@r.get("/screener/meta")
async def screener_meta():
    return await asyncio.to_thread(screener.meta)


@r.post("/screener/run")
async def screener_run(b: Screen):
    return await asyncio.to_thread(screener.run, b.model_dump())


@r.post("/screener/refresh", status_code=202)
async def screener_refresh():
    if not PROVIDERS["sec"].configured:
        raise SourceError("sec", "The screener reads SEC data, which isn't set up yet.", "Set SEC_CONTACT_EMAIL in your .env file.")
    if not screener.state["running"]:
        jobs.spawn(screener.refresh())
        await asyncio.sleep(0)
    return screener.state


@r.get("/screener/saved")
def saved():
    with Session() as s:
        return [{"id": c.id, "name": c.name, "config": c.config} for c in s.query(ScreenerConfig).order_by(ScreenerConfig.id)]


@r.post("/screener/saved", status_code=201)
def save_screen(b: ScreenSave):
    with Session() as s:
        c = ScreenerConfig(name=b.name.strip(), config=b.config.model_dump())
        s.add(c)
        s.commit()
        return {"id": c.id, "name": c.name, "config": c.config}


@r.delete("/screener/saved/{i}")
def del_screen(i: int):
    return _delete(ScreenerConfig, i)


def _delete(model, key):
    with Session() as s:
        o = s.get(model, key)
        if not o:
            raise HTTPException(404, "That item no longer exists.")
        s.delete(o)
        s.commit()
    return {"ok": True}


# ---- watchlist --------------------------------------------------------------------------------------
class WatchIn(BaseModel):
    symbol: str
    note: str = Field("", max_length=1000)


@r.get("/watchlist/symbols")
def watch_symbols():
    with Session() as s:
        return [w.symbol for w in s.query(WatchItem).order_by(WatchItem.added_at)]


@r.get("/watchlist")
async def watchlist():
    with Session() as s:
        items = [(w.symbol, w.name, w.note, aware(w.added_at)) for w in s.query(WatchItem).order_by(WatchItem.added_at)]

    async def one(i):
        sy, name, note, at = i
        out = {"symbol": sy, "name": name, "note": note, "added_at": at}
        q, h, n, co = await gather(quotes.quote(sy), quotes.history(sy, "2Y"), news.stories(sy, name, limit=3), company.resolve(sy))
        out["quote"] = q if ok(q) else err(q)
        out["returns"] = [x for x in quotes.returns([(p.t, p.v) for p in h[0].points]) if x["window"] in ("1M", "3M", "1Y")] if ok(h) else None
        out["spark"] = [p.v for p in h[0].points[-90:]] if ok(h) else []
        out["news"] = [{"title": c["title"], "url": c["lead"]["url"], "publisher": c["lead"]["publisher"], "published_at": c["published_at"]} for c in n["stories"]] if ok(n) else []
        if ok(co):
            fu, cal = await gather(company.fundamentals(co["cik"]), _next(sy))
            if ok(fu) and fu.quarterly:
                q0 = fu.quarterly[-1]
                g = lambda k: (q0["cells"].get(k) or {}).get("value")
                out["results"] = {"period": q0["period"], "end": q0["end"], "revenue": g("revenue"), "revenue_growth": g("revenue_growth"), "net_income": g("net_income"), "eps": g("eps"), "currency": fu.currency, "url": (q0["cells"].get("revenue") or q0["cells"].get("net_income") or {}).get("url")}
            out["next_earnings"] = cal if ok(cal) else None
        return out
    return {"items": await gather(*[one(i) for i in items]), "retrieved_at": now()}


async def _next(sy):
    d = now().date()
    rows, f, pid = await company.market.earnings_calendar(d, date(d.year + 1, d.month, 1), sy)
    return {"date": min(x["date"] for x in rows), "source": PROVIDERS[pid].name} if rows else None


@r.post("/watchlist", status_code=201)
async def watch_add(b: WatchIn):
    s_ = sym(b.symbol)
    name = await _known(s_)
    with Session() as s:
        if not s.get(WatchItem, s_):
            s.add(WatchItem(symbol=s_, name=name, note=b.note))
            s.commit()
    return {"symbol": s_, "name": name}


@r.patch("/watchlist/{s_}")
def watch_note(s_: str, b: WatchIn):
    with Session() as s:
        w = s.get(WatchItem, sym(s_))
        if not w:
            raise HTTPException(404, "Not on your watchlist.")
        w.note = b.note
        s.commit()
    return {"ok": True}


@r.delete("/watchlist/{s_}")
def watch_del(s_: str):
    return _delete(WatchItem, sym(s_))


async def _known(s_: str) -> str:
    """Company or fund name; refuses symbols that don't exist."""
    d, f = await gather(company.sec.directory(), company.sec.fund_directory())
    if ok(d):
        for x in d.data:
            if x["ticker"] == s_:
                return x["name"]
    if ok(f) and any(x["symbol"] == s_ for x in f.data):
        return f"{s_} fund"
    if not ok(d):
        raise d
    raise HTTPException(404, f"No SEC-registered company or fund uses the ticker {s_}.")


# ---- paper portfolio --------------------------------------------------------------------------------
class HoldIn(BaseModel):
    symbol: str
    quantity: float = Field(gt=0, le=1e12)
    price: float = Field(gt=0, le=1e9)
    opened_on: date | None = None
    scenario: str = Field("Main", min_length=1, max_length=80)


@r.get("/portfolio")
async def portfolio():
    with Session() as s:
        hs = list(s.query(PaperHolding).order_by(PaperHolding.id))
    syms = sorted({h.symbol for h in hs})
    q = dict(zip(syms, await gather(*[quotes.quote(x) for x in syms])))
    prof = dict(zip(syms, await gather(*[_sector(x) for x in syms])))
    scen: dict[str, dict] = {}
    for h in hs:
        sc = scen.setdefault(h.scenario, {"name": h.scenario, "holdings": []})
        x = q[h.symbol]
        px = x["price"].value if ok(x) else None
        sec_ = prof[h.symbol] if ok(prof[h.symbol]) else "Unknown"
        sc["holdings"].append({"id": h.id, "symbol": h.symbol, "name": h.name, "quantity": h.quantity, "price": h.price, "opened_on": h.opened_on, "sector": sec_, "cost": h.quantity * h.price, "quote": x if ok(x) else err(x),
                               "value": px * h.quantity if px else None, "gain": (px - h.price) * h.quantity if px else None, "gain_pct": (px / h.price - 1) * 100 if px else None})
    for sc in scen.values():
        H = sc["holdings"]
        priced = [h for h in H if h["value"] is not None]
        tot = sum(h["value"] for h in priced)
        cost = sum(h["cost"] for h in priced)
        w, secs = {}, {}
        for h in priced:
            h["weight"] = h["value"] / tot * 100
            w[h["symbol"]] = w.get(h["symbol"], 0) + h["weight"]
            secs[h["sector"]] = secs.get(h["sector"], 0) + h["weight"]
        hhi = sum((x / 100) ** 2 for x in w.values())
        notes = []
        if w:
            top = max(w, key=w.get)
            if w[top] > 25: notes.append(f"{top} is {w[top]:.0f}% of this portfolio. If it fell by half, the whole portfolio would fall about {w[top] / 2:.0f}%.")
            ts = max(secs, key=secs.get)
            if ts not in ("Unknown", "Fund") and secs[ts] > 40: notes.append(f"{secs[ts]:.0f}% is in {ts.lower()}. Companies in one sector often fall together, so this is less spread out than the number of holdings suggests.")
            if not notes: notes.append("No single holding or sector dominates. A fall in the whole market would still affect most of it.")
        sc.update(value=tot if priced else None, cost=cost, gain=tot - cost if priced else None, gain_pct=(tot / cost - 1) * 100 if priced and cost else None, unpriced=len(H) - len(priced), allocation=[{"name": k, "weight": v} for k, v in sorted(w.items(), key=lambda x: -x[1])],
                  sectors=[{"name": k, "weight": v} for k, v in sorted(secs.items(), key=lambda x: -x[1])], effective_holdings=1 / hhi if hhi else None, notes=notes)
    return {"scenarios": list(scen.values()), "retrieved_at": now()}


async def _sector(s_):
    if s_ in etf.EXAMPLES or s_ in await company.fund_symbols():
        return "Fund"
    return (await company.profile(s_))["sector"] or "Unknown"


@r.post("/portfolio", status_code=201)
async def hold_add(b: HoldIn):
    s_ = sym(b.symbol)
    if b.opened_on and b.opened_on > now().date():
        raise HTTPException(422, "The purchase date can't be in the future.")
    name = await _known(s_)
    with Session() as s:
        h = PaperHolding(symbol=s_, name=name, quantity=b.quantity, price=b.price, opened_on=b.opened_on.isoformat() if b.opened_on else None, scenario=b.scenario.strip())
        s.add(h)
        s.commit()
        return {"id": h.id}


@r.delete("/portfolio/{i}")
def hold_del(i: int):
    """For mistakes. The removal is counted, so dropping losers can't quietly improve the track record."""
    with Session() as s:
        h = s.get(PaperHolding, i)
        if not h:
            raise HTTPException(404, "That holding no longer exists.")
        day = track.today()
        s.add(PaperTrade(symbol=h.symbol, name=h.name, scenario=h.scenario, status="removed", quantity=h.quantity, open_price=h.price, opened_on=h.opened_on or day, closed_on=day))
        s.delete(h)
        s.commit()
    return {"ok": True}


class CloseIn(BaseModel):
    quantity: float | None = Field(None, gt=0)
    price: float | None = Field(None, gt=0, le=1e9)   # left out: the latest market price is used
    closed_on: date | None = None


@r.post("/portfolio/{i}/close", status_code=201)
async def hold_close(i: int, b: CloseIn):
    with Session() as s:
        h = s.get(PaperHolding, i)
        if not h:
            raise HTTPException(404, "That holding no longer exists.")
    day = track.today()
    closed, opened = b.closed_on.isoformat() if b.closed_on else day, h.opened_on or track.day_of(aware(h.created_at))
    if closed > day:
        raise HTTPException(422, "The closing date can't be in the future.")
    if closed < opened:
        raise HTTPException(422, "The closing date can't be before the purchase date.")
    if closed < day and b.price is None:
        raise HTTPException(422, "Enter the closing price for a past date.")
    if b.price is not None:
        px, src, as_of = b.price, "Typed in by you", None
    else:
        q = (await quotes.quote(h.symbol))["price"]
        if q.freshness == "stale":
            raise SourceError(q.provider, "Only an old saved price is available, so this can't be closed at the market price.", "Try again later, or type a price.")
        px, src, as_of = q.value, q.source, q.as_of
    sector = (await gather(_sector(h.symbol)))[0]
    with Session() as s:
        h = s.get(PaperHolding, i)   # read again: it may have changed while the price was fetched
        if not h:
            raise HTTPException(404, "That holding no longer exists.")
        n = b.quantity or h.quantity
        if n > h.quantity * (1 + 1e-9):
            raise HTTPException(422, f"This holding has only {h.quantity:g} shares.")
        t = PaperTrade(symbol=h.symbol, name=h.name, sector=sector if ok(sector) else "Unknown", scenario=h.scenario, quantity=n, open_price=h.price, close_price=px, opened_on=opened, closed_on=closed,
                       hindsight=track.is_hindsight(opened, aware(h.created_at)) or closed < day, price_source=src, price_as_of=as_of)
        s.add(t)
        if h.quantity - n <= h.quantity * 1e-9:
            s.delete(h)
        else:
            h.quantity -= n
        s.commit()
        return {"id": t.id, "price": px, "source": src}


@r.get("/signals")
async def signal_record(strategy: str | None = None):
    if strategy and strategy not in signals.RULES:
        raise HTTPException(422, "Unknown rule.")
    return await signals.record(strategy)


@r.post("/signals/refresh", status_code=202)
async def signal_refresh():
    if not signals.state["running"]:
        jobs.spawn(signals.refresh())
        await asyncio.sleep(0)
    return signals.state


@r.get("/track-record")
async def track_record(scenario: str | None = Query(None, max_length=80)):
    return await track.record(scenario)


# ---- AI research ------------------------------------------------------------------------------------
class Ask(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    depth: Literal["quick", "detailed", "deep"] = "quick"
    session_id: int | None = None


def _plain(content: dict) -> str:
    return content.get("text") or "\n".join(f"{s['heading']}: {s['body']}" for s in content.get("sections", []))


@r.post("/research")
async def ask(b: Ask):
    """Server-sent events: plan, agent progress, then the finished answer."""
    with Session() as s:
        cs = s.get(ChatSession, b.session_id) if b.session_id else None
        if not cs:
            cs = ChatSession(title=b.question[:120], context={"symbols": []})
            s.add(cs)
            s.commit()
        sid, prior = cs.id, list((cs.context or {}).get("symbols", []))
        hist = [{"role": m.role, "text": _plain(m.content)} for m in s.query(ChatMessage).filter_by(session_id=sid).order_by(ChatMessage.id)]
        s.add(ChatMessage(session_id=sid, role="user", content={"text": b.question, "depth": b.depth}))
        s.commit()
    q: asyncio.Queue = asyncio.Queue()

    async def work():
        try:
            out = await research(b.question, b.depth, history=hist, prior=prior, emit=q.put)
            with Session() as s:
                m = ChatMessage(session_id=sid, role="assistant", content=out)
                s.add(m)
                if c := s.get(ChatSession, sid):
                    c.context = {"symbols": out["symbols"] or prior}
                    c.updated_at = now()
                s.commit()
            await q.put({"type": "answer", "session_id": sid, "answer": out})
        except SourceError as e:
            await q.put({"type": "error", "error": e.reason, "fix": e.fix})
        except Exception:
            jobs.log.exception("research failed")
            await q.put({"type": "error", "error": "The research stopped because of an unexpected error.", "fix": "Try again. The server log has details."})
        await q.put(None)

    async def stream():
        jobs.spawn(work())   # keeps going, and is saved, even if the browser disconnects
        yield f"data: {json.dumps({'type': 'session', 'session_id': sid})}\n\n"
        while True:
            try:
                ev = await asyncio.wait_for(q.get(), 15)
            except TimeoutError:
                yield ": still working\n\n"
                continue
            if ev is None:
                return
            yield f"data: {json.dumps(ev, default=str)}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@r.get("/sessions")
def sessions():
    with Session() as s:
        return [{"id": c.id, "title": c.title, "updated_at": aware(c.updated_at)} for c in s.query(ChatSession).order_by(ChatSession.updated_at.desc()).limit(60)]


@r.get("/sessions/{i}")
def session(i: int):
    with Session() as s:
        c = s.get(ChatSession, i)
        if not c:
            raise HTTPException(404, "That conversation no longer exists.")
        return {"id": c.id, "title": c.title, "messages": [{"role": m.role, "content": m.content} for m in s.query(ChatMessage).filter_by(session_id=i).order_by(ChatMessage.id)]}


@r.delete("/sessions/{i}")
def session_del(i: int):
    with Session() as s:
        s.execute(delete(ChatMessage).where(ChatMessage.session_id == i))
        s.commit()
    return _delete(ChatSession, i)


# ---- reports ----------------------------------------------------------------------------------------
class ReportIn(BaseModel):
    symbol: str
    depth: Literal["detailed", "deep"] = "detailed"


@r.post("/reports", status_code=202)
async def report_new(b: ReportIn):
    c = await company.resolve(sym(b.symbol))
    with Session() as s:
        o = Report(symbol=c["ticker"], title=f"{c['name']} ({c['ticker']})", depth=b.depth)
        s.add(o)
        s.commit()
        rid = o.id
    jobs.spawn(jobs.write_report(rid))
    return {"id": rid}


def _rep(o: Report, full=False) -> dict:
    d = {"id": o.id, "symbol": o.symbol, "title": o.title, "depth": o.depth, "status": o.status, "progress": o.progress, "error": o.error, "created_at": aware(o.created_at)}
    return d | ({"content": o.content} if full else {})


@r.get("/reports")
def reports():
    with Session() as s:
        return [_rep(o) for o in s.query(Report).order_by(Report.id.desc()).limit(100)]


@r.get("/reports/{i}")
def report(i: int):
    with Session() as s:
        o = s.get(Report, i)
        if not o:
            raise HTTPException(404, "That report no longer exists.")
        return _rep(o, True)


@r.get("/reports/{i}/pdf")
async def report_pdf(i: int):
    with Session() as s:
        o = s.get(Report, i)
        if not o or o.status != "ready":
            raise HTTPException(404, "This report isn't ready to export.")
        content, name = o.content, f"ATLAS_{o.symbol}_{o.created_at:%Y-%m-%d}.pdf"
    data = await asyncio.to_thread(pdf.render, content)
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@r.delete("/reports/{i}")
def report_del(i: int):
    return _delete(Report, i)


