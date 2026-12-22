"""Background work: report writing, the daily briefing, warming caches, and the weekly-or-daily screener refresh."""
import asyncio
import logging
from .agents.orchestrator import research
from .config import settings
from .db import Report, ScreenerRow, Session, aware, now
from .http import SourceError, prune_raw
from .services import briefing, economy, markets, news, screener, signals

log = logging.getLogger("atlas.jobs")
_tasks: set[asyncio.Task] = set()
_report_slots = asyncio.Semaphore(2)


def spawn(coro) -> asyncio.Task:
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return t


async def write_report(rid: int) -> None:
    async with _report_slots:
        with Session() as s:
            r = s.get(Report, rid)
            if not r:
                return
            sym, depth = r.symbol, r.depth
            r.status = "running"
            s.commit()
        prog: list[dict] = []

        async def emit(ev):
            if ev["type"] == "agent":
                prog[:] = [p for p in prog if p["name"] != ev["name"]] + [{k: ev.get(k) for k in ("name", "state", "note", "seconds")}]
                with Session() as s:
                    if row := s.get(Report, rid):
                        row.progress = list(prog)
                        s.commit()
        try:
            out = await research(f"Full research report on {sym}", depth, symbol=sym, report=True, emit=emit)
            ok_ = bool(out["sources"]) and out["symbols"]
            with Session() as s:
                if row := s.get(Report, rid):
                    row.content, row.title, row.status = out, out["title"], "ready" if ok_ else "failed"
                    row.error = None if ok_ else (out["gaps"] or ["No source returned any data."])[0]
                    s.commit()
        except Exception as e:
            log.exception("report %s failed", rid)
            with Session() as s:
                if row := s.get(Report, rid):
                    row.status, row.error = "failed", e.reason if isinstance(e, SourceError) else "The report stopped because of an unexpected error. The server log has details."
                    s.commit()


def recover() -> None:
    """A restart interrupts running reports; say so rather than leaving them spinning."""
    with Session() as s:
        for r in s.query(Report).filter(Report.status.in_(["queued", "running"])):
            r.status, r.error = "failed", "The server restarted while this report was being written. Create it again."
        s.commit()


async def _safe(name, coro):
    try:
        await coro
    except SourceError as e:
        log.info("job %s: %s", name, e)
    except Exception:
        log.exception("job %s failed", name)


async def loop() -> None:
    if not settings().background_jobs:
        return
    await asyncio.sleep(3)
    n = 0
    while True:
        if n % 10 == 0:
            await _safe("overview", markets.overview())
            await _safe("news", news.stories())
        if n % 60 == 0:
            await _safe("economy", economy.dashboard())
            await _safe("briefing", briefing.today())
            with Session() as s:
                newest = aware(s.query(ScreenerRow.retrieved_at).order_by(ScreenerRow.retrieved_at.desc()).limit(1).scalar())
            if signals.due():
                spawn(_safe("signals", signals.refresh()))
            if settings().sec_contact_email and (not newest or (now() - newest).total_seconds() > 20 * 3600):
                spawn(_safe("screener", screener.refresh()))
        if n % 1440 == 0:
            await asyncio.to_thread(prune_raw)
        n += 1
        await asyncio.sleep(60)
