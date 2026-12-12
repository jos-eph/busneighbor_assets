#!/usr/bin/env python3
"""Build septatrips.json — where every scheduled bus trip ends.

Reads the bus feed from the SEPTA public GTFS bundle and writes, for each
route and direction, the places its trips end:

    sign       the destination on the bus, from trip_headsign
    stop       the last stop's id, and stop_name its name
    days       how many of those trips follow which day pattern
    trips      the trip ids: the first, then the gap from each to the next

The live vehicle feed names each bus's trip but not its destination, so the
app looks the trip up here.

A new schedule is published before it starts, and a new season replaces
nearly every trip id. So the file holds several schedules, each one whole:
the one just built, then every other that hasn't started, and the latest
other that has. Those come from the last published copy (--previous).

The format is a promise to app versions already installed. Adding a field is
fine; anything incompatible needs a new file name.

Stdlib only, so CI needs no dependency install.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import itertools
import json
import os
import sys
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple
from zoneinfo import ZoneInfo

import build_septa_meta
from build_septa_shapes import _rows, same_content, serialize

SCHEMA_VERSION = 1
OUTPUT_NAME = "septatrips.json"

# A few unusable trips shouldn't hold up the rest. More means a broken feed.
MAX_UNUSABLE_SHARE = 0.01

# Some trips never run during their schedule: standby buses for a Metro line,
# or a holiday just after it ends. Usually that's under 5% of trips, and 17% at
# most in the year to December 2026. More means a broken calendar.
MAX_IDLE_SHARE = 0.25

# SEPTA's service dates are local ones.
SERVICE_TIME_ZONE = ZoneInfo("America/New_York")

WEEKDAY_COLUMNS = (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
)
SERVICE_ADDED, SERVICE_REMOVED = "1", "2"

# Hand-kept corrections to trip_headsign, matched exactly.
DEFAULT_HEADSIGN_OVERRIDES_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "headsign_overrides.json"
)


class End(NamedTuple):
    """One place that trips of one route and direction end."""

    route: str
    direction: int
    sign: str
    stop: str
    stop_name: str


class Trip(NamedTuple):
    end: End
    days: str  # one character per day of the schedule, "1" if the trip runs


def _cell(row: dict, column: str) -> str:
    return (row.get(column) or "").strip()


def _parse_day(text: str) -> date:
    return datetime.strptime(text, "%Y%m%d").date()


def _days_between(first: str, last: str) -> list[date]:
    start, end = _parse_day(first), _parse_day(last)
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


# --- Reading the schedule ---------------------------------------------------


def last_stops(feed: zipfile.ZipFile) -> dict[str, str]:
    """trip_id -> the stop with its highest stop_sequence."""
    last: dict[str, tuple[int, str]] = {}
    for row in _rows(feed, "stop_times.txt"):
        trip_id, sequence = row["trip_id"], int(row["stop_sequence"])
        if trip_id not in last or sequence > last[trip_id][0]:
            last[trip_id] = (sequence, _cell(row, "stop_id"))
    return {trip_id: stop for trip_id, (_, stop) in last.items()}


def service_days(feed: zipfile.ZipFile) -> dict[str, set[date]]:
    """service_id -> the days it runs: calendar.txt, then its exceptions."""
    missing = {"calendar.txt", "calendar_dates.txt"} - set(feed.namelist())
    if missing:
        raise ValueError(f"the bus feed has no {' or '.join(sorted(missing))}")
    runs: dict[str, set[date]] = collections.defaultdict(set)
    for row in _rows(feed, "calendar.txt"):
        runs[row["service_id"]].update(
            day for day in _days_between(row["start_date"], row["end_date"])
            if row[WEEKDAY_COLUMNS[day.weekday()]] == "1"
        )
    for row in _rows(feed, "calendar_dates.txt"):
        day, kind = _parse_day(row["date"]), row["exception_type"]
        if kind == SERVICE_ADDED:
            runs[row["service_id"]].add(day)
        elif kind == SERVICE_REMOVED:
            runs[row["service_id"]].discard(day)
        else:
            raise ValueError(f"calendar_dates.txt has exception_type {kind!r}")
    return runs


def _trip_number(trip_id: str) -> int:
    """The id as a number, which is how the file stores it."""
    if not (trip_id.isascii() and trip_id.isdigit()) or str(int(trip_id)) != trip_id:
        raise ValueError(f"trip id {trip_id!r} is not a plain whole number")
    return int(trip_id)


def _end_of(row: dict, stop: str | None, stop_names: dict[str, str]) -> End | None:
    """Where a trips.txt row ends, or None when the feed doesn't say."""
    route, direction, sign = (
        _cell(row, column) for column in ("route_id", "direction_id", "trip_headsign")
    )
    if not (route and direction and sign and stop):
        return None
    return End(route, int(direction), sign, stop, stop_names.get(stop, ""))


