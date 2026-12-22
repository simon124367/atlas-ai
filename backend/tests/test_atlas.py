"""Covers the checklist in the brief: search, retrieval, reconciliation, citations, agents, exports, failures."""
import io
import json
import re
from datetime import date, datetime, timedelta, timezone
import fake_world as W
import pytest
from app import http, llm
from app.agents import orchestrator, writer
from app.agents.ledger import CITE, Ledger, check_text
from app.http import NotConfigured, SourceError
from app.models import DataPoint, NewsItem
from app.providers import sec
from app.services import company, economy, etf, markets, news, quotes, screener
from app.services.reconcile import reconcile

NOW = datetime.now(timezone.utc)


# ---- financial statements ---------------------------------------------------------------------------
async def test_annual_and_derived_quarters_add_up():
    fu = await company.fundamentals(900001)
    a = fu.annual[-1]
    q = [r for r in fu.quarterly if a["start"] <= r["start"] and r["end"] <= a["end"]]
    assert len(q) == 4
    for m in ("revenue", "net_income", "operating_cash_flow", "capex", "free_cash_flow"):
        assert sum(r["cells"][m]["value"] for r in q) == pytest.approx(a["cells"][m]["value"], abs=4), m
    q4 = q[-1]
    assert q4["period"].startswith("Q4") and q4["cells"]["revenue"]["basis"] == "calculated"
    assert q[0]["cells"]["revenue"]["basis"] == "actual"


async def test_every_reported_cell_links_to_its_filing():
    fu = await company.fundamentals(900001)
    for r in fu.annual + fu.quarterly:
        for m, c in r["cells"].items():
            assert c is None or c["url"].startswith("https://www.sec.gov/Archives/edgar/data/900001/"), m


async def test_split_is_flagged_and_eps_growth_withheld():
    fu = await company.fundamentals(900001)
    i = next(i for i, r in enumerate(fu.annual) if r["period"] == f"FY{W.Y - 2}")
    assert "split" in fu.annual[i]["split_warning"] and fu.annual[i]["cells"]["eps_growth"] is None


async def test_restated_figure_wins_and_says_so():
    fu = await company.fundamentals(900002)
    c = next(r for r in fu.annual if r["period"] == f"FY{W.Y - 2}")["cells"]["revenue"]
    assert "Restated" in c["note"]


async def test_ttm_and_ratios():
    fu = await company.fundamentals(900003)
    s = fu.summary()
    last4 = fu.quarterly[-4:]
    assert s["revenue"].value == pytest.approx(sum(r["cells"]["revenue"]["value"] for r in last4))
    assert s["net_margin"].value == pytest.approx(12, abs=.01) and s["roe"].basis == "calculated"
    assert s["total_debt"].value > 0 and s["debt_to_equity"].unit == "ratio"


async def test_no_pe_for_a_company_losing_money():
    fu = await company.fundamentals(900004)
    v = await company.valuation("LOSS", fu)
    assert "pe" not in v["metrics"]
    assert "lost money" in next(m for m in v["missing"] if m.metric == "pe").reason


async def test_segments_text_and_risks():
    b = await company.business("TLSC")
    seg = b["segments"]["segment"]
    assert [s["name"] for s in seg] == ["Data Center", "Consumer Devices"]
    assert seg[0]["value"] == pytest.approx(28e9, rel=.001) and seg[0]["growth"] == pytest.approx(52, abs=.1)
    assert {"United States", "Taiwan"} <= {g["name"] for g in b["segments"]["geography"]}
    assert "designs invented products" in b["description"] and len(b["risks"]) == 4


async def test_earnings_release_guidance_is_separate_from_results():
    e = await company.earnings("TLSC")
    r = e["release"]
    assert any("$14.0 billion" in g for g in r["guidance"]) and not any("forward-looking" in g for g in r["guidance"])
    assert "said Alex Example" in r["commentary"][0]
    assert any("inventory charge" in n for n in r["negative"])
    assert e["next"]["date"] > date.today().isoformat() and e["surprises"]["rows"][0]["estimate"] == 1.5


# ---- disagreement between sources -------------------------------------------------------------------
def dp(v, pid, as_of="2026-01-05", fresh="eod"):
    return DataPoint(metric="m", label="M", value=v, provider=pid, source=pid, as_of=as_of, freshness=fresh)


