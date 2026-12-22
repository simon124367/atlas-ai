"""News feeds. Only headlines and the short summaries publishers put in their own feeds are kept."""
import hashlib
import html
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from lxml import etree
from ..http import Fetched, SourceError, fetch, now, utc
from ..models import NewsItem
from ..registry import PROVIDERS
from .market import finnhub, massive

DJ = "https://feeds.content.dowjones.io/public/rss/"
FEEDS = [  # publisher, url, kind
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "news"),
    ("CNBC", "https://www.cnbc.com/id/15839069/device/rss/rss.html", "news"),
    ("CNBC", "https://www.cnbc.com/id/19854910/device/rss/rss.html", "news"),
    ("MarketWatch", DJ + "mw_topstories", "news"),
    ("MarketWatch", DJ + "mw_realtimeheadlines", "news"),
    ("The Wall Street Journal", DJ + "RSSMarketsMain", "news"),
    ("Financial Times", "https://www.ft.com/markets?format=rss", "news"),
    ("Bloomberg", "https://feeds.bloomberg.com/markets/news.rss", "news"),
    ("The Economist", "https://www.economist.com/finance-and-economics/rss.xml", "news"),
    ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex", "news"),
    ("Business Insider", "https://markets.businessinsider.com/rss/news", "news"),
    ("Seeking Alpha", "https://seekingalpha.com/feed.xml", "opinion"),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", "official"),
    ("SEC", "https://www.sec.gov/news/pressreleases.rss", "official"),
]


def clean(s: str | None, n: int = 400) -> str:
    s = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s or "")))).strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def _id(url: str) -> str:
    return hashlib.sha1(url.split("?")[0].encode()).hexdigest()[:14]


def _safe(url: str | None) -> bool:
    return bool(url and re.match(r"https?://", url))


def parse_feed(xml: str, publisher: str, kind: str, at: datetime) -> list[NewsItem]:
    root = etree.fromstring(xml.encode(), etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
    if root is None:
        raise SourceError("rss", f"{publisher}'s feed could not be read.")
    out = []
    for it in root.xpath("//*[local-name()='item' or local-name()='entry']")[:40]:
        g = lambda n: next((c.text for c in it if isinstance(c.tag, str) and etree.QName(c).localname == n and c.text), None)
        link = g("link") or next((c.get("href") for c in it if isinstance(c.tag, str) and etree.QName(c).localname == "link"), None)
        title, raw = clean(g("title"), 300), g("pubDate") or g("published") or g("updated") or g("date")
        pub = None
        if raw:
            try:
                pub = parsedate_to_datetime(raw)
            except (ValueError, TypeError):
                try:
                    pub = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                except ValueError:
                    pass
            if pub and pub.tzinfo is None:
                pub = pub.replace(tzinfo=timezone.utc)
        if title and _safe(link):
            out.append(NewsItem(id=_id(link), title=title, url=link.strip(), publisher=publisher, published_at=pub,
                                retrieved_at=at, summary=clean(g("description") or g("summary")), provider="rss", kind=kind))
    return out


async def rss(publisher: str, url: str, kind: str) -> list[NewsItem]:
    f = await fetch("rss", url, kind="text", ttl=600)
    return parse_feed(f.data, publisher, kind, f.retrieved_at)


async def finnhub_company(symbol: str, days: int = 14) -> list[NewsItem]:
    d = now().date()
    f = await finnhub("company-news", 900, symbol=symbol, **{"from": (d - timedelta(days=days)).isoformat(), "to": d.isoformat()})
    return _fh(f, [symbol])


async def finnhub_market(category: str = "general") -> list[NewsItem]:
    return _fh(await finnhub("news", 600, category=category), [])


def _fh(f: Fetched, tickers: list[str]) -> list[NewsItem]:
    return [NewsItem(id=_id(r["url"]), title=clean(r["headline"], 300), url=r["url"], publisher=r.get("source") or "Unknown",
                     published_at=utc(r["datetime"]) if r.get("datetime") else None, retrieved_at=f.retrieved_at,
                     summary=clean(r.get("summary")), tickers=tickers or [t for t in (r.get("related") or "").split(",") if t],
                     provider="finnhub", kind="opinion" if "alpha" in (r.get("source") or "").lower() else "news")
            for r in f.data[:80] if r.get("headline") and _safe(r.get("url"))]


async def massive_news(symbol: str | None = None) -> list[NewsItem]:
    f = await massive("/v2/reference/news", 1800, ticker=symbol, limit=50, order="desc", sort="published_utc")
    return [NewsItem(id=_id(r["article_url"]), title=clean(r["title"], 300), url=r["article_url"],
                     publisher=(r.get("publisher") or {}).get("name") or "Unknown",
                     published_at=datetime.fromisoformat(r["published_utc"].replace("Z", "+00:00")),
                     retrieved_at=f.retrieved_at, summary=clean(r.get("description")), tickers=r.get("tickers") or [],
                     provider="massive") for r in f.data.get("results") or [] if _safe(r.get("article_url"))]


async def reddit(symbol: str, name: str) -> tuple[list[NewsItem], Fetched]:
    """Official Reddit API with app-only OAuth."""
    from ..config import settings
    import base64
    s = settings()
    basic = base64.b64encode(f"{s.reddit_client_id}:{s.reddit_client_secret}".encode()).decode()
    tok = await fetch("reddit", "https://www.reddit.com/api/v1/access_token", {"grant_type": "client_credentials"},
                      method="POST", headers={"Authorization": "Basic " + basic}, ttl=3000, store=False)
    f = await fetch("reddit", "https://oauth.reddit.com/r/stocks+investing+wallstreetbets+StockMarket/search",
                    {"q": f'"{symbol}" OR "{name}"', "restrict_sr": "1", "sort": "new", "t": "week", "limit": 60},
                    headers={"Authorization": "Bearer " + tok.data["access_token"]}, ttl=1800)
    return [NewsItem(id=c["data"]["id"], title=clean(c["data"]["title"], 300), url="https://www.reddit.com" + c["data"]["permalink"],
                     publisher="r/" + c["data"]["subreddit"], published_at=utc(c["data"]["created_utc"]),
                     retrieved_at=f.retrieved_at, summary=clean(c["data"].get("selftext"), 240), tickers=[symbol],
                     provider="reddit", kind="social") for c in f.data["data"]["children"]], f


__all__ = ["FEEDS", "PROVIDERS", "rss", "finnhub_company", "finnhub_market", "massive_news", "reddit", "parse_feed", "clean"]
