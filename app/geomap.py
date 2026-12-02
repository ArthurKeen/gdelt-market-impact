"""Where it happened: the day's events, the chokepoints and the supply paths, on a map.

Nothing here is new data. The events and their locations are GDELT's own
(ActionGeo, the `Location` nodes built by scripts/build_graph.py), the chokepoint
boxes are the exposure graph's regions, and the paths and ship counts arrive
with /api/event. The map only puts them in one picture: a reader sees at a
glance whether the day's news sits on a route that matters.

A GDELT location can be a city, a province or just a country. A country-level
event lands on GDELT's point for that country, so a large dot there is many
reports that named only the country, not one place that saw them all.
"""
from __future__ import annotations

# The day's events, grouped by place. Ranked by coverage, capped: a busy day has
# a few thousand places, most named by one small report, and drawing every one
# hides the few that matter.
LOCATIONS_AQL = """
FOR e IN Event
  FILTER e.dateAdded == @date
  FOR l IN 1..1 OUTBOUND e locatedIn
    FILTER l.lat != null AND l.lng != null
    COLLECT key = l._key, name = l.name, country = l.countryCode, lat = l.lat, lng = l.lng
      AGGREGATE events = COUNT(1), mentions = SUM(e.numMentions),
                conflict = SUM(e.quadClass >= 3 ? 1 : 0)
    SORT mentions DESC
    LIMIT @limit
    RETURN { key, name, country, lat, lng, events, mentions, conflict }
"""

# The evidence graph's events, so the map can mark the same ones.
EVENT_PLACES_AQL = """
FOR k IN @keys
  LET e = DOCUMENT("Event", k)
  FILTER e != null
  FOR l IN 1..1 OUTBOUND e locatedIn
    FILTER l.lat != null AND l.lng != null
    LIMIT 1
    RETURN { event: k, name: l.name, lat: l.lat, lng: l.lng,
             mentions: e.numMentions, conflict: e.quadClass >= 3 }
"""

CHOKEPOINTS_AQL = """
FOR c IN Chokepoint
  RETURN { key: c._key, name: c.name, box: c.box }
"""

# Where each country sits on the map: a point inside it near the middle, for
# drawing a path's far end. Keyed by the exposure graph's country names
# (scripts/exposure_reference.py COUNTRIES). Not a measurement of anything.
COUNTRY_POINTS = {
    "Japan": (36.2, 138.3), "South Korea": (36.5, 127.9), "Taiwan": (23.7, 121.0),
    "India": (22.5, 79.0), "China": (34.5, 104.0), "United States": (39.5, -98.5),
    "Saudi Arabia": (24.0, 45.0), "Qatar": (25.3, 51.2),
}

LIMIT = 250


def day_map(run, date: str, event_keys: list[str]) -> dict:
    """Missing collections (a database built without the exposure graph) give an
    emptier map, not a failed request: the same rule as paths.day_paths."""
    def soft(query: str, **binds) -> list[dict]:
        try:
            return run(query, **binds)
        except Exception as e:  # arango.exceptions.AQLQueryExecuteError
            if getattr(e, "error_code", None) == 1203:   # collection not found
                return []
            raise

    return {
        "date": date,
        "locations": soft(LOCATIONS_AQL, date=date, limit=LIMIT),
        "events": soft(EVENT_PLACES_AQL, keys=event_keys[:20]) if event_keys else [],
        "chokepoints": soft(CHOKEPOINTS_AQL),
        "countries": {k: {"lat": v[0], "lng": v[1]} for k, v in COUNTRY_POINTS.items()},
        "limit": LIMIT,
    }