def test_reconcile_prefers_official_and_reports_conflict():
    b = reconcile([dp(100, "finnhub"), dp(110, "treasury")], 1)
    assert b.provider == "treasury" and b.conflict["has_conflict"] and b.conflict["checked_against"][0]["status"] == "conflict"


def test_reconcile_treats_older_figure_as_outdated_not_conflicting():
    b = reconcile([dp(100, "treasury", "2026-01-02"), dp(110, "fred", "2026-01-05")], 1)
    assert b.provider == "fred" and not b.conflict["has_conflict"] and b.conflict["checked_against"][0]["status"] == "outdated"


def test_reconcile_never_prefers_a_stale_copy():
    assert reconcile([dp(1, "treasury", fresh="stale"), dp(1, "fmp")], 1).provider == "fmp"


async def test_price_conflict_reaches_the_user(api):
    W.tweak["fmp_price"] = 1.06
    p = (await api.get("/api/stocks/TLSC")).json()["valuation"]["quote"]["price"]
    assert p["conflict"]["has_conflict"] and p["conflict"]["checked_against"][0]["difference_pct"] == pytest.approx(6, abs=.1)


# ---- failure handling -------------------------------------------------------------------------------
async def test_source_down_without_copy_is_an_error_not_a_number(api):
    W.down.update({"finnhub.io", "financialmodelingprep.com", "api.massive.com", "www.alphavantage.co"})
    r = (await api.get("/api/stocks/TLSC")).json()
    assert r["valuation"]["quote"] is None and "market_cap" not in r["valuation"]["metrics"]
    assert r["valuation"]["summary"]["revenue"]["value"] > 0      # filings still work
    assert any("could not be reached" in e["reason"] for e in r["valuation"]["errors"])


async def test_old_copy_is_labelled_stale():
    a, f = await economy.macro.fred_series("SP500", "2026-01-01", ttl=0)
    assert not f.stale
    W.down.add("fred.stlouisfed.org")
    b, g = await economy.macro.fred_series("SP500", "2026-01-01", ttl=0)
    assert g.stale and g.retrieved_at == f.retrieved_at and b == a


async def test_retries_then_circuit_breaker():
    W.status["finnhub.io"] = 503
    for _ in range(4):
        with pytest.raises(SourceError):
            await quotes.market.fh_quote("TLSC")
    n = len(W.calls)
    assert n == 12          # three tries each
    with pytest.raises(SourceError, match="paused"):
        await quotes.market.fh_quote("TLSC")
    assert len(W.calls) == n


async def test_rejected_key_is_not_retried():
    W.status["finnhub.io"] = 401
    with pytest.raises(SourceError, match="rejected the API key"):
        await quotes.market.fh_quote("TLSC")
    assert len(W.calls) == 1


async def test_quote_falls_back_to_another_provider():
    W.down.add("finnhub.io")
    q = await quotes.quote("TLSC")
    assert q["price"].provider == "fmp"


async def test_missing_key_explains_the_fix(monkeypatch):
    monkeypatch.setattr(http.settings(), "finnhub_api_key", "")
    with pytest.raises(NotConfigured) as e:
        await quotes.market.fh_quote("TLSC")
    assert "FINNHUB_API_KEY" in e.value.fix


async def test_keys_never_leak(api, caplog):
    out = ""
    for u in ("/api/providers", "/api/stocks/TLSC", "/api/market/overview", "/api/etfs/compare?symbols=FNDX", "/api/stocks/TLSC/news"):
        out += (await api.get(u)).text
    from app.db import RawFetch, Session
    with Session() as s:
        out += " ".join(r.url for r in s.query(RawFetch))
    assert "LEAKCANARY" not in out + caplog.text


async def test_internal_token(api, monkeypatch):
    monkeypatch.setattr(http.settings(), "atlas_internal_token", "s3")
    assert (await api.get("/api/prefs")).status_code == 401
    assert (await api.get("/api/prefs", headers={"x-atlas-token": "s3"})).status_code == 200


# ---- markets, economy, funds ------------------------------------------------------------------------
async def test_overview_has_every_indicator_with_provenance():
    o = await markets.overview()
    assert {r["id"] for r in o["rows"]} == set(markets.BOARD)
    for r in o["rows"]:
        assert "error" not in r, r
        v = r["value"]
        assert v.source and v.retrieved_at and v.as_of and v.freshness and r["prev_close"] is not None
    y10 = next(r for r in o["rows"] if r["id"] == "y10")
    assert y10["change_pct"] is None and y10["value"].conflict     # points, not percent; checked against FRED


