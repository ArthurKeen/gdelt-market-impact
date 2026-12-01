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


def _docs(run, keys: list[str]) -> dict[str, dict]:
    """Series documents by key. A missing collection (PortWatch never loaded) -> {}."""
    try:
        return {d["_key"]: d for d in run(TRAFFIC_AQL, keys=keys)}
    except Exception as e:
        if getattr(e, "error_code", None) == 1203:
            return {}
        raise


# A REROUTE DAY: ships are avoiding the Red Sea and going round Africa instead.
# Both halves must hold, as 7-day averages of all ships against each chokepoint's
# own 2019-2022 normal: Bab el-Mandeb at or below 75%, the Cape at or above 125%.
# Measured 2026-12-01 on the full PortWatch history: this flags no day before the
# Red Sea crisis and every day from 2024-01-15 but one. Either half alone is
# noisy: the Cape spiked in early 2020 and Bab el-Mandeb dipped during the March
# 2021 Suez blockage. Neighbouring thresholds (70%/130%, 80%/120%) move the start
# by days and add at most six pre-crisis days, so the rule is not tuned to taste.
CAPE, RED_SEA = "cape_of_good_hope", "bab_el_mandeb"
REROUTE = {"windowDays": 7, "baselineEnd": "2022-12-31",
           "redSeaMax": 0.75, "capeMin": 1.25}


def _ratio(doc: dict, date: str) -> float | None:
    """7-day average of all ships to `date`, over the 2019-2022 daily average."""
    dates, total = doc.get("dates") or [], doc.get("nTotal") or []
    w = REROUTE["windowDays"]
    try:
        i = dates.index(date)
    except ValueError:
        return None
    recent = total[i - w + 1:i + 1] if i + 1 >= w else []
    base = [v for d, v in zip(dates, total) if d <= REROUTE["baselineEnd"] and v is not None]
    if len(recent) < w or None in recent or not base:
        return None
    return (sum(recent) / w) / (sum(base) / len(base))


def reroute(docs: dict[str, dict], date: str) -> dict | None:
    """Whether `date` is a reroute day, with both ratios. None when either series
    does not cover the day (before 2019, or PortWatch not loaded)."""
    if RED_SEA not in docs or CAPE not in docs:
        return None
    red, cape = _ratio(docs[RED_SEA], date), _ratio(docs[CAPE], date)
    if red is None or cape is None:
        return None
    return {"redSea": round(red, 2), "cape": round(cape, 2),
            "reroute": red <= REROUTE["redSeaMax"] and cape >= REROUTE["capeMin"],
            **REROUTE}


def gate_cape(run, date: str, paths: list[dict]) -> list[dict]:
    """Keep the Cape of Good Hope path only on a reroute day.

    Its region box catches events on the South African coast, which says nothing
    about shipping. Off a reroute day, or with no traffic data, the path is
    dropped; on one, it carries the two ratios so the reader can see why.
    """
    if not any(p.get("chokepointKey") == CAPE for p in paths):
        return paths
    r = reroute(_docs(run, [RED_SEA, CAPE]), date)
    if not r or not r["reroute"]:
        return [p for p in paths if p.get("chokepointKey") != CAPE]
    return [{**p, "reroute": r} if p.get("chokepointKey") == CAPE else p for p in paths]


def day_traffic(run, date: str, keys: list[str]) -> list[dict]:
    """Counts for the chokepoints this day already reached. Missing collection -> []."""
    if not keys:
        return []
    by = _docs(run, keys)
    out = []
    for key in keys:
        if key not in by:
            continue
        row = around(by[key], date)
        if row:
            out.append(row)
    return out
