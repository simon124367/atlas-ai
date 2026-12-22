"""Every outside source the app knows about, with its reliability tier, limits and status.

Quality is a 0-100 weight used when two sources disagree. The bands mirror the product rules:
official filings and statistics agencies > company IR > data vendors > journalism > social.
"""
from dataclasses import dataclass
from .config import settings


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    role: str
    quality: int
    tier: str                 # official | company | vendor | journalism | social
    home: str
    per_minute: int = 60
    per_day: int | None = None
    key_name: str | None = None      # attribute on Settings
    env: str | None = None
    signup: str | None = None
    keyless: bool = False
    freshness: str = "eod"
    unlocks: str = ""

    @property
    def key(self) -> str:
        if self.id == "massive":
            return settings().massive_key
        return getattr(settings(), self.key_name) if self.key_name else ""

    @property
    def configured(self) -> bool:
        if self.id == "sec":
            return bool(settings().sec_contact_email)
        if self.id == "reddit":
            return bool(settings().reddit_client_id and settings().reddit_client_secret)
        if self.id == "rss":
            return settings().rss_enabled
        return self.keyless or bool(self.key)


_P = [
    Provider("sec", "SEC EDGAR", "Company filings, reported financials, fund holdings", 100, "official",
             "https://www.sec.gov/edgar", per_minute=300, env="SEC_CONTACT_EMAIL",
             signup="https://www.sec.gov/os/accessing-edgar-data", freshness="periodic",
             unlocks="Company search, reported financials, filings, segments, earnings releases, screener, fund holdings"),
    Provider("fred", "FRED, Federal Reserve Bank of St. Louis", "Economic series, index closes, release dates", 96,
             "official", "https://fred.stlouisfed.org", per_minute=100, key_name="fred_api_key", env="FRED_API_KEY",
             signup="https://fredaccount.stlouisfed.org/apikeys", keyless=True, freshness="eod",
             unlocks="Works without a key through public CSV downloads. A free key adds the official release calendar"),
    Provider("treasury", "U.S. Treasury", "Daily yield curve", 98, "official", "https://home.treasury.gov",
             per_minute=30, keyless=True),
    Provider("fiscaldata", "U.S. Treasury Fiscal Data", "Federal debt, upcoming auctions", 98, "official",
             "https://fiscaldata.treasury.gov", per_minute=30, keyless=True),
    Provider("bls", "U.S. Bureau of Labor Statistics", "CPI and jobs data, release schedule", 98, "official",
             "https://www.bls.gov", per_minute=20, per_day=25, key_name="bls_api_key", env="BLS_API_KEY",
             signup="https://data.bls.gov/registrationEngine/", keyless=True, freshness="periodic",
             unlocks="Works without a key. A free key raises the daily limit"),
    Provider("bea", "U.S. Bureau of Economic Analysis", "GDP and PCE release schedule", 98, "official",
             "https://www.bea.gov", per_minute=20, keyless=True, freshness="periodic"),
    Provider("finnhub", "Finnhub", "Stock quotes, peers, company news, earnings calendar", 78, "vendor",
             "https://finnhub.io", per_minute=55, key_name="finnhub_api_key", env="FINNHUB_API_KEY",
             signup="https://finnhub.io/register", freshness="live",
             unlocks="Stock and ETF quotes, valuation ratios, peers, company news, earnings dates"),
    Provider("massive", "Massive (formerly Polygon.io)", "Daily prices for the whole U.S. market", 78, "vendor",
             "https://massive.com", per_minute=5, key_name="massive_api_key", env="MASSIVE_API_KEY",
             signup="https://massive.com/dashboard/signup",
             unlocks="Two years of daily price charts, and every price-based screener filter"),
    Provider("fmp", "Financial Modeling Prep", "Quotes, fund profiles, segments, estimates", 74, "vendor",
             "https://financialmodelingprep.com", per_minute=60, per_day=240, key_name="fmp_api_key",
             env="FMP_API_KEY", signup="https://site.financialmodelingprep.com/developer/docs",
             unlocks="A second opinion on quotes, longer price history, fund sector data, analyst estimates"),
    Provider("alphavantage", "Alpha Vantage", "Gold and silver, fund profiles, long price history", 74, "vendor",
             "https://www.alphavantage.co", per_minute=5, per_day=24, key_name="alphavantage_api_key",
             env="ALPHAVANTAGE_API_KEY", signup="https://www.alphavantage.co/support/#api-key",
             unlocks="Gold and silver, ETF expense ratios and sectors, 20-year price charts, forward P/E"),
    Provider("coingecko", "CoinGecko", "Cryptocurrency prices", 72, "vendor", "https://www.coingecko.com",
             per_minute=10, key_name="coingecko_api_key", env="COINGECKO_API_KEY",
             signup="https://www.coingecko.com/en/api", keyless=True, freshness="delayed",
             unlocks="Works without a key. A free demo key raises the rate limit"),
    Provider("frankfurter", "Frankfurter (ECB reference rates)", "Currency exchange rates", 88, "official",
             "https://frankfurter.dev", per_minute=30, keyless=True),
    Provider("rss", "Publisher RSS feeds", "Headlines from CNBC, MarketWatch, WSJ, FT and others", 60, "journalism",
             "", per_minute=120, keyless=True, freshness="live"),
    Provider("reddit", "Reddit", "Investor discussion, for sentiment only", 15, "social", "https://www.reddit.com",
             per_minute=50, env="REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET",
             signup="https://www.reddit.com/prefs/apps", freshness="live",
             unlocks="Community sentiment on the stock page"),
]
PROVIDERS: dict[str, Provider] = {p.id: p for p in _P}

