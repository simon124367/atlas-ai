"""Official statistics: FRED, Treasury, BLS, release calendars, currencies."""
import csv
import io
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from lxml import etree
from ..http import Fetched, SourceError, fetch, now
from ..registry import PROVIDERS

ET = ZoneInfo("America/New_York")


async def fred_series(sid: str, start: str | None = None, ttl: float = 3600) -> tuple[list[tuple[str, float]], Fetched]:
    """Observations, oldest first. Uses the API with a key, the public CSV download without one."""
    if key := PROVIDERS["fred"].key:
        f = await fetch("fred", "https://api.stlouisfed.org/fred/series/observations",
                        {"series_id": sid, "api_key": key, "file_type": "json", "observation_start": start}, ttl=ttl)
        obs = [(o["date"], o["value"]) for o in f.data["observations"]]
    else:
        f = await fetch("fred", "https://fred.stlouisfed.org/graph/fredgraph.csv", {"id": sid, "cosd": start},
                        kind="text", ttl=ttl)
        rows = list(csv.reader(io.StringIO(f.data)))
        if not rows or len(rows[0]) != 2 or "date" not in rows[0][0].lower():
            raise SourceError("fred", f"FRED did not return data for {sid}.")
        obs = [(r[0], r[1]) for r in rows[1:] if len(r) == 2]
    out = []
    for d, v in obs:
        try:
            out.append((d, float(v)))
        except ValueError:   # "." or empty marks a holiday or missing value
            pass
    if not out:
        raise SourceError("fred", f"FRED has no observations for {sid}.")
    return out, f


def fred_url(sid: str) -> str:
    return f"https://fred.stlouisfed.org/series/{sid}"


RELEASES = {10: ("Consumer Price Index", "cpi", "08:30"), 54: ("Personal Income and Outlays (PCE)", "pce", "08:30"),
            50: ("Employment Situation", "jobs", "08:30"), 53: ("Gross Domestic Product", "gdp", "08:30"),
            9: ("Advance Retail Sales", "retail", "08:30")}


async def fred_release_dates(rid: int, start: date, end: date) -> tuple[list[str], Fetched]:
    key = PROVIDERS["fred"].key
    if not key:
        raise SourceError("fred", "The FRED release calendar needs a free API key.", "Add FRED_API_KEY to your .env file.")
    f = await fetch("fred", "https://api.stlouisfed.org/fred/release/dates",
                    {"release_id": rid, "api_key": key, "file_type": "json", "include_release_dates_with_no_data": "true",
                     "sort_order": "desc", "limit": 60}, ttl=6 * 3600)
    return sorted(r["date"] for r in f.data["release_dates"] if start.isoformat() <= r["date"] <= end.isoformat()), f


async def ics(provider: str, url: str) -> tuple[list[dict], Fetched]:
    """Minimal iCalendar reader for the BLS and BEA release schedules."""
    f = await fetch(provider, url, kind="text", ttl=12 * 3600)
    if "BEGIN:VCALENDAR" not in f.data:
        raise SourceError(provider, f"{PROVIDERS[provider].name} did not return its release calendar.")
    text = re.sub(r"\r?\n[ \t]", "", f.data)
    out = []
    for ev in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        m = re.search(r"^DTSTART([^:\n]*):(\d{8})(?:T(\d{4})\d{2}(Z?))?", ev, re.M)
        s = re.search(r"^SUMMARY[^:\n]*:(.*)$", ev, re.M)
        if not (m and s):
            continue
        d = datetime.strptime(m[2] + (m[3] or "0000"), "%Y%m%d%H%M")
        if m[4]:
            d = d.replace(tzinfo=ZoneInfo("UTC")).astimezone(ET)
        out.append({"title": s[1].strip().replace("\\,", ","), "date": d.date().isoformat(),
                    "time": d.strftime("%H:%M") if m[3] else None})
    return out, f


async def treasury_curve(year: int | None = None) -> tuple[list[dict], Fetched]:
    y = year or now().astimezone(ET).year
    base = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
    f = await fetch("treasury", base, {"data": "daily_treasury_yield_curve", "field_tdr_date_value": y},
                    kind="text", ttl=1800)
    root = etree.fromstring(f.data.encode(), etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    names = {"BC_1MONTH": "1M", "BC_3MONTH": "3M", "BC_6MONTH": "6M", "BC_1YEAR": "1Y", "BC_2YEAR": "2Y", "BC_3YEAR": "3Y",
             "BC_5YEAR": "5Y", "BC_7YEAR": "7Y", "BC_10YEAR": "10Y", "BC_20YEAR": "20Y", "BC_30YEAR": "30Y"}
    out = []
    for p in root.xpath("//*[local-name()='properties']"):
        row = {"date": None, "yields": {}}
        for c in p:
            n = etree.QName(c).localname
            if n == "NEW_DATE":
                row["date"] = (c.text or "")[:10]
            elif n in names and c.text:
                row["yields"][names[n]] = float(c.text)
        if row["date"]:
            out.append(row)
    if not out and year is None:
        return await treasury_curve(y - 1)   # first days of January
    return sorted(out, key=lambda r: r["date"]), f


FD = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"


async def debt() -> tuple[list[tuple[str, float]], Fetched]:
    f = await fetch("fiscaldata", f"{FD}/v2/accounting/od/debt_to_penny",
                    {"fields": "record_date,tot_pub_debt_out_amt", "sort": "-record_date", "page[size]": 800}, ttl=6 * 3600)
    return sorted((r["record_date"], float(r["tot_pub_debt_out_amt"])) for r in f.data["data"]
                  if r["tot_pub_debt_out_amt"] not in (None, "null")), f


async def auctions() -> tuple[list[dict], Fetched]:
    # The dataset keeps past auctions and lists the oldest first, so ask only for recent and future ones.
    since = (now().astimezone(ET).date() - timedelta(days=7)).isoformat()
    f = await fetch("fiscaldata", f"{FD}/v1/accounting/od/upcoming_auctions", {"filter": f"auction_date:gte:{since}", "sort": "auction_date", "page[size]": 100}, ttl=6 * 3600)
    return f.data["data"], f


async def bls_latest(ids: list[str]) -> tuple[dict[str, list[dict]], Fetched]:
    key, y = PROVIDERS["bls"].key, now().year
    v = "v2" if key else "v1"
    body = {"seriesid": ids, "startyear": str(y - 2), "endyear": str(y)} | ({"registrationkey": key} if key else {})
    # The key travels in the body, so the cache key uses a copy without it.
    def check(d):
        if d.get("status") != "REQUEST_SUCCEEDED":
            raise SourceError("bls", "BLS did not accept the request: " + "; ".join(d.get("message", []))[:200])
    f = await fetch("bls", f"https://api.bls.gov/publicAPI/{v}/timeseries/data/", method="POST", body=body,
                    ttl=6 * 3600, validate=check)
    return {s["seriesID"]: [x for x in s["data"] if x["period"] != "M13"] for s in f.data["Results"]["series"]}, f


async def fx(base: str = "USD", days: int = 400) -> tuple[dict[str, dict[str, float]], Fetched]:
    start = (now().date() - timedelta(days=days)).isoformat()
    f = await fetch("frankfurter", f"https://api.frankfurter.dev/v1/{start}..",
                    {"base": base, "symbols": "EUR,JPY,GBP,CAD,CHF,AUD,CNY,MXN"}, ttl=3600)
    return f.data["rates"], f
