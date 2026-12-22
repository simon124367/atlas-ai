"""Economic indicators, release calendar, and plain-language explanations of how each one matters."""
import re
from datetime import date, datetime, timedelta
from ..http import SourceError, gather, now, ok
from ..models import DataPoint, Point, Series
from ..providers import macro, market
from ..registry import PROVIDERS
from .reconcile import reconcile

E = dict  # readability of the table below
# transform: level | yoy | change | annualized (already) ; fred id ; decimals
INDICATORS: dict[str, dict] = {
    "cpi": E(label="Consumer price inflation (CPI)", fred="CPIAUCSL", t="yoy", unit="pct", group="Inflation", origin="U.S. Bureau of Labor Statistics", freq="monthly",
             what="How much more a typical basket of goods and services costs than a year ago."),
    "core_cpi": E(label="Core CPI", fred="CPILFESL", t="yoy", unit="pct", group="Inflation", origin="U.S. Bureau of Labor Statistics", freq="monthly",
                  what="Consumer inflation without food and energy, which swing around the most."),
    "pce": E(label="PCE inflation", fred="PCEPI", t="yoy", unit="pct", group="Inflation", origin="U.S. Bureau of Economic Analysis", freq="monthly",
             what="A broader inflation measure. The Federal Reserve sets its 2% goal in terms of this one."),
    "core_pce": E(label="Core PCE", fred="PCEPILFE", t="yoy", unit="pct", group="Inflation", origin="U.S. Bureau of Economic Analysis", freq="monthly",
                  what="PCE inflation without food and energy. Fed officials watch it for the underlying trend."),
    "unemployment": E(label="Unemployment rate", fred="UNRATE", t="level", unit="pct", group="Jobs", origin="U.S. Bureau of Labor Statistics", freq="monthly",
                      what="The share of people in the labor force who want a job and don't have one."),
    "payrolls": E(label="Payroll change", fred="PAYEMS", t="change", unit="thousand jobs", group="Jobs", origin="U.S. Bureau of Labor Statistics", freq="monthly",
                  what="Jobs added or lost in the month, from a survey of employers. Often revised."),
    "fed_upper": E(label="Fed funds target, upper bound", fred="DFEDTARU", t="level", unit="pct", group="Interest rates", origin="Federal Reserve", freq="daily",
                   what="The top of the range the Federal Reserve sets for overnight lending between banks."),
    "fed_funds": E(label="Effective fed funds rate", fred="DFF", t="level", unit="pct", group="Interest rates", origin="Federal Reserve", freq="daily",
                   what="The rate banks actually charge each other overnight."),
    "y2": E(label="2-year Treasury yield", fred="DGS2", t="level", unit="pct", group="Interest rates", origin="Federal Reserve H.15", freq="daily",
            what="Moves mostly with expectations for Fed policy."),
    "y10": E(label="10-year Treasury yield", fred="DGS10", t="level", unit="pct", group="Interest rates", origin="Federal Reserve H.15", freq="daily",
             what="A benchmark for mortgages and for how investors value future profits."),
    "y30": E(label="30-year Treasury yield", fred="DGS30", t="level", unit="pct", group="Interest rates", origin="Federal Reserve H.15", freq="daily",
             what="The government's longest regular borrowing cost."),
    "curve": E(label="10-year minus 2-year yield", fred="T10Y2Y", t="level", unit="pct points", group="Interest rates", origin="Federal Reserve Bank of St. Louis", freq="daily",
               what="When this is negative, short-term rates exceed long-term ones. That has often come before recessions, with long and uneven gaps."),
    "gdp": E(label="Real GDP growth, annual rate", fred="A191RL1Q225SBEA", t="level", unit="pct", group="Growth", origin="U.S. Bureau of Economic Analysis", freq="quarterly",
             what="Growth in the economy's total output after inflation, compared with the previous quarter."),
    "sentiment": E(label="Consumer sentiment", fred="UMCSENT", t="level", unit="index", group="Consumers", origin="University of Michigan", freq="monthly",
                   what="How households feel about their finances and the economy. Published on FRED one month late at the university's request."),
    "retail": E(label="Retail sales", fred="RSAFS", t="yoy", unit="pct", group="Consumers", origin="U.S. Census Bureau", freq="monthly",
                what="Spending at shops, restaurants and online, compared with a year ago and not adjusted for inflation."),
    "manufacturing": E(label="Manufacturing output", fred="IPMAN", t="yoy", unit="pct", group="Growth", origin="Federal Reserve G.17", freq="monthly",
                       what="Change in factory production from a year ago. The ISM survey is widely quoted too, but needs a license."),
    "housing": E(label="Housing starts", fred="HOUST", t="level", unit="thousand homes, annual rate", group="Housing", origin="U.S. Census Bureau", freq="monthly",
                 what="New homes on which construction began."),
    "home_prices": E(label="Home prices", fred="CSUSHPISA", t="yoy", unit="pct", group="Housing", origin="S&P Cotality Case-Shiller", freq="monthly",
                     what="Change in national home prices from a year ago. Arrives about two months late."),
    "mortgage": E(label="30-year mortgage rate", fred="MORTGAGE30US", t="level", unit="pct", group="Housing", origin="Freddie Mac", freq="weekly",
                  what="The average rate on a new 30-year fixed mortgage."),
    "debt": E(label="Federal debt", fred=None, t="level", unit="USD", group="Government", origin="U.S. Treasury", freq="daily",
              what="Everything the U.S. government owes, including to its own trust funds."),
}