async def test_overview_survives_dead_sources():
    W.down.update({"fred.stlouisfed.org", "api.coingecko.com"})
    rows = {r["id"]: r for r in (await markets.overview())["rows"]}
    assert "error" in rows["sp500"] and "error" in rows["btc"] and "value" in rows["y10"]


async def test_economy_cross_checks_and_yoy():
    d = {i["id"]: i for i in (await economy.dashboard())["indicators"]}
    assert d["cpi"]["latest"].value == pytest.approx(2.9, abs=.01)
    assert d["cpi"]["latest"].conflict["checked_against"] and not d["cpi"]["latest"].conflict["has_conflict"]
    assert d["debt"]["latest"].value > 3e13 and all("latest" in i for i in d.values())


async def test_calendar():
    c = await economy.calendar(ahead=60)
    kinds = {e["kind"] for e in c["events"]}
    assert {"cpi", "pce", "auction", "earnings"} <= kinds and not c["errors"]
    for e in c["events"]:
        assert e["source"] and isinstance(e["occurred"], bool)
    assert [e["date"] for e in c["events"]] == sorted(e["date"] for e in c["events"])


async def test_etf_compare():
    c = await etf.compare(["FNDX", "FNDQ"])
    a = c["funds"][0]
    assert a["portfolio"]["count"] == 64 and sum(x["weight"] for x in a["portfolio"]["countries"]) == pytest.approx(100, abs=.1)
    assert a["facts"]["expense_ratio"].value == pytest.approx(.03) and not a["facts"]["expense_ratio"].conflict["has_conflict"]
    assert any("charges the least" in n for n in c["notes"]) and a["distributions"]["rows"]


def test_returns_leave_uncovered_windows_empty():
    pts = [((date(2026, 1, 1) + timedelta(days=i)).isoformat(), 100 + i) for i in range(100)]
    r = {x["window"]: x["pct"] for x in quotes.returns(pts)}
    assert r["3M"] is not None and r["1Y"] is None and r["5Y"] is None and r["Max"] == pytest.approx(99)


# ---- screener ---------------------------------------------------------------------------------------
async def test_screener_end_to_end(api):
    await screener.refresh()
    assert screener.state["error"] is None, screener.state
    m = (await api.get("/api/screener/meta")).json()
    assert m["companies"] == 5 and "Technology" in m["sectors"] and all(f["available"] for f in m["fields"]), [f for f in m["fields"] if not f["available"]]
    r = (await api.post("/api/screener/run", json={"filters": [{"field": "revenue_growth", "min": 5}, {"field": "net_margin", "min": 5}]})).json()
    assert {x["symbol"] for x in r["rows"]} == {"TLSC", "MKWL", "FIXB"}
    assert all(x["net_margin"]["source"] and x["net_margin"]["retrieved_at"] for x in r["rows"])
    r = (await api.post("/api/screener/run", json={"filters": [{"field": "pe", "max": 1000}]})).json()
    assert "LOSS" not in {x["symbol"] for x in r["rows"]} and r["excluded_missing_data"] == 1
    s = (await api.post("/api/screener/saved", json={"name": "Growers", "config": {"filters": [{"field": "roe", "min": 1}]}})).json()
    assert (await api.get("/api/screener/saved")).json()[0]["config"]["filters"][0]["field"] == "roe"
    assert (await api.delete(f"/api/screener/saved/{s['id']}")).status_code == 200


# ---- news -------------------------------------------------------------------------------------------
def art(t, pub, s="", h=1, kind="news"):
    return NewsItem(id=t[:8] + pub, title=t, url=f"https://x/{pub}/{t[:5]}", publisher=pub, summary=s, published_at=NOW - timedelta(hours=h), retrieved_at=NOW, provider="rss", kind=kind)


def test_clustering_and_independence():
    same = "Acme Rockets wins lunar cargo contract from space agency"
    items = [art(same, "A", "(Reuters) Acme Rockets won a lunar cargo contract"), art(same, "B", "(Reuters) Acme Rockets won a lunar cargo contract"), art("Space agency picks Acme Rockets for lunar cargo contract", "C", "The award covers four flights"), art("Wheat prices jump on drought", "A"), art("Central bank holds rates steady", "B")]
    cl = news.cluster(items)
    big = next(c for c in cl if c["article_count"] > 1)
    assert big["article_count"] == 3 and big["independent_count"] == 2 and len(cl) == 3   # the wire copy counts once


