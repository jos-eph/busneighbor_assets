#!/usr/bin/env python3
"""Fail when live buses stop matching septatrips.json.

Reads the positions a coverage sample just took and counts the buses whose
trip the published file can place on their route and direction. Normally
that's all of them. A low share means riders are losing destinations: the
file lacks the schedule in effect, or the provider's trip ids are wrong.

Stdlib only.
"""

from __future__ import annotations

import argparse
import collections
import itertools
import json
import sys

MIN_SHARE = 0.90
# Too few buses to judge: a feed outage, or the middle of the night.
MIN_BUSES = 30


def scheduled_trips(document: dict) -> dict[int, set[tuple[str, int]]]:
    """trip id -> the (route, direction) pairs it has in any schedule."""
    if document.get("v") != 1:
        raise ValueError(f"unsupported v {document.get('v')!r}")
    trips = collections.defaultdict(set)
    for feed in document["feeds"]:
        for route_id, directions in feed["routes"].items():
            for direction in directions:
                for end in direction["ends"]:
                    for trip in itertools.accumulate(end["trips"]):
                        trips[trip].add((route_id, direction["dir"]))
    return trips


def tally(positions: dict, trips: dict[int, set[tuple[str, int]]]) -> tuple[int, dict[str, int]]:
    """(buses with a trip, unplaced buses by route)."""
    at = {name: i for i, name in enumerate(positions["fields"])}
    total, unplaced = 0, collections.Counter()
    for row in positions["vehicles"]:
        trip, route_id, direction = (row[at[n]] for n in ("trip_id", "route_id", "direction_id"))
        if not trip:
            continue
        total += 1
        pairs = trips.get(int(trip), ()) if trip.isdigit() else ()
        if not any(r == route_id and direction in (None, d) for r, d in pairs):
            unplaced[route_id or "no route"] += 1
    return total, unplaced


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--positions", required=True, help="positions.json from sample_realtime_coverage.py")
    parser.add_argument("--trips", required=True, help="the published septatrips.json")
    args = parser.parse_args(argv)
    with open(args.positions, encoding="utf-8") as handle:
        positions = json.load(handle)
    with open(args.trips, encoding="utf-8") as handle:
        document = json.load(handle)

    total, unplaced = tally(positions, scheduled_trips(document))
    if total < MIN_BUSES:
        print(f"::notice::Only {total} buses have a trip; too few to judge.")
        return 0
    placed = total - sum(unplaced.values())
    schedules = ", ".join(f"{f['gtfs_version']} from {f['start']}" for f in document["feeds"])
    summary = f"{placed} of {total} buses have a destination ({placed / total:.1%}). Schedules: {schedules}."
    if placed / total < MIN_SHARE:
        worst = ", ".join(f"{r} ({n})" for r, n in unplaced.most_common(10))
        print(f"::error::{summary} Unplaced: {worst}")
        return 1
    print(f"::notice::{summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
