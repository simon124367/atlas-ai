"""An imitation of the outside world for tests. Every company and number here is invented.

Responses copy the documented shapes of the real services, so parsing, reconciliation and failure handling can be
tested without a network. The product itself never imports this file.
"""
import json
import math
import random
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote
import httpx

TODAY = datetime.now(timezone.utc).date()
Y = TODAY.year if TODAY.month > 3 else TODAY.year - 1   # last fiscal year end is Dec 31, Y-1
COS = {  # cik: (ticker, name, exchange, sic, sic description, base revenue, growth, net margin, shares, price)
    900001: ("TLSC", "TESTLINE SEMICONDUCTOR CORP", "Nasdaq", "3674", "Semiconductors & Related Devices", 40e9, .38, .31, 2.4e9, 184.2),
    900002: ("MKWL", "MOCKWELL DEVICES INC", "Nasdaq", "3674", "Semiconductors & Related Devices", 22e9, .11, .09, 1.6e9, 96.4),
    900003: ("SMPL", "SAMPLETON FOODS CO", "NYSE", "2000", "Food & Kindred Products", 31e9, .02, .12, 1.1e9, 58.3),
    900004: ("LOSS", "REDINK MOTORS INC", "NYSE", "3711", "Motor Vehicles & Passenger Car Bodies", 5e9, .25, -.4, .9e9, 14.1),
    900005: ("FIXB", "FIXTURE BANCORP", "NYSE", "6021", "National Commercial Banks", 18e9, .06, .24, .7e9, 77.0),
}
BY_T = {v[0]: k for k, v in COS.items()}
FUNDS = {"FNDX": (900101, "S000900101", "Fixture 500 Index Fund"), "FNDQ": (900102, "S000900102", "Fixture Growth 100 Fund")}
PRICE = {v[0]: v[9] for v in COS.values()} | {"FNDX": 612.4, "FNDQ": 540.1, "IWM": 241.7, "SPY": 640.0} | {s: 50 + i * 9 for i, s in enumerate("XLK XLF XLV XLE XLI XLY XLP XLU XLB XLRE XLC".split())}
down: set[str] = set()          # hosts that time out
status: dict[str, int] = {}     # host -> forced HTTP status
calls: list[str] = []
tweak: dict = {}                # e.g. {"fmp_price": 1.05}


def walk(seed: str, end: float, n: int, vol=.013, drift=.0006) -> list[float]:
    r = random.Random(seed)
    out = [end]
    for _ in range(n - 1):
        out.append(out[-1] / (1 + r.gauss(drift, vol)))
    return out[::-1]


def bdays(n: int, end=None) -> list[date]:
    d, out = end or TODAY - timedelta(days=1), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def accn(cik, y, q):
    return f"{cik:010d}-{y % 100:02d}-{q:06d}"


