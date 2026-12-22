"""The evidence ledger: the only thing agents may cite.

An agent never hands another agent a bare statement. It hands over numbered evidence, each item tied to a source
the server really fetched. Report text cites those numbers, and quality control checks the text against them.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime
from ..http import now
from ..models import DataPoint
from ..registry import PROVIDERS, publisher_quality
from ..services.company import money


@dataclass
class Evidence:
    n: int
    kind: str          # filing | market | macro | news | official | opinion | sentiment | calculated
    claim: str
    source: str
    url: str | None
    retrieved_at: str
    published_at: str | None = None
    quality: int = 50
    agent: str = ""
    freshness: str | None = None
    flags: list[str] = field(default_factory=list)
    data: dict | None = None

    def public(self) -> dict:
        return {k: getattr(self, k) for k in ("n", "kind", "claim", "source", "url", "retrieved_at", "published_at", "quality", "agent", "freshness", "flags")}


def fmt(p: DataPoint) -> str:
    v = p.value
    if not isinstance(v, (int, float)):
        return str(v)
    u = p.unit
    if u == "pct": return f"{v:.2f}%"
    if u == "rate": return f"{v:,.4f}"
    if u == "ratio": return f"{v:.1f}"
    if u == "shares": return f"{v / 1e9:.2f} billion shares" if v >= 1e9 else f"{v / 1e6:.1f} million shares"
    if u.endswith("/share"): return f"{money(v, p.currency or 'USD')} per share"
    if p.currency and u == p.currency: return money(v, p.currency)
    if u == "USD": return money(v)
    return f"{v:,.2f} {u}".strip() if u not in ("index", "") else f"{v:,.2f}"


class Ledger:
    def __init__(self):
        self.items: list[Evidence] = []
        self._seen: dict[tuple, Evidence] = {}
        self.gaps: list[str] = []
        self.conflicts: list[dict] = []

    def add(self, kind: str, claim: str, source: str, url: str | None, retrieved_at, agent: str, published_at=None, quality=50, freshness=None, flags=None, data=None) -> Evidence:
        k = (claim, url)
        if k in self._seen:
            return self._seen[k]
        s = lambda d: d.isoformat() if isinstance(d, datetime) else d
        e = Evidence(len(self.items) + 1, kind, claim, source, url, s(retrieved_at) or now().isoformat(), s(published_at), quality, agent, freshness, list(flags or []), data)
        self.items.append(e)
        self._seen[k] = e
        return e

    def point(self, p: DataPoint, who: str, agent: str) -> Evidence:
        when = p.period or (f"as of {p.as_of[:10]}" if p.as_of else "")
        tail = {"estimated": " (analyst estimate)", "calculated": " (calculated)"}.get(p.basis, "")
        pid = p.provider
        kind = "macro" if pid in ("fred", "treasury", "bls", "fiscaldata", "bea") else "filing" if p.source == "SEC EDGAR" else "market"
        e = self.add(kind, f"{who + ' ' if who else ''}{p.label.lower() if who and not p.label.isupper() and p.label[:2] != p.label[:2].upper() else p.label}: {fmt(p)}{f', {when}' if when else ''}{tail}.",
                     p.source, p.source_url, p.retrieved_at, agent, p.published_at, 75 if p.source.startswith("Calculated from") else PROVIDERS[pid].quality if pid in PROVIDERS else 50, p.freshness, data={"metric": p.metric, "value": p.value})
        if p.freshness == "stale":
            e.flags.append("stale")
        if p.conflict and p.conflict["has_conflict"]:
            e.flags.append("sources disagree")
            self.conflicts.append({"n": e.n, "what": f"{who} {p.label}".strip(), "used": fmt(p), "used_source": p.source, "others": [
                {"source": o["source"], "value": fmt(p.model_copy(update={"value": o["value"]})), "difference_pct": o["difference_pct"], "url": o["url"]} for o in p.conflict["checked_against"] if o["status"] == "conflict"], "rule": p.conflict["rule"]})
        return e

    def news(self, c: dict, agent: str) -> Evidence:
        a = c["lead"]
        kind = {"official": "official", "opinion": "opinion"}.get(a["kind"], "news")
        n = c["independent_count"]
        claim = f"{a['publisher']}: {a['title']}" + (f" {a['summary'][:260]}" if a["summary"] and a["summary"] != a["title"] else "") + (f" (reported independently by {n} publishers)" if n > 1 else "")
        return self.add(kind, claim, a["publisher"], a["url"], a["retrieved_at"], agent, a["published_at"], publisher_quality(a["publisher"]), flags=[] if n > 1 or kind == "official" else ["single source"], data={"cluster": c["id"]})

    def gap(self, text: str) -> None:
        if text not in self.gaps:
            self.gaps.append(text)

    def get(self, n: int) -> Evidence | None:
        return self.items[n - 1] if 0 < n <= len(self.items) else None

    def prompt(self, only: set[str] | None = None) -> str:
        out = [f"[{e.n}] ({e.kind}; {e.source}; published {(e.published_at or 'n/a')[:10]}{'; ' + ', '.join(e.flags) if e.flags else ''}) {e.claim}" for e in self.items if not only or e.agent in only]
        return "\n".join(out)


# ---- quality control --------------------------------------------------------------------------------
_NUM = re.compile(r"(?<![\w.])(?P<cur>[$€£¥])?\s?(?P<n>\d[\d,]*(?:\.\d+)?)\s?(?P<u>%|percent(?:age points?)?|trillion|billion|million|thousand|bn|[TBMK]\b|x\b)?", re.I)
_MULT = {"trillion": 1e12, "t": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
BANNED = [(re.compile(p, re.I), why) for p, why in [
    (r"\bguaranteed?\b(?!.{0,20}\b(not|no|never))(?<!not guaranteed)(?<!no guarantee)", "Promises an outcome"), (r"\b(?:risk[- ]free|can't lose|cannot lose|sure thing|no[- ]brainer)\b", "Downplays risk"),
    (r"\b(?:you should|we recommend|I recommend|investors should)\s+(?:\w+\s+){0,2}(?:buy|sell|short|hold)\b", "Gives a buy or sell recommendation"),
    (r"\b(?:strong|a|definite|clear) (?:buy|sell)\b", "Gives a buy or sell recommendation"), (r"\bwill (?:definitely|certainly|surely) (?:rise|fall|go up|go down|double|outperform|beat)\b", "States a prediction as certain")]]


def numbers(text: str) -> list[tuple[float, float, str]]:
    """(value, tolerance from its printed precision, raw text) for figures worth checking."""
    text = CITE.sub(" ", text)
    text = re.sub(r"\b(?:S&P|Russell|Fortune|Nasdaq|FTSE|Nikkei|Dow|Wilshire|STOXX|CSI|TOPIX)(?:\s+Europe)?[\s-]\d[\d,]*\b|\b\d+[- ](?:year|week|month|day|quarter)s?\b", " ", text)
    text = re.sub(r"\b\d{4}-\d\d-\d\d\b|\b(?:FY|Q[1-4]|CY)\s?\d{0,4}\b|\b(?:Form\s+)?(?:10-[KQ]|8-K|20-F)\b|\b(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.? \d{1,2}\b", " ", text)
    out = []
    for m in _NUM.finditer(text):
        raw, unit = m["n"].replace(",", ""), (m["u"] or "").lower()
        v = float(raw)
        if not m["cur"] and not unit and (v <= 31 or (1900 <= v <= 2100 and "." not in raw)):
            continue   # counts, days and years
        k = _MULT.get(unit, 1)
        dec = len(raw.split(".")[1]) if "." in raw else 0
        out.append((v * k, 0.5001 * 10 ** -dec * k, m.group(0).strip()))
    return out


def check_text(text: str, led: Ledger) -> list[dict]:
    """Every problem found in a passage. Runs in code, so a persuasive model can't talk its way past it."""
    issues = []
    for s in re.split(r"(?<=[.!?\]])\s+(?=[A-Z\"\u201c])|\n+", text):
        if not (s := s.strip()):
            continue
        cites = [int(x) for g in CITE.findall(s) for x in g.split(",")]
        bad = [c for c in cites if not led.get(c)]
        if bad:
            issues.append({"type": "bad citation", "sentence": s, "detail": f"Cites source {bad[0]}, which does not exist."})
        for rx, why in BANNED:
            if rx.search(s):
                issues.append({"type": "misleading", "sentence": s, "detail": why + "."})
        nums = numbers(s)
        if not nums:
            continue
        good = [led.get(c) for c in cites if led.get(c)]
        if not good:
            issues.append({"type": "missing citation", "sentence": s, "detail": f"States {nums[0][2]} without a source."})
            continue
        have = [n[0] for e in good for n in numbers(e.claim)] + [e.data["value"] for e in good if e.data and isinstance(e.data.get("value"), (int, float))]
        for v, tol, raw in nums:
            if not any(abs(abs(h) - v) <= tol + abs(h) * 1e-9 for h in have):
                issues.append({"type": "unsupported number", "sentence": s, "detail": f"{raw} does not appear in the cited sources."})
                break
    return issues


def strip_sentences(text: str, bad: set[str]) -> str:
    for b in bad:
        text = text.replace(b, "")
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()
