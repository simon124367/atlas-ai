"""Collects news, sorts it into topics, and groups articles covering the same underlying story."""
import hashlib
import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from ..http import SourceError, gather, now, ok
from ..models import NewsItem
from ..providers import news as feeds
from ..registry import PROVIDERS, publisher_quality

CATEGORIES = {
    "breaking": "Breaking", "technology": "Technology", "ai": "Artificial intelligence", "healthcare": "Healthcare",
    "energy": "Energy", "banking": "Banking", "consumer": "Consumer goods", "automotive": "Automotive", "crypto": "Cryptocurrency",
    "fed": "Federal Reserve", "international": "International markets", "earnings": "Company earnings"}
_KW = {
    "technology": r"tech|software|chip|semiconductor|cloud|apple|microsoft|google|alphabet|amazon|meta\b|nvidia|cyber|smartphone|intel\b|amd\b",
    "ai": r"\bai\b|a\.i\.|artificial intelligence|openai|anthropic|chatgpt|machine learning|data cent(?:er|re)|large language",
    "healthcare": r"health|drug|pharma|biotech|fda\b|medicare|hospital|vaccine|obesity|pfizer|lilly|novo",
    "energy": r"\boil\b|crude|opec|natural gas|energy|exxon|chevron|solar|nuclear|pipeline|refiner|brent",
    "banking": r"\bbanks?\b|jpmorgan|goldman|citigroup|wells fargo|morgan stanley|lender|credit union|private credit",
    "consumer": r"retail|consumer|walmart|target\b|costco|nike|procter|coca-cola|pepsi|grocery|restaurant|starbucks|mcdonald",
    "automotive": r"\bautos?\b|automaker|\bcars?\b|vehicle|\bevs?\b|tesla|ford\b|general motors|\bgm\b|toyota|rivian|stellantis",
    "crypto": r"bitcoin|crypto|ethereum|stablecoin|blockchain|coinbase|\bbtc\b|solana",
    "fed": r"federal reserve|\bfed\b|fomc|rate cut|rate hike|interest rates?|powell|monetary policy|central bank",
    "international": r"china|chinese|japan|europe|ecb\b|\bboj\b|\buk\b|britain|india|emerging market|tariff|hong kong|germany|yuan|\byen\b",
    "earnings": r"earnings|quarterly (?:results|profit|sales|revenue)|\bq[1-4]\b|guidance|profit (?:rises|falls|beats|misses)|results top|beats estimates|misses estimates",
}
_RX = {k: re.compile(v, re.I) for k, v in _KW.items()}
_STOP = set("a an the of to in on for and or as at by with from is are was be it its this that after before over amid says say said will would could may new how why what who more than but not has have had into up down out about here just your you their his her stock stocks shares market markets".split())


def categorize(i: NewsItem) -> list[str]:
    t = f"{i.title} {i.summary}"
    out = [k for k, r in _RX.items() if r.search(t)]
    if i.published_at and now() - i.published_at < timedelta(hours=6):
        out.append("breaking")
    return out


