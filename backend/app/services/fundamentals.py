"""Turns raw XBRL company facts into clean annual, quarterly and trailing-twelve-month figures.

Companies report cash flow year-to-date and skip a separate fourth quarter, so quarterly figures often
have to be derived. Everything derived is marked `calculated`; everything else links to the filing it is from.
"""
from collections import defaultdict
from datetime import date, datetime
from ..models import DataPoint
from ..providers.sec import filing_url

# metric: (label, unit kind, period type, us-gaap tags by preference, ifrs tags)
METRICS: dict[str, tuple[str, str, str, list[str], list[str]]] = {
    "revenue": ("Revenue", "money", "flow", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense", "SalesRevenueGoodsNet"],
        ["Revenue", "RevenueFromContractsWithCustomers"]),
    "cost_of_revenue": ("Cost of revenue", "money", "flow", ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"], ["CostOfSales"]),
    "gross_profit": ("Gross profit", "money", "flow", ["GrossProfit"], ["GrossProfit"]),
    "operating_income": ("Operating income", "money", "flow", ["OperatingIncomeLoss"], ["ProfitLossFromOperatingActivities"]),
    "net_income": ("Net income", "money", "flow", ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
        ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"]),
    "eps": ("Diluted earnings per share", "per_share", "flow", ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"],
        ["DilutedEarningsLossPerShare", "BasicEarningsLossPerShare"]),
    "diluted_shares": ("Diluted shares", "shares", "avg", ["WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfShareOutstandingBasicAndDiluted", "WeightedAverageNumberOfSharesOutstandingBasic"], ["AdjustedWeightedAverageShares", "WeightedAverageShares"]),
    "operating_cash_flow": ("Operating cash flow", "money", "flow", ["NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"], ["CashFlowsFromUsedInOperatingActivities"]),
    "capex": ("Capital expenditure", "money", "flow", ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
        ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"]),
    "depreciation": ("Depreciation and amortization", "money", "flow", ["DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet", "DepreciationAndAmortization", "Depreciation"], ["DepreciationAndAmortisationExpense"]),
    "income_tax": ("Income tax", "money", "flow", ["IncomeTaxExpenseBenefit"], ["IncomeTaxExpenseContinuingOperations"]),
    "pretax_income": ("Pre-tax income", "money", "flow", ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"], ["ProfitLossBeforeTax"]),
    "dividends_paid": ("Dividends paid", "money", "flow", ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends", "PaymentsOfOrdinaryDividends"],
        ["DividendsPaidClassifiedAsFinancingActivities"]),
    "rnd": ("Research and development", "money", "flow", ["ResearchAndDevelopmentExpense"], ["ResearchAndDevelopmentExpense"]),
    "assets": ("Total assets", "money", "instant", ["Assets"], ["Assets"]),
    "liabilities": ("Total liabilities", "money", "instant", ["Liabilities"], ["Liabilities"]),
    "equity": ("Shareholders' equity", "money", "instant", ["StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], ["EquityAttributableToOwnersOfParent", "Equity"]),
    "cash": ("Cash and equivalents", "money", "instant", ["CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "CashAndDueFromBanks"], ["CashAndCashEquivalents"]),
    "short_investments": ("Short-term investments", "money", "instant", ["MarketableSecuritiesCurrent", "ShortTermInvestments",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent"], []),
    "debt_noncurrent": ("Long-term debt", "money", "instant", ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"], ["NoncurrentPortionOfNoncurrentBorrowings"]),
    "debt_current": ("Current debt", "money", "instant", ["LongTermDebtCurrent", "DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"], ["CurrentBorrowings"]),
    "short_borrowings": ("Short-term borrowings", "money", "instant", ["CommercialPaper", "ShortTermBorrowings"], []),
    "debt_total_tag": ("Long-term debt, total", "money", "instant", ["LongTermDebt", "DebtLongtermAndShorttermCombinedAmount"], ["Borrowings"]),
}


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _fy(end: str) -> int:
    """Fiscal years are named after the calendar year they end in. 52/53-week years can spill into early January."""
    d = date.fromisoformat(end)
    return d.year if d.month > 1 or d.day > 7 else d.year - 1


class Fundamentals:
    def __init__(self, facts: dict, cik: int, retrieved_at: datetime, stale: bool = False):
        self.cik, self.retrieved_at, self.stale = cik, retrieved_at, stale
        self.name = facts.get("entityName", "")
        f = facts.get("facts", {})
        self.taxonomy = "us-gaap" if "us-gaap" in f and ("Assets" in f["us-gaap"] or "ifrs-full" not in f) else "ifrs-full"
        self._tax, self._dei = f.get(self.taxonomy, {}), f.get("dei", {})
        self.currency = self._currency()
        # by metric: {(start|None, end): fact}, keeping the most recently filed value for each period
        self.raw: dict[str, dict] = {m: self._collect(m) for m in METRICS}
        self.annual, self.quarterly = self._annual(), self._quarterly()
        self._tax, self.raw = {}, {}   # tens of megabytes, and no longer needed

    def _currency(self) -> str:
        n: dict[str, str] = defaultdict(str)
        for tag in ("Assets", "NetIncomeLoss", "ProfitLoss"):
            for u, vals in self._tax.get(tag, {}).get("units", {}).items():
                if len(u) == 3:
                    n[u] = max(n[u], max(v["end"] for v in vals))
        return max(n, key=lambda k: (n[k], k == "USD")) if n else "USD"

    def _collect(self, metric: str) -> dict:
        _, kind, ptype, gaap, ifrs = METRICS[metric]
        unit = {"money": self.currency, "per_share": f"{self.currency}/shares", "shares": "shares"}[kind]
        out: dict = {}
        for rank, tag in enumerate(gaap if self.taxonomy == "us-gaap" else ifrs):
            seen: dict = {}
            for v in self._tax.get(tag, {}).get("units", {}).get(unit, []):
                k = (v.get("start"), v["end"])
                if ptype != "instant" and not v.get("start"):
                    continue
                if k in seen and seen[k]["filed"] >= v["filed"]:
                    continue
                first = seen[k]["first"] if k in seen else v["val"]
                seen[k] = {"val": v["val"], "filed": v["filed"], "accn": v["accn"], "form": v["form"], "tag": tag, "first": first}
            for k, v in seen.items():
                out.setdefault(k, v)   # earlier tags win
        return out

    # ---- periods ----
    def _annual_ends(self) -> list[tuple[str, str]]:
        # Full-year durations. Rolling 12-month periods in quarterly filings are excluded by form.
        ks = {}
        for m in ("net_income", "revenue", "operating_cash_flow"):
            for (s, e), v in self.raw[m].items():
                if s and 340 <= _days(s, e) <= 385 and v["form"].split("/")[0] in ("10-K", "20-F", "40-F", "10-KT", "8-K"):
                    ks.setdefault(e, s)
        ends = sorted(ks)
        keep = [e for i, e in enumerate(ends) if i == len(ends) - 1 or _days(e, ends[i + 1]) > 300]
        return [(ks[e], e) for e in keep]

    def _find(self, metric: str, start: str, end: str, slack: int = 6) -> dict | None:
        r = self.raw[metric]
        if (start, end) in r:
            return r[(start, end)]
        for (s, e), v in r.items():
            if s and abs(_days(s, start)) <= slack and abs(_days(e, end)) <= slack:
                return v
        return None

    def _instant(self, metric: str, end: str) -> dict | None:
        r = self.raw[metric]
        return r.get((None, end)) or next((v for (s, e), v in r.items() if abs(_days(e, end)) <= 6), None)

    def _cell(self, v: dict | None, basis="actual", note=None) -> dict | None:
        if v is None:
            return None
        c = {"value": v["val"], "basis": basis, "filed": v.get("filed"), "form": v.get("form"),
             "url": filing_url(self.cik, v["accn"]) if v.get("accn") else None, "tag": v.get("tag"), "note": note}
        if basis == "actual" and v.get("first") not in (None, v["val"]) and v["val"]:
            if abs(v["first"] - v["val"]) / abs(v["val"]) > 0.005:
                c["note"] = f"Restated. First reported as {v['first']:,}."
        return c

    def _annual(self) -> list[dict]:
        rows = []
        for s, e in self._annual_ends():
            row = {"period": f"FY{_fy(e)}", "start": s, "end": e, "cells": {}}
            for m, (_, _, pt, _, _) in METRICS.items():
                row["cells"][m] = self._cell(self._instant(m, e) if pt == "instant" else self._find(m, s, e))
            rows.append(self._derive(row))
        return self._growth(rows[-12:], 1)

    def _quarterly(self) -> list[dict]:
        cell: dict[str, dict] = defaultdict(dict)
        spans: dict[str, str] = {}
        for m, (_, _, pt, _, _) in METRICS.items():
            if pt == "instant":
                continue
            r = self.raw[m]
            for (s, e), v in r.items():
                if s and 80 <= _days(s, e) <= 100:
                    cell[e][m] = self._cell(v)
                    spans.setdefault(e, s)
            if pt == "avg":
                continue
            # year-to-date minus the previous year-to-date gives the missing quarter
            by_start: dict[str, list] = defaultdict(list)
            for (s, e), v in r.items():
                if s:
                    by_start[s].append((e, v))
            for s, lst in by_start.items():
                lst.sort(key=lambda x: x[0])
                for (e0, v0), (e1, v1) in zip(lst, lst[1:]):
                    if 80 <= _days(e0, e1) <= 100 and m not in cell[e1] and m != "eps":
                        cell[e1][m] = self._cell({**v1, "val": v1["val"] - v0["val"]}, "calculated",
                                                 "Year-to-date figure minus the previous year-to-date figure.")
                        spans.setdefault(e1, e0)
        ends = sorted(e for e in cell if e in spans and ("revenue" in cell[e] or "net_income" in cell[e]))
        ends = [e for i, e in enumerate(ends) if i == len(ends) - 1 or _days(e, ends[i + 1]) > 60]
        fy = {e: s for s, e in self._annual_ends()}
        rows = []
        for e in ends[-24:]:
            c = cell[e]
            for m, (_, _, pt, _, _) in METRICS.items():
                if pt == "instant":
                    c[m] = self._cell(self._instant(m, e))
            if not c.get("eps") and c.get("net_income"):
                sh = c.get("diluted_shares") or (self._cell(self._find("diluted_shares", fy[e], e)) if e in fy else None)
                if sh and sh["value"]:
                    c["eps"] = {**c["net_income"], "value": round(c["net_income"]["value"] / sh["value"], 2), "basis": "calculated",
                                "note": "Quarterly net income divided by the full year's average diluted shares. Approximate."}
            nxt = [y for y in fy if y >= e]
            prev = [y for y in fy if y < e]
            if e in fy:
                q = 4
            else:
                anchor = max(prev) if prev else None
                q = max(1, min(4, round(_days(anchor, e) / 91.3))) if anchor else None
            year = _fy(min(nxt)) if nxt else _fy(max(prev)) + 1 if prev else date.fromisoformat(e).year
            rows.append(self._derive({"period": f"Q{q} FY{year}" if q else e, "start": spans[e], "end": e, "cells": dict(c)}))
        return self._growth(rows, 4)

    def _derive(self, row: dict) -> dict:
        c = row["cells"]
        v = lambda m: c[m]["value"] if c.get(m) else None

        def calc(name, val, note, src):
            s = c.get(src) or {}
            c[name] = None if val is None else {"value": val, "basis": "calculated", "note": note, "url": s.get("url"),
                                                "filed": s.get("filed"), "form": s.get("form"), "tag": None}
        rev = v("revenue")
        if not c.get("gross_profit") and rev is not None and v("cost_of_revenue") is not None:
            calc("gross_profit", rev - v("cost_of_revenue"), "Revenue minus cost of revenue.", "revenue")
        ocf, capex = v("operating_cash_flow"), v("capex")
        calc("free_cash_flow", ocf - capex if ocf is not None and capex is not None else None,
             "Operating cash flow minus capital expenditure.", "operating_cash_flow")
        parts = [v("debt_noncurrent"), v("debt_current"), v("short_borrowings")]
        if v("debt_noncurrent") is not None:
            calc("total_debt", sum(p or 0 for p in parts), "Long-term debt plus current debt and short-term borrowings. Leases excluded.", "debt_noncurrent")
        else:
            t = v("debt_total_tag")
            calc("total_debt", t + (v("short_borrowings") or 0) if t is not None else None, "Long-term debt including the current portion.", "debt_total_tag")
        for name, m in (("gross_margin", "gross_profit"), ("operating_margin", "operating_income"), ("net_margin", "net_income"), ("fcf_margin", "free_cash_flow")):
            calc(name, v(m) / rev * 100 if rev and rev > 0 and v(m) is not None else None, f"{name.replace('_', ' ').capitalize()} is the figure divided by revenue.", "revenue")
        return row

    @staticmethod
    def _growth(rows: list[dict], lag: int) -> list[dict]:
        for i, r in enumerate(rows):
            for m in ("revenue", "net_income", "eps"):
                r["cells"][m + "_growth"] = None
                if i >= lag and (a := r["cells"].get(m)) and (b := rows[i - lag]["cells"].get(m)):
                    gap = _days(rows[i - lag]["end"], r["end"])
                    if 350 <= gap <= 380 and b["value"] and b["value"] > 0:  # growth from a loss has no meaning
                        r["cells"][m + "_growth"] = {"value": (a["value"] / b["value"] - 1) * 100, "basis": "calculated",
                                                     "note": "Change from the same period a year earlier.", "url": a["url"], "filed": a["filed"], "form": a["form"], "tag": None}
        for i in range(1, len(rows)):   # a jump in share count this large is almost always a stock split
            a, b = rows[i - 1]["cells"].get("diluted_shares"), rows[i]["cells"].get("diluted_shares")
            if a and b and a["value"] and not 0.6 < b["value"] / a["value"] < 1.8:
                rows[i]["split_warning"] = "Share count changed sharply here, which usually means a stock split. Per-share figures before this period may not be comparable."
                rows[i]["cells"]["eps_growth"] = None
        return rows

    # ---- trailing twelve months and ratios ----
    def ttm(self, metric: str) -> dict | None:
        """Sum of the last four quarters; the latest fiscal year when quarters are incomplete."""
        q = self.quarterly[-4:]
        cells = [r["cells"].get(metric) for r in q]
        if len(q) == 4 and all(cells) and 260 <= _days(q[0]["end"], q[3]["end"]) <= 290 and \
                (not self.annual or q[3]["end"] >= self.annual[-1]["end"]):
            return {"value": sum(c["value"] for c in cells), "basis": "calculated", "period": f"12 months to {q[3]['end']}",
                    "end": q[3]["end"], "url": cells[-1]["url"], "filed": cells[-1]["filed"], "note": "Sum of the last four reported quarters."}
        if self.annual and (c := self.annual[-1]["cells"].get(metric)):
            return {**c, "period": self.annual[-1]["period"], "end": self.annual[-1]["end"]}
        return None

    def latest(self, metric: str) -> dict | None:
        rows = sorted(self.quarterly[-3:] + self.annual[-1:], key=lambda r: r["end"], reverse=True)
        for r in rows:
            if c := r["cells"].get(metric):
                return {**c, "period": f"At {r['end']}", "end": r["end"]}
        return None

    def shares_outstanding(self) -> dict | None:
        u = self._dei.get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
        rows = self.quarterly[-1:] or self.annual[-1:]
        dil = rows[0]["cells"].get("diluted_shares") if rows else None
        if u:
            v = max(u, key=lambda x: (x["end"], x["filed"]))
            # Multi-class companies report each class separately; the plain figure can then be missing or partial.
            if (not dil or v["val"] > 0.7 * dil["value"]) and (not rows or v["end"] >= rows[0]["end"]):
                return {"value": v["val"], "basis": "actual", "period": f"At {v['end']}", "end": v["end"],
                        "url": filing_url(self.cik, v["accn"]), "filed": v["filed"], "note": "Shares outstanding on the filing's cover page."}
        if dil:
            return {**dil, "period": rows[0]["period"], "end": rows[0]["end"], "note": "Average diluted shares, used because a single cover-page count is not available."}
        return None

    def point(self, metric: str, cell: dict | None, label: str | None = None, unit: str | None = None) -> DataPoint | None:
        if not cell:
            return None
        kind = METRICS[metric][1] if metric in METRICS else "money"
        u = unit or {"money": self.currency, "per_share": f"{self.currency}/share", "shares": "shares"}[kind]
        return DataPoint(metric=metric, label=label or (METRICS[metric][0] if metric in METRICS else metric.replace("_", " ").capitalize()),
                         value=cell["value"], unit=u, currency=self.currency if u not in ("pct", "ratio", "shares") else None,
                         provider="sec", source="SEC EDGAR", source_url=cell.get("url"), retrieved_at=self.retrieved_at,
                         period=cell.get("period"), as_of=cell.get("end"), published_at=cell.get("filed"),
                         basis=cell.get("basis", "actual"), freshness="stale" if self.stale else "periodic", note=cell.get("note"))

    def summary(self) -> dict[str, DataPoint]:
        """Headline figures: trailing twelve months for flows, latest balance for balances, and the ratios built on them."""
        out: dict[str, DataPoint] = {}
        for m in ("revenue", "gross_profit", "operating_income", "net_income", "operating_cash_flow", "free_cash_flow", "dividends_paid", "depreciation", "capex", "rnd"):
            if p := self.point(m, self.ttm(m)):
                out[m] = p
        for m in ("cash", "short_investments", "total_debt", "equity", "assets"):
            if p := self.point(m, self.latest(m)):
                out[m] = p
        if p := self.point("shares", self.shares_outstanding(), "Shares outstanding", "shares"):
            out["shares"] = p
        val = lambda m: out[m].value if m in out else None

        def ratio(name, label, num, den, note, base, unit="pct"):
            if num is not None and den and den > 0:
                b = out[base]
                out[name] = b.model_copy(update={"metric": name, "label": label, "value": num / den * (100 if unit == "pct" else 1),
                                                 "unit": unit, "currency": None, "basis": "calculated", "note": note})
        rev = val("revenue")
        same = lambda a: a in out and "revenue" in out and out[a].as_of == out["revenue"].as_of
        for n, l, m in (("gross_margin", "Gross margin", "gross_profit"), ("operating_margin", "Operating margin", "operating_income"), ("net_margin", "Net profit margin", "net_income"), ("fcf_margin", "Free cash flow margin", "free_cash_flow")):
            if same(m):
                ratio(n, l, val(m), rev, f"{out[m].label} divided by revenue over the same twelve months.", m)
        if "net_income" in out:
            ratio("roe", "Return on equity", val("net_income"), val("equity"), "Twelve-month net income divided by latest shareholders' equity.", "net_income")
        if "operating_income" in out and "equity" in out:
            tax, pre = self.ttm("income_tax"), self.ttm("pretax_income")
            rate = min(max(tax["value"] / pre["value"], 0), 0.4) if tax and pre and pre["value"] > 0 else 0.21
            cap = (val("equity") or 0) + (val("total_debt") or 0) - (val("cash") or 0)
            ratio("roic", "Return on invested capital", val("operating_income") * (1 - rate), cap,
                  f"Operating income after a {rate * 100:.0f}% tax rate, divided by equity plus debt minus cash.", "operating_income")
        if "total_debt" in out:
            ratio("debt_to_equity", "Debt to equity", val("total_debt"), val("equity"), "Total debt divided by shareholders' equity.", "total_debt", "ratio")
        src = self.quarterly[-1:] or self.annual[-1:]
        if self.annual and (g := self.annual[-1]["cells"].get("revenue_growth")):
            out["revenue_growth_annual"] = self.point("revenue_growth_annual", {**g, "period": self.annual[-1]["period"], "end": self.annual[-1]["end"]}, "Revenue growth, last fiscal year", "pct")
        if src and self.quarterly and (g := src[0]["cells"].get("revenue_growth")):
            out["revenue_growth_quarter"] = self.point("revenue_growth_quarter", {**g, "period": src[0]["period"], "end": src[0]["end"]}, "Revenue growth, latest quarter", "pct")
        return out
