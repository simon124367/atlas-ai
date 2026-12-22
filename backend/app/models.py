"""The provenance model. No figure moves through the app without one of these around it."""
from datetime import date, datetime
from typing import Any, Literal
from pydantic import BaseModel

Basis = Literal["actual", "estimated", "calculated"]
Freshness = Literal["live", "delayed", "eod", "periodic", "stale"]


class DataPoint(BaseModel):
    metric: str
    label: str
    value: float | str | None = None
    unit: str = ""            # USD, pct, ratio, shares, index, USD/share
    currency: str | None = None
    provider: str = ""
    source: str = ""
    source_url: str | None = None
    retrieved_at: datetime | None = None
    period: str | None = None       # "FY2025", "Q3 2026", "TTM to 2026-09-30"
    as_of: str | None = None        # date or timestamp the value refers to
    published_at: str | None = None
    basis: Basis = "actual"
    freshness: Freshness = "periodic"
    note: str | None = None
    conflict: dict[str, Any] | None = None  # filled in by reconciliation


class Unavailable(BaseModel):
    """What we return instead of inventing a number."""
    metric: str
    label: str
    reason: str
    fix: str | None = None


class Point(BaseModel):
    t: str
    v: float


class Series(BaseModel):
    id: str
    label: str
    unit: str = ""
    points: list[Point] = []
    provider: str = ""
    source: str = ""
    source_url: str | None = None
    retrieved_at: datetime | None = None
    freshness: Freshness = "eod"
    note: str | None = None


class NewsItem(BaseModel):
    id: str
    title: str
    url: str
    publisher: str
    published_at: datetime | None = None
    retrieved_at: datetime
    summary: str = ""
    tickers: list[str] = []
    provider: str
    kind: Literal["news", "official", "opinion", "social"] = "news"


def iso(d: date | datetime | None) -> str | None:
    return d.isoformat() if d else None