def _day_pattern(days: set[date], span: list[date]) -> str:
    return "".join("1" if day in days else "0" for day in span)


def read_trips(feed: zipfile.ZipFile, span: list[date]) -> dict[int, Trip]:
    """Every usable trip, by number."""
    stop_names = {row["stop_id"]: _cell(row, "stop_name") for row in _rows(feed, "stops.txt")}
    last, services = last_stops(feed), service_days(feed)
    trips: dict[int, Trip] = {}
    unusable = 0
    for row in _rows(feed, "trips.txt"):
        trip_id = _cell(row, "trip_id")
        number = _trip_number(trip_id)
        end = _end_of(row, last.get(trip_id), stop_names)
        if end is None:
            unusable += 1
            continue
        days = services.get(row["service_id"], set())
        trips[number] = Trip(end, _day_pattern(days, span))
    _check_unusable(unusable, unusable + len(trips))
    _check_idle(sum("1" not in trip.days for trip in trips.values()), len(trips))
    return trips


def _check_unusable(unusable: int, total: int) -> None:
    if not unusable:
        return
    print(f"Left out {unusable} of {total} trips with no stops, sign, or direction",
          file=sys.stderr)
    if unusable > total * MAX_UNUSABLE_SHARE:
        raise ValueError(
            f"{unusable} of {total} trips have no stops, sign, or direction; "
            "refusing to publish a possibly broken feed"
        )


def _check_idle(idle: int, total: int) -> None:
    if not idle:
        return
    print(f"{idle} of {total} trips don't run during the schedule", file=sys.stderr)
    if idle > total * MAX_IDLE_SHARE:
        raise ValueError(
            f"{idle} of {total} trips don't run during the schedule; "
            "refusing to publish a possibly broken calendar"
        )


# --- Writing and reading the format -----------------------------------------


def _gaps(numbers: list[int]) -> list[int]:
    return numbers[:1] + [b - a for a, b in zip(numbers, numbers[1:])]


def pack(info: dict[str, str], trips: dict[int, Trip]) -> dict:
    """One schedule in the published format. unpack() reverses it."""
    by_end: dict[End, list[int]] = collections.defaultdict(list)
    for number in sorted(trips):
        by_end[trips[number].end].append(number)

    def most_trips_first(end: End):
        return end.route, end.direction, -len(by_end[end]), end.sign, end.stop, end.stop_name

    patterns: dict[str, int] = {}
    routes: dict[str, list[dict]] = {}
    for end in sorted(by_end, key=most_trips_first):
        numbers = by_end[end]
        directions = routes.setdefault(end.route, [])
        if not directions or directions[-1]["dir"] != end.direction:
            directions.append({"dir": end.direction, "ends": []})
        followed = collections.Counter(trips[number].days for number in numbers)
        directions[-1]["ends"].append({
            "sign": end.sign,
            "stop": end.stop,
            "stop_name": end.stop_name,
            "days": [
                [patterns.setdefault(pattern, len(patterns)), count]
                for pattern, count in followed.items()
            ],
            "trips": _gaps(numbers),
        })
    return {**info, "days": list(patterns), "routes": routes}


def _ends(feed: dict):
    """(End, its entry in the file) for each end of a schedule."""
    for route, directions in feed["routes"].items():
        for direction in directions:
            for entry in direction["ends"]:
                yield End(route, direction["dir"], entry["sign"], entry["stop"],
                          entry["stop_name"]), entry


def ends_by_trip(feed: dict) -> dict[int, End]:
    return {
        number: end
        for end, entry in _ends(feed)
        for number in itertools.accumulate(entry["trips"])
    }


