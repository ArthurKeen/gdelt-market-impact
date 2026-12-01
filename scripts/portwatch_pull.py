"""Pull daily IMF PortWatch chokepoint traffic -> data/portwatch.jsonl.

Satellite-AIS transit counts for Hormuz, Bab el-Mandeb, Suez and the Cape of
Good Hope. Free, no API key. Ships *none* of the data in the repo (same rule as
prices): the code pulls; `data/` is gitignored.

Why PortWatch and not a free live AIS stream: shore-receiver AIS does not cover
the Gulf or the Red Sea (a 2026-11-30 probe saw ships off Rotterdam and none
there). PortWatch is the IMF/Oxford chokepoint monitor over satellite AIS: daily
transits by ship type plus estimated trade volume, history from 2019.

Caveats (carry into every consumer):
  * `capacity*` is PortWatch's ESTIMATE of cargo carried, in metric tons: each
    ship's deadweight tonnage times a payload rate estimated from its AIS draft
    and dimensions. Draft is entered by the crew and not always updated, so it is
    an estimate, not a measured cargo.
  * A transit is a ship crossing the chokepoint boundary; the same ship is not
    counted again within 48 hours.
  * IMF terms of use: pull in code; do not redistribute the dump. Cite as
    "Sources: UN Global Platform; IMF PortWatch (portwatch.imf.org)".
  * The ArcGIS FeatureServer needs a browser-like User-Agent; roughly half the
    requests fail and must be retried.
  * A day that could not be fetched stops the load: the pull reports the missing
    days and exits 3, and a rerun fetches only the incomplete months.

    python scripts/portwatch_pull.py
    python scripts/portwatch_pull.py --from 2019-01-01 --to 2026-11-22
    python scripts/portwatch_pull.py --load   # also write ChokepointTraffic
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys
import time
from typing import Any

import requests

# Our Chokepoint._key -> PortWatch portid / display name.
# IDs measured 2026-11-30 against Daily_Chokepoints_Data (Abqaiq day: Hormuz
# n_tanker=53 matches the published sample).
CHOKEPOINTS: dict[str, dict[str, str]] = {
    "hormuz": {
        "portid": "chokepoint6",
        "portname": "Strait of Hormuz",
    },
    "bab_el_mandeb": {
        "portid": "chokepoint4",
        "portname": "Bab el-Mandeb Strait",
    },
    "suez": {
        "portid": "chokepoint1",
        "portname": "Suez Canal",
    },
    "cape_of_good_hope": {
        "portid": "chokepoint7",
        "portname": "Cape of Good Hope",
    },
}

ENDPOINT = (
    "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/"
    "Daily_Chokepoints_Data/FeatureServer/0/query"
)
# PortWatch's recommended citation (Daily_Chokepoints_Data item metadata).
SOURCE = ("UN Global Platform; IMF PortWatch (Daily Chokepoints Data)",
          "https://portwatch.imf.org/")
# capacity_* is "total trade volume (in metric tons)": deadweight tonnage times a
# payload rate estimated from draft and dimensions (item metadata, read
# 2026-12-01). Carry this onto every series doc.
CAPACITY_NOTE = (
    "capacity* is PortWatch's estimate of cargo carried, in metric tons: each "
    "ship's deadweight tonnage times a payload rate estimated from its AIS draft "
    "and dimensions. Draft is entered by the crew, so this is an estimate, not a "
    "measured cargo"
)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json,text/plain,*/*",
    "Referer": "https://portwatch.imf.org/",
}
PAGE = 2000          # FeatureServer maxRecordCount is 10000; keep pages modest
MAX_ATTEMPTS = 20    # this layer returns "Invalid URL" ~half the time
# "Object reference not set" does not clear on retry (June 2019: 20/20).
# Stop repeating that where and split the window instead.
OBJECT_STREAK = 4
# Explicit field lists have been measured to fail more often than `*` on this
# service; take everything and pick the columns we care about.
OUT_FIELDS = "*"


def _ymd_where(start: str, end: str) -> str:
    """Inclusive [start, end] as a year/month/day predicate.

    Filtering on the epoch-ms `date` field returns ArcGIS HTTP 400
    ``Invalid URL`` from this FeatureServer (measured 2026-11-30). The
    extracted `year`/`month`/`day` columns do not. Prefer the shortest
    predicate that covers the window — a bare ``year=Y AND month=M`` for a
    full month fails less often than the same with day bounds.
    """
    s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if s > e:
        raise ValueError(f"start {start} is after end {end}")
    if s.year != e.year or s.month != e.month:
        raise ValueError(f"_ymd_where expects a single calendar month, got {start}..{end}")
    month_end = (s.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    if s.day == 1 and e == month_end:
        return f"year={s.year} AND month={s.month}"
    if s.day == 1:
        return f"year={s.year} AND month={s.month} AND day<={e.day}"
    if e == month_end:
        return f"year={s.year} AND month={s.month} AND day>={s.day}"
    return (f"year={s.year} AND month={s.month} "
            f"AND day>={s.day} AND day<={e.day}")


def _iso_from_attrs(a: dict[str, Any]) -> str:
    """Prefer year/month/day (UTC calendar day); fall back to the date field."""
    y, m, d = a.get("year"), a.get("month"), a.get("day")
    if y and m and d:
        return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"
    raw = a.get("date")
    if raw is None:
        raise ValueError(f"row missing date fields: {a!r}")
    if isinstance(raw, str):
        return raw[:10]
    return dt.datetime.fromtimestamp(raw / 1000, tz=dt.timezone.utc).date().isoformat()


def feature_to_row(chokepoint: str, attrs: dict[str, Any]) -> dict[str, Any]:
    """Normalize one FeatureServer attribute bag into a JSONL row."""
    return {
        "chokepoint": chokepoint,
        "portid": attrs["portid"],
        "portname": attrs.get("portname") or CHOKEPOINTS[chokepoint]["portname"],
        "date": _iso_from_attrs(attrs),
        "nContainer": attrs.get("n_container"),
        "nDryBulk": attrs.get("n_dry_bulk"),
        "nGeneralCargo": attrs.get("n_general_cargo"),
        "nRoro": attrs.get("n_roro"),
        "nTanker": attrs.get("n_tanker"),
        "nCargo": attrs.get("n_cargo"),
        "nTotal": attrs.get("n_total"),
        "capacityContainer": attrs.get("capacity_container"),
        "capacityDryBulk": attrs.get("capacity_dry_bulk"),
        "capacityGeneralCargo": attrs.get("capacity_general_cargo"),
        "capacityRoro": attrs.get("capacity_roro"),
        "capacityTanker": attrs.get("capacity_tanker"),
        "capacityCargo": attrs.get("capacity_cargo"),
        "capacity": attrs.get("capacity"),
        "source": SOURCE[0],
        "sourceUrl": SOURCE[1],
    }


class PortWatchQueryError(RuntimeError):
    """A where clause did not return rows. The caller narrows the window
    instead of aborting the rest of the history."""


class PortWatchObjectError(PortWatchQueryError):
    """The same where returned ArcGIS 'Object reference…' on every try.

    Retrying it does not help. The caller splits the date window, or, for a
    single day, asks for one chokepoint at a time.
    """


def _is_object_reference(err: object) -> bool:
    text = err.get("message") if isinstance(err, dict) else str(err)
    return "Object reference not set" in text


def query_page(session: requests.Session, where: str, offset: int) -> list[dict]:
    """One page of features, with retries. Empty list means end of results."""
    # No orderByFields: sorting client-side. Pairing orderBy with a wide where
    # has returned ArcGIS "Invalid URL" (400) on this layer. Omit resultOffset
    # when it is 0 — some responses treat a bare 0 as malformed.
    params: dict[str, Any] = {
        "where": where,
        "outFields": OUT_FIELDS,
        "returnGeometry": "false",
        "resultRecordCount": PAGE,
        "f": "json",
    }
    if offset:
        params["resultOffset"] = offset
    last_err: Exception | str | None = None
    object_streak = 0
    for attempt in range(MAX_ATTEMPTS):
        try:
            r = session.get(ENDPOINT, params=params, headers=HEADERS, timeout=90)
            if r.status_code != 200:
                last_err = f"HTTP {r.status_code}"
            else:
                js = r.json()
                if "error" in js:
                    last_err = js["error"]
                else:
                    return [f["attributes"] for f in (js.get("features") or [])]
        except (requests.RequestException, ValueError, KeyError) as e:
            last_err = e
        if _is_object_reference(last_err):
            object_streak += 1
            if object_streak >= OBJECT_STREAK:
                raise PortWatchObjectError(
                    f"PortWatch object-reference on {where!r} (offset={offset})")
        else:
            object_streak = 0
        wait = min(8.0, 0.8 * (1.7 ** attempt))
        if attempt == 0 or attempt % 3 == 2:
            print(f"    retry {attempt + 1}/{MAX_ATTEMPTS}: {last_err}", flush=True)
        time.sleep(wait)
    raise PortWatchQueryError(
        f"PortWatch query failed after {MAX_ATTEMPTS} attempts "
        f"(offset={offset}): {last_err}")


def _month_windows(start: str, end: str) -> list[tuple[str, str]]:
    """Split [start, end] into per-calendar-month windows (keeps where-clauses small)."""
    s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    out: list[tuple[str, str]] = []
    cur = s
    while cur <= e:
        month_end = (cur.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
        last = min(month_end, e)
        out.append((cur.isoformat(), last.isoformat()))
        cur = month_end + dt.timedelta(days=1)
    return out


# Reverse map for client-side filtering after a whole-month pull.
_PORTID_TO_KEY = {v["portid"]: k for k, v in CHOKEPOINTS.items()}


def _days(start: str, end: str) -> list[str]:
    d, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    out = []
    while d <= e:
        out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def _split_span(start: str, end: str) -> tuple[tuple[str, str], tuple[str, str]] | None:
    """Halve an inclusive date span. None when the span is a single day."""
    days = _days(start, end)
    if len(days) < 2:
        return None
    mid = len(days) // 2
    return (days[0], days[mid - 1]), (days[mid], days[-1])


def month_complete(rows: list[dict], keys: list[str], start: str, end: str) -> bool:
    """True when every requested chokepoint already has every day in the window."""
    have = {(r["chokepoint"], r["date"]) for r in rows}
    return all((k, day) in have for k in keys for day in _days(start, end))


def missing_days(rows: list[dict], keys: list[str], start: str, end: str) -> list[tuple[str, str]]:
    """Every (chokepoint, day) in [start, end] that has no row.

    A window that keeps failing is narrowed and, at worst, a single cell is
    skipped so the rest of the history still arrives. This is what stops that
    skip from passing as success: measured 2026-12-01, a full pull reported
    done with Bab el-Mandeb 2021-08-16 absent, although the source has it.
    """
    have = {(r["chokepoint"], r["date"]) for r in rows}
    return [(k, d) for k in keys for d in _days(start, end) if (k, d) not in have]


def write_rows(path: pathlib.Path, rows: list[dict]) -> None:
    """Rewrite the JSONL, last row winning on a duplicate (chokepoint, date)."""
    seen: dict[tuple[str, str], dict] = {}
    for r in rows:
        seen[(r["chokepoint"], r["date"])] = r
    ordered = [seen[k] for k in sorted(seen)]
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        for r in ordered:
            fh.write(json.dumps(r) + "\n")
    tmp.replace(path)


def read_rows(path: pathlib.Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.open(encoding="utf-8") if ln.strip()]


def _attrs_for_where(session: requests.Session, where: str) -> list[dict]:
    """Every attribute row for ``where``, following resultOffset until a short page."""
    out: list[dict] = []
    offset = 0
    while True:
        page = query_page(session, where, offset)
        if not page:
            break
        out.extend(page)
        if len(page) < PAGE:
            break
        offset += len(page)
    return out


def _keep(keys: list[str], attrs: list[dict], span: set[str]) -> list[dict]:
    want_ids = {CHOKEPOINTS[k]["portid"] for k in keys}
    rows = []
    for attrs_row in attrs:
        portid = attrs_row.get("portid")
        if portid not in want_ids:
            continue
        row = feature_to_row(_PORTID_TO_KEY[portid], attrs_row)
        if row["date"] in span:
            rows.append(row)
    return rows


def _narrow(session: requests.Session, keys: list[str],
            start: str, end: str, where: str, span: set[str],
            why: str) -> list[dict]:
    """Halve a failed window. A single day is asked per chokepoint, and a cell
    that still fails is skipped."""
    halves = _split_span(start, end)
    if halves:
        print(f"    [portwatch] {why} on {start}..{end}; splitting", flush=True)
        left, right = halves
        return (_rows_for_window(session, keys, left[0], left[1])
                + _rows_for_window(session, keys, right[0], right[1]))
    print(f"    [portwatch] {why} on {start}; one chokepoint at a time", flush=True)
    rows: list[dict] = []
    for key in keys:
        one = f"{where} AND portid='{CHOKEPOINTS[key]['portid']}'"
        try:
            attrs = _attrs_for_where(session, one)
        except PortWatchQueryError:
            print(f"    [portwatch] skipped {key} {start}", flush=True)
            continue
        rows.extend(_keep([key], attrs, span))
    return rows


def _rows_for_window(session: requests.Session, keys: list[str],
                     start: str, end: str, *, again: bool = True) -> list[dict]:
    """Rows for one calendar-month window.

    A bare ``year AND month`` is the query that usually works. Object-reference
    is split immediately — repeating that where does not help. Any other
    exhausted query (usually ArcGIS ``Invalid URL``) is tried once more, then
    narrowed the same way, so one bad streak does not abort the history.
    """
    span = set(_days(start, end))
    where = _ymd_where(start, end)
    try:
        return _keep(keys, _attrs_for_where(session, where), span)
    except PortWatchObjectError:
        return _narrow(session, keys, start, end, where, span, "object-reference")
    except PortWatchQueryError:
        if again:
            print(f"    [portwatch] {start}..{end} failed; trying once more",
                  flush=True)
            return _rows_for_window(session, keys, start, end, again=False)
        return _narrow(session, keys, start, end, where, span, "gave up")


def pull_range(session: requests.Session, keys: list[str],
               start: str, end: str, existing: list[dict] | None = None,
               on_month=None) -> list[dict]:
    """Daily rows for the requested chokepoints in [start, end] (inclusive).

    Pulls **by calendar month with no portid filter** and keeps only our
    chokepoints client-side. Measured 2026-11-30: ``portid='…' AND year=…``
    returns ArcGIS ``Invalid URL`` for long stretches, while a bare
    ``year=Y AND month=M`` eventually succeeds. One month × 28 chokepoints is
    ~840 rows — well under the page size — so this is also fewer round-trips
    than one query per chokepoint. A month whose bare query returns
    object-reference is split (see ``_rows_for_window``).

    A month already complete in ``existing`` is skipped, and ``on_month`` is
    called after each fetched month so a long pull can be resumed.
    """
    rows = list(existing or [])
    for w_start, w_end in _month_windows(start, end):
        if month_complete(rows, keys, w_start, w_end):
            print(f"  [portwatch] month {w_start[:7]}: already complete", flush=True)
            continue
        print(f"  [portwatch] month {w_start[:7]} ...", flush=True)
        fresh = _rows_for_window(session, keys, w_start, w_end)
        span = set(_days(w_start, w_end))
        rows = [r for r in rows
                if not (r["chokepoint"] in keys and r["date"] in span)]
        rows.extend(fresh)
        print(f"  [portwatch] month {w_start[:7]}: kept {len(fresh)} rows", flush=True)
        if on_month:
            on_month(rows)
    lo, hi = start, end
    rows = [r for r in rows if r["chokepoint"] in keys and lo <= r["date"] <= hi]
    rows.sort(key=lambda r: (r["chokepoint"], r["date"]))
    return rows


def series_docs(rows: list[dict]) -> list[dict]:
    """One ChokepointTraffic document per chokepoint — PriceSeries shape.

    Parallel date/count/capacity arrays so a day lookup is an index into the
    arrays (or a calendar map later). `_key` matches `Chokepoint._key`.
    """
    by_cp: dict[str, list[dict]] = {}
    for r in rows:
        by_cp.setdefault(r["chokepoint"], []).append(r)
    docs = []
    for key, group in sorted(by_cp.items()):
        group = sorted(group, key=lambda r: r["date"])
        # Last write wins on a duplicate date (should not happen).
        seen: dict[str, dict] = {}
        for r in group:
            seen[r["date"]] = r
        ordered = [seen[d] for d in sorted(seen)]
        docs.append({
            "_key": key,
            "chokepoint": key,
            "portid": ordered[0]["portid"],
            "portname": ordered[0]["portname"],
            "source": SOURCE[0],
            "sourceUrl": SOURCE[1],
            "capacityNote": CAPACITY_NOTE,
            "dates": [r["date"] for r in ordered],
            "nTanker": [r["nTanker"] for r in ordered],
            "nContainer": [r["nContainer"] for r in ordered],
            "nDryBulk": [r["nDryBulk"] for r in ordered],
            "nGeneralCargo": [r["nGeneralCargo"] for r in ordered],
            "nRoro": [r["nRoro"] for r in ordered],
            "nCargo": [r["nCargo"] for r in ordered],
            "nTotal": [r["nTotal"] for r in ordered],
            "capacityTanker": [r["capacityTanker"] for r in ordered],
            "capacity": [r["capacity"] for r in ordered],
            "firstDate": ordered[0]["date"],
            "lastDate": ordered[-1]["date"],
            "n": len(ordered),
        })
    return docs


def load_series(database, rows: list[dict]) -> int:
    """Upsert ChokepointTraffic docs keyed by Chokepoint._key."""
    if not database.has_collection("ChokepointTraffic"):
        database.create_collection("ChokepointTraffic")
    docs = series_docs(rows)
    if docs:
        database.collection("ChokepointTraffic").import_bulk(docs, on_duplicate="replace")
    return len(docs)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="start", default="2019-01-01",
                    help="inclusive start YYYY-MM-DD (default 2019-01-01)")
    ap.add_argument("--to", dest="end", default=None,
                    help="inclusive end YYYY-MM-DD (default: today UTC)")
    ap.add_argument("--out", default="data/portwatch.jsonl")
    ap.add_argument("--chokepoints", default=",".join(CHOKEPOINTS),
                    help="comma-separated keys (default: all four)")
    ap.add_argument("--load", action="store_true",
                    help="also write ChokepointTraffic into ARANGO_DATABASE")
    args = ap.parse_args()

    end = args.end or dt.datetime.now(dt.timezone.utc).date().isoformat()
    keys = [k.strip() for k in args.chokepoints.split(",") if k.strip()]
    unknown = [k for k in keys if k not in CHOKEPOINTS]
    if unknown:
        raise SystemExit(f"unknown chokepoint key(s): {unknown}; "
                         f"known: {sorted(CHOKEPOINTS)}")

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    print(f"  [portwatch] {', '.join(keys)}  {args.start} .. {end}", flush=True)
    have = read_rows(out)
    all_rows = pull_range(
        session, keys, args.start, end, existing=have,
        on_month=lambda rows: write_rows(out, rows))
    write_rows(out, all_rows)
    by = {}
    for r in all_rows:
        by[r["chokepoint"]] = by.get(r["chokepoint"], 0) + 1
    for k, n in sorted(by.items()):
        print(f"  [portwatch] {k}: {n:,} days")
    print(f"[portwatch_pull] {len(all_rows):,} rows -> {out}")

    # PortWatch publishes with a lag of several days; a default end of "today"
    # would always look incomplete. Check up to the last day it has published.
    last = max((r["date"] for r in all_rows), default=args.start)
    gaps = missing_days(all_rows, keys, args.start, min(end, last))
    if gaps:
        print(f"[portwatch_pull] INCOMPLETE: {len(gaps)} day(s) missing, nothing loaded. "
              "Rerun to fetch them (complete months are skipped):")
        for k, d in gaps[:30]:
            print(f"    {k} {d}")
        return 3

    if args.load:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        from _common import db
        n = load_series(db(), all_rows)
        print(f"[portwatch_pull] ChokepointTraffic: {n} docs loaded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
