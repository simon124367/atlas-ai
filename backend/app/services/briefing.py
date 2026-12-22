"""The daily market briefing and the seven-question story analysis."""
import logging
from pydantic import BaseModel
from .. import llm
from ..agents.ledger import CITE, Ledger, check_text, strip_sentences
from ..agents.team import Ctx, economic_analyst, market_researcher
from ..agents.writer import SYSTEM, c
from ..db import Briefing, Session, now
from ..http import gather, ok
from ..providers.macro import ET
from . import economy, news

log = logging.getLogger("atlas.briefing")
HEADS = ["What happened in the markets", "Industries", "Company announcements", "Economic developments", "Coming up", "Market mood", "What to understand"]


class Part(BaseModel):
    heading: str
    body: str


class BriefDraft(BaseModel):
    sections: list[Part]


async def _nop(_):
    return None


async def build() -> dict:
    ctx = Ctx("daily market briefing", "quick", [], {"fed", "economy", "market"}, emit=_nop)
    st, cal, *_ = await gather(news.stories(limit=80), economy.calendar(back=1, ahead=10), market_researcher(ctx), economic_analyst(ctx))
    led = ctx.led
    evs = {}
    if ok(st):
        biz = [x for x in st["stories"] if x["status"] != "opinion"]
        top = sorted(sorted(biz, key=lambda x: x["published_at"] or "", reverse=True), key=lambda x: -x["independent_count"])[:8]
        co = [x for x in biz if "earnings" in x["categories"] or x["tickers"]][:5]
        evs["top"] = [(x, led.news(x, "Market Researcher").n) for x in top]
        evs["co"] = [(x, led.news(x, "Market Researcher").n) for x in co]
        for s in st["sources"]:
            if s["error"]:
                led.gap(f"{s['source']}: {s['error']}")
    else:
        led.gap("News: " + st.reason)
    if ok(cal):
        up = [e for e in cal["events"] if not e["occurred"] and e["importance"] >= 2][:8]
        evs["cal"] = [(e, led.add("official", f"{e['title']} is scheduled for {e['date']}{' at ' + e['time'] + ' ET' if e['time'] else ''}.", e["source"], e["url"], e["retrieved_at"], "Economic Analyst", quality=95).n) for e in up]
        for e in cal["errors"]:
            led.gap(f"{e['source']}: {e['reason']}")
    engine = "rules"
    parts = _rules(ctx, evs)
    if llm.available() and led.items:
        try:
            d = await llm.structured(SYSTEM, f"<evidence>\n{led.prompt()}\n</evidence>\n\n<not_available>\n{chr(10).join(led.gaps[:15])}\n</not_available>\n\nWrite today's market briefing with exactly these headings in order: {'; '.join(HEADS)}. One or two short paragraphs each, every one with citations. "
                                     "Describe market moves without claiming a cause unless a cited article reports it. If a section has no evidence, say so in one sentence.", BriefDraft, max_tokens=9000, effort="medium")
            parts = [(s.heading, s.body) for s in d.sections]
            engine = "ai"
        except llm.LLMError as e:
            log.warning("briefing fell back to rules: %s", e)
    out, removed = [], 0
    for h, b in parts:
        bad = {i["sentence"] for i in check_text(b, led)}
        removed += len(bad)
        b = strip_sentences(b, bad)
        ns = sorted({int(x) for g in CITE.findall(b) for x in g.split(",")})
        out.append({"heading": h, "body": b or "No connected source covered this today.", "sources": [led.get(n).public() for n in ns if led.get(n)]})
    return {"sections": out, "engine": engine, "removed": removed, "gaps": led.gaps, "generated_at": now().isoformat()}


def _rules(ctx: Ctx, ev: dict) -> list[tuple[str, str]]:
    mk = ctx.data.get("market", {})

    def move(k):
        r, n = mk[k]
        if r["change_pct"] is not None:
            return f"{r['label']} {'rose' if r['change'] >= 0 else 'fell'} {abs(r['change_pct']):.2f}%{c(n)}."
        return f"The {r['label']} yield {'rose' if r['change'] >= 0 else 'fell'} {abs(r['change']):.2f} percentage points to {r['value'].value:.2f}%{c(n)}." if r["change"] is not None else ""
    mv = " ".join(move(k) for k in ("sp500", "nasdaq", "dow", "russell", "y10", "wti", "gold", "btc") if k in mk)
    ind = ""
    if s := ctx.data.get("sectors"):
        rows, n = s
        ind = f"{rows[0]['sector']} led at {rows[0]['change_pct']:+.2f}%, followed by {rows[1]['sector'].lower()} at {rows[1]['change_pct']:+.2f}%{c(n)}. {rows[-1]['sector']} was weakest at {rows[-1]['change_pct']:+.2f}%{c(n)}." if len(rows) > 2 else ""
    bl = lambda k: "\n".join(f"- {x['lead']['title'].rstrip('.')} ({x['lead']['publisher']}{f', reported by {x_n} publishers' if (x_n := x['independent_count']) > 1 else ''}){c(n)}" for x, n in ev.get(k, []))
    ec = " ".join(f"{p.label} was {economy_fmt(p)} for {p.period}{c(n)}." for k, (p, _, n, _) in (ctx.data.get("econ") or {}).items() if k in ("core_pce", "unemployment", "fed_upper", "gdp"))
    cal = "\n".join(f"- {e['title']}, {e['date']}{' at ' + e['time'] + ' Eastern' if e['time'] else ''}{c(n)}" for e, n in ev.get("cal", []))
    mood = ""
    if "vix" in mk:
        r, n = mk["vix"]
        v = r["value"].value
        mood = f"The VIX, which reflects expected swings in the S&P 500, closed at {v:.2f}{c(n)}. " + ("Readings below about 15 are usually considered calm." if v < 15 else "That is within its usual middle range." if v < 22 else "That is above its usual range, a sign of nervousness.") + (f" It {'rose' if r['change'] >= 0 else 'fell'} {abs(r['change_pct']):.2f}% on the day{c(n)}." if r["change_pct"] is not None else "")
    fed = "\n".join(f"- {i.title}{c(n)}" for i, n in ctx.data.get("fed", []))
    return [(HEADS[0], mv), (HEADS[1], ind), (HEADS[2], bl("co")), (HEADS[3], "\n\n".join(x for x in (ec, fed) if x)), (HEADS[4], cal), (HEADS[5], mood),
            (HEADS[6], (bl("top") + "\n\n" if ev.get("top") else "") + "One day's move says little on its own. Headlines often attach a reason to a move after the fact, and the stated reason isn't always the real one.")]