def facts(cik: int) -> dict:
    """Quarterlies with year-to-date cash flow, no separate Q4, one restatement, one 4-for-1 split."""
    t, name, _, _, _, base, g, nm, sh, _ = COS[cik]
    F: dict[str, dict[str, list]] = {}

    def add(tag, unit, s, e, v, y, q, form, filed):
        row = {"end": e, "val": v, "accn": accn(cik, y, q), "fy": y, "fp": "FY" if q == 4 else f"Q{q}", "form": form, "filed": filed}
        F.setdefault(tag, {}).setdefault(unit, []).append(row | ({"start": s} if s else {}))
    ends = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
    starts = {1: "01-01", 2: "04-01", 3: "07-01", 4: "10-01"}
    filed = {1: "05-02", 2: "08-01", 3: "10-31"}
    for y in range(Y - 6, Y + 1):
        ytd = {"r": 0., "o": 0., "c": 0., "n": 0.}
        for q in (1, 2, 3, 4):
            e = f"{y}-{ends[q]}"
            fl = f"{y}-{filed[q]}" if q < 4 else f"{y + 1}-02-20"
            if fl > TODAY.isoformat():
                break
            yr = base * (1 + g) ** (y - (Y - 1))
            rev = round(yr * (.22 + .02 * q))
            ni = round(rev * nm)
            ocf, cap = round(rev * (nm + .08)), round(rev * .05)
            shares = sh if y >= Y - 2 else sh / 4 if t == "TLSC" else sh
            for k, v in (("r", rev), ("n", ni), ("o", ocf), ("c", cap)):
                ytd[k] += v
            form, s = ("10-K" if q == 4 else "10-Q"), f"{y}-{starts[q]}"
            tags = "RevenueFromContractWithCustomerExcludingAssessedTax" if t != "SMPL" else "Revenues"
            for tag, k, v in ((tags, "r", rev), ("NetIncomeLoss", "n", ni), ("CostOfRevenue", "r", rev * .45), ("OperatingIncomeLoss", "n", ni * 1.2 if ni > 0 else ni)):
                m = {"CostOfRevenue": .45, "OperatingIncomeLoss": 1.2 if ni > 0 else 1}.get(tag, 1)
                if q < 4:
                    add(tag, "USD", s, e, round(v), y, q, form, fl)
                if q > 1:
                    add(tag, "USD", f"{y}-01-01", e, round(ytd[k] * m), y, q, form, fl)
            for tag, k in (("NetCashProvidedByUsedInOperatingActivities", "o"), ("PaymentsToAcquirePropertyPlantAndEquipment", "c")):
                add(tag, "USD", f"{y}-01-01", e, round(ytd[k]), y, q, form, fl)
            if q < 4:
                add("EarningsPerShareDiluted", "USD/shares", s, e, round(ni / shares, 2), y, q, form, fl)
                add("WeightedAverageNumberOfDilutedSharesOutstanding", "shares", s, e, shares, y, q, form, fl)
            else:
                add("EarningsPerShareDiluted", "USD/shares", f"{y}-01-01", e, round(ytd["n"] / shares, 2), y, q, form, fl)
                add("WeightedAverageNumberOfDilutedSharesOutstanding", "shares", f"{y}-01-01", e, shares, y, q, form, fl)
            eq = yr * .8
            for tag, v in (("StockholdersEquity", eq), ("Assets", eq * 1.7), ("Liabilities", eq * .7), ("CashAndCashEquivalentsAtCarryingValue", yr * .2), ("LongTermDebtNoncurrent", yr * .15), ("LongTermDebtCurrent", yr * .02)):
                add(tag, "USD", None, e, round(v), y, q, form, fl)
            if t == "SMPL":
                add("PaymentsOfDividendsCommonStock", "USD", f"{y}-01-01", e, round(ytd["n"] * .5), y, q, form, fl)
    if t == "MKWL":   # restate one annual revenue figure a year later
        L = F["RevenueFromContractWithCustomerExcludingAssessedTax"]["USD"]
        old = next(x for x in L if x["start"] == f"{Y - 2}-01-01" and x["end"] == f"{Y - 2}-12-31")
        L.append(old | {"val": round(old["val"] * .97), "filed": f"{Y}-02-20", "accn": accn(cik, Y - 1, 4)})
    return {"cik": cik, "entityName": name, "facts": {"dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"end": f"{Y}-10-20" if TODAY >= date(Y, 11, 1) else f"{Y}-02-10", "val": sh, "accn": accn(cik, Y, 3), "filed": f"{Y}-10-31" if TODAY >= date(Y, 11, 1) else f"{Y}-02-20", "form": "10-Q"}]}}},
                                                       "us-gaap": {k: {"label": k, "units": u} for k, u in F.items()}}}