# Requested sources that have no public API we may use. They are linked to, never scraped.
LINK_ONLY = [
    ("Google Finance", "No public API", "https://www.google.com/finance/quote/{s}:{gx}"),
    ("TradingView", "No public data API; charts here use its open-source chart library",
     "https://www.tradingview.com/symbols/{s}/"),
    ("Yahoo Finance", "No official market data API. Headlines come from its RSS feed",
     "https://finance.yahoo.com/quote/{s}"),
    ("Nasdaq", "Exchange data requires a paid license", "https://www.nasdaq.com/market-activity/stocks/{l}"),
    ("NYSE", "Exchange data requires a paid license", "https://www.nyse.com/quote/{s}"),
    ("Stock Analysis", "No public API", "https://stockanalysis.com/stocks/{l}/"),
    ("Macrotrends", "Terms do not permit automated collection", "https://www.macrotrends.net/stocks/research"),
    ("CompaniesMarketCap", "No public API", "https://companiesmarketcap.com/"),
    ("Reuters", "Requires a Reuters license. Reuters stories appear when a licensed feed carries them",
     "https://www.reuters.com/markets/"),
    ("Associated Press", "Requires an AP license. AP stories appear when a licensed feed carries them",
     "https://apnews.com/business"),
    ("Barron's", "No working public feed", "https://www.barrons.com/market-data/stocks/{l}"),
    ("Stocktwits", "API is closed to new developers", "https://stocktwits.com/symbol/{s}"),
]

# Publisher weights for journalism, used for ordering coverage, never to turn a claim into a fact.
PUBLISHER_QUALITY = {
    "Federal Reserve": 98, "SEC": 98, "Reuters": 85, "Associated Press": 85, "Bloomberg": 84,
    "Financial Times": 84, "The Wall Street Journal": 84, "The Economist": 80, "CNBC": 74, "Barron's": 76,
    "MarketWatch": 72, "Yahoo Finance": 62, "Business Insider": 58, "Seeking Alpha": 40,
}


def publisher_quality(name: str) -> int:
    for k, v in PUBLISHER_QUALITY.items():
        if k.lower() in name.lower():
            return v
    return 50