EFFECTS = {
    "Inflation": {"Borrowing costs": "High inflation tends to keep the Fed from cutting rates, which holds up borrowing costs.",
                  "Consumer spending": "When prices rise faster than pay, households can buy less with the same income.",
                  "Corporate earnings": "Companies that can raise prices protect their margins. Those that can't absorb higher costs.",
                  "Business investment": "Unpredictable prices make long projects harder to plan.",
                  "Market sectors": "Energy and other commodity producers have often held up better in inflationary periods. Long-duration growth shares have often been more sensitive.",
                  "Volatility": "Surprises against expectations tend to move bonds and shares more than the level itself."},
    "Jobs": {"Borrowing costs": "A weakening job market can bring rate cuts closer. A very tight one can delay them.",
             "Consumer spending": "Wages are most households' main income, so employment feeds straight into spending.",
             "Corporate earnings": "Strong hiring supports sales but can raise wage costs.",
             "Business investment": "Labor shortages can push companies toward automation.",
             "Market sectors": "Retail, travel and housing depend most on employment.",
             "Volatility": "The monthly jobs report is one of the most market-moving scheduled releases."},
    "Interest rates": {"Borrowing costs": "Policy rates feed quickly into credit cards and business loans. Mortgages follow longer-term yields more closely.",
                       "Consumer spending": "Higher rates make big purchases on credit dearer and reward saving.",
                       "Corporate earnings": "Companies refinancing debt pay more when rates are high.",
                       "Business investment": "Projects need a higher return to be worth financing.",
                       "Market sectors": "Banks can earn more on loans, while real estate and utilities, which borrow heavily, tend to feel pressure.",
                       "Volatility": "Unexpected changes in the rate path tend to reprice most assets at once."},
    "Growth": {"Borrowing costs": "Strong growth can keep rates higher. Contraction usually brings pressure to cut.",
               "Consumer spending": "Spending is the largest part of GDP, so the two move together.",
               "Corporate earnings": "Total sales across companies tend to follow growth over time.",
               "Business investment": "Firms expand when they expect demand to last.",
               "Market sectors": "Industrials and materials follow the cycle closely. Consumer staples and healthcare do less.",
               "Volatility": "Markets look ahead, so shares often move before growth data does."},
    "Consumers": {"Borrowing costs": "Strong demand can add to inflation, which matters for rates.",
                  "Consumer spending": "Retail sales measure it directly. Sentiment is a weaker guide to what people go on to do.",
                  "Corporate earnings": "Retailers, travel firms and card issuers see the effect first.",
                  "Business investment": "Steady demand gives companies a reason to add capacity.",
                  "Market sectors": "Consumer discretionary companies are the most exposed.",
                  "Volatility": "Individual reports are noisy and often revised."},
    "Housing": {"Borrowing costs": "Housing responds to mortgage rates more than almost any other part of the economy.",
                "Consumer spending": "Home purchases bring spending on furniture, appliances and renovation.",
                "Corporate earnings": "Builders, lenders and home-improvement chains are directly exposed.",
                "Business investment": "Residential construction is itself a component of investment.",
                "Market sectors": "Homebuilders, banks and building-materials firms are most affected.",
                "Volatility": "Housing data usually moves the wider market less than inflation or jobs."},
    "Government": {"Borrowing costs": "Heavy borrowing adds to the supply of Treasuries, which can push up yields if demand doesn't keep pace.",
                   "Consumer spending": "Spending and tax changes behind the debt affect household income.",
                   "Corporate earnings": "Government contracts and subsidies matter for defense, healthcare and infrastructure.",
                   "Business investment": "Economists disagree about how much public borrowing crowds out private investment.",
                   "Market sectors": "Rate-sensitive sectors feel any rise in long-term yields.",
                   "Volatility": "Debt-ceiling deadlines and weak auctions have caused short bursts of volatility."}}
