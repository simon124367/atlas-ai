"""The one door to the outside world.

Rate limits, daily budgets, retries, circuit breaking, caching, raw-response storage and health all live
here, so individual providers only describe their endpoints. When a source fails and an older copy exists,
the older copy is returned with stale=True. Callers must show that; it is never passed off as current.
"""
import asyncio
import hashlib
import json
import logging
import random
import time
import zlib
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
import httpx
from sqlalchemy import delete
from .config import settings
from .db import ProviderUsage, RawFetch, Session, aware, now
from .registry import PROVIDERS

log = logging.getLogger("atlas.http")


class SourceError(Exception):
    """A source could not answer. `reason` is safe to show to people."""
    def __init__(self, provider: str, reason: str, fix: str | None = None, status: int | None = None):
        super().__init__(f"{provider}: {reason}")
        self.provider, self.reason, self.fix, self.status = provider, reason, fix, status


class NotConfigured(SourceError):
    pass


@dataclass
class Fetched:
    data: Any
    retrieved_at: datetime
    url: str
    stale: bool = False
    stale_reason: str | None = None


@dataclass
class Health:
    ok: int = 0
    failed: int = 0
    consecutive: int = 0
    last_ok: datetime | None = None
    last_error: str | None = None
    last_error_at: datetime | None = None
    latency_ms: float | None = None
    open_until: float = 0.0
    window: deque = field(default_factory=deque)


health: dict[str, Health] = defaultdict(Health)
_locks: dict[str, asyncio.Lock] = {}
_client: httpx.AsyncClient | None = None
transport_override: httpx.AsyncBaseTransport | None = None  # set by the test-suite only

SECRET_PARAMS = {"api_key", "apikey", "token", "apiKey", "registrationkey", "x_cg_demo_api_key"}


def client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(25, connect=8), follow_redirects=True,
                                    transport=transport_override, limits=httpx.Limits(max_connections=40))
    return _client


async def close() -> None:
    global _client
    if _client:
        await _client.aclose()
        _client = None
    _locks.clear()


def public_url(url: str, params: dict | None) -> str:
    clean = {k: v for k, v in (params or {}).items() if k not in SECRET_PARAMS and v is not None}
    return str(httpx.URL(url, params=clean)) if clean else url


# ---- cache -------------------------------------------------------------------------------------------
_mem: dict[str, tuple[float, Fetched]] = {}
_redis = None


def _r():
    global _redis
    if _redis is None and settings().redis_url:
        import redis.asyncio as redis
        _redis = redis.from_url(settings().redis_url, socket_timeout=3, socket_connect_timeout=3)
    return _redis


def _pack(f: Fetched) -> bytes:
    return zlib.compress(json.dumps({"d": f.data, "t": f.retrieved_at.isoformat(), "u": f.url}).encode(), 3)


def _unpack(b: bytes) -> Fetched:
    o = json.loads(zlib.decompress(b))
    return Fetched(o["d"], datetime.fromisoformat(o["t"]), o["u"])


async def _cache_get(key: str) -> Fetched | None:
    if r := _r():
        try:
            b = await r.get("atlas:" + key)
            return _unpack(b) if b else None
        except Exception as e:
            log.warning("redis read failed, using memory: %s", e)
    hit = _mem.get(key)
    return hit[1] if hit and hit[0] > time.time() else None


async def _cache_put(key: str, f: Fetched, ttl: float) -> None:
    if ttl <= 0:
        return
    if r := _r():
        try:
            await r.set("atlas:" + key, _pack(f), ex=max(1, int(ttl)))
            return
        except Exception as e:
            log.warning("redis write failed, using memory: %s", e)
    if len(_mem) > 400:
        t = time.time()
        for k in [k for k, v in _mem.items() if v[0] < t] or list(_mem)[:100]:
            _mem.pop(k, None)
    _mem[key] = (time.time() + ttl, f)


BIG = 750_000   # characters


def big(data: Any) -> bool:
    """Large responses are re-read from the database instead of held in memory, so ATLAS fits on a small server."""
    if isinstance(data, str):
        return len(data) >= BIG
    if isinstance(data, dict):
        return "facts" in data or len(data.get("data") or data.get("results") or ()) > 2000
    return False


