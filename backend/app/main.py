import hmac
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from . import http, jobs
from .config import settings
from .db import init_db
from .http import SourceError
from .routes.api import r

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)   # its request lines include query strings, and so API keys


@asynccontextmanager
async def life(app: FastAPI):
    init_db()
    jobs.recover()
    t = jobs.spawn(jobs.loop())
    yield
    t.cancel()
    await http.close()


app = FastAPI(title="ATLAS AI", version="1.0.0", lifespan=life)
app.include_router(r)


@app.middleware("http")
async def guard(req: Request, call_next):
    tok = settings().atlas_internal_token
    if tok and req.url.path != "/api/health" and not hmac.compare_digest(req.headers.get("x-atlas-token", "").encode(), tok.encode()):
        return JSONResponse({"error": "Not allowed."}, 401)
    return await call_next(req)


@app.exception_handler(SourceError)
async def source_error(_, e: SourceError):
    return JSONResponse({"error": e.reason, "fix": e.fix, "provider": e.provider}, 404 if e.status == 404 else 503)
