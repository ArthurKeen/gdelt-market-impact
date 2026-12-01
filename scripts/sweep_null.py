#!/usr/bin/env python3
"""Does the sweep's "zero survivors" depend on the correction it used?

multiple_testing.py corrects for 405,987 tests with Bonferroni, which assumes the
tests are independent. They are not: every class is measured against 14 targets
at three overlapping horizons from the same dates, and classes share dates. With
the strongest result missing the Bonferroni bar by only 3.4x, a correction that
respects that dependence could plausibly let it through. Two checks:

1. **Benjamini-Hochberg** false discovery rate on the real results, the
   correction most quants expect. (It cannot pass the strongest result if
   Bonferroni fails it, but it can pass a cluster of slightly weaker ones.)

2. **A shifted-date null** (Westfall-Young min-p). Rerun the whole search with
   every event date moved by the same random number of days, wrapping round the
   corpus span. A shift keeps every source of dependence intact: which classes
   share dates, which targets and horizons share a class, how news clusters in
   time. It only breaks the link between the news and the prices. The share of
   shifted runs whose best result is at least as strong as the real best is a
   family-wise p-value with no independence assumption, and the 5th percentile of
   their best p is the dependence-aware bar.

    python scripts/sweep_null.py                 # 100 shifts, all cores
    python scripts/sweep_null.py --shifts 20     # quicker, coarser
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import math
import multiprocessing as mp
import pathlib
import random
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from _common import db                                   # noqa: E402
from multiple_testing import (ACTORS, ALPHA, CELLS_AQL, HORIZONS, MIN_BLOCKS,  # noqa: E402
                              MIN_OBS, P_FLOOR_T, TOPK, t_two_sided_p)

SPAN = (dt.date(2013, 4, 1), dt.date(2026, 10, 31))
OUT = pathlib.Path("docs/sweep-null.json")
MIN_SHIFT = 60            # days; a tiny shift would nearly re-test the real dates

G: dict = {}              # shared with forked workers


def load(database) -> None:
    cells = database.aql.execute(CELLS_AQL, bind_vars={"set": ACTORS, "until": None},
                                 batch_size=100000, stream=True, ttl=3600)
    groups = collections.defaultdict(list)
    for c in cells:
        groups[(c["a"], c["b"], c["c"])].append((c["m"], c["dt"]))
    classes = []
    for key, evs in groups.items():
        if len(evs) < MIN_BLOCKS:
            continue
        evs.sort(reverse=True)
        classes.append((key, [d for _, d in evs[:TOPK]]))
    ps = {p["_key"]: p for p in database.collection("PriceSeries").all()}
    base = {b["_key"]: b for b in database.collection("BaselineStats").all()}
    targets = {s["proxySymbol"]: s["name"] for s in database.collection("Sector").all()}
    targets.update({c["symbol"]: c["name"] for c in database.collection("Commodity").all()})
    G.update(classes=classes, ps=ps, base=base, targets=targets, bm=ps["_GSPC"])


def shifted(day: str, k: int) -> str:
    d = dt.date.fromisoformat(day)
    span = (SPAN[1] - SPAN[0]).days + 1
    return (SPAN[0] + dt.timedelta(days=((d - SPAN[0]).days + k) % span)).isoformat()


def study(dates, sym, h):
    """Identical to multiple_testing.sweep's study(), without the --until replay."""
    b, p = G["base"].get(f"{sym}_{h}"), G["ps"].get(sym)
    if not b or not p:
        return None
    bm = G["bm"]
    obs, used = [], set()
    for d in dates:
        i = p["prev"].get(d)
        if i is None or i + h >= len(p["closes"]) or i in used:
            continue
        if p["closes"][i] <= 0 or p["closes"][i + h] <= 0:
            continue
        used.add(i)
        raw = p["closes"][i + h] / p["closes"][i] - 1
        bench = 0.0
        if b.get("useAbnormal"):
            j = bm["pos"].get(p["dates"][i])
            if j is not None and j + h < len(bm["closes"]) and bm["closes"][j] > 0:
                bench = bm["closes"][j + h] / bm["closes"][j] - 1
        obs.append(raw - bench)
    n = len(obs)
    if n < MIN_OBS:
        return None
    sd = statistics.stdev(obs)
    if sd == 0:
        return None
    excess = statistics.mean(obs) - b["mean"]
    return excess / (sd / math.sqrt(n)), n


