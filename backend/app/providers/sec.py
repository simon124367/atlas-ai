"""SEC EDGAR: ticker directory, filings, XBRL company facts, cross-company frames, filing text, N-PORT."""
import re
from datetime import date
from lxml import etree, html as lhtml
from ..http import Fetched, SourceError, fetch

DATA, WWW = "https://data.sec.gov", "https://www.sec.gov"
DAY = 86400


async def directory() -> Fetched:
    """[{cik, name, ticker, exchange}] for every SEC registrant with a ticker, largest first."""
    f = await fetch("sec", f"{WWW}/files/company_tickers_exchange.json", ttl=DAY)
    fields = f.data["fields"]
    rows = [dict(zip(fields, r)) for r in f.data["data"]]
    return Fetched(rows, f.retrieved_at, f.url, f.stale, f.stale_reason)


async def fund_directory() -> Fetched:
    f = await fetch("sec", f"{WWW}/files/company_tickers_mf.json", ttl=DAY)
    rows = [dict(zip(f.data["fields"], r)) for r in f.data["data"]]
    return Fetched(rows, f.retrieved_at, f.url, f.stale, f.stale_reason)


async def submissions(cik: int) -> Fetched:
    return await fetch("sec", f"{DATA}/submissions/CIK{cik:010d}.json", ttl=1800)


async def company_facts(cik: int) -> Fetched:
    return await fetch("sec", f"{DATA}/api/xbrl/companyfacts/CIK{cik:010d}.json", ttl=6 * 3600)


async def frame(tag: str, unit: str, period: str) -> Fetched:
    return await fetch("sec", f"{DATA}/api/xbrl/frames/us-gaap/{tag}/{unit}/{period}.json", ttl=DAY)


def filing_url(cik: int, accession: str, doc: str = "") -> str:
    a = accession.replace("-", "")
    return f"{WWW}/Archives/edgar/data/{cik}/{a}/{doc or accession + '-index.htm'}"


def filings(sub: dict, forms: set[str] | None = None, limit: int = 40) -> list[dict]:
    r, cik, out = sub["filings"]["recent"], int(sub["cik"]), []
    for i, form in enumerate(r["form"]):
        if forms and form not in forms:
            continue
        acc = r["accessionNumber"][i]
        out.append({"form": form, "accession": acc, "filed": r["filingDate"][i],
                    "period": r.get("reportDate", [""] * (i + 1))[i],
                    "accepted": r.get("acceptanceDateTime", [""] * (i + 1))[i],
                    "items": r.get("items", [""] * (i + 1))[i],
                    "description": r.get("primaryDocDescription", [""] * (i + 1))[i] or form,
                    "url": filing_url(cik, acc, r["primaryDocument"][i]),
                    "index_url": filing_url(cik, acc)})
        if len(out) >= limit:
            break
    return out


async def document(url: str) -> Fetched:
    """Filings are immutable, so keep them for a month."""
    return await fetch("sec", url, kind="text", ttl=30 * DAY)


async def exhibits(index_url: str) -> dict[str, str]:
    """{document type: url} from a filing's index page, which labels every exhibit whatever its file is called."""
    f = await document(index_url)
    out: dict[str, str] = {}
    for row in _tree(f.data).xpath("//tr"):
        cells = [" ".join("".join(td.itertext()).split()) for td in row.xpath("./td")]
        href = next(iter(row.xpath(".//a/@href")), None)
        kind = next((c.upper() for c in cells if re.fullmatch(r"(?i)EX-[\d.]+|8-K(/A)?|10-[KQ]", c)), None)
        if kind and href and href.lower().endswith((".htm", ".html", ".txt")):
            out.setdefault(kind, WWW + href.replace("/ix?doc=", ""))
    return out


async def earnings_release(sub: dict, on_or_before: date | None = None) -> tuple[dict, str, Fetched] | None:
    """Latest 8-K reporting Item 2.02 (results of operations) and its press release exhibit."""
    cik = int(sub["cik"])
    for fl in filings(sub, {"8-K", "8-K/A"}, 60):
        if "2.02" not in (fl["items"] or ""):
            continue
        ex = await exhibits(fl["index_url"])
        # 99.1 is the press release by convention; some companies label it plain 99.
        url = ex.get("EX-99.1") or ex.get("EX-99.01") or ex.get("EX-99") or next((u for t, u in sorted(ex.items()) if t.startswith("EX-99")), None)
        if not url:
            continue
        return fl, url, await document(url)
    return None