CAVEAT = "These are tendencies seen in the past, not rules. Markets often react to the gap between the data and what was expected, and several forces act at once."


def transform(obs: list[tuple[str, float]], t: str) -> list[tuple[str, float]]:
    if t == "level":
        return obs
    if t == "change":
        return [(b[0], b[1] - a[1]) for a, b in zip(obs, obs[1:])]
    by = dict(obs)
    out = []
    for d, v in obs:
        y = f"{int(d[:4]) - 1}{d[4:]}"
        if y in by and by[y]:
            out.append((d, (v / by[y] - 1) * 100))
    return out


def period_label(d: str, freq: str) -> str:
    x = date.fromisoformat(d)
    return {"monthly": x.strftime("%B %Y"), "quarterly": f"Q{(x.month - 1) // 3 + 1} {x.year}", "weekly": f"Week ending {x:%b} {x.day}, {x.year}"}.get(freq, f"{x:%b} {x.day}, {x.year}")


async def indicator(iid: str, years: int = 12) -> tuple[DataPoint, DataPoint | None, Series]:
    """(latest, previous, series)."""
    i = INDICATORS[iid]
    if iid == "debt":
        obs, f = await macro.debt()
        pid, url = "fiscaldata", "https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/debt-to-the-penny"
    else:
        start = date(now().year - years - 1, 1, 1).isoformat()
        obs, f = await macro.fred_series(i["fred"], start, ttl=3600 if i["freq"] == "daily" else 3 * 3600)
        pid, url = "fred", macro.fred_url(i["fred"])
    vals = transform(obs, i["t"])
    if not vals:
        raise SourceError(pid, f"Not enough history to calculate {i['label'].lower()}.")
    src = PROVIDERS[pid].name

    def dp(o):
        return DataPoint(metric=iid, label=i["label"], value=round(o[1], 4), unit=i["unit"], provider=pid, source=src, source_url=url, retrieved_at=f.retrieved_at,
                         period=period_label(o[0], i["freq"]), as_of=o[0], basis="calculated" if i["t"] != "level" else "actual",
                         freshness="stale" if f.stale else "periodic", currency="USD" if i["unit"] == "USD" else None,
                         note=f"Data from {i['origin']}." + (" Percentage change from a year earlier, calculated from the published index." if i["t"] == "yoy" else " Difference from the previous month, calculated from published totals." if i["t"] == "change" else "") + (f" {f.stale_reason}" if f.stale else ""))
    ser = Series(id=iid, label=i["label"], unit=i["unit"], points=[Point(t=d, v=round(v, 4)) for d, v in vals], provider=pid, source=src, source_url=url,
                 retrieved_at=f.retrieved_at, freshness="stale" if f.stale else "periodic")
    return dp(vals[-1]), dp(vals[-2]) if len(vals) > 1 else None, ser