async def test_company_news(api):
    r = (await api.get("/api/stocks/TLSC/news")).json()
    top = r["stories"][0]
    assert top["article_count"] == 4 and top["status"] == "corroborated"
    a = (await api.post(f"/api/news/{top['id']}/analyze")).json()
    assert len(a["answers"]) == 8 and a["engine"] == "rules" and a["sources"][0]["url"]


# ---- quality control --------------------------------------------------------------------------------
def test_quality_control_catches_inventions():
    led = Ledger()
    led.add("filing", "TLSC revenue: $40.00 billion, FY2025.", "SEC EDGAR", "u", NOW, "x", data={"value": 40.0e9})
    ok = "Revenue was $40 billion [1]."
    assert check_text(ok, led) == []
    kinds = lambda t: {i["type"] for i in check_text(t, led)}
    assert kinds("Revenue was $47 billion [1].") == {"unsupported number"}
    assert kinds("Margins hit 62%.") == {"missing citation"}
    assert kinds("Growth continued [7].") == {"bad citation"}
    assert kinds("This is a risk-free investment.") == {"misleading"} and kinds("Investors should buy the shares.") == {"misleading"}
    assert kinds("Dividends are not guaranteed.") == set()
    assert kinds("The S&P 500, the Nasdaq-100 and the Russell 2000 track different groups of companies.") == set()


# ---- agents and chat --------------------------------------------------------------------------------
def events(text):
    return [json.loads(x[6:]) for x in text.split("\n\n") if x.startswith("data: ")]


async def ask(api, q, depth="quick", sid=None):
    ev = events((await api.post("/api/research", json={"question": q, "depth": depth, "session_id": sid})).text)
    assert ev[-1]["type"] == "answer", ev[-1]
    return ev, ev[-1]["answer"], ev[-1]["session_id"]


async def test_all_eight_agents_collaborate(api):
    ev, a, _ = await ask(api, "Research TLSC", "detailed")
    done = {t["name"] for t in a["trace"] if t["state"] == "done"}
    assert {"Company Analyst", "News Investigator", "Competitor Analyst", "Economic Analyst", "Data Verification Agent", "Report Writer", "Quality Control Agent"} <= done
    assert a["engine"] == "rules" and a["qc"]["found"] == [], a["qc"]
    cited = {int(x) for s in a["sections"] for g in CITE.findall(s["body"]) for x in g.split(",")}
    assert cited and cited <= {s["n"] for s in a["sources"]}
    assert all(s["retrieved_at"] and s["source"] for s in a["sources"])
    _, m, _ = await ask(api, "What happened in the markets today?")
    assert "Market Researcher" in {t["name"] for t in m["trace"]}


async def test_followup_remembers_company(api):
    _, a, sid = await ask(api, "What are the biggest risks facing Testline Semiconductor?")
    assert a["symbols"] == ["TLSC"] and "customers" in a["sections"][0]["body"]
    _, b, _ = await ask(api, "Summarize its latest earnings", sid=sid)
    assert b["symbols"] == ["TLSC"] and any("quarter" in s["heading"] for s in b["sections"])
    msgs = (await api.get(f"/api/sessions/{sid}")).json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"] * 2


async def test_concept_question_needs_no_sources(api):
    _, a, _ = await ask(api, "Explain what P/E means")
    assert "share price" in a["sections"][0]["body"] and a["sources"] == []
    _, a, _ = await ask(api, "Explain why a company's revenue increased while its profit decreased.")
    assert "costs grow faster" in a["sections"][0]["body"]


async def test_unknown_company_is_not_invented(api):
    _, a, _ = await ask(api, "Research $ZZZZ")
    assert not a["symbols"] and not any("ZZZZ reported" in s["body"] for s in a["sections"])