def tenk(cik: int) -> str:
    t, name, _, _, _, base, g, *_ = COS[cik]
    y = Y - 1
    seg = [("DataCenterMember", .7, .52), ("ConsumerDevicesMember", .3, .08)]
    geo = [("country:US", .55, .3), ("country:TW", .25, .5), ("t:EuropeAndOtherMember", .2, .2)]
    ctx, val = "", ""
    n = 0
    for ax, rows in (("us-gaap:StatementBusinessSegmentsAxis", seg), ("srt:StatementGeographicalAxis", geo)):
        for m, share, gr in rows:
            for yy, amt in ((y, base * share), (y - 1, base * share / (1 + gr))):
                n += 1
                extra = '<xbrldi:explicitMember dimension="srt:ConsolidationItemsAxis">us-gaap:OperatingSegmentsMember</xbrldi:explicitMember>' if "Segments" in ax else ""
                mm = m if ":" in m else "t:" + m
                ctx += f'<xbrli:context id="c{n}"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="{ax}">{mm}</xbrldi:explicitMember>{extra}</xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>{yy}-01-01</xbrli:startDate><xbrli:endDate>{yy}-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
                val += f'<tr><td>{m}</td><td><ix:nonFraction contextRef="c{n}" name="us-gaap:Revenues" scale="6" unitRef="usd" decimals="-6">{amt / 1e6:,.0f}</ix:nonFraction></td></tr>'
    para = "This is an invented company used for software testing, and this sentence is long enough to look like body text in an annual report filed with the regulator. " * 2
    risks = "".join(f"<p><b>{h}</b></p><p>{para}</p>" for h in ("A small number of customers account for a large part of our revenue and losing one could harm our results.", "Our manufacturing depends on a few suppliers and any interruption may adversely affect our ability to ship products.", "Export controls could limit sales of our products in important markets.", "Demand for our products may fall short of the inventory and capacity we have committed to."))
    return f"""<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body><div style="display:none"><ix:header><ix:resources>{ctx}</ix:resources></ix:header></div>
<p>Table of contents</p><p>Item 1. Business</p><p>Item 1A. Risk Factors</p><p>Item 7. Management's Discussion</p>
<p>Item 1. Business</p><p>{name.title()} designs invented products for testing. It sells accelerators to data centers and chips to makers of consumer devices, mostly through distributors and direct contracts with large customers.</p><p>{para}</p><p>{para}</p>
<p>Item 1A. Risk Factors</p>{risks}<p>Item 1B. Unresolved Staff Comments</p><p>None.</p>
<p>Item 7. Management's Discussion and Analysis</p><p>{para} Inventory provisions rose as we adjusted purchase commitments.</p><table>{val}</table><p>Item 7A. Market risk</p><p>Item 8. Financial Statements</p></body></html>"""


def release(cik: int) -> str:
    n = COS[cik][1].title()
    return f"""<html><body><h1>{n} reports third quarter results</h1><p>Record quarterly revenue increased 38% from a year ago, led by data center products.</p>
<p>Operating expenses increased and gross margin declined 0.8 points because of a $120 million inventory charge.</p>
<p>\u201cDemand from data center customers was strong across every region, and we expanded supply to meet it during the quarter,\u201d said Alex Example, chief executive officer.</p>
<p>Revenue for the fourth quarter is expected to be $14.0 billion, plus or minus 2%.</p>
<p>This release contains forward-looking statements that involve risks and uncertainties and actual results could differ materially from the 2% range.</p></body></html>"""