def _stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def _tokens(s: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9][a-z0-9.%&'-]*[a-z0-9%]|[a-z0-9]", s.lower()) if w not in _STOP]


_WIRE = re.compile(r"\((Reuters|AP|Bloomberg)\)|^(Reuters|AP)\s*[-\u2014]|(?:The )?(Associated Press|Reuters)\b", re.I)


def cluster(items: list[NewsItem], threshold: float = 0.34, hours: int = 60) -> list[dict]:
    """Group articles about one event. Similarity is TF-IDF cosine over headline (weighted) and summary."""
    docs = [Counter(_tokens(i.title) * 3 + _tokens(i.summary)[:40]) for i in items]
    df = Counter(w for d in docs for w in d)
    n = len(items) or 1
    vec = []
    for d in docs:
        v = {w: (1 + math.log(c)) * math.log(1 + n / df[w]) for w, c in d.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1
        vec.append({w: x / norm for w, x in v.items()})
    cos = lambda a, b: sum(x * b.get(w, 0) for w, x in a.items()) if len(a) < len(b) else sum(x * a.get(w, 0) for w, x in b.items())
    old = datetime(1970, 1, 1, tzinfo=timezone.utc)
    order = sorted(range(len(items)), key=lambda i: items[i].published_at or old, reverse=True)
    groups: list[list[int]] = []
    for i in order:
        best, score = None, threshold
        for g in groups:
            lead = items[g[0]]
            if lead.published_at and items[i].published_at and abs(lead.published_at - items[i].published_at) > timedelta(hours=hours):
                continue
            s = max(cos(vec[i], vec[j]) for j in g[:6])
            if s > score:
                best, score = g, s
        best.append(i) if best is not None else groups.append([i])
    out = []
    for g in groups:
        arts = [items[i] for i in g]
        # Independent reporting: one per publisher, and republished wire copy counts once with its original.
        origins, seen_vec = set(), []
        for i in g:
            it = items[i]
            m = _WIRE.search(it.summary) or _WIRE.search(it.title)
            origin = next((x for x in m.groups() if x), "").lower().replace("the ", "") if m else it.publisher.lower()
            origin = {"associated press": "ap"}.get(origin, origin)
            if any(cos(vec[i], v) > 0.9 for v in seen_vec):
                continue   # near-identical text: a syndicated copy
            seen_vec.append(vec[i])
            origins.add(origin)
        arts.sort(key=lambda a: (a.kind != "official", -publisher_quality(a.publisher)))
        lead = arts[0]
        news_origins = len(origins)
        cats = Counter(c for a in arts for c in categorize(a))
        out.append({
            "id": hashlib.sha1("|".join(sorted(a.id for a in arts)).encode()).hexdigest()[:12],
            "title": lead.title, "summary": lead.summary, "lead": lead.model_dump(mode="json"),
            "articles": [a.model_dump(mode="json") for a in arts],
            "article_count": len(arts), "independent_count": news_origins,
            "official": any(a.kind == "official" for a in arts),
            "status": "official" if any(a.kind == "official" for a in arts) else "corroborated" if news_origins >= 2
                      else "opinion" if lead.kind == "opinion" else "single source",
            "categories": [c for c, _ in cats.most_common()], "tickers": sorted({t for a in arts for t in a.tickers})[:12],
            "published_at": max((a.published_at for a in arts if a.published_at), default=None),
            "first_seen": min((a.published_at for a in arts if a.published_at), default=None)})
    out.sort(key=lambda c: c["published_at"] or old, reverse=True)
    for c in out:
        for k in ("published_at", "first_seen"):
            c[k] = c[k].isoformat() if c[k] else None
    return out


async def collect(symbol: str | None = None, name: str = "") -> tuple[list[NewsItem], list[dict]]:
    """All configured sources in parallel, plus a status line per source."""
    jobs, labels = [], []
    if symbol:
        if PROVIDERS["finnhub"].configured:
            jobs.append(feeds.finnhub_company(symbol)); labels.append("Finnhub company news")
        if PROVIDERS["massive"].configured:
            jobs.append(feeds.massive_news(symbol)); labels.append("Massive news")
    else:
        if PROVIDERS["finnhub"].configured:
            jobs.append(feeds.finnhub_market()); labels.append("Finnhub market news")
    if PROVIDERS["rss"].configured:
        for pub, url, kind in feeds.FEEDS:
            jobs.append(feeds.rss(pub, url, kind)); labels.append(pub)
    items, status, seen = [], {}, set()
    for lab, r in zip(labels, await gather(*jobs)):
        s = status.setdefault(lab, {"source": lab, "ok": False, "count": 0, "error": None})
        if ok(r):
            s["ok"], s["count"], s["error"] = True, s["count"] + len(r), None
            items += r
        elif not s["ok"]:
            s["error"] = r.reason
    if symbol:
        short = re.sub(r"\b(inc|corp|corporation|co|company|ltd|plc|holdings?|group|class [a-c]|the|platforms|n\.?v|s\.?a)\b\.?|[,/].*$", "", name, flags=re.I).strip()
        rx = re.compile(rf"(?:\({re.escape(symbol)}\)|\${re.escape(symbol)}\b" + (rf"|\b{re.escape(short)}\b" if len(short) > 2 else "") + ")", re.I)
        items = [i for i in items if symbol in i.tickers or rx.search(i.title + " " + i.summary)]
    out = []
    for i in items:
        if i.id not in seen and (not i.published_at or i.published_at < now() + timedelta(hours=2)):
            seen.add(i.id)
            out.append(i)
    return out, list(status.values())


async def stories(symbol: str | None = None, name: str = "", category: str | None = None, limit: int = 60) -> dict:
    items, status = await collect(symbol, name)
    if not items and not any(s["ok"] for s in status):
        raise SourceError("rss", "None of the news sources could be reached.")
    cl = cluster(items)
    if category:
        cl = [c for c in cl if category in c["categories"]]
    counts = Counter(k for c in cl for k in c["categories"]) if not category else None
    return {"stories": cl[:limit], "total": len(cl), "articles": len(items), "sources": status, "counts": counts, "retrieved_at": now().isoformat()}


_POS = re.compile(r"\b(bull(?:ish)?|calls?|buy(?:ing)?|long|moon|beat|undervalued|strong|growth|upgrade|rally|breakout)\b", re.I)
_NEG = re.compile(r"\b(bear(?:ish)?|puts?|sell(?:ing)?|short(?:ing)?|crash|miss(?:ed)?|overvalued|weak|downgrade|bubble|bagholder|dump)\b", re.I)


async def sentiment(symbol: str, name: str) -> dict:
    posts, f = await feeds.reddit(symbol, name)
    pos = sum(1 for p in posts if len(_POS.findall(p.title + p.summary)) > len(_NEG.findall(p.title + p.summary)))
    neg = sum(1 for p in posts if len(_NEG.findall(p.title + p.summary)) > len(_POS.findall(p.title + p.summary)))
    return {"posts": [p.model_dump(mode="json") for p in posts[:15]], "sample": len(posts), "positive": pos, "negative": neg,
            "neutral": len(posts) - pos - neg, "retrieved_at": f.retrieved_at.isoformat(), "source": "Reddit",
            "method": "Counts positive and negative market words in post titles and text. A rough mood reading, not evidence about the company."}