# ---- filing text ------------------------------------------------------------------------------------
_BLOCK = {"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "table", "br"}


def _tree(markup: str):
    parser = lhtml.HTMLParser(huge_tree=True, encoding="utf-8")
    return lhtml.fromstring(markup.encode("utf-8", "ignore"), parser=parser)


def to_text(markup: str) -> str:
    root = _tree(markup)
    for bad in root.xpath("//script|//style|//*[local-name()='header' and contains(name(),'ix')]|//*[contains(translate(@style,' ',''),'display:none')]"):
        if bad.getparent() is not None:
            bad.drop_tree()
    parts: list[str] = []

    def walk(el):
        block = isinstance(el.tag, str) and el.tag.lower() in _BLOCK
        cell = isinstance(el.tag, str) and el.tag.lower() in ("td", "th")
        if block:
            parts.append("\n")
        if el.text and isinstance(el.tag, str):
            parts.append(el.text)
        for c in el:
            walk(c)
            if c.tail:
                parts.append(c.tail)
        parts.append("\n" if block else " " if cell else "")
    walk(root)
    t = "".join(parts).replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"\s+", " ", x).strip() for x in t.split("\n")]
    return "\n".join(x for x in lines if x)


_ITEMS = {"business": (r"item\s*1\s*[.:\u2014-]?\s*(?:description of\s+)?business", r"item\s*1a"),
          "risks": (r"item\s*1a\s*[.:\u2014-]?\s*risk\s*factors", r"item\s*1b|item\s*1c|item\s*2\b"),
          "mda": (r"item\s*7\s*[.:\u2014-]?\s*management.{0,3}s\s+discussion", r"item\s*7a|item\s*8\b"),
          "mda_q": (r"item\s*2\s*[.:\u2014-]?\s*management.{0,3}s\s+discussion", r"item\s*3\b|item\s*4\b")}


def section(text: str, name: str) -> str:
    """The longest stretch between an item heading and the next one; the table of contents loses on length."""
    start, end = _ITEMS[name]
    best = ""
    for m in re.finditer(r"(?im)^" + start, text):
        e = re.compile(r"(?im)^(?:" + end + ")").search(text, m.end())
        seg = text[m.end(): e.start() if e else m.end() + 60000]
        if len(seg) > len(best):
            best = seg
    return best.strip(" .\n")


def risk_headings(risks: str, limit: int = 12) -> list[str]:
    """Risk factors are introduced by a full-sentence heading on its own line."""
    out, lines = [], risks.split("\n")
    for i, ln in enumerate(lines[:-1]):
        if 45 <= len(ln) <= 330 and ln.endswith(".") and ln.count(". ") <= 1 and len(lines[i + 1]) > 200 \
                and re.search(r"\b(may|could|might|can|adversely|harm|risk|subject to|depend|fail)", ln, re.I):
            if not re.match(r"(?i)(the following|you should|these risks|in addition|for example|as a result)", ln):
                out.append(ln)
        if len(out) >= limit:
            break
    return out


# ---- inline XBRL segments ---------------------------------------------------------------------------
_AXES = {"StatementBusinessSegmentsAxis": "segment", "ProductOrServiceAxis": "product",
         "StatementGeographicalAxis": "geography"}