def _raw_get(key: str) -> tuple[Fetched, datetime] | None:
    with Session() as s:
        row = s.get(RawFetch, key)
        if not row:
            return None
        text = zlib.decompress(row.body).decode()
        return Fetched(json.loads(text) if row.kind == "json" else text, aware(row.retrieved_at), row.url), aware(row.expires_at)


def _raw_put(key: str, provider: str, url: str, kind: str, text: str, at: datetime, ttl: float) -> None:
    with Session() as s:
        s.merge(RawFetch(key=key, provider=provider, url=url, kind=kind, body=zlib.compress(text.encode(), 6),
                         retrieved_at=at, expires_at=at + timedelta(seconds=ttl)))
        s.commit()


def prune_raw(days: int = 30) -> int:
    with Session() as s:
        n = s.execute(delete(RawFetch).where(RawFetch.retrieved_at < now() - timedelta(days=days))).rowcount
        s.commit()
        return n


# ---- limits ------------------------------------------------------------------------------------------
def usage_today(provider: str) -> int:
    with Session() as s:
        row = s.get(ProviderUsage, (provider, now().date().isoformat()))
        return row.calls if row else 0


def _count(provider: str) -> None:
    with Session() as s:
        k = (provider, now().date().isoformat())
        row = s.get(ProviderUsage, k)
        if row:
            row.calls = ProviderUsage.calls + 1
        else:
            s.add(ProviderUsage(provider=k[0], day=k[1], calls=1))
        try:
            s.commit()
        except Exception:  # two first calls of the day raced
            s.rollback()


async def _respect_rate(provider: str, max_wait: float, reserve: int = 0) -> None:
    """`reserve` leaves that many requests a minute free, so background jobs never starve someone using the app."""
    p, h = PROVIDERS[provider], health[provider]
    if p.per_day and usage_today(provider) >= (p.per_day if not (provider == "bls" and p.key) else 450):
        raise SourceError(provider, f"{p.name}'s daily request allowance is used up. It resets at midnight UTC.")
    limit = p.per_minute - reserve
    # No awaits between the check and the append, so this needs no lock and never makes others queue behind a sleeper.
    while True:
        t = time.monotonic()
        while h.window and h.window[0] < t - 60:
            h.window.popleft()
        # SEC asks for no more than 10 requests a second; we stay at 8.
        burst = sum(1 for x in h.window if x > t - 1) if provider == "sec" else 0
        if len(h.window) < limit and burst < 8:
            h.window.append(t)
            return
        wait = 0.15 if burst >= 8 else h.window[len(h.window) - limit] + 60.05 - t
        if wait > max_wait:
            raise SourceError(provider, f"{p.name}'s rate limit was reached. Try again in {int(wait) + 1} seconds.")
        max_wait -= wait
        await asyncio.sleep(wait)


# ---- fetch -------------------------------------------------------------------------------------------
async def fetch(provider: str, url: str, params: dict | None = None, *, ttl: float = 300, kind: str = "json",
                headers: dict | None = None, method: str = "GET", body: dict | None = None,
                max_wait: float = 20, validate=None, store: bool = True, force: bool = False,
                reserve: int = 0) -> Fetched:
    p = PROVIDERS[provider]
    if not p.configured:
        fix = f"Add {p.env} to your .env file" + (f" (free at {p.signup})." if p.signup else ".")
        if provider == "sec":
            fix = "Set SEC_CONTACT_EMAIL in your .env file. The SEC requires a contact address; no sign-up is needed."
        raise NotConfigured(provider, f"{p.name} is not set up yet.", fix)
    purl = public_url(url, params)
    key = hashlib.sha256(f"{method}|{purl}|{json.dumps(body, sort_keys=True) if body else ''}".encode()).hexdigest()
    if not force and (hit := await _cache_get(key)):
        return hit
    async with _locks.setdefault(key, asyncio.Lock()):
        if not force and (hit := await _cache_get(key)):
            return hit
        raw = await asyncio.to_thread(_raw_get, key) if store else None
        if raw and not force and raw[1] > now():
            if not big(raw[0].data):
                await _cache_put(key, raw[0], (raw[1] - now()).total_seconds())
            return raw[0]
        try:
            f, text = await _request(provider, url, purl, params, kind, headers, method, body, max_wait, validate, reserve)
        except SourceError as e:
            if raw:
                old = Fetched(raw[0].data, raw[0].retrieved_at, raw[0].url, True, e.reason)
                return old
            raise
        if not store or len(text) < BIG:
            await _cache_put(key, f, ttl)
        if store:
            await asyncio.to_thread(_raw_put, key, provider, purl, kind, text, f.retrieved_at, ttl)
        return f