def submissions(cik: int) -> dict:
    t, name, ex, sic, sd, *_ = COS[cik]
    y = Y
    rows = [("8-K", accn(cik, y, 90), f"{y}-10-30", f"{y}-09-30", "ex-body.htm", "2.02,9.01"), ("10-Q", accn(cik, y, 3), f"{y}-10-31", f"{y}-09-30", "q3.htm", ""), ("8-K", accn(cik, y, 80), f"{y}-09-12", f"{y}-09-10", "other.htm", "5.02"), ("10-K", accn(cik, y - 1, 4), f"{y}-02-20", f"{y - 1}-12-31", "annual.htm", "")]
    c = lambda i: [r[i] for r in rows]
    return {"cik": f"{cik:010d}", "name": name.title(), "tickers": [t], "exchanges": [ex], "sic": sic, "sicDescription": sd, "stateOfIncorporationDescription": "DE", "fiscalYearEnd": "1231", "website": "", "investorWebsite": "",
            "filings": {"recent": {"form": c(0), "accessionNumber": c(1), "filingDate": c(2), "reportDate": c(3), "primaryDocument": c(4), "items": c(5), "acceptanceDateTime": [x + "T20:05:00.000Z" for x in c(2)], "primaryDocDescription": c(0)}}}


def nport(sym: str) -> str:
    cik, sid, name = FUNDS[sym]
    r = random.Random(sym)
    base = [(v[1].title(), "US", 1 + 5 * i) for i, v in enumerate(COS.values())]
    names = base + [(f"Invented Holding {i}", r.choice(["US", "US", "US", "IE", "CA", "NL"]), 2) for i in range(1, 60 if sym == "FNDX" else 25)]
    tot = sum(x[2] for x in names)
    h = "".join(f'<invstOrSec><name>{n}</name><lei>N/A</lei><title>{n}</title><cusip>{abs(hash(n)) % 10 ** 9:09d}</cusip><balance>1</balance><valUSD>{w / tot * 5e11:.2f}</valUSD><pctVal>{w / tot * 100:.6f}</pctVal><assetCat>EC</assetCat><invCountry>{c}</invCountry></invstOrSec>' for n, c, w in names)
    return f"""<?xml version="1.0"?><edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData><genInfo><regName>Fixture Index Funds</regName><seriesName>{name}</seriesName><seriesId>{sid}</seriesId><repPdDate>{Y}-09-30</repPdDate></genInfo><fundInfo><totAssets>501000000000</totAssets><netAssets>500000000000</netAssets></fundInfo><invstOrSecs>{h}</invstOrSecs></formData></edgarSubmission>"""


LEVEL = {"SP500": 6400, "NASDAQCOM": 21000, "DJIA": 45000, "NASDAQ100": 23500, "VIXCLS": 17.4, "DCOILWTICO": 66.2, "DCOILBRENTEU": 69.9, "DGS2": 3.62, "DGS10": 4.11, "DGS30": 4.7, "T10Y2Y": .49, "DFEDTARU": 4.0, "DFF": 3.88, "MORTGAGE30US": 6.3,
         "UNRATE": 4.4, "A191RL1Q225SBEA": 2.1, "UMCSENT": 57.2, "HOUST": 1310}
INDEXED = {"CPIAUCSL": .029, "CPILFESL": .031, "PCEPI": .026, "PCEPILFE": .028, "RSAFS": .038, "IPMAN": .008, "CSUSHPISA": .014}


def fred(sid: str, start: str) -> list[tuple[str, float]]:
    a = date.fromisoformat(start or "2010-01-01")
    if sid in INDEXED or sid in ("PAYEMS", "UNRATE", "UMCSENT", "HOUST"):
        out, d = [], date(a.year, a.month, 1)
        end = (TODAY.replace(day=1) - timedelta(days=20)).replace(day=1)
        i = 0
        while d <= end:
            m = (d.year - 2010) * 12 + d.month
            out.append((d.isoformat(), round(240 * (1 + INDEXED[sid]) ** (m / 12), 3) if sid in INDEXED else 150000 + m * 140 + (m * 37 % 90) if sid == "PAYEMS" else round(LEVEL[sid] * (1 + .03 * math.sin(m / 5)), 1)))
            d = (d.replace(day=28) + timedelta(days=5)).replace(day=1)
            i += 1
        return out
    if sid == "A191RL1Q225SBEA":
        return [(f"{y}-{m:02d}-01", round(2 + math.sin(y * 4 + m), 1)) for y in range(a.year, TODAY.year + 1) for m in (1, 4, 7, 10) if date(y, m, 1) < TODAY - timedelta(days=110)]
    n = max(5, int((TODAY - a).days * 5 / 7) - 3)
    ds = bdays(n)
    small = LEVEL[sid] < 10
    return [(d.isoformat(), round(v, 2)) for d, v in zip(ds, walk(sid, LEVEL[sid], n, .012 if small else .009, 0 if small else .0004))]


