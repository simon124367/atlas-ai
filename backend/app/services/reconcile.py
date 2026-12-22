"""Cross-source checks: choose the most authoritative figure and say so when sources disagree."""
from datetime import date, datetime
from ..models import DataPoint
from ..registry import PROVIDERS


def _day(p: DataPoint) -> date | None:
    try:
        return datetime.fromisoformat(p.as_of.replace("Z", "+00:00")).date() if p.as_of else None
    except ValueError:
        return None


def reconcile(points: list[DataPoint], tolerance_pct: float, max_gap_days: int = 0) -> DataPoint | None:
    """Return the preferred point with a `conflict` record comparing it with the others.

    Figures only count as conflicting when they describe the same date (within max_gap_days);
    otherwise the older one is reported as outdated rather than wrong.
    """
    pts = [p for p in points if isinstance(p.value, (int, float))]
    if not pts:
        return None
    dated = [d for p in pts if (d := _day(p))]
    newest = max(dated) if dated else None

    def rank(p: DataPoint):
        d = _day(p)
        behind = (newest - d).days if newest and d else 0
        return (p.freshness == "stale", behind > max_gap_days, -PROVIDERS[p.provider].quality if p.provider in PROVIDERS else 0)
    pts.sort(key=rank)
    best = pts[0].model_copy()
    if len(pts) == 1:
        return best
    others, conflict = [], False
    for p in pts[1:]:
        a, b = _day(best), _day(p)
        same = not (a and b) or abs((a - b).days) <= max_gap_days
        diff = abs(p.value - best.value) / abs(best.value) * 100 if best.value else (0.0 if p.value == best.value else 100.0)
        disagree = same and diff > tolerance_pct
        conflict |= disagree
        others.append({"source": p.source, "value": p.value, "as_of": p.as_of, "url": p.source_url,
                       "difference_pct": round(diff, 3), "status": "conflict" if disagree else "agrees" if same else "outdated"})
    best.conflict = {"has_conflict": conflict, "tolerance_pct": tolerance_pct, "checked_against": others,
                     "rule": f"{best.source} was used because it ranks highest for freshness and source reliability."}
    return best