async def cross_checks() -> dict[str, DataPoint]:
    """The same figures direct from the agencies that produce them."""
    out: dict[str, DataPoint] = {}
    curve, bls = await gather(macro.treasury_curve(), macro.bls_latest(["CUSR0000SA0", "LNS14000000"]))
    if ok(curve):
        rows, f = curve
        for iid, k in (("y2", "2Y"), ("y10", "10Y"), ("y30", "30Y")):
            if v := rows[-1]["yields"].get(k):
                out[iid] = DataPoint(metric=iid, label=INDICATORS[iid]["label"], value=v, unit="pct", provider="treasury", source="U.S. Treasury", as_of=rows[-1]["date"],
                                     period=period_label(rows[-1]["date"], "daily"), retrieved_at=f.retrieved_at, freshness="stale" if f.stale else "eod",
                                     source_url="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve")
    if ok(bls):
        d, f = bls
        def rows(sid):
            return sorted((f"{x['year']}-{x['period'][1:]}-01", float(x["value"])) for x in d.get(sid, []) if x["period"].startswith("M") and re.fullmatch(r"-?[\d.]+", x["value"]))
        for iid, sid, t in (("cpi", "CUSR0000SA0", "yoy"), ("unemployment", "LNS14000000", "level")):
            if v := transform(rows(sid), t):
                out[iid] = DataPoint(metric=iid, label=INDICATORS[iid]["label"], value=round(v[-1][1], 4), unit="pct", provider="bls", source=PROVIDERS["bls"].name, as_of=v[-1][0],
                                     period=period_label(v[-1][0], "monthly"), retrieved_at=f.retrieved_at, freshness="stale" if f.stale else "periodic",
                                     basis="calculated" if t == "yoy" else "actual", source_url=f"https://data.bls.gov/timeseries/{sid}")
    return out


async def dashboard() -> dict:
    ids = list(INDICATORS)
    res = await gather(cross_checks(), *[indicator(i) for i in ids])
    checks = res[0] if ok(res[0]) else {}
    out = []
    for iid, r in zip(ids, res[1:]):
        i = INDICATORS[iid]
        row = {"id": iid, "label": i["label"], "group": i["group"], "what": i["what"], "origin": i["origin"], "unit": i["unit"], "freq": i["freq"]}
        if ok(r):
            latest, prev, ser = r
            if iid in checks:
                latest = reconcile([latest, checks[iid]], tolerance_pct=2 if iid == "cpi" else 0.5)
            row |= {"latest": latest, "previous": prev, "spark": [p.v for p in ser.points[-(60 if i["freq"] == "daily" else 24):]]}
        elif iid in checks:
            row |= {"latest": checks[iid], "previous": None, "spark": []}
        else:
            row |= {"error": r.reason, "fix": r.fix}
        out.append(row)
    return {"indicators": out, "effects": EFFECTS, "caveat": CAVEAT}


# ---- calendar ---------------------------------------------------------------------------------------
# The Fed publishes meeting dates as a web page, not a feed. Checked against federalreserve.gov on 2026-12-21,
# including the revised 2027 schedule announced on 2026-11-12. Update this list when the Fed changes it.
FOMC_CHECKED = "2026-12-21"
FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FOMC = [("2026-12-08", "2026-12-09", True), ("2027-01-26", "2027-01-27", True), ("2027-03-16", "2027-03-17", True), ("2027-04-27", "2027-04-28", True),
        ("2027-06-08", "2027-06-09", True), ("2027-07-27", "2027-07-28", True), ("2027-09-14", "2027-09-15", True), ("2027-10-26", "2027-10-27", False),
        ("2027-11-16", "2027-11-17", True), ("2028-01-25", "2028-01-26", True)]
_BLS_WANT = {"consumer price index": "cpi", "employment situation": "jobs", "producer price index": "ppi", "job openings": "jolts"}


def _event(kind, title, day, tm, source, url, retrieved, note=None, importance=2, symbol=None) -> dict:
    n = now().astimezone(macro.ET)
    at = datetime.combine(date.fromisoformat(day), datetime.strptime(tm or "23:59", "%H:%M").time(), macro.ET)
    return {"kind": kind, "title": title, "date": day, "time": tm, "timezone": "ET" if tm else None, "source": source, "url": url, "symbol": symbol,
            "retrieved_at": retrieved.isoformat() if hasattr(retrieved, "isoformat") else retrieved, "occurred": at < n, "note": note, "importance": importance}