def economy_fmt(p):
    from ..agents.ledger import fmt
    return fmt(p)


async def today(force: bool = False) -> dict:
    day = now().astimezone(ET).date().isoformat()
    with Session() as s:
        row = s.query(Briefing).filter_by(day=day).first()
        if row and not force:
            return row.content | {"day": day}
    content = await build()
    with Session() as s:
        row = s.query(Briefing).filter_by(day=day).first() or Briefing(day=day, content={})
        row.content, row.created_at = content, now()
        s.add(row)
        s.commit()
    return content | {"day": day}


# ---- story analysis ---------------------------------------------------------------------------------
class StoryDraft(BaseModel):
    what_happened: str
    who_is_involved: str
    confirmed: str
    uncertain: str
    why_it_matters: str
    short_term: str
    long_term: str
    watch_next: str


QUESTIONS = [("what_happened", "What happened"), ("who_is_involved", "Who is involved"), ("confirmed", "What is confirmed"), ("uncertain", "What is still uncertain"), ("why_it_matters", "Why it matters"),
             ("short_term", "Possible short-term effects"), ("long_term", "Possible long-term effects"), ("watch_next", "What to watch")]
_done: dict[str, dict] = {}


async def analyze(cl: dict) -> dict:
    if cl["id"] in _done:
        return _done[cl["id"]]
    led = Ledger()
    for a in cl["articles"][:12]:
        led.add("official" if a["kind"] == "official" else "opinion" if a["kind"] == "opinion" else "news", f"{a['publisher']}: {a['title']}. {a['summary']}", a["publisher"], a["url"], a["retrieved_at"], "News Investigator", a["published_at"])
    engine, note = "rules", "ATLAS reads the headline and summary each publisher provides in its feed, not the full article."
    r = _story_rules(cl)
    if llm.available():
        try:
            d = await llm.structured(SYSTEM, f"<evidence>\n{led.prompt()}\n</evidence>\nIndependent publishers: {cl['independent_count']}. Official source present: {cl['official']}.\n\nAnalyse this one news story for a beginner. You have only headlines and short summaries, so stay within them. "
                                     "'confirmed' holds only what an official source or at least two independent publishers state. Everything else belongs in 'uncertain'. Effects are possibilities, never predictions: use 'could' and 'may'. One to three sentences each, with citations where you use evidence.", StoryDraft, max_tokens=4000, effort="low")
            r = {k: (strip_sentences(v, {i["sentence"] for i in check_text(v, led)}) or "Not stated in the available reports.") for k, v in d.model_dump().items()}
            engine = "ai"
        except llm.LLMError as e:
            note += f" The AI model was unavailable ({e}), so this uses fixed rules."
    out = {"id": cl["id"], "answers": [{"id": k, "question": q, "answer": r[k]} for k, q in QUESTIONS], "sources": [e.public() for e in led.items], "engine": engine, "note": note, "generated_at": now().isoformat()}
    if len(_done) > 300:
        _done.pop(next(iter(_done)))
    _done[cl["id"]] = out
    return out


def _story_rules(cl: dict) -> dict:
    a, n = cl["lead"], cl["independent_count"]
    cats = [news.CATEGORIES[k] for k in cl["categories"] if k != "breaking"]
    grp = {"fed": "Interest rates", "banking": "Interest rates", "consumer": "Consumers", "energy": "Inflation"}
    g = next((grp[k] for k in cl["categories"] if k in grp), None)
    eff = economy.EFFECTS.get(g, {})
    conf = "An official source published this directly [1]." if cl["official"] else f"{n} independent publishers report the same event." if n > 1 else "Nothing yet. Only one publisher in the connected feeds has reported it."
    return {"what_happened": f"{a['title'].rstrip('.')}. {a['summary']} [1]" if a["summary"] else f"{a['title']} [1]", "who_is_involved": (f"Companies tagged by the source: {', '.join(cl['tickers'])}. " if cl["tickers"] else "") + (f"Areas: {', '.join(cats).lower()}." if cats else "The available summaries don't name an industry."),
            "confirmed": conf, "uncertain": "Details that appear in only one article, any figures the official parties haven't published, and any stated reasons for market moves.",
            "why_it_matters": "Judging significance takes interpretation. Add an AI model key for a written explanation." + (f" In general: {eff['Corporate earnings']}" if eff else ""),
            "short_term": eff.get("Volatility", "Not assessed without an AI model."), "long_term": eff.get("Business investment", "Not assessed without an AI model."),
            "watch_next": "Look for a company filing or official statement, and for a second independent report." if n < 2 and not cl["official"] else "Look for follow-up filings, official data, and corrections to early reports."}


