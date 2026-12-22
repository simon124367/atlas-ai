"""Try every source for real and print what works:  python -m app.livecheck"""
import asyncio
import sys
from datetime import timedelta
from . import http, llm
from .db import init_db, now
from .http import SourceError
from .providers import macro, market, news, sec
from .registry import PROVIDERS
from .services import company, etf


async def main() -> int:
    init_db()
    y = now().date() - timedelta(days=5)

    async def fin():
        fu = await company.fundamentals(320193)
        s = fu.summary()
        return f"Apple revenue {company.money(s['revenue'].value)}, {s['revenue'].period}"

    async def segs():
        b = await company.business("AAPL")
        return f"{len(b['segments'])} revenue breakdowns, {len(b['risks'])} risk headings"

    async def rel():
        e = await company.earnings("AAPL")
        return f"release filed {e['release']['filed']}" if e["release"] else "no release found"

    async def feed(u):
        return f"{len(await news.rss(*u))} items"

    async def last(c, i=-1):
        rows, _ = await c
        return str(rows[i])[:90]
    T = [("sec", "Company financials", fin), ("sec", "Annual report text and segments", segs), ("sec", "Earnings release", rel), ("sec", "Fund holdings (VOO)", lambda: _f(etf.portfolio("VOO"), lambda p: f"{p['count']} holdings on {p['as_of']}")),
         ("sec", "Screener frames", lambda: _f(sec.frame("NetIncomeLoss", "USD", f"CY{now().year - 2}"), lambda f: f"{len(f.data['data'])} companies")),
         ("fred", "S&P 500 close", lambda: last(macro.fred_series("SP500"))), ("treasury", "Yield curve", lambda: last(macro.treasury_curve())), ("fiscaldata", "Federal debt", lambda: last(macro.debt())), ("fiscaldata", "Upcoming auctions", lambda: _f(macro.auctions(), lambda r: f"{len(r[0])} auctions")),
         ("bls", "CPI", lambda: _f(macro.bls_latest(["CUSR0000SA0"]), lambda r: str(r[0]["CUSR0000SA0"][0])[:80])), ("bls", "Release calendar", lambda: _f(macro.ics("bls", "https://www.bls.gov/schedule/news_release/bls.ics"), lambda r: f"{len(r[0])} events")),
         ("bea", "Release calendar", lambda: _f(macro.ics("bea", "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"), lambda r: f"{len(r[0])} events")),
         ("frankfurter", "Exchange rates", lambda: _f(macro.fx(), lambda r: f"{len(r[0])} days")), ("coingecko", "Crypto prices", lambda: _f(market.crypto_markets(), lambda r: f"Bitcoin {r[0][0]['current_price']}")),
         ("finnhub", "Quote", lambda: _f(market.fh_quote("AAPL"), lambda r: str(r[0]["price"]))), ("finnhub", "Earnings calendar", lambda: _f(market.earnings_calendar(y, y + timedelta(days=20)), lambda r: f"{len(r[0])} dates")),
         ("massive", "Daily prices", lambda: _f(market.massive_daily("AAPL"), lambda r: f"{len(r[0])} days")), ("massive", "Whole market", lambda: _f(market.massive_grouped(y - timedelta(days=max(0, y.weekday() - 4))), lambda r: f"{len(r[0])} stocks")),
         ("fmp", "Quote", lambda: _f(market.fmp_quote("AAPL"), lambda r: str(r[0]["price"]))), ("alphavantage", "Gold", lambda: last(market.av_metal("GOLD"))), ("alphavantage", "Fund profile", lambda: _f(market.av("ETF_PROFILE", symbol="QQQ"), lambda f: f"expense ratio {f.data.get('net_expense_ratio')}")),
         ("reddit", "Search", lambda: _f(news.reddit("AAPL", "Apple"), lambda r: f"{len(r[0])} posts"))] + [("rss", f"{u[0]} ({u[1].split('/')[2]})", (lambda u=u: feed(u))) for u in news.FEEDS]
    bad = 0
    for pid, what, fn in T:
        name = PROVIDERS[pid].name
        if not PROVIDERS[pid].configured:
            print(f"  skip   {name}: {what}. Not set up ({PROVIDERS[pid].env})")
            continue
        try:
            print(f"  ok     {name}: {what}. {await fn()}")
        except SourceError as e:
            bad += 1
            print(f"  FAIL   {name}: {what}. {e.reason}")
        except Exception as e:
            bad += 1
            print(f"  FAIL   {name}: {what}. The response had an unexpected shape ({type(e).__name__}: {e})")
    if llm.available():
        try:
            from .agents.orchestrator import Plan
            await llm.structured("Plan research.", "Research NVIDIA", Plan, max_tokens=1500, fast=True)
            await llm.structured("Plan research.", "Research NVIDIA", Plan, max_tokens=4000, effort="low")
            print("  ok     Claude API: both models answered")
        except llm.LLMError as e:
            bad += 1
            print(f"  FAIL   Claude API: {e}")
    else:
        print("  skip   Claude API: Not set up (ANTHROPIC_API_KEY)")
    await http.close()
    print(f"\n{bad} problem(s)." if bad else "\nEverything that is set up is working.")
    return 1 if bad else 0


async def _f(c, fmt):
    return fmt(await c)

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
