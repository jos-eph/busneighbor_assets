#!/usr/bin/env python3
"""Compare two dated feed releases: which routes were added, ended, renamed, or changed.

Writes route_changes_<new date>.json, which the website reads to keep a page at an
ended route's address and to note a changed route's new ends and stops. The app never
reads it.

Each release is a folder holding septameta_<date>.json, and when the release has them,
route_names_<date>.json, septashapes_<date>.json, and route_stops_<date>.json. Without
the lines and stops of both feeds, the comparison is of routes only: nothing is listed
as changed, and an ended route gets no nearby routes.

Stdlib only, like the rest of the release workflow.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import build_route_pages
import route_facts
from report_route_changes import same_name

# A route counts as changed when one of these holds; smaller differences are the
# feed's day-to-day noise.
MIN_STOP_CHANGES = 3
MIN_LENGTH_CHANGE = 0.10

# Nearby routes for an ended one: picked one at a time, each the current route with a
# stop within NEARBY_RADIUS_M of the most of its stops that no route picked so far is near,
# as long as that's at least NEARBY_MIN_NEW_SHARE of its stops and NEARBY_MIN_NEW_STOPS stops.
NEARBY_RADIUS_M = 150
NEARBY_MIN_NEW_SHARE = 0.05
NEARBY_MIN_NEW_STOPS = 3
MAX_NEARBY = 3

FORMAT_VERSION = 1


@dataclass(frozen=True)
class Feed:
    date: str            # YYYYMMDD, the feed's start date
    meta: dict           # septameta_<date>.json
    names: dict          # route id -> name; empty when the release has none
    shapes: dict | None  # septashapes "routes", or None
    stops: dict | None   # route_stops "stops", or None

    @property
    def detailed(self) -> bool:
        return self.shapes is not None and self.stops is not None


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def load_feed(folder: Path) -> Feed:
    """A release's files, found by the date in its septameta file's name."""
    metas = sorted(folder.glob("septameta_*.json"))
    if len(metas) != 1:
        raise ValueError(f"{folder}: expected one septameta_<date>.json, found {len(metas)}")
    date = metas[0].stem.removeprefix("septameta_")
    shapes = _read(folder / f"septashapes_{date}.json")
    stops = _read(folder / f"route_stops_{date}.json")
    return Feed(
        date=date,
        meta=json.loads(metas[0].read_text(encoding="utf-8")),
        names=_read(folder / f"route_names_{date}.json") or {},
        shapes=shapes["routes"] if shapes else None,
        stops=stops["stops"] if stops else None,
    )


def listed(meta: dict) -> set[str]:
    """Every route id the feed lists, offered or not."""
    return {r.strip() for r in meta["buses"]["route_list"] if isinstance(r, str)}


def with_pages(meta: dict) -> list[str]:
    """The routes the website builds a page for, in catalog order."""
    return [r for r in build_route_pages.offered_routes(meta) if r not in build_route_pages.SHUTTLES]


def iso_date(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:]}"


def ends(feed: Feed, route_id: str) -> list[str]:
    found = route_facts.end_points(feed.shapes.get(route_id, []), feed.stops) if feed.detailed else None
    return list(found) if found else []


def direction_stops(feed: Feed, route_id: str) -> set[tuple[str, str]]:
    """(direction, stop name) for each of the route's stops. By direction, since most stops
    are a pair, one on each side of the street, and a route can drop just one of them."""
    return {(str(direction.get("dir")), name)
            for direction in feed.shapes.get(route_id, [])
            for listed in route_facts.stop_lists([direction], feed.stops)
            for name in listed["stops"]}


def nearby_routes(ended_stops: list[tuple[float, float]], routes: list[str], shapes: dict,
                  stops: dict) -> tuple[list[str], int]:
    """The routes, from `routes`, that between them stop near the most of an ended route's
    stops, and the percent of its stops they're near. Ties go to the earlier route in `routes`."""
    if not ended_stops:
        return [], 0
    near = route_facts.routes_near_each(ended_stops, routes, shapes, stops, NEARBY_RADIUS_M)
    floor = max(NEARBY_MIN_NEW_STOPS, NEARBY_MIN_NEW_SHARE * len(ended_stops))
    left = set(range(len(ended_stops)))
    picked: list[str] = []
    while len(picked) < MAX_NEARBY:
        gains = {r: sum(1 for i in left if r in near[i]) for r in routes if r not in picked}
        best = max(gains, key=gains.get, default=None)   # max keeps the first of a tie
        if best is None or gains[best] < floor:
            break
        picked.append(best)
        left = {i for i in left if best not in near[i]}
    covered = round(100 * (len(ended_stops) - len(left)) / len(ended_stops)) if picked else 0
    return picked, covered