async def test_ai_draft_is_corrected_then_stripped(api, monkeypatch):
    """A model that invents figures: the first revision fixes one, and code removes the other."""
    seen = []

    async def fake(system, prompt, cls, **k):
        seen.append(cls.__name__)
        if cls is orchestrator.Plan:
            return orchestrator.Plan(symbols=["TLSC"], topics=["earnings"], category="none")
        first = seen.count("Draft") == 1
        n = re.search(r"\[(\d+)\] \(filing[^)]*\) TLSC revenue: (\$[\d.]+ billion)", prompt)
        good = f"Revenue was {n[2]} [{n[1]}]."
        return writer.Draft(title="T", sections=[writer.Section(heading="A", body=good + (" Profit was $999 billion [1]." if first else "") + " Market share is 87%.")], uncertainty="Some.", follow_ups=["x"])

    async def loop(*a, **k):
        return "notes"
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "structured", fake)
    monkeypatch.setattr(llm, "tool_loop", loop)
    _, a, _ = await ask(api, "How is TLSC doing?", "detailed")
    body = a["sections"][0]["body"]
    assert a["engine"] == "ai" and "Revenue was" in body and "999" not in body and "87%" not in body
    assert a["qc"] | {"found": None, "checked": None} == {"found": None, "checked": None, "fixed": 1, "removed": 1}


async def test_ai_failure_falls_back_openly(api, monkeypatch):
    async def boom(*a, **k):
        raise llm.LLMError("The AI model could not be reached.")
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "structured", boom)
    _, a, _ = await ask(api, "Research TLSC")
    assert a["engine"] == "rules" and "unavailable" in a["engine_note"] and a["sections"]


async def test_agent_tools(monkeypatch):
    from app.agents.team import Ctx, tool_runner

    async def nop(_):
        pass
    c = Ctx("q", "detailed", [], set(), emit=nop)
    run = tool_runner(c)
    t = await run("search_filings", {"symbol": "TLSC", "query": "inventory purchase commitments"})
    assert "purchase commitments" in t and c.led.items[0].url
    assert "Core PCE" in await run("get_economic_indicator", {"id": "core_pce"})
    assert "held 64 positions" in await run("get_fund", {"symbol": "FNDX"})
    assert "TLSC" in await run("get_earnings", {"symbol": "TLSC"})
    assert await run("nope", {}) == "Unknown tool."