_REV = {"Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "RevenuesNetOfInterestExpense"}
_REGIONS = {"US": "United States", "CN": "China", "TW": "Taiwan", "SG": "Singapore", "JP": "Japan", "GB": "United Kingdom",
            "DE": "Germany", "IN": "India", "CA": "Canada", "KR": "South Korea", "HK": "Hong Kong", "IE": "Ireland",
            "NL": "Netherlands", "FR": "France", "EMEA": "Europe, Middle East and Africa", "MX": "Mexico", "BR": "Brazil"}


def _member(q: str) -> str:
    n = re.sub(r"(Segment)?(Member)?$", "", q.split(":")[-1])
    if n in _REGIONS:
        return _REGIONS[n]
    n = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", n)
    return re.sub(r"\bAnd\b", "and", n)


def revenue_segments(markup: str) -> dict[str, list[dict]]:
    """Revenue by segment, product and geography, straight from the tagged facts in a 10-K or 10-Q."""
    root = _tree(markup)
    ctx = {}
    for c in root.iter():
        if not isinstance(c.tag, str) or not c.tag.lower().endswith("context") or not c.get("id"):
            continue
        dims, start, end = [], None, None
        for e in c.iter():
            t = e.tag.lower() if isinstance(e.tag, str) else ""
            if t.endswith("explicitmember"):
                dims.append((e.get("dimension", "").split(":")[-1], (e.text or "").strip()))
            elif t.endswith("startdate"):
                start = (e.text or "").strip()
            elif t.endswith("enddate"):
                end = (e.text or "").strip()
        if start and end:
            ctx[c.get("id")] = (dims, start, end)
    found: dict[str, dict] = {}
    for e in root.iter():
        if not isinstance(e.tag, str) or not e.tag.lower().endswith("nonfraction"):
            continue
        if e.get("name", "").split(":")[-1] not in _REV or (cid := e.get("contextref") or e.get("contextRef")) not in ctx:
            continue
        dims, start, end = ctx[cid]
        dims = [d for d in dims if not (d[0] == "ConsolidationItemsAxis" and "OperatingSegments" in d[1])]
        if len(dims) != 1 or dims[0][0] not in _AXES:
            continue
        try:
            v = float(re.sub(r"[^\d.]", "", "".join(e.itertext()))) * 10 ** int(e.get("scale") or 0)
            days = (date.fromisoformat(end) - date.fromisoformat(start)).days
        except ValueError:
            continue
        if e.get("sign") == "-":
            v = -v
        kind = _AXES[dims[0][0]]
        found.setdefault(kind, {})[(_member(dims[0][1]), start, end)] = (v, days)
    out: dict[str, list[dict]] = {}
    for kind, facts in found.items():
        longest = max(d for _, d in facts.values())
        end = max(e for (_, _, e), (_, d) in facts.items() if d >= longest - 10)
        cur = {n: v for (n, _, e), (v, d) in facts.items() if e == end and d >= longest - 10}
        prior = {}
        for (n, _, e), (v, d) in facts.items():
            if d >= longest - 10 and 350 <= (date.fromisoformat(end) - date.fromisoformat(e)).days <= 380:
                prior[n] = v
        out[kind] = sorted(({"name": n, "value": v, "period_end": end, "days": longest,
                             "growth": (v / prior[n] - 1) * 100 if prior.get(n) else None} for n, v in cur.items()),
                           key=lambda x: -x["value"])
    return out


# ---- N-PORT fund holdings ---------------------------------------------------------------------------
async def nport(cik: int, series: str | None) -> tuple[dict, Fetched]:
    """Latest public monthly portfolio report for a fund series."""
    f = await fetch("sec", f"{WWW}/cgi-bin/browse-edgar", {"action": "getcompany", "CIK": series or f"{cik:010d}",
                    "type": "NPORT-P", "dateb": "", "owner": "include", "count": "10", "output": "atom"},
                    kind="text", ttl=DAY)
    accs = re.findall(r"<accession-n(?:umber|unber)>\s*([\d-]+)", f.data)
    if not accs:
        raise SourceError("sec", "No public portfolio report was found for this fund.")
    url = f"{WWW}/Archives/edgar/data/{cik}/{accs[0].replace('-', '')}/primary_doc.xml"
    d = await fetch("sec", url, kind="text", ttl=30 * DAY)
    return parse_nport(d.data) | {"url": url, "index_url": filing_url(cik, accs[0])}, d


def parse_nport(xml: str) -> dict:
    root = etree.fromstring(xml.encode(), etree.XMLParser(huge_tree=True, resolve_entities=False, no_network=True))

    def one(el, name):
        r = el.xpath(f".//*[local-name()='{name}']")
        return (r[0].text or "").strip() if r else None

    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None
    gen = root.xpath("//*[local-name()='genInfo']")[0]
    fund = root.xpath("//*[local-name()='fundInfo']")[0]
    hold = []
    for h in root.xpath("//*[local-name()='invstOrSec']"):
        g = lambda n: next(((c.text or "").strip() for c in h if etree.QName(c).localname == n), None)
        tick = h.xpath(".//*[local-name()='ticker']/@value")
        hold.append({"name": g("name") or g("title"), "ticker": tick[0] if tick else None, "cusip": g("cusip"),
                     "value": num(g("valUSD")), "weight": num(g("pctVal")), "country": g("invCountry"),
                     "asset": g("assetCat")})
    hold.sort(key=lambda x: -(x["weight"] or 0))
    return {"registrant": one(gen, "regName"), "series": one(gen, "seriesName"), "as_of": one(gen, "repPdDate"),
            "net_assets": num(one(fund, "netAssets")), "total_assets": num(one(fund, "totAssets")), "holdings": hold}


