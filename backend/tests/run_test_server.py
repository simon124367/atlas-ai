"""Serve the API against the invented test world, for checking the interface:  python tests/run_test_server.py"""
import os
import sys
import tempfile
from pathlib import Path

here = Path(__file__).parent
sys.path[:0] = [str(here), str(here.parent)]
os.environ.update({"DATABASE_URL": f"sqlite:///{tempfile.mkdtemp()}/t.db", "SEC_CONTACT_EMAIL": "tests@example.com", "BACKGROUND_JOBS": "false", "REDIS_URL": "", "ANTHROPIC_API_KEY": "", "ATLAS_INTERNAL_TOKEN": "test-token",
                   **({} if "--no-keys" in sys.argv else {"FINNHUB_API_KEY": "t", "FMP_API_KEY": "t", "ALPHAVANTAGE_API_KEY": "t", "MASSIVE_API_KEY": "t"})})
import fake_world  # noqa: E402
import uvicorn  # noqa: E402
from app import http  # noqa: E402
from app.main import app  # noqa: E402

http.transport_override = fake_world.transport
fake_world.tweak["fmp_price"] = 1.03      # so there is a disagreement to look at


from app.services import signals  # noqa: E402

signals.UNIVERSE = [s for s in fake_world.PRICE if s != "SPY"]


async def _no_wait(*a, **k):
    return None
http._respect_rate = _no_wait
print("TEST DATA ONLY. Every company and figure is invented.")
uvicorn.run(app, port=int(os.environ.get("PORT", 8000)), log_level="warning")
