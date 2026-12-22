import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
_d = tempfile.mkdtemp()
os.environ.update(DATABASE_URL=os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_d}/t.db", REDIS_URL=os.environ.get("TEST_REDIS_URL", ""), SEC_CONTACT_EMAIL="tests@example.com", FINNHUB_API_KEY="LEAKCANARY-fh", FMP_API_KEY="LEAKCANARY-fmp",
                  ALPHAVANTAGE_API_KEY="LEAKCANARY-av", MASSIVE_API_KEY="LEAKCANARY-ms", ANTHROPIC_API_KEY="", BACKGROUND_JOBS="false", FRED_API_KEY="", ATLAS_INTERNAL_TOKEN="")
import fake_world  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from app import http  # noqa: E402
from app.db import Base, engine, init_db  # noqa: E402

http.transport_override = fake_world.transport


@pytest.fixture(autouse=True)
def limits(monkeypatch):
    """Tests shouldn't wait on real vendors' rate limits."""
    async def quick(*a, **k):
        return None
    monkeypatch.setattr(http, "_respect_rate", quick)
    real = __import__("asyncio").sleep
    monkeypatch.setattr(http.asyncio, "sleep", lambda s: real(0))


@pytest_asyncio.fixture(autouse=True)
async def clean():
    Base.metadata.drop_all(engine)
    init_db()
    http._mem.clear(); http.health.clear()
    fake_world.down.clear(); fake_world.status.clear(); fake_world.tweak.clear(); fake_world.calls.clear()
    from app.services import company, retrieval, screener
    company._fund_cache.clear(); retrieval._index.clear(); screener._cache.clear()
    await http.close()
    http._redis = None
    if http.settings().redis_url:
        await http._r().flushdb()
    yield
    await http.close()


@pytest_asyncio.fixture
async def api():
    import httpx
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=120) as c:
        yield c
