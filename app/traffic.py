"""Ships through a chokepoint on one day, from IMF PortWatch.

Read beside the supply paths. A count of tankers is not a price move and never
enters the verdict. `capacityTanker` is PortWatch's estimate of cargo carried
(metric tons, from each ship's draft and size), not a measured cargo.
"""
from __future__ import annotations

TRAFFIC_AQL = """
FOR t IN ChokepointTraffic
  FILTER t._key IN @keys
  RETURN {
    _key: t._key, portname: t.portname, dates: t.dates,
    nTanker: t.nTanker, nTotal: t.nTotal, capacityTanker: t.capacityTanker,
    capacityNote: t.capacityNote, source: t.source, sourceUrl: t.sourceUrl
  }
"""


def around(doc: dict, date: str, before: int = 2, after: int = 3) -> dict | None:
    """The day's counts plus a few neighbours, or None if that day is not in the series."""
    dates = doc.get("dates") or []
    try:
        i = dates.index(date)
    except ValueError:
        return None
    lo = max(0, i - before)
    hi = min(len(dates), i + after + 1)

    def at(j: int) -> dict:
        return {
            "date": dates[j],
            "nTanker": doc["nTanker"][j],
            "nTotal": doc["nTotal"][j],
            "capacityTanker": doc["capacityTanker"][j],
        }

    return {
        "chokepoint": doc["_key"],
        "portname": doc.get("portname"),
        "on": date,
        "nTanker": doc["nTanker"][i],
        "nTotal": doc["nTotal"][i],
        "capacityTanker": doc["capacityTanker"][i],
        "nearby": [at(j) for j in range(lo, hi)],
        "capacityNote": doc.get("capacityNote"),
        "source": doc.get("source"),
        "sourceUrl": doc.get("sourceUrl"),
    }


def day_traffic(run, date: str, keys: list[str]) -> list[dict]:
    """Counts for the chokepoints this day already reached. Missing collection -> []."""
    if not keys:
        return []
    try:
        docs = run(TRAFFIC_AQL, keys=keys)
    except Exception as e:
        if getattr(e, "error_code", None) == 1203:
            return []
        raise
    by = {d["_key"]: d for d in docs}
    out = []
    for key in keys:
        if key not in by:
            continue
        row = around(by[key], date)
        if row:
            out.append(row)
    return out
