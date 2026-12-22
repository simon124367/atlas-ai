# ATLAS AI

An investing research platform where every figure can show its source, its timing and whether other sources agree.

It is an educational research tool. It gives no financial advice, connects to no brokerage and places no trades.

## Start

You need [Python 3.11+](https://www.python.org/downloads/) and [Node.js 20.9+](https://nodejs.org).

```
python start.py
```

It asks for your email (the SEC requires a contact address from automated tools), installs everything, builds the app and opens http://localhost:3000. The first run takes a few minutes.

Then check every data source against the real services:

```
python start.py check
```

**Do this first.** ATLAS was built in a workspace that could not reach these services, so it has been tested against simulated responses, not live ones. The check prints `ok` or `FAIL` for each source. A `FAIL` with "unexpected shape" means a provider's format differs from its documentation and that one integration needs a fix; the rest keep working.

### With Docker, PostgreSQL and Redis

```
cp .env.example .env      # set SEC_CONTACT_EMAIL and ATLAS_INTERNAL_TOKEN
docker compose up --build
```

### Put it online

`render.yaml` sets up everything on [Render](https://render.com): the web app, a private data server and a database.

1. Run `python start.py check` on your computer first, so you publish something that works.
2. Put this folder in a **private** GitHub repository. `.gitignore` keeps your `.env` file out; check that it isn't there.
3. In Render, choose **New**, then **Blueprint**, and pick the repository. Enter a long password, your email and any API keys you have. Leave the others blank.
4. Open the `atlas-web` address and sign in.

ATLAS refuses to open online without a password, because anyone who got in would be spending your API allowances. Keep it to yourself unless you have redistribution rights for the data (see Keys).

## Keys

Keys go in `.env`, never in the browser. Restart after changing them. The Settings page shows what each one unlocks and how each source is doing.

| Key | Cost | What it adds |
|---|---|---|
| `SEC_CONTACT_EMAIL` | None, not a key | Company search, reported financials, filings, segments, earnings releases, fund holdings, screener |
| `ANTHROPIC_API_KEY` | Paid by use | Written answers, reports, briefings and story explanations. Without it, fixed rules assemble them from the same evidence |
| `FINNHUB_API_KEY` | Free tier | Stock and fund prices, peers, company news, earnings dates and estimates, sector moves |
| `MASSIVE_API_KEY` | Free tier | Daily price charts, dividends, and every price-based screener filter. Formerly Polygon.io |
| `ALPHAVANTAGE_API_KEY` | Free tier, 25 requests a day | Gold and silver, ETF costs and sectors, 20-year charts, forward P/E |
| `FRED_API_KEY` | Free | The official economic release calendar |
| `FMP_API_KEY` | Free tier | A second source for prices, longer history |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` | Free | Community mood |

These work with no key: FRED series and index closes, Treasury yields, federal debt and auctions, BLS, exchange rates, crypto and publisher headlines.

Free tiers are generally licensed for personal use. **Before offering ATLAS to other people or charging for it, get redistribution rights from each data vendor and publisher, and review the FRED terms for copyrighted series such as the S&P 500.** Set `RSS_ENABLED=false` for a commercial deployment.

## How accuracy is enforced

1. **Evidence first.** Agents can't hand each other claims. They add numbered evidence to a ledger, each item tied to something the server really fetched.
2. **Reconciliation.** The same figure from several sources is compared. Official sources win, fresher data beats stale, and a disagreement beyond the tolerance is shown to you, not averaged away. A figure from an earlier date is called outdated, not conflicting.
3. **Quality control in code.** After the report is written, software checks that every citation exists, that every figure appears in the source it cites, and that nothing promises returns or tells you to buy or sell. The AI model gets one chance to correct problems. Anything still unsupported is deleted, and the answer lists what was caught.
4. **Missing means missing.** If a source fails, you see the reason. An older saved copy is used only with a visible "saved copy" mark.

What this can't do: confirm that a correct figure is being *interpreted* well, or catch a wrong claim that contains no figure. Read the linked sources before relying on anything.

## The agents

| Agent | Does |
|---|---|
| Market Researcher | Indexes, yields, commodities, currencies, crypto, sectors |
| Company Analyst | Filings, financials, segments, risks, earnings, funds |
| News Investigator | Collects articles, groups repeats, counts independent reports |
| Economic Analyst | Indicators checked against the issuing agency, Fed announcements |
| Competitor Analyst | Side-by-side comparison. Never ranks valuation |
| Data Verification | Conflicts, stale data, filing age, balance-sheet arithmetic. Code, not a model |
| Report Writer | Writes from the ledger only |
| Quality Control | The checks in step 3 above |

With an AI key, Detailed and Deep research add a follow-up step in which the model can search inside filings and call the same data tools to close gaps.

## Known limits

- **Not connected:** Google Finance, TradingView data, Nasdaq, NYSE, Stock Analysis, Macrotrends, CompaniesMarketCap, Reuters, AP, Barron's and Stocktwits have no public API or need a paid license. ATLAS links to them. Reuters or AP stories appear only if a connected feed carries them. Bloomberg, FT, WSJ and The Economist are headlines and summaries from their RSS feeds, not full articles.
- **Index levels** are end-of-day closes from FRED. The Russell 2000 is shown through the IWM fund and labelled that way. Oil spot prices arrive several days late.
- **Forward P/E** needs analyst estimates. The screener fills it in for about 15 large companies per refresh because of the free daily limit.
- **The ISM manufacturing survey** and **Conference Board confidence index** need licenses. ATLAS uses Fed manufacturing output and University of Michigan sentiment.
- **Fund holdings** come from SEC reports that become public with a delay. Index tracking compares price changes only, without dividends.
- **Fourth-quarter and cash flow quarters** are calculated from annual and year-to-date totals, and marked. Revenue is taken from standard tags, so an unusual filer can be missing a figure. ATLAS then says "not reported".
- **Foreign companies** filing under IFRS show financials in their own currency. Ratios that mix currencies are left out.
- **Fed meeting dates** are kept in `backend/app/services/economy.py`, last checked December 21, 2026, including the revised 2027 schedule. The Fed offers no feed, so update that list when it changes.
- **Track Record, app signals.** Three fixed rules in `backend/app/services/signals.py` call hypothetical trades in 32 large companies. The backtest covers about two years minus a warm-up, on a company list chosen today, so it flatters the rules. Live signals are logged before the next market open and never edited, but ATLAS must be running each evening to log them. The AI research agents still give no buy or sell advice.
- **Track Record, your paper trades.** Only closed trades count, and backdated ones are left out by default.
- **One shared workspace.** There is an optional password (`ATLAS_PASSWORD`) but no separate user accounts. Add accounts before running it for a group.

## Development

```
cd backend  && pip install -r requirements-dev.txt && pytest
python tests/run_test_server.py            # API with invented companies, to work on the interface offline
cd frontend && npm run dev                 # set ATLAS_INTERNAL_TOKEN=test-token when using the test server
```

Layout:

```
backend/app/http.py         rate limits, retries, caching, saved copies, source health
backend/app/registry.py     every source: reliability, limits, what it unlocks
backend/app/providers/      one parser per outside service
backend/app/services/       normalizing, reconciling, screening, briefing, PDF
backend/app/agents/         ledger and quality control, team, writer, orchestrator
backend/tests/              58 tests, and the invented world they run against
frontend/app/               pages       frontend/components/   shared interface parts
```

Raw responses, normalized figures and generated analysis are stored in separate tables (`backend/app/db.py`).