def trips_by_day(feed: dict) -> dict[End, collections.Counter]:
    """How many trips each end has on each day of the schedule, by position."""
    totals: dict[End, collections.Counter] = {}
    for end, entry in _ends(feed):
        on_day = totals.setdefault(end, collections.Counter())
        for pattern, count in entry["days"]:
            for position, runs in enumerate(feed["days"][pattern]):
                if runs == "1":
                    on_day[position] += count
    return totals


def check_packed(feed: dict, trips: dict[int, Trip]) -> None:
    """Fail unless the packed schedule decodes to exactly `trips`."""
    if ends_by_trip(feed) != {number: trip.end for number, trip in trips.items()}:
        raise ValueError(f"{feed['gtfs_version']} does not decode to the same trips")
    for end, entry in _ends(feed):
        if sum(count for _, count in entry["days"]) != len(entry["trips"]):
            raise ValueError(f"{end} has day counts that don't add up to its trips")
    expected = {trip.end: collections.Counter() for trip in trips.values()}
    for trip in trips.values():
        expected[trip.end].update(p for p, runs in enumerate(trip.days) if runs == "1")
    if trips_by_day(feed) != expected:
        raise ValueError(f"{feed['gtfs_version']} does not decode to the same days")


# --- Corrections, and the earlier schedules ---------------------------------


def headsign_overrides(path: str) -> dict[str, str]:
    """{sign as published: sign to show}. A malformed file fails the build."""
    data = build_septa_meta._load_json_object(path, "headsign overrides")
    for sign, corrected in data.items():
        if not (isinstance(corrected, str) and sign.strip() and corrected.strip()):
            raise ValueError(f"headsign overrides {path}: {sign!r} needs a sign to show")
    return data


def _merged(first: dict, second: dict) -> dict:
    """Two entries for what is now one end."""
    counts = collections.Counter(dict(first["days"]))
    counts.update(dict(second["days"]))
    numbers = sorted([*itertools.accumulate(first["trips"]),
                      *itertools.accumulate(second["trips"])])
    return {**first, "days": [list(pair) for pair in counts.items()], "trips": _gaps(numbers)}


def _corrected_ends(entries: list[dict], overrides: dict[str, str]) -> list[dict]:
    by_place: dict[tuple, dict] = {}
    for entry in entries:
        entry = {**entry, "sign": overrides.get(entry["sign"], entry["sign"])}
        place = (entry["sign"], entry["stop"], entry["stop_name"])
        by_place[place] = _merged(by_place[place], entry) if place in by_place else entry
    return sorted(by_place.values(), key=lambda entry: (
        -len(entry["trips"]), entry["sign"], entry["stop"], entry["stop_name"]))


def correct_headsigns(feed: dict, overrides: dict[str, str]) -> dict:
    """The schedule with its signs corrected, joining ends that become one.

    Works on the published format, so a new correction reaches the earlier
    schedules too, whose trips are no longer at hand.
    """
    return {**feed, "routes": {
        route: [{**direction, "ends": _corrected_ends(direction["ends"], overrides)}
                for direction in directions]
        for route, directions in feed["routes"].items()
    }}


def note_unused_overrides(feeds: list[dict], overrides: dict[str, str]) -> None:
    signs = {end.sign for feed in feeds for end, _ in _ends(feed)}
    for sign in sorted(overrides.keys() - signs):
        print(f"::notice::headsign_overrides.json: no trip is signed {sign!r} any more.")


def still_needed(feeds: list[dict], start: str, today: str) -> list[dict]:
    """The published schedules to keep beside a new one that starts on `start`.

    Every one that hasn't started, then the latest that has. Not just the
    newest: SEPTA sometimes updates this season after publishing the next.
    """
    others = sorted((feed for feed in feeds if feed["start"] != start),
                    key=lambda feed: feed["start"])
    started = [feed for feed in others if feed["start"] <= today]
    return [feed for feed in others if feed["start"] > today] + started[-1:]


def load_published(path: str) -> dict:
    """The last published copy. Anything wrong with it fails the build, since
    building without it would drop the earlier schedules."""
    document = build_septa_meta._load_json_object(path, "previous")
    if document.get("v") != SCHEMA_VERSION or not document.get("feeds"):
        raise ValueError(f"previous file {path} has v {document.get('v')!r} "
                         f"and {len(document.get('feeds') or [])} schedules")
    return document


# --- Putting it together ----------------------------------------------------


