"""Persistence. Three layers are kept apart on purpose:

raw_fetch     what a source actually returned, byte for byte
screener_row, daily_close   normalized figures, each carrying its source and timestamps
report, chat_message, briefing   AI- or rule-generated analysis, which only references evidence
"""
from datetime import datetime, timezone
from sqlalchemy import (JSON, Boolean, DateTime, Float, Integer, LargeBinary, String, Text, UniqueConstraint,
                        create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .config import settings


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class RawFetch(Base):
    __tablename__ = "raw_fetch"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    url: Mapped[str] = mapped_column(Text)  # never contains an API key
    kind: Mapped[str] = mapped_column(String(8))
    body: Mapped[bytes] = mapped_column(LargeBinary)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProviderUsage(Base):
    __tablename__ = "provider_usage"
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    calls: Mapped[int] = mapped_column(Integer, default=0)


class DailyClose(Base):
    __tablename__ = "daily_close"
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    close: Mapped[float] = mapped_column(Float)
    provider: Mapped[str] = mapped_column(String(32))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ScreenerRow(Base):
    __tablename__ = "screener_row"
    cik: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    name: Mapped[str] = mapped_column(String(200))
    exchange: Mapped[str | None] = mapped_column(String(32))
    sic: Mapped[str | None] = mapped_column(String(8))
    industry: Mapped[str | None] = mapped_column(String(160))
    sector: Mapped[str | None] = mapped_column(String(64))
    facts: Mapped[dict] = mapped_column(JSON, default=dict)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ScreenerConfig(Base):
    __tablename__ = "screener_config"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    config: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class WatchItem(Base):
    __tablename__ = "watch_item"
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PaperHolding(Base):
    __tablename__ = "paper_holding"
    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200), default="")
    quantity: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    opened_on: Mapped[str | None] = mapped_column(String(10))
    scenario: Mapped[str] = mapped_column(String(80), default="Main")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PaperTrade(Base):
    """A finished simulated trade. status "removed" marks a holding deleted without a result, kept only as a count."""
    __tablename__ = "paper_trade"
    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200), default="")
    sector: Mapped[str] = mapped_column(String(64), default="Unknown")
    scenario: Mapped[str] = mapped_column(String(80), default="Main")
    status: Mapped[str] = mapped_column(String(10), default="closed")
    quantity: Mapped[float] = mapped_column(Float)
    open_price: Mapped[float] = mapped_column(Float)
    close_price: Mapped[float | None] = mapped_column(Float)
    opened_on: Mapped[str] = mapped_column(String(10))
    closed_on: Mapped[str] = mapped_column(String(10))
    hindsight: Mapped[bool] = mapped_column(Boolean, default=False)
    price_source: Mapped[str] = mapped_column(String(80), default="")
    price_as_of: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ModelTrade(Base):
    """One trade called by a published rule. `live` rows were logged before the entry and are never deleted or rewritten."""
    __tablename__ = "model_trade"
    id: Mapped[int] = mapped_column(primary_key=True)
    strategy: Mapped[str] = mapped_column(String(24), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    signal_day: Mapped[str] = mapped_column(String(10))
    signal_price: Mapped[float] = mapped_column(Float)
    live: Mapped[bool] = mapped_column(Boolean, default=False)
    entry_day: Mapped[str | None] = mapped_column(String(10))
    entry_price: Mapped[float | None] = mapped_column(Float)
    exit_day: Mapped[str | None] = mapped_column(String(10))
    exit_price: Mapped[float | None] = mapped_column(Float)
    last_day: Mapped[str] = mapped_column(String(10))
    last_price: Mapped[float] = mapped_column(Float)
    result_pct: Mapped[float | None] = mapped_column(Float)   # after costs; fixed once closed
    logged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Report(Base):
    __tablename__ = "report"
    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(240))
    depth: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    progress: Mapped[list] = mapped_column(JSON, default=list)
    content: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ChatSession(Base):
    __tablename__ = "chat_session"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ChatMessage(Base):
    __tablename__ = "chat_message"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(Integer, index=True)
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Briefing(Base):
    __tablename__ = "briefing"
    __table_args__ = (UniqueConstraint("day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[str] = mapped_column(String(10))
    content: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Pref(Base):
    __tablename__ = "pref"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


def _url(u: str) -> str:
    for p in ("postgres://", "postgresql://"):
        if u.startswith(p):
            return "postgresql+psycopg://" + u[len(p):]
    return u


_u = _url(settings().database_url)
engine = create_engine(_u, pool_pre_ping=True,
                       connect_args={"check_same_thread": False, "timeout": 30} if _u.startswith("sqlite") else {})
if _u.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _pragma(conn, _):
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")

Session = sessionmaker(engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)


def aware(d: datetime | None) -> datetime | None:
    """SQLite drops tzinfo; everything we store is UTC."""
    return d.replace(tzinfo=timezone.utc) if d and d.tzinfo is None else d