async def _request(provider, url, purl, params, kind, headers, method, body, max_wait, validate, reserve):
    p, h = PROVIDERS[provider], health[provider]
    # Feeds come from many publishers, so each site gets its own breaker and one dead publisher can't pause the rest.
    site = httpx.URL(url).host if provider == "rss" else None
    br = health[f"rss:{site}"] if site else h
    if br.open_until > time.monotonic():
        raise SourceError(provider, f"{site or p.name} is not responding. Requests are paused briefly before trying again.")
    hd = {"User-Agent": f"ATLAS-AI/1.0 ({settings().sec_contact_email or 'self-hosted research tool'})",
          "Accept-Encoding": "gzip, deflate", **(headers or {})}
    last: SourceError | None = None
    for attempt in range(3):
        await _respect_rate(provider, max_wait, reserve)
        await asyncio.to_thread(_count, provider)
        t0 = time.monotonic()
        retry_after = None
        try:
            r = await client().request(method, url, params=params, headers=hd, json=body)
        except httpx.HTTPError as e:
            last = SourceError(provider, f"{site or p.name} could not be reached ({type(e).__name__}).")
        else:
            h.latency_ms = round((time.monotonic() - t0) * 1000)
            if r.status_code == 200:
                text = r.text
                try:
                    data = json.loads(text) if kind == "json" else text
                    if validate:
                        validate(data)
                except SourceError as e:   # e.g. a limit message delivered with HTTP 200
                    _fail(h, e.reason, trip=False)
                    raise
                except ValueError:
                    e = SourceError(provider, f"{p.name} returned something that is not valid {kind.upper()}.")
                    _fail(h, e.reason)
                    raise e
                h.ok += 1
                h.consecutive = br.consecutive = 0
                h.last_ok = now()
                return Fetched(data, now(), purl), text
            if r.status_code in (401, 402, 403):
                why = {401: "rejected the API key", 402: "does not include this data on your plan",
                       403: "refused this request. The data may not be included in your plan"}[r.status_code]
                e = SourceError(provider, f"{p.name} {why}.", status=r.status_code)
                _fail(h, e.reason, trip=False)
                raise e
            if r.status_code == 404:
                raise SourceError(provider, f"{p.name} has no data for this request.", status=404)
            last = SourceError(provider, f"{site or p.name} answered with an error (HTTP {r.status_code}).", status=r.status_code)
            if r.status_code != 429 and r.status_code < 500:
                break
            ra = r.headers.get("retry-after", "")
            retry_after = float(ra) if ra.isdigit() else None
        if attempt < 2:
            delay = retry_after if retry_after is not None else 0.6 * 2 ** attempt + random.random() * 0.3
            if delay > max_wait:
                break
            await asyncio.sleep(delay)
    _fail(br, last.reason)
    if br is not h:
        _fail(h, last.reason, trip=False)
    raise last


def _fail(h: Health, reason: str, trip: bool = True) -> None:
    h.failed += 1
    h.last_error, h.last_error_at = reason, now()
    if trip:
        h.consecutive += 1
        if h.consecutive >= 4:
            h.open_until = time.monotonic() + 60


async def gather(*aws):
    """Run in parallel; SourceErrors come back as values so one dead source never sinks a page."""
    out = await asyncio.gather(*aws, return_exceptions=True)
    for o in out:
        if isinstance(o, BaseException) and not isinstance(o, SourceError):
            if not isinstance(o, Exception):
                raise o
            log.error("unexpected source failure", exc_info=o)
    return [SourceError("app", "This source's response could not be read.") if isinstance(o, Exception)
            and not isinstance(o, SourceError) else o for o in out]


def ok(x) -> bool:
    return not isinstance(x, Exception) and x is not None


def utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)
