"""The map's world outline: Natural Earth 1:110m, as two SVG paths.

Input is world-atlas's `countries-110m.json` (TopoJSON; ISC, (c) Michael Bostock;
the data is Natural Earth, public domain):

    curl -sSfLO https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-110m.json
    python3 scripts/build_world_outline.py countries-110m.json

Writes `app/static/vendor/world-110m.json`: {"land": <path>, "borders": <path>}
in plain degrees (x = longitude, y = -latitude), the equirectangular projection
the map panel draws in. Precomputed once, so the page needs no TopoJSON or
projection library and nothing from a map-tile service: the deployed service
cannot assume either is reachable.
"""
from __future__ import annotations

import json
import pathlib
import sys

OUT = pathlib.Path(__file__).resolve().parent.parent / "app/static/vendor/world-110m.json"


def decode_arcs(topo: dict) -> list[list[tuple[float, float]]]:
    """Quantized, delta-encoded arcs -> absolute (lon, lat) points."""
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    out = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        out.append(pts)
    return out


def ring(arcs: list[list[tuple[float, float]]], ids: list[int]) -> list[tuple[float, float]]:
    """Stitch a ring from arc ids; a negative id ~i is arc i reversed."""
    pts: list[tuple[float, float]] = []
    for i in ids:
        a = arcs[i] if i >= 0 else arcs[~i][::-1]
        pts.extend(a if not pts else a[1:])   # consecutive arcs share an endpoint
    return pts


def unwrap(pts: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """A ring that crosses the antimeridian (Russia's Chukotka, Fiji, Antarctica)
    jumps 360 degrees between two points, and filled as-is it paints a band
    across the whole map. Make its longitudes continuous instead, then draw a
    second copy shifted a world-width so both ends of the map show the piece."""
    out = [pts[0]]
    for x, y in pts[1:]:
        px = out[-1][0]
        while x - px > 180:
            x -= 360
        while px - x > 180:
            x += 360
        out.append((x, y))
    copies = [out]
    if max(x for x, _ in out) > 180:
        copies.append([(x - 360, y) for x, y in out])
    if min(x for x, _ in out) < -180:
        copies.append([(x + 360, y) for x, y in out])
    return copies


def split(pts: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """A border line that crosses the antimeridian: break it there."""
    runs, cur = [], [pts[0]]
    for a, b in zip(pts, pts[1:]):
        if abs(b[0] - a[0]) > 180:
            runs.append(cur)
            cur = []
        cur.append(b)
    runs.append(cur)
    return runs


def path(lines: list[list[tuple[float, float]]], close: bool) -> str:
    parts = []
    for pts in lines:
        if len(pts) < 2:
            continue
        head = f"M{pts[0][0]:.2f} {-pts[0][1]:.2f}"
        body = "".join(f"L{x:.2f} {-y:.2f}" for x, y in pts[1:])
        parts.append(head + body + ("Z" if close else ""))
    return "".join(parts)


def polygons(geom: dict) -> list[list[list[int]]]:
    if geom["type"] == "Polygon":
        return [geom["arcs"]]
    if geom["type"] == "MultiPolygon":
        return geom["arcs"]
    return []


def build(topo: dict) -> dict[str, str]:
    arcs = decode_arcs(topo)
    land = [c for g in topo["objects"]["land"]["geometries"]
            for poly in polygons(g) for r in poly for c in unwrap(ring(arcs, r))]
    # Interior borders: arcs used by two different countries (the mesh d3 draws
    # with topojson.mesh(..., (a, b) => a !== b)).
    owners: dict[int, set[int]] = {}
    for n, g in enumerate(topo["objects"]["countries"]["geometries"]):
        for poly in polygons(g):
            for r in poly:
                for i in r:
                    owners.setdefault(i if i >= 0 else ~i, set()).add(n)
    borders = [run for i, who in sorted(owners.items()) if len(who) > 1 for run in split(arcs[i])]
    return {"land": path(land, close=True), "borders": path(borders, close=False)}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    topo = json.loads(pathlib.Path(argv[1]).read_text())
    out = build(topo)
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(f"wrote {OUT} ({OUT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
