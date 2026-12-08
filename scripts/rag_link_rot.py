#!/usr/bin/env python3
"""Can a RAG arm still get the article text behind GDELT's coverage, and is
what survives representative?

Companion to scripts/rag_coverage_check.py (same events, same matching, same
measures). GDELT keeps URLs and extracted fields, not article text, so a
text-retrieval arm has to fetch the articles. This:

1. collects every coverage URL for an event, with the GKG measures for each
   (importer / company / volume / time / chain, defined in rag_coverage_check);
2. fetches a seeded random sample and classifies each page:
     usable   HTTP 200, page names the event, >= 1,500 chars of visible text
     thin     HTTP 200, names the event, little text (paywall, stub, video)
     moved    HTTP 200, no longer names the event (redirect to a home page...)
     blocked  401 / 403 / 429 / 451: exists, refuses automated fetches
     gone     404 / 410
     error    DNS, timeout, TLS, other HTTP codes (402 paywall lands here)
3. compares the GKG measures of the usable pages with the whole coverage: the
   bias check. GKG fields exist for every article, dead or alive, so the
   comparison needs no text.

Requests send a browser user-agent, one GET per article, 16 at a time, so the
usable share is an upper bound on what a self-identifying crawler would get.

    python scripts/rag_link_rot.py --out docs/rag-link-rot.json \
        --details docs/rag-link-rot-urls.json

Results and what they say: docs/rag-coverage-check.md, "Can the text be fetched?".
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import html
import io
import json
import random
import re
import sys
import urllib.error
import urllib.request
import zipfile

import rag_coverage_check as R

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
KEYWORD = {"abqaiq-2019": r"abqaiq|buqayq|khurais", "jeddah-2022": r"jeddah|jiddah",
           "redsea-2023": r"houthi"}
SAMPLE = {"abqaiq-2019": 300, "jeddah-2022": 150, "redsea-2023": 150}
SEED = 20261207
MEASURES = ("importer", "company", "volume", "time", "chain")
TAG = re.compile(r"<script.*?</script>|<style.*?</style>|<[^>]+>", re.DOTALL | re.IGNORECASE)


def coverage(key: str) -> dict[str, dict]:
    """URL -> its GKG measures, for every article naming the event."""
    spec = R.EVENTS[key]
    ms = [re.compile(m) for m in spec["all"]]
    out: dict[str, dict] = {}
    files = [ts for d in spec["days"] for ts in R.stamps(d)]
    with cf.ThreadPoolExecutor(12) as pool:
        for blob in pool.map(R.fetch, files):
            if not blob:
                continue
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                raw = z.read(z.namelist()[0]).decode("utf-8", "replace")
            for line in raw.split("\n"):
                p = line.split("\t")
                if len(p) < 27 or not p[R.URL_F].startswith("http") or p[R.URL_F] in out:
                    continue
                text = " ".join((p[R.URL_F], p[R.LOCS_V1], p[R.PERSONS], p[R.ORGS],
                                 p[R.ALLNAMES])).lower()
                if not all(m.search(text) for m in ms):
                    continue
                objs = [a.split(",")[1].lower() for a in p[R.AMOUNTS].split(";")
                        if a.count(",") >= 2]
                imp = bool(R.importers(p[R.LOCS_V1]))
                vol = any(R.BARRELS.search(o) for o in objs)
                tim = any(R.DURATION.search(o) for o in objs)
                out[p[R.URL_F]] = {"importer": imp, "company": bool(R.DOWNSTREAM_COS.search(text)),
                                   "volume": vol, "time": tim, "chain": imp and vol and tim}
    return out


def probe(args: tuple[str, str]) -> tuple[str, str, object]:
    url, kw = args
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(2_000_000).decode("utf-8", "replace")
            final = r.geturl()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429, 451):
            return url, "blocked", e.code
        if e.code in (404, 410):
            return url, "gone", e.code
        return url, "error", e.code
    except Exception as e:  # noqa: BLE001 - classify every failure; one bad page must not end the sample
        return url, "error", type(e).__name__
    text = re.sub(r"\s+", " ", html.unescape(TAG.sub(" ", body)))
    if not re.search(kw, text, re.IGNORECASE):
        return url, "moved", final
    return url, ("usable" if len(text) >= 1500 else "thin"), len(text)


def shares(rows: list[dict]) -> dict:
    n = len(rows)
    return {"n": n, **{m: round(sum(r[m] for r in rows) / n, 4) if n else None
                       for m in MEASURES}}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True,
                    help="summary: counts and the bias check (published)")
    ap.add_argument("--details",
                    help="per-link results (third-party URLs; kept out of the public copy)")
    args = ap.parse_args(argv[1:])
    out, details = {}, {}
    for key, n in SAMPLE.items():
        cov = coverage(key)
        urls = sorted(cov)
        sample = random.Random(SEED).sample(urls, min(n, len(urls)))
        with cf.ThreadPoolExecutor(16) as pool:
            res = list(pool.map(probe, [(u, KEYWORD[key]) for u in sample]))
        counts = collections.Counter(r[1] for r in res)
        usable = [cov[u] for u, cls, _ in res if cls == "usable"]
        lost = [cov[u] for u, cls, _ in res if cls != "usable"]
        out[key] = {"coverage_urls": len(urls), "sampled": len(sample),
                    "counts": dict(counts),
                    "bias": {"all_coverage": shares(list(cov.values())),
                             "sample_usable": shares(usable),
                             "sample_lost": shares(lost)}}
        details[key] = res
        line = "  ".join(f"{k} {100 * counts[k] / len(sample):4.1f}%" for k in
                         ("usable", "thin", "moved", "blocked", "gone", "error"))
        print(f"{key:12} urls {len(urls):5d} sampled {len(sample):3d}  {line}", flush=True)
        for label, s in out[key]["bias"].items():
            print(f"   {label:13} n {s['n']:5d}  " + "  ".join(
                f"{m} {100 * s[m]:5.1f}%" for m in MEASURES), flush=True)
        with open(args.out, "w") as f:
            json.dump(out, f, indent=1, default=str)
        if args.details:
            with open(args.details, "w") as f:
                json.dump(details, f, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