def run(k: int) -> dict:
    """One full search with every event date moved k days. Returns its best result."""
    tested, cands, top, loose = 0, [], [], 0
    for key, dates in G["classes"]:
        ds = [shifted(d, k) for d in dates] if k else dates
        for h in HORIZONS:
            for sym in G["targets"]:
                r = study(ds, sym, h)
                if not r:
                    continue
                tested += 1
                t, n = r
                loose += abs(t) >= 2.5
                rec = (abs(t), t, n, key, h, sym)
                if abs(t) >= P_FLOOR_T:
                    cands.append(rec)
                top.append(rec)
    # Exact p only where it can matter: every |t| >= 4, or the 25 largest |t| if
    # none clears 4 (below 4 no cell can beat one that does, at any n).
    pool = cands or sorted(top, reverse=True)[:25]
    best = min(((t_two_sided_p(t, n - 1, steps=40000), t, n, key, h, sym)
                for _, t, n, key, h, sym in pool), key=lambda x: x[0])
    p, t, n, key, h, sym = best
    return {"shift": k, "tested": tested, "loose": loose / tested,
            "p": p, "t": round(t, 2), "n": n,
            "cell": f"{key[0]}->{key[1]} {key[2]} {h}d {sym}",
            "pvals": sorted(t_two_sided_p(t, n - 1, steps=40000) for _, t, n, *_ in cands)
            if k == 0 else None}


def benjamini_hochberg(pvals: list[float], m: int, q: float = ALPHA) -> int:
    """Number of discoveries at FDR q, given the smallest p-values out of m tests."""
    found = 0
    for i, p in enumerate(sorted(pvals), 1):
        if p <= i * q / m:
            found = i
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shifts", type=int, default=100)
    ap.add_argument("--seed", type=int, default=20261117)
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 1))
    args = ap.parse_args()

    t0 = time.time()
    load(db())
    print(f"loaded {len(G['classes']):,} classes in {time.time() - t0:.0f}s")

    real = run(0)
    m = real["tested"]
    bar = ALPHA / m
    print(f"real search: {real['loose']:.2%} clear |t| >= 2.5")
    print(f"real search: {m:,} tests, best {real['cell']} t {real['t']} n {real['n']} "
          f"p {real['p']:.3g} (Bonferroni bar {bar:.3g}: misses by {real['p'] / bar:.1f}x)")
    bh = benjamini_hochberg(real["pvals"], m)
    print(f"Benjamini-Hochberg at FDR {ALPHA}: {bh} discoveries "
          f"(from {len(real['pvals'])} results with |t| >= {P_FLOOR_T})")

    span = (SPAN[1] - SPAN[0]).days + 1
    rng = random.Random(args.seed)
    ks = [rng.randrange(MIN_SHIFT, span - MIN_SHIFT) for _ in range(args.shifts)]
    t1 = time.time()
    with mp.get_context("fork").Pool(args.workers) as pool:
        null = []
        for i, r in enumerate(pool.imap_unordered(run, ks), 1):
            null.append(r)
            if i % 10 == 0 or i == len(ks):
                print(f"  {i}/{len(ks)} shifted searches ({time.time() - t1:.0f}s)")
    nps = sorted(r["p"] for r in null)
    as_strong = sum(1 for p in nps if p <= real["p"])
    fwer_p = (1 + as_strong) / (1 + len(nps))
    bar_dep = nps[max(0, math.ceil(0.05 * len(nps)) - 1)]
    loose = sorted(r["loose"] for r in null)
    print(f"\nshifted-date null, {len(nps)} searches:")
    print(f"  share clearing |t| >= 2.5 by chance: median {statistics.median(loose):.2%}, "
          f"middle 90% {loose[int(0.05 * len(loose))]:.2%} .. {loose[int(0.95 * len(loose)) - 1]:.2%}; "
          f"real {real['loose']:.2%}")
    print(f"  best p per search: median {statistics.median(nps):.3g}, "
          f"5th percentile {bar_dep:.3g}")
    print(f"  searches whose best was at least as strong as the real best: {as_strong}")
    print(f"  family-wise p for the real best (no independence assumed): {fwer_p:.3f}")
    print(f"  dependence-aware 5% bar: p < {bar_dep:.3g} "
          f"(1 in {1 / bar_dep:,.0f}; Bonferroni's is 1 in {1 / bar:,.0f})")
    print(f"  effective number of independent tests ~ {ALPHA / bar_dep:,.0f} of {m:,}")
    verdict = "survives" if fwer_p < ALPHA else "does not survive"
    print(f"  => the real best {verdict} a correction that respects the dependence")

    OUT.write_text(json.dumps({
        "computedAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "tests": m, "real": {k: real[k] for k in ("cell", "t", "n", "p")},
        "bonferroniBar": bar, "bonferroniMiss": real["p"] / bar,
        "benjaminiHochberg": {"q": ALPHA, "discoveries": bh},
        "realLooseRate": real["loose"],
        "null": {"shifts": len(nps), "seed": args.seed, "minShiftDays": MIN_SHIFT,
                 "looseRate": loose,
                 "bestP": nps, "asStrongAsReal": as_strong, "familyWiseP": fwer_p,
                 "dependenceAwareBar": bar_dep, "effectiveTests": ALPHA / bar_dep},
    }, indent=1) + "\n")
    print(f"\nwritten: {OUT}  ({time.time() - t0:.0f}s total)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