async def calendar(back: int = 7, ahead: int = 60, symbols: list[str] | None = None) -> dict:
    today = now().astimezone(macro.ET).date()
    a, b = today - timedelta(days=back), today + timedelta(days=ahead)
    ev, errs = [], []
    if today > date.fromisoformat(FOMC[-1][1]):
        errs.append({"source": "Federal Reserve", "reason": "The built-in meeting schedule has run out. Check federalreserve.gov."})
    for s, e, decision in FOMC:
        if a.isoformat() <= e <= b.isoformat():
            ev.append(_event("fomc", "Fed interest rate decision" if decision else "Fed strategy meeting, no rate decision planned", e, "14:00" if decision else None, "Federal Reserve", FOMC_URL, FOMC_CHECKED,
                             f"Meeting runs {s} to {e}. Dates are tentative until the Fed confirms them. Schedule last checked {FOMC_CHECKED}.", 3))
    jobs = {}
    if PROVIDERS["fred"].key:
        for rid in macro.RELEASES:
            jobs[("fred", rid)] = macro.fred_release_dates(rid, a, b)
    else:
        jobs[("bls", 0)] = macro.ics("bls", "https://www.bls.gov/schedule/news_release/bls.ics")
        jobs[("bea", 0)] = macro.ics("bea", "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics")
    jobs[("auction", 0)] = macro.auctions()
    if PROVIDERS["finnhub"].configured:
        jobs[("earn", 0)] = market.earnings_calendar(a, min(b, today + timedelta(days=21)))
    for (k, rid), r in zip(jobs, await gather(*jobs.values())):
        if not ok(r):
            errs.append({"source": PROVIDERS[r.provider].name if r.provider in PROVIDERS else k, "reason": r.reason, "fix": r.fix})
        elif k == "fred":
            t, kind, tm = macro.RELEASES[rid]
            ev += [_event(kind, t, d, tm, "FRED release calendar", f"https://fred.stlouisfed.org/releases/calendar?rid={rid}", r[1].retrieved_at, "Usual release time.", 3 if kind in ("cpi", "jobs") else 2) for d in r[0]]
        elif k in ("bls", "bea"):
            for x in r[0]:
                t = x["title"].lower()
                kind = next((v for q, v in _BLS_WANT.items() if t.startswith(q)), None) if k == "bls" else "pce" if "personal income" in t else "gdp" if re.match(r"(gdp|gross domestic product)(?!.*(state|county))", t) else None
                if kind and a.isoformat() <= x["date"] <= b.isoformat():
                    ev.append(_event(kind, x["title"], x["date"], x["time"], PROVIDERS[k].name, "https://www.bls.gov/schedule/" if k == "bls" else "https://www.bea.gov/news/schedule", r[1].retrieved_at, None, 3 if kind in ("cpi", "jobs") else 2))
        elif k == "auction":
            for x in r[0]:
                d = x.get("auction_date")
                if d and a.isoformat() <= d <= b.isoformat():
                    ev.append(_event("auction", f"{x.get('security_term', '')} Treasury {str(x.get('security_type', 'security')).lower()} auction".strip(), d, None, "U.S. Treasury Fiscal Data",
                                     "https://fiscaldata.treasury.gov/datasets/upcoming-auctions/", r[1].retrieved_at, None, 1))
        elif k == "earn":
            want = set(symbols or [])
            rows = [x for x in r[0] if x["symbol"] in want or (x["revenue_estimate"] or 0) >= 5e9]
            for x in rows:
                ev.append(_event("earnings", f"{x['symbol']} earnings", x["date"], None, PROVIDERS[r[2]].name, "https://finnhub.io/docs/api/earnings-calendar", r[1].retrieved_at,
                                 {"bmo": "Before the market opens.", "amc": "After the market closes."}.get(x["hour"] or "", None), 3 if x["symbol"] in want else 2, x["symbol"]))
    seen, uniq = set(), []
    for e in sorted(ev, key=lambda e: (e["date"], e["time"] or "99", -e["importance"])):
        if (k := (e["title"], e["date"])) not in seen:
            seen.add(k); uniq.append(e)
    return {"events": uniq, "errors": errs, "from": a.isoformat(), "to": b.isoformat(), "timezone": "Eastern Time"}