def change(old: Feed, new: Feed, route_id: str) -> dict | None:
    """What changed about a route in both feeds, or None when nothing worth saying did."""
    if not (old.shapes.get(route_id) and new.shapes.get(route_id)):
        return None
    before, after = ends(old, route_id), ends(new, route_id)
    old_stops, new_stops = direction_stops(old, route_id), direction_stops(new, route_id)
    added = sorted(name for _, name in new_stops - old_stops)
    removed = sorted(name for _, name in old_stops - new_stops)
    old_length = route_facts.path_length_m(old.shapes[route_id])
    new_length = route_facts.path_length_m(new.shapes[route_id])
    length_change = (new_length - old_length) / old_length if old_length else 0.0
    if (set(before) == set(after) and len(added) + len(removed) < MIN_STOP_CHANGES
            and abs(length_change) < MIN_LENGTH_CHANGE):
        return None
    # One name per stop: a stop dropped in both directions is listed twice.
    return {"id": route_id, "ends_before": before, "ends_after": after,
            "stops_added": added, "stops_removed": removed,
            "length_change_pct": round(length_change * 100)}


def diff_feeds(old: Feed, new: Feed) -> dict:
    """The route changes from one feed to the next, each list in the new feed's catalog order
    (an ended route in the old feed's)."""
    old_pages, new_pages = with_pages(old.meta), with_pages(new.meta)
    old_listed, new_listed = listed(old.meta), listed(new.meta)
    gone = [r for r in old_pages if r not in new_listed]
    arrived = [r for r in new_pages if r not in old_listed]
    gone_names = {r: old.names.get(r) for r in gone}
    renamed = []
    for route_id in arrived:
        matches = same_name(new.names.get(route_id), gone_names)
        if len(matches) == 1 and not any(r["from"] == matches[0] for r in renamed):
            renamed.append({"from": matches[0], "to": route_id, "name": new.names[route_id]})
    renamed_from = {r["from"] for r in renamed}
    renamed_to = {r["to"] for r in renamed}

    detailed = old.detailed and new.detailed
    ended = []
    for route_id in gone:
        if route_id in renamed_from:
            continue
        nearby, covered = (nearby_routes(
            route_facts.stop_positions(old.shapes.get(route_id, []), old.stops),
            new_pages, new.shapes, new.stops) if detailed else ([], 0))
        ended.append({"id": route_id, "name": old.names.get(route_id, ""),
                      "ends": ends(old, route_id), "nearby": nearby,
                      "nearby_covers_pct": covered})
    changed = []
    if detailed:
        new_set = set(arrived)
        for route_id in new_pages:
            if route_id in old_pages and route_id not in new_set:
                found = change(old, new, route_id)
                if found:
                    changed.append(found)
    return {
        "v": FORMAT_VERSION,
        "from_feed": old.date,
        "to_feed": new.date,
        "effective_date": iso_date(new.date),
        "detailed": detailed,
        "added": [{"id": r, "name": new.names.get(r, "")} for r in arrived if r not in renamed_to],
        "ended": ended,
        "renamed": renamed,
        "changed": changed,
    }


def to_json(changes: dict) -> str:
    return json.dumps(changes, indent=1, ensure_ascii=False) + "\n"


def summary(changes: dict) -> str:
    """One Markdown paragraph for the run summary."""
    parts = [f"{len(changes[k])} {label}" for k, label in
             (("ended", "ended"), ("added", "added"), ("renamed", "renamed"),
              ("changed", "changed"))]
    detail = "" if changes["detailed"] else (
        " Routes only: a release lacks its lines and stops, so nothing is listed as changed.")
    return (f"Route changes from feed {changes['from_feed']} to {changes['to_feed']}: "
            f"{', '.join(parts)}.{detail}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-dir", required=True, help="the earlier release's files")
    parser.add_argument("--new-dir", required=True, help="the later release's files")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    changes = diff_feeds(load_feed(Path(args.old_dir)), load_feed(Path(args.new_dir)))
    Path(args.output).write_text(to_json(changes), encoding="utf-8")
    print(summary(changes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