def curve(year: int) -> str:
    ds = [d for d in bdays(500) if d.year == year]
    v = {"BC_1MONTH": 3.8, "BC_3MONTH": 3.75, "BC_6MONTH": 3.7, "BC_1YEAR": 3.6, "BC_2YEAR": 3.62, "BC_5YEAR": 3.8, "BC_10YEAR": 4.11, "BC_20YEAR": 4.6, "BC_30YEAR": 4.7}
    e = "".join(f"<entry><content><m:properties><d:NEW_DATE>{d}T00:00:00</d:NEW_DATE>" + "".join(f"<d:{k}>{x + .05 * math.sin(i / 9) - (.05 * math.sin((len(ds) - 1) / 9) if d == ds[-1] else 0):.2f}</d:{k}>" for k, x in v.items()) + "</m:properties></content></entry>" for i, d in enumerate(ds))
    return f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:m="urn:m" xmlns:d="urn:d">{e}</feed>'


def rss(items) -> str:
    n = datetime.now(timezone.utc)
    return "<rss><channel>" + "".join(f"<item><title>{t}</title><link>{u}</link><description>{d}</description><pubDate>{(n - timedelta(hours=h)).strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate></item>" for t, u, d, h in items) + "</channel></rss>"


NEWS = {
    "cnbc.com": [("Testline Semiconductor posts record data center revenue in third quarter", "https://cnbc.example/a1", "Testline Semiconductor (TLSC) reported record quarterly revenue led by data center chips.", 3), ("Oil slips as crude inventories build", "https://cnbc.example/a2", "Crude prices edged lower after a larger inventory build.", 5)],
    "feeds.content.dowjones.io": [("Testline Semiconductor reports record revenue on data center chips", "https://mw.example/b1", "Third quarter revenue at Testline Semiconductor hit a record as data center demand grew.", 4), ("Fixture Bancorp to close 40 bank branches", "https://mw.example/b2", "The lender said the closures will finish next year.", 8)],
    "ft.com": [("Testline Semiconductor record third quarter revenue driven by data center demand", "https://ft.example/c1", "The chip designer posted record revenue for the quarter.", 2)],
    "feeds.bloomberg.com": [("European carmakers weigh new tariff rules", "https://bb.example/d1", "Automakers in Germany are reviewing plans.", 6)],
    "seekingalpha.com": [("Why Redink Motors could struggle for years", "https://sa.example/e1", "The author argues cash burn is too high.", 9)],
    "federalreserve.gov": [("Federal Reserve issues FOMC statement", "https://www.federalreserve.gov/newsevents/x1.htm", "Federal Reserve issues FOMC statement.", 30), ("Minutes of the Federal Open Market Committee", "https://www.federalreserve.gov/newsevents/x2.htm", "Minutes released.", 200)],
    "sec.gov": [("SEC proposes changes to disclosure forms", "https://www.sec.gov/news/y1", "The proposal is open for comment.", 20)],
}


def J(o, code=200):
    return httpx.Response(code, json=o)


def T(s, code=200):
    return httpx.Response(code, text=s)


