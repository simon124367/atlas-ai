"""Search inside a company's own filings (the retrieval half of RAG). BM25 over passages, no external index."""
import asyncio
import math
import re
from collections import Counter
from ..http import gather, ok
from ..providers import sec
from .company import filing_text, resolve
from .news import _tokens

_index: dict[str, tuple[list[dict], list[Counter], Counter, float]] = {}


def passages(text: str, size: int = 900) -> list[str]:
    out, cur = [], ""
    for ln in text.split("\n"):
        if len(ln) < 25 and not cur:
            continue
        if len(cur) + len(ln) > size and cur:
            out.append(cur.strip())
            cur = ""
        cur += ln + "\n"
        while len(cur) > size * 2:
            out.append(cur[:size].strip()); cur = cur[size:]
    return out + ([cur.strip()] if cur.strip() else [])


async def _build(symbol: str):
    r = await resolve(symbol)
    sub = await sec.submissions(r["cik"])
    res = await gather(filing_text(sub.data, {"10-K", "20-F", "40-F"}), filing_text(sub.data, {"10-Q"}), sec.earnings_release(sub.data))
    docs = []
    for x in res[:2]:
        if ok(x):
            fl, _, text = x
            docs += [{"text": p, "title": f"{r['ticker']} Form {fl['form']}", "url": fl["url"], "filed": fl["filed"]} for p in passages(text)]
    if ok(res[2]):
        fl, url, d = res[2]
        docs += [{"text": p, "title": f"{r['ticker']} earnings release", "url": url, "filed": fl["filed"]} for p in passages(await asyncio.to_thread(sec.to_text, d.data))]
    if not docs:
        raise next(x for x in res if not ok(x))
    tf = [Counter(_tokens(d["text"])) for d in docs]
    df = Counter(w for t in tf for w in t)
    return docs, tf, df, sum(sum(t.values()) for t in tf) / len(tf), sub.retrieved_at


async def search_filings(symbol: str, query: str, k: int = 4) -> list[dict]:
    key = symbol.upper()
    if key not in _index:
        if len(_index) > 12:
            _index.pop(next(iter(_index)))
        _index[key] = await _build(key)
    docs, tf, df, avg, at = _index[key]
    n, q, scored = len(docs), set(_tokens(query)), []
    for d, t in zip(docs, tf):
        ln, s = sum(t.values()), 0.0
        for w in q:
            if c := t.get(w):
                s += math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5)) * c * 2.2 / (c + 1.2 * (0.25 + 0.75 * ln / avg))
        if s > 0:
            scored.append((s, d))
    scored.sort(key=lambda x: -x[0])
    return [{**d, "text": re.sub(r"\s+", " ", d["text"]), "retrieved_at": at} for _, d in scored[:k]]