def build_schedule(bundle_path: str) -> dict:
    """The bundle's own schedule, as published."""
    feed = build_septa_meta.open_bus_feed(bundle_path)
    meta = build_septa_meta.feed_meta(feed)
    trips = read_trips(feed, _days_between(meta["start_date"], meta["end_date"]))
    info = {"gtfs_version": meta["version"], "start": meta["start_date"], "end": meta["end_date"]}
    schedule = pack(info, trips)
    check_packed(schedule, trips)
    if len(schedule["routes"]) < build_septa_meta.MIN_ROUTES:
        raise ValueError(
            f"only {len(schedule['routes'])} routes have trips, below the "
            f"{build_septa_meta.MIN_ROUTES} sanity floor; refusing to publish "
            "a possibly truncated feed"
        )
    return schedule


def build(bundle_path: str, generated: datetime, today: str, previous: dict | None = None,
          overrides: dict[str, str] | None = None) -> dict:
    overrides = overrides or {}
    schedule = build_schedule(bundle_path)
    earlier = still_needed(previous["feeds"], schedule["start"], today) if previous else []
    feeds = [schedule, *earlier]
    note_unused_overrides([schedule], overrides)
    return {
        "v": SCHEMA_VERSION,
        "generated": generated.strftime("%Y-%m-%dT%H:%M:%SZ"),
        # The schedule just built comes first: is_current relies on it.
        "feeds": [correct_headsigns(feed, overrides) for feed in feeds],
    }


def is_current(published: dict, septameta: dict) -> bool:
    """Whether the published file was built from septameta.json's feed."""
    return published["feeds"][0]["gtfs_version"] == septameta["meta"]["version"]


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _report(document: dict, payload: bytes) -> None:
    for feed in document["feeds"]:
        ends = [entry for _, entry in _ends(feed)]
        directions = sum(len(entries) for entries in feed["routes"].values())
        print(
            f"{feed['gtfs_version']} from {feed['start']}: "
            f"{sum(len(entry['trips']) for entry in ends)} trips, {len(feed['routes'])} routes, "
            f"{directions} directions, {len(ends)} ends, {len(feed['days'])} day patterns",
            file=sys.stderr,
        )
    print(f"{len(payload) // 1024} KB raw, {len(gzip.compress(payload)) // 1024} KB gzipped",
          file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="out")
    parser.add_argument(
        "--source-url",
        default=build_septa_meta.DEFAULT_SOURCE_URL,
        help="SEPTA GTFS bundle URL (ignored when --gtfs-zip is given)",
    )
    parser.add_argument("--gtfs-zip", help="use this local bundle instead of downloading")
    parser.add_argument("--previous", help="the last published septatrips.json")
    parser.add_argument(
        "--today",
        metavar="YYYYMMDD",
        help="the service date to build for (default: today in Philadelphia)",
    )
    parser.add_argument(
        "--headsign-overrides",
        default=DEFAULT_HEADSIGN_OVERRIDES_PATH,
        help="headsign_overrides.json to correct trip_headsign with",
    )
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("A", "B"),
        help="exit 0 if two septatrips.json files match apart from `generated`, else 1",
    )
    parser.add_argument(
        "--is-current",
        nargs=2,
        metavar=("PUBLISHED", "SEPTAMETA"),
        help="exit 0 if a septatrips.json was built from septameta.json's feed, else 1",
    )
    args = parser.parse_args(argv)

    if args.compare:
        return 0 if same_content(*(_load(path) for path in args.compare)) else 1
    if args.is_current:
        return 0 if is_current(*(_load(path) for path in args.is_current)) else 1

    # Before the download, so a bad input fails at once.
    previous = load_published(args.previous) if args.previous else None
    overrides = headsign_overrides(args.headsign_overrides)
    now = datetime.now(timezone.utc)
    today = args.today or now.astimezone(SERVICE_TIME_ZONE).strftime("%Y%m%d")

    os.makedirs(args.output_dir, exist_ok=True)
    bundle = args.gtfs_zip
    if bundle is None:
        bundle = os.path.join(args.output_dir, "gtfs_public.zip")
        print(f"Downloading {args.source_url}", file=sys.stderr)
        build_septa_meta.download(args.source_url, bundle)

    document = build(bundle, now, today, previous, overrides)
    payload = serialize(document)
    path = os.path.join(args.output_dir, OUTPUT_NAME)
    with open(path, "wb") as handle:
        handle.write(payload)
    _report(document, payload)
    print(f"Wrote {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