# ---- the Claude API wire format ---------------------------------------------------------------------
async def test_llm_request_shape(monkeypatch):
    """Runs the real SDK against a local transport and checks what goes over the wire."""
    import anthropic
    import httpx2 as httpx
    bodies = []

    def sse(blocks, stop):
        ev = [("message_start", {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "model": "x", "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 5, "output_tokens": 0}}})]
        for i, (start, delta) in enumerate(blocks):
            ev += [("content_block_start", {"type": "content_block_start", "index": i, "content_block": start}), ("content_block_delta", {"type": "content_block_delta", "index": i, "delta": delta}), ("content_block_stop", {"type": "content_block_stop", "index": i})]
        ev += [("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 9}}), ("message_stop", {"type": "message_stop"})]
        return "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in ev)
    text = lambda t: sse([({"type": "text", "text": ""}, {"type": "text_delta", "text": t})], "end_turn")

    def h(req):
        b = json.loads(req.content)
        bodies.append(b)
        if b.get("tools") and len(b["messages"]) == 1:
            out = sse([({"type": "tool_use", "id": "t1", "name": "get_news", "input": {}}, {"type": "input_json_delta", "partial_json": '{"symbol":"TLSC"}'})], "tool_use")
        elif b.get("tools"):
            out = text("done")
        else:
            out = text("not json" if len(bodies) == 1 else '{"symbols":["TLSC"],"topics":["news"],"category":"none"}')
        return httpx.Response(200, text=out, headers={"content-type": "text/event-stream"})
    monkeypatch.setattr(llm, "_client", anthropic.AsyncAnthropic(api_key="k", http_client=httpx.AsyncClient(transport=httpx.MockTransport(h))))
    p = await llm.structured("s", "p", orchestrator.Plan, effort="low")
    assert p.symbols == ["TLSC"] and len(bodies) == 2          # invalid JSON is retried once
    f = bodies[0]["output_config"]
    assert f["format"]["type"] == "json_schema" and f["format"]["schema"]["additionalProperties"] is False and f["effort"] == "low"
    assert not {"temperature", "top_p", "tool_choice", "thinking"} & set(bodies[0])

    async def run(name, args):
        return f"{name} {args['symbol']}"
    assert await llm.tool_loop("s", "p", [{"name": "get_news", "description": "d", "input_schema": {"type": "object", "properties": {"symbol": {"type": "string"}}}}], run) == "done"
    assert bodies[-1]["messages"][-1]["content"][0]["content"] == "get_news TLSC"


# ---- reports, portfolio, watchlist ------------------------------------------------------------------
async def test_report_and_pdf(api):
    from app import jobs
    from pypdf import PdfReader
    rid = (await api.post("/api/reports", json={"symbol": "TLSC", "depth": "deep"})).json()["id"]
    import asyncio
    await asyncio.gather(*list(jobs._tasks))
    r = (await api.get(f"/api/reports/{rid}")).json()
    assert r["status"] == "ready", r["error"]
    assert [s["heading"] for s in r["content"]["sections"]] == writer.REPORT_SECTIONS and r["content"]["qc"]["found"] == []
    pdf = await api.get(f"/api/reports/{rid}/pdf")
    t = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
    assert "Source bibliography" in t and "Retrieved" in t and "not a licensed financial adviser" in t and "Side by side" in t


async def test_paper_portfolio(api):
    for s, n, p in (("TLSC", 10, 100), ("SMPL", 5, 60)):
        assert (await api.post("/api/portfolio", json={"symbol": s, "quantity": n, "price": p})).status_code == 201
    sc = (await api.get("/api/portfolio")).json()["scenarios"][0]
    assert sc["value"] == pytest.approx(10 * 184.2 + 5 * 58.3) and sc["gain"] == pytest.approx(sc["value"] - 1300)
    assert sum(a["weight"] for a in sc["allocation"]) == pytest.approx(100) and any("TLSC is" in n for n in sc["notes"])
    assert (await api.post("/api/portfolio", json={"symbol": "NOPE", "quantity": 1, "price": 1})).status_code == 404
    assert (await api.post("/api/portfolio", json={"symbol": "TLSC", "quantity": -1, "price": 1})).status_code == 422


async def test_watchlist(api):
    await api.post("/api/watchlist", json={"symbol": "TLSC"})
    w = (await api.get("/api/watchlist")).json()["items"][0]
    assert w["quote"]["price"]["value"] == 184.2 and w["results"]["revenue"] and w["next_earnings"]["date"] and w["news"] and len(w["returns"]) == 3
    assert (await api.delete("/api/watchlist/TLSC")).status_code == 200 and (await api.get("/api/watchlist")).json()["items"] == []


async def test_search(api):
    f = lambda q: api.get("/api/search", params={"q": q})
    assert (await f("tlsc")).json()["results"][0]["symbol"] == "TLSC"
    assert (await f("sampleton")).json()["results"][0]["symbol"] == "SMPL"
    assert (await f("FNDX")).json()["results"][0]["type"] == "fund"


async def test_briefing_has_sources_beside_sections(api):
    b = (await api.get("/api/market/briefing")).json()
    assert len(b["sections"]) == 7
    for s in b["sections"][:6]:
        assert s["sources"], s["heading"]
    assert b["removed"] == 0


async def test_sec_section_parser_skips_table_of_contents():
    t = sec.to_text(W.tenk(900001))
    assert len(sec.section(t, "business")) > 300 and "customers account" in sec.section(t, "risks")


async def test_background_work_never_blocks_people(monkeypatch):
    """A bulk job waiting for its next slot must not hold up an interactive request."""
    import asyncio
    import importlib.util
    spec = importlib.util.find_spec("app.http")
    ns = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ns)          # a clean copy, without the test-suite's shortcut
    for _ in range(3):
        await ns._respect_rate("massive", 1, reserve=2)
    bulk = asyncio.create_task(ns._respect_rate("massive", 120, reserve=2))
    await asyncio.sleep(0)
    await asyncio.wait_for(ns._respect_rate("massive", 1), 1)
    bulk.cancel()
    await ns._respect_rate("massive", 1)
    with pytest.raises(Exception, match="rate limit"):
        await ns._respect_rate("massive", 1)


async def test_ties_are_not_ranked():
    c = await company.compare(["TLSC", "MKWL", "SMPL"])
    assert "gross_margin" not in c["ranks"] and c["ranks"]["net_margin"] == {"TLSC": 1, "SMPL": 2, "MKWL": 3}


def test_rising_costs_are_not_listed_as_good_news():
    r = company.extract_release("Operating expenses increased 22% from a year ago as the company hired more engineers.\nRevenue increased 9% from a year ago, helped by strong demand for services.")
    assert len(r["positive"]) == 1 and r["positive"][0].startswith("Revenue")


async def test_one_dead_publisher_does_not_pause_the_others():
    W.down.add("www.ft.com")
    for _ in range(5):
        with pytest.raises(SourceError, match="www.ft.com"):
            await news.feeds.rss("Financial Times", "https://www.ft.com/markets?format=rss", "news")
    assert await news.feeds.rss("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "news")


# ---- track record -----------------------------------------------------------------------------------
async def _trade(api, sym, qty, price, close=None, **k):
    i = (await api.post("/api/portfolio", json={"symbol": sym, "quantity": qty, "price": price, **k})).json()["id"]
    return i, await api.post(f"/api/portfolio/{i}/close", json={} if close is None else close)


async def test_track_record_math(api):
    from app.services.track import wilson
    ago = lambda n: (date.today() - timedelta(days=n)).isoformat()
    _, r = await _trade(api, "TLSC", 10, 100)                       # closes at the 184.20 quote: a win
    assert r.status_code == 201 and r.json()["price"] == 184.2 and r.json()["source"] == "Finnhub"
    await _trade(api, "SMPL", 100, 80, {"price": 60})                # a bigger loss
    await _trade(api, "MKWL", 1, 50, {"price": 55})                  # a win
    await _trade(api, "TLSC", 1, 10, opened_on=ago(200))             # entered with hindsight
    d = (await api.get("/api/track-record")).json()
    s = d["views"]["fair"]["stats"]
    assert (s["count"], s["wins"], s["losses"]) == (3, 2, 1) and s["win_rate"] == pytest.approx(66.667, abs=.01)
    assert s["total"] == pytest.approx(842 - 2000 + 5) and s["profit_factor"] == pytest.approx(847 / 2000)
    assert not s["enough"] and any("too few" in n for n in d["views"]["fair"]["notes"]) and any("does not mean making money" in n for n in d["views"]["fair"]["notes"])
    assert d["hindsight"] == 1 and d["views"]["all"]["stats"]["count"] == 4
    old = next(t for t in d["trades"] if t["hindsight"])
    assert old["market_pct"] is not None and d["views"]["all"]["stats"]["market_compared"] == 1
    assert d["views"]["fair"]["curve"][-1]["v"] == pytest.approx(s["total"])
    assert wilson(5, 10) == pytest.approx((23.66, 76.34), abs=.01)


async def test_track_record_partial_close_and_removals(api):
    i, r = await _trade(api, "TLSC", 10, 100, {"quantity": 4})
    assert r.status_code == 201 and (await api.get("/api/portfolio")).json()["scenarios"][0]["holdings"][0]["quantity"] == 6
    assert (await api.post(f"/api/portfolio/{i}/close", json={"quantity": 7})).status_code == 422
    assert (await api.post(f"/api/portfolio/{i}/close", json={"closed_on": "2020-01-01", "price": 5})).status_code == 422
    d = (await api.get("/api/track-record")).json()
    assert d["open"] == {"count": 1, "priced": 1, "up": 1, "gain": pytest.approx(505.2)}
    await api.delete(f"/api/portfolio/{i}")
    d = (await api.get("/api/track-record")).json()
    assert d["removed"] == 1 and d["views"]["fair"]["stats"]["count"] == 1      # counted, never scored


async def test_track_record_survives_missing_sources(api):
    assert (await api.get("/api/track-record")).json()["views"]["fair"]["stats"] == {"count": 0}
    await _trade(api, "TLSC", 1, 100, {"price": 120}, opened_on=(date.today() - timedelta(days=60)).isoformat())
    W.down.update({"fred.stlouisfed.org"})
    d = (await api.get("/api/track-record")).json()
    assert d["benchmark"]["error"] and d["trades"][0]["market_pct"] is None and d["views"]["all"]["stats"]["win_rate"] == 100


# ---- rule-based signals -----------------------------------------------------------------------------
def _path(closes, start=date(2025, 1, 1)):
    out, d = [], start
    for i, c in enumerate(closes):
        while d.weekday() > 4:
            d += timedelta(days=1)
        out.append({"t": d.isoformat(), "o": closes[i - 1] if i else c, "h": c, "l": c, "c": c, "v": 1})
        d += timedelta(days=1)
    return out


def test_signals_never_look_ahead():
    """Cutting off the future must not change any decision already made."""
    from app.services.signals import RULES, Rule
    bars = [{"t": str(i), "o": c, "c": c} for i, c in enumerate(W.walk("look", 100, 480, .02))]
    for rule in RULES:
        whole = Rule(bars).trades(rule)
        assert whole, rule
        for cut in (200, 260, 333, 410):
            part = Rule(bars[:cut]).trades(rule)
            assert [t["signal"] for t in part] == [t["signal"] for t in whole if t["signal"] < cut][: len(part)]
            assert [t["exit"] for t in part if t["exit"]] == [t["exit"] for t in whole if t["exit"] and t["exit"] < cut]
        for t in whole:
            assert t["entry"] in (None, t["signal"] + 1) and (t["exit"] is None or t["exit"] > t["entry"])


def test_breakout_enters_and_exits_at_the_next_open():
    from app.services.signals import Rule
    closes = [100.0] * 160 + [101.0] + [110.0] * 25 + [90.0] * 5
    t = Rule(_path(closes)).trades("breakout")[0]
    assert (t["signal"], t["entry"], t["exit"]) == (160, 161, 187)


def test_followable_needs_logging_before_the_open():
    from app.services.signals import followable
    from zoneinfo import ZoneInfo
    et = lambda *a: datetime(*a, tzinfo=ZoneInfo("America/New_York"))
    assert followable("2026-12-18", et(2026, 12, 21, 9, 0)) and not followable("2026-12-18", et(2026, 12, 21, 9, 31))   # Friday to Monday


async def test_signal_record_end_to_end(api, monkeypatch):
    from app.services import signals
    monkeypatch.setattr(signals, "UNIVERSE", [s for s in W.PRICE if s != "SPY"])
    await signals.refresh()
    assert signals.state["error"] is None
    d = (await api.get("/api/signals")).json()
    s = d["views"]["backtest"]["stats"]
    done = [t for t in d["closed"] if not t["live"]]
    assert s["count"] >= 30 and s["wins"] + s["losses"] + s["flat"] == s["count"] and d["views"]["backtest"]["chance"]["win_rate"] > 0
    for t in done:
        assert t["gain_pct"] == pytest.approx((t["close_price"] / t["open_price"] - 1) * 100 - signals.COST) and t["opened_on"] > t["signal_day"] and t["closed_on"] > t["opened_on"]
    n = s["count"]
    await signals.refresh()       # running again must not duplicate anything
    assert (await api.get("/api/signals")).json()["views"]["backtest"]["stats"]["count"] == n
    one = (await api.get("/api/signals?strategy=trend")).json()
    assert {t["strategy"] for t in one["closed"]} <= {"trend"}


async def test_live_signals_are_logged_first_and_never_rewritten():
    from app.db import ModelTrade, Session
    from app.services import signals
    up = [100.0] * 160 + [101.0]
    bars = _path(up)
    night = datetime.fromisoformat(bars[-1]["t"] + "T23:00:00+00:00")
    signals._save("TLSC", bars, night)
    get = lambda: [(t.live, t.signal_day, t.entry_price, t.exit_price, t.result_pct) for t in Session().query(ModelTrade).filter_by(strategy="breakout")]
    assert get() == [(True, bars[-1]["t"], None, None, None)]
    more = _path(up + [110.0] * 25 + [90.0] * 5)
    signals._save("TLSC", more, NOW)
    live = [x for x in get() if x[0]]
    assert len(live) == 1 and live[0][4] == pytest.approx((90 / 101 - 1) * 100 - signals.COST)     # a loss, and it stays on record
    signals._save("TLSC", _path([50.0] * 191), NOW)
    assert [x for x in get() if x[0]] == live
    signals._save("MKWL", bars, night + timedelta(days=9))      # found too late to act on
    assert not Session().query(ModelTrade).filter_by(symbol="MKWL", strategy="breakout").one().live


async def test_signals_need_prices(monkeypatch, api):
    from app.services import signals
    monkeypatch.setattr(signals, "UNIVERSE", ["TLSC", "MKWL"])
    W.down.update({"api.massive.com"})
    await signals.refresh()
    d = (await api.get("/api/signals")).json()
    assert d["state"]["error"] and d["views"]["backtest"]["stats"] == {"count": 0} and d["open"] == []


async def test_large_responses_stay_out_of_memory(monkeypatch):
    monkeypatch.setattr(http.settings(), "redis_url", "")
    fu = await company.fundamentals(900001)
    await sec.company_facts(900001)
    assert fu.annual and not fu.raw and not any(isinstance(f.data, dict) and "facts" in f.data for _, f in http._mem.values() if len(str(f.data)) > http.BIG)
    n = len(W.calls)
    assert (await sec.company_facts(900001)).data["entityName"] and len(W.calls) == n     # served from the database, not fetched again