def handler(req: httpx.Request) -> httpx.Response:
    h, p, q = req.url.host, unquote(req.url.path), {k: v[0] for k, v in parse_qs(req.url.query.decode()).items()}
    calls.append(f"{h}{p}")
    if h in down:
        raise httpx.ConnectTimeout("down", request=req)
    if h in status:
        return httpx.Response(status[h], text="error")
    if h == "www.sec.gov" and p.startswith("/files/company_tickers_exchange"):
        return J({"fields": ["cik", "name", "ticker", "exchange"], "data": [[k, v[1], v[0], v[2]] for k, v in COS.items()]})
    if h == "www.sec.gov" and p.startswith("/files/company_tickers_mf"):
        return J({"fields": ["cik", "seriesId", "classId", "symbol"], "data": [[v[0], v[1], "C1", k] for k, v in FUNDS.items()]})
    if h == "data.sec.gov":
        if m := re.search(r"/submissions/CIK(\d+)\.json", p):
            return J(submissions(int(m[1]))) if int(m[1]) in COS else T("", 404)
        if m := re.search(r"/companyfacts/CIK(\d+)\.json", p):
            return J(facts(int(m[1])))
        if m := re.search(r"/frames/us-gaap/(\w+)/(\w+)/CY(\d{4})(Q4I)?\.json", p):
            rows = []
            for cik in COS:
                u = facts(cik)["facts"]["us-gaap"].get(m[1], {}).get("units", {}).get(m[2], [])
                x = [f for f in u if f["end"] == f"{m[3]}-12-31" and (m[4] or f.get("start") == f"{m[3]}-01-01")]
                if x:
                    rows.append({"cik": cik, "val": x[-1]["val"], "end": x[-1]["end"], "accn": x[-1]["accn"], "entityName": COS[cik][1], "loc": "US-DE"})
            return J({"tag": m[1], "data": rows}) if rows else T("", 404)
    if h == "www.sec.gov":
        if m := re.search(r"/data/(\d+)/(\w+)/[\d-]+-index\.htm$", p):   # the press release has an unhelpful file name, as real ones often do
            row = lambda n, t, d: f'<tr><td>{n}</td><td>{d}</td><td><a href="{"/ix?doc=" if t == "8-K" else ""}/Archives/edgar/data/{m[1]}/{m[2]}/{d}">{d}</a></td><td>{t}</td><td>1</td></tr>'
            return T("<html><table>" + row(1, "8-K", "ex-body.htm") + row(2, "EX-99.1", "q3pr.htm") + row(3, "EX-99.2", "q3cfo.htm") + "</table></html>")
        if "browse-edgar" in p:
            f = next((k for k, v in FUNDS.items() if v[1] == q["CIK"]), None)
            return T(f"<feed><entry><content><accession-number>{accn(FUNDS[f][0], Y, 7)}</accession-number></content></entry></feed>" if f else "<feed></feed>")
        if m := re.search(r"/data/(\d+)/\w+/(.+)$", p):
            cik, doc = int(m[1]), m[2]
            if doc == "primary_doc.xml":
                return T(nport(next(k for k, v in FUNDS.items() if v[0] == cik)))
            return T(release(cik) if doc == "q3pr.htm" else tenk(cik))
    if h == "fred.stlouisfed.org":
        obs = fred(q["id"], q.get("cosd"))
        return T("observation_date," + q["id"] + "\n" + "\n".join(f"{d},{v}" for d, v in obs))
    if h == "home.treasury.gov":
        return T(curve(int(q["field_tdr_date_value"])))
    if h == "api.fiscaldata.treasury.gov":
        if "debt" in p:
            return J({"data": [{"record_date": d.isoformat(), "tot_pub_debt_out_amt": str(38e12 + i * 5e9)} for i, d in enumerate(bdays(500))][::-1]})
        if "auction_date:gte:" not in q.get("filter", ""):   # like the real service, which starts with the oldest records
            return J({"data": [{"auction_date": "2024-03-14", "security_term": "8-Week", "security_type": "Bill"}]})
        return J({"data": [{"auction_date": (TODAY + timedelta(days=5)).isoformat(), "security_term": "10-Year", "security_type": "Note"}]})
    if h == "api.bls.gov":
        S = {"CUSR0000SA0": fred("CPIAUCSL", f"{TODAY.year - 2}-01-01"), "LNS14000000": fred("UNRATE", f"{TODAY.year - 2}-01-01")}
        ids = json.loads(req.content)["seriesid"]
        return J({"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": i, "data": [{"year": d[:4], "period": "M" + d[5:7], "value": str(v)} for d, v in S[i]][::-1]} for i in ids]}})
    if h in ("www.bls.gov", "www.bea.gov"):
        d1, t1 = (TODAY + timedelta(days=9)), "Consumer Price Index" if "bls" in h else "Personal Income and Outlays"
        return T(f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART;TZID=US-Eastern:{d1:%Y%m%d}T083000\r\nSUMMARY:{t1}\r\nEND:VEVENT\r\nEND:VCALENDAR")
    if h == "api.frankfurter.dev":
        R = {"EUR": .86, "JPY": 152.0, "GBP": .75, "CAD": 1.38, "CHF": .8, "AUD": 1.52, "CNY": 7.1, "MXN": 18.2}
        W = {k: walk(k, v, 270, .004, 0) for k, v in R.items()}
        return J({"base": "USD", "rates": {d.isoformat(): {k: round(W[k][i], 4) for k in R} for i, d in enumerate(bdays(270))}})
    if h == "api.coingecko.com":
        C = {"bitcoin": 98000, "ethereum": 3600, "solana": 180, "ripple": 2.4}
        if "markets" in p:
            return J([{"id": k, "current_price": v, "price_change_24h": v * .012, "price_change_percentage_24h": 1.2145, "last_updated": datetime.now(timezone.utc).isoformat(), "sparkline_in_7d": {"price": walk(k, v, 168, .004)}, "price_change_percentage_7d_in_currency": 3.1, "price_change_percentage_30d_in_currency": -4.2, "price_change_percentage_1y_in_currency": 22.0} for k, v in C.items()])
        c = p.split("/")[4]
        return J({"prices": [[int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000), v] for d, v in zip([TODAY - timedelta(days=364 - i) for i in range(365)], walk(c, C[c], 365, .025))]})
    if h == "finnhub.io":
        s = q.get("symbol", "")
        if p.endswith("/quote"):
            if s not in PRICE:
                return J({"c": 0, "t": 0})
            return J({"c": PRICE[s], "pc": round(PRICE[s] / (1 + random.Random(s).gauss(.003, .012)), 2), "t": int(datetime.now(timezone.utc).timestamp()) - 40})
        if p.endswith("/stock/metric"):
            c = COS[BY_T[s]]
            return J({"metric": {"marketCapitalization": c[8] * c[9] / 1e6 * tweak.get("fh_cap", 1), "beta": 1.3}})
        if p.endswith("/stock/peers"):
            return J(["TLSC", "MKWL", "SMPL"])
        if p.endswith("/stock/earnings"):
            return J([{"period": f"{Y}-09-30", "actual": 1.6, "estimate": 1.5, "surprisePercent": 6.67}])
        if p.endswith("/calendar/earnings"):
            return J({"earningsCalendar": [{"symbol": s or "TLSC", "date": (TODAY + timedelta(days=12)).isoformat(), "hour": "amc", "epsEstimate": 1.7, "revenueEstimate": 1.4e10}]})
        if p.endswith("/company-news"):
            return J([{"headline": "Testline Semiconductor record revenue lifts data center outlook", "url": "https://fh.example/z1", "source": "Reuters", "datetime": int(datetime.now(timezone.utc).timestamp()) - 9000, "summary": "(Reuters) Testline Semiconductor posted record third quarter revenue on data center chips."}] if s == "TLSC" else [])
        if p.endswith("/news"):
            return J([])
    if h == "financialmodelingprep.com":
        s = q.get("symbol", "")
        if p.endswith("/quote"):
            return J([{"symbol": s, "price": PRICE[s] * tweak.get("fmp_price", 1), "previousClose": PRICE[s] * .99, "timestamp": int(datetime.now(timezone.utc).timestamp()) - 100}] if s in PRICE else [])
        if p.endswith("/etf/info"):
            return J([{"symbol": s, "expenseRatio": .03 if s == "FNDX" else .2, "assetsUnderManagement": 5e11, "inceptionDate": "2001-01-01", "etfCompany": "Fixture", "domicile": "US"}])
        if p.endswith("sector-weightings"):
            return J([{"sector": "Technology", "weightPercentage": "34.1%"}, {"sector": "Financials", "weightPercentage": "13%"}, {"sector": "Healthcare", "weightPercentage": "10%"}])
        return J([])
    if h == "www.alphavantage.co":
        f = q["function"]
        if f == "GOLD_SILVER_HISTORY":
            v = 4100 if q["symbol"] == "GOLD" else 52
            return J({"data": [{"date": d.isoformat(), "value": str(round(x, 2))} for d, x in zip(bdays(300), walk(q["symbol"], v, 300, .01))][::-1]})
        if f == "TIME_SERIES_WEEKLY_ADJUSTED":
            return J({"Weekly Adjusted Time Series": {(TODAY - timedelta(days=7 * (900 - i))).isoformat(): {"5. adjusted close": str(round(v, 2))} for i, v in enumerate(walk(q["symbol"], PRICE.get(q["symbol"], 100), 900, .03))}})
        if f == "OVERVIEW" and q["symbol"] in BY_T:
            return J({"Symbol": q["symbol"], "ForwardPE": "24.5", "RevenueTTM": "1", "LatestQuarter": "2001-01-01"})
        if f == "ETF_PROFILE":
            return J({"net_assets": "500000000000", "net_expense_ratio": "0.0003" if q["symbol"] == "FNDX" else "0.002", "dividend_yield": "0.012", "portfolio_turnover": "0.03", "inception_date": "2001-01-01", "leveraged": "NO", "sectors": [{"sector": "INFORMATION TECHNOLOGY", "weight": "0.341"}, {"sector": "FINANCIALS", "weight": "0.13"}, {"sector": "HEALTH CARE", "weight": "0.10"}]})
        return J({"Information": "limit"})
    if h == "api.massive.com":
        if m := re.search(r"/ticker/([\w.]+)/range", p):
            if m[1] not in PRICE:
                return J({"results": []})
            ds, w = bdays(500), walk(m[1], PRICE[m[1]], 500, .018)
            return J({"results": [{"t": int(datetime(d.year, d.month, d.day, 5, tzinfo=timezone.utc).timestamp() * 1000), "o": v * .995, "h": v * 1.012, "l": v * .985, "c": round(v, 2), "v": 1e6} for d, v in zip(ds, w)]})
        if m := re.search(r"/stocks/(\d{4}-\d\d-\d\d)", p):
            d = date.fromisoformat(m[1])
            if d.weekday() > 4:
                return J({"results": []})
            ds = bdays(400)
            i = ds.index(d) if d in ds else 0
            return J({"results": [{"T": s, "c": round(walk(s, v, 400, .018)[i], 2)} for s, v in PRICE.items()]})
        if "dividends" in p:
            return J({"results": [{"ex_dividend_date": f"{Y}-09-20", "cash_amount": 1.7}, {"ex_dividend_date": f"{Y}-06-20", "cash_amount": 1.65}]})
        return J({"results": []})
    for k, items in NEWS.items():
        if h.endswith(k) and h != "data.sec.gov":
            return T(rss(items if "RSSMarkets" not in p and "realtime" not in p and "/id/15839069" not in p and "/id/19854910" not in p else []))
    return T("<rss><channel></channel></rss>")


transport = httpx.MockTransport(handler)
