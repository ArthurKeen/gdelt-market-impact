#!/usr/bin/env python3
"""Does the news itself say who gets hit downstream, how much, and when?

The article's hook is "Standard RAG retrieves what happened in the news. It
completely misses who gets hit downstream." Before building a RAG-vs-graph
comparison, this checks the premise on the coverage a text retriever would see:
GDELT 2.0's Global Knowledge Graph, every article in GDELT's whole 15-minute
feed for the day (not this project's corpus, which keeps only eleven countries
and so could never surface Japan).

For each supply event, "coverage" is the articles naming it (EVENTS below). In
that coverage, count the share of articles that:

  importer   name a downstream importing country among their locations:
             Japan, South Korea, China, India or Taiwan (FIPS JA KS CH IN TW)
  company    name a downstream refiner or chipmaker (DOWNSTREAM_COS)
  volume     state a quantity of oil in barrels (GKG Amounts)
  time       state a duration in days, weeks or months (GKG Amounts): a proxy
             for stockpiles and transit times, and a generous one
  chain      do all of importer + volume + time in the same article

A name is an upper bound on the multi-hop reasoning: "Japan condemned the
attack" counts as naming Japan. So every share here overstates what a text
retriever would actually hand an LLM about downstream exposure.

Decision rule, written before the first run (2026-12-07):
  * If 30% or more of Abqaiq coverage names a downstream importer, "completely
    misses who gets hit" is false for headline events, and the argument moves
    to quantities and timing.
  * If the smaller facility days stay below 10%, the "who" claim holds for
    events nobody has written the downstream story about.
  * If under 20% of coverage carries both a volume and a duration, the "how
    much / when" argument stands.

    python scripts/rag_coverage_check.py --out docs/rag-coverage-check.json

Results and what they say: docs/rag-coverage-check.md.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import io
import json
import re
import sys
import urllib.error
import urllib.request
import zipfile

URL = "https://data.gdeltproject.org/gdeltv2/{ts}.gkg.csv.zip"

# GKG 2.1 columns (tab-separated, 27 fields).
URL_F, LOCS_V1, PERSONS, ORGS, AMOUNTS, ALLNAMES = 4, 9, 11, 13, 24, 23

FACILITIES = r"abqaiq|buqayq|khurais|ras tanura|shaybah|safaniya|khafji|kharg|haradh"
EVENTS = {
    "abqaiq-2019": {
        "label": "Abqaiq/Khurais attack (headline)",
        "days": ["2019-09-14", "2019-09-15", "2019-09-16"],
        "all": [r"abqaiq|buqayq|khurais"],
    },
    "redsea-2023": {
        "label": "Red Sea: shipping lines pause transits (headline)",
        "days": ["2023-12-15", "2023-12-16", "2023-12-17"],
        "all": [r"houthi", r"red sea|bab el|bab al|maersk|hapag|mediterranean shipping|shipping"],
    },
    "pipeline-2019": {
        "label": "East-West pipeline pumping stations (smaller)",
        "days": ["2019-05-14", "2019-05-15"],
        "all": [r"aramco", r"pipeline|pumping|afif|dawadmi"],
    },
    "jeddah-2020": {
        "label": "Jeddah distribution station (smaller)",
        "days": ["2020-11-23", "2020-11-24"],
        "all": [r"aramco", r"jeddah|jiddah"],
    },
    "rastanura-2021": {
        "label": "Ras Tanura terminal (smaller)",
        "days": ["2021-03-07", "2021-03-08"],
        "all": [r"ras tanura"],
    },
    "jeddah-2022": {
        "label": "Jeddah storage depot (smaller)",
        "days": ["2022-03-25", "2022-03-26"],
        "all": [r"aramco", r"jeddah|jiddah"],
    },
    "facility-2026-03": {
        "label": "H5's busiest facility day, 2026-03-07 (headline)",
        "days": ["2026-03-07", "2026-03-08"],
        "all": [FACILITIES],
    },
}
IMPORTERS = {"JA": "Japan", "KS": "South Korea", "CH": "China", "IN": "India", "TW": "Taiwan"}
DOWNSTREAM_COS = re.compile(
    r"eneos|jxtg|idemitsu|cosmo oil|fuji oil|sk innovation|gs caltex|s-oil|hyundai oilbank|"
    r"sinopec|petrochina|reliance industries|indian oil|bharat petroleum|hindustan petroleum|"
    r"formosa petrochemical|cpc corp|tsmc|taiwan semiconductor|samsung electronics|sk hynix")
BARRELS = re.compile(r"barrel")
DURATION = re.compile(r"^\s*(days?|weeks?|months?)\b")


def stamps(day: str):
    d = dt.datetime.fromisoformat(day)
    for i in range(96):
        yield (d + dt.timedelta(minutes=15 * i)).strftime("%Y%m%d%H%M%S")


def fetch(ts: str) -> bytes | None:
    """One 15-minute GKG file; None if GDELT has none or three tries fail.
    Missing files are counted and printed per event, never silently dropped."""
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(URL.format(ts=ts), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            print(f"  {ts}: HTTP {e.code} (try {attempt}/3)", file=sys.stderr)
        except (urllib.error.URLError, OSError) as e:
            print(f"  {ts}: {e} (try {attempt}/3)", file=sys.stderr)
    return None


def importers(locs: str) -> set[str]:
    out = set()
    for loc in locs.split(";"):
        parts = loc.split("#")
        if len(parts) > 2 and parts[2] in IMPORTERS:
            out.add(parts[2])
    return out


def scan(blob: bytes, matchers: list[re.Pattern]) -> dict:
    tally = {"articles": 0, "coverage": 0, "bg_importer": 0, "importer": 0, "company": 0,
             "volume": 0, "time": 0, "volume_and_time": 0, "chain": 0,
             "by_country": {c: 0 for c in IMPORTERS}, "examples": []}
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        raw = z.read(z.namelist()[0]).decode("utf-8", "replace")
    for line in raw.split("\n"):
        p = line.split("\t")
        if len(p) < 27:
            continue
        tally["articles"] += 1
        imp = importers(p[LOCS_V1])
        if imp:
            tally["bg_importer"] += 1
        text = " ".join((p[URL_F], p[LOCS_V1], p[PERSONS], p[ORGS], p[ALLNAMES])).lower()
        if not all(m.search(text) for m in matchers):
            continue
        tally["coverage"] += 1
        objs = [a.split(",")[1].lower() for a in p[AMOUNTS].split(";") if a.count(",") >= 2]
        vol = any(BARRELS.search(o) for o in objs)
        tim = any(DURATION.search(o) for o in objs)
        tally["importer"] += bool(imp)
        tally["company"] += bool(DOWNSTREAM_COS.search(text))
        tally["volume"] += vol
        tally["time"] += tim
        tally["volume_and_time"] += vol and tim
        tally["chain"] += bool(imp) and vol and tim
        for c in imp:
            tally["by_country"][c] += 1
        if imp and vol and len(tally["examples"]) < 3:
            tally["examples"].append(p[URL_F])
    return tally


def merge(a: dict, b: dict) -> dict:
    for k, v in b.items():
        if k == "by_country":
            for c, n in v.items():
                a[k][c] += n
        elif k == "examples":
            a[k] = (a[k] + v)[:5]
        else:
            a[k] += v
    return a


def run_event(key: str, spec: dict, workers: int) -> dict:
    matchers = [re.compile(m) for m in spec["all"]]
    total = {"articles": 0, "coverage": 0, "bg_importer": 0, "importer": 0, "company": 0,
             "volume": 0, "time": 0, "volume_and_time": 0, "chain": 0,
             "by_country": {c: 0 for c in IMPORTERS}, "examples": []}
    files = [ts for d in spec["days"] for ts in stamps(d)]
    missing = 0
    with cf.ThreadPoolExecutor(workers) as pool:
        for blob in pool.map(fetch, files):
            if blob is None:
                missing += 1
                continue
            merge(total, scan(blob, matchers))
    total["files"], total["missing"] = len(files), missing
    return total


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:5.1f}%" if d else "    -"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", help="comma-separated event keys")
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args(argv[1:])
    keys = args.only.split(",") if args.only else list(EVENTS)
    results = {}
    print(f"{'event':18} {'cover':>6} {'import':>7} {'company':>7} {'volume':>7} "
          f"{'time':>7} {'vol+t':>7} {'chain':>7} {'bg imp':>7}  missing")
    for k in keys:
        r = run_event(k, EVENTS[k], args.workers)
        r["label"], r["days"] = EVENTS[k]["label"], EVENTS[k]["days"]
        results[k] = r
        c = r["coverage"]
        print(f"{k:18} {c:6d} {pct(r['importer'], c):>7} {pct(r['company'], c):>7} "
              f"{pct(r['volume'], c):>7} {pct(r['time'], c):>7} "
              f"{pct(r['volume_and_time'], c):>7} {pct(r['chain'], c):>7} "
              f"{pct(r['bg_importer'], r['articles']):>7}  {r['missing']}/{r['files']}",
              flush=True)
        with open(args.out, "w") as f:
            json.dump(results, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
