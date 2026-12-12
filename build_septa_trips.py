#!/usr/bin/env python3
"""Build septatrips.json — where every scheduled bus trip ends.

Reads the bus feed from the SEPTA public GTFS bundle and writes, for each
route and direction, the places its trips end:

    sign            the destination on the bus, from trip_headsign
    last_stop       the last stop's id and name
    trip_ids        the trips, under the calendar that says which days they run:
                    {"saturdays": "892101-892157, 892160"}
    other_trip_ids  the same, for ids that aren't plain whole numbers, which
                    can't be written as ranges. Left out when there are none.

The live vehicle feed names each bus's trip but not its destination, so the
app looks the trip up here.

A new schedule is published before it starts, and a new season replaces
nearly every trip id. So the file holds several schedules, each one whole:
the one just built, then every other that hasn't started, and the latest
other that has. Those come from the last published copy (--previous).

Once an app release reads the file, its format is a promise to installed
versions. Adding a field is fine; anything incompatible needs a new file name.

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
from typing import Iterable, NamedTuple
from zoneinfo import ZoneInfo

import build_septa_meta
from build_septa_shapes import _rows, same_content

SCHEMA_VERSION = 2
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

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WEEK_NAMES = {WEEKDAYS[:5]: "weekdays", WEEKDAYS[5:]: "weekends", WEEKDAYS: "every_day"} | {
    (day,): f"{column}s" for day, column in zip(WEEKDAYS, WEEKDAY_COLUMNS)}
# A calendar this short is listed, and a name spells out this many dates.
MAX_DAYS_LISTED = 2
MAX_DATES_NAMED = 2

DIRECTION_PREFIX = "direction_"
# Characters a value can take before it's broken up over several lines.
MAX_LINE = 120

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
    days: frozenset[date]  # the days of the schedule it runs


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


def _end_of(row: dict, stop: str | None, stop_names: dict[str, str]) -> End | None:
    """Where a trips.txt row ends, or None when the feed doesn't say."""
    route, direction, sign = (
        _cell(row, column) for column in ("route_id", "direction_id", "trip_headsign")
    )
    if not (route and direction and sign and stop):
        return None
    return End(route, int(direction), sign, stop, stop_names.get(stop, ""))


def read_trips(feed: zipfile.ZipFile, span: list[date]) -> dict[str, Trip]:
    """Every usable trip, by id."""
    stop_names = {row["stop_id"]: _cell(row, "stop_name") for row in _rows(feed, "stops.txt")}
    last = last_stops(feed)
    in_span = {service: frozenset(days.intersection(span))
               for service, days in service_days(feed).items()}
    trips: dict[str, Trip] = {}
    unusable = 0
    for row in _rows(feed, "trips.txt"):
        trip_id = _cell(row, "trip_id")
        end = _end_of(row, last.get(trip_id), stop_names)
        if end is None or not trip_id:
            unusable += 1
            continue
        trips[trip_id] = Trip(end, in_span.get(row["service_id"], frozenset()))
    _check_unusable(unusable, unusable + len(trips))
    _check_idle(sum(not trip.days for trip in trips.values()), len(trips))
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


# --- Calendars --------------------------------------------------------------


def calendar_rule(days: frozenset[date], span: list[date]) -> dict:
    """The days as a rule a person can read. calendar_days() reverses it.

    Usually the weekdays it runs `every` week, with a `from` or `until` if it
    doesn't last the whole schedule, the dates it skips (`except`), and those it
    adds (`plus`). Days that follow no weekly rule are listed under `only`.
    """
    only = {"only": sorted(map(str, days))}
    covered = [day for day in span if days and min(days) <= day <= max(days)]
    total, runs = (collections.Counter(day.weekday() for day in some) for some in (covered, days))
    week = [weekday for weekday in range(7) if runs[weekday] * 2 > total[weekday]]
    if len(days) <= MAX_DAYS_LISTED or not week:
        return only
    regular = [day for day in span if day.weekday() in week]
    first, last = (pick(days.intersection(regular)) for pick in (min, max))
    usual = {day for day in regular if first <= day <= last}
    skipped, added = sorted(map(str, usual - days)), sorted(map(str, days - usual))
    if (len(skipped) + len(added)) * 2 >= len(days):  # hardly a rule
        return only
    rule = {"every": [WEEKDAYS[weekday] for weekday in week]}
    if regular[0] < first:
        rule["from"] = str(first)
    if regular[-1] > last:
        rule["until"] = str(last)
    return rule | {key: dates for key, dates in (("except", skipped), ("plus", added)) if dates}


def calendar_days(rule: dict, span: list[date]) -> frozenset[date]:
    if "only" in rule:
        return frozenset(map(date.fromisoformat, rule["only"]))
    first, last = rule.get("from", str(span[0])), rule.get("until", str(span[-1]))
    usual = {day for day in span
             if WEEKDAYS[day.weekday()] in rule["every"] and first <= str(day) <= last}
    skipped, added = (set(map(date.fromisoformat, rule.get(key, []))) for key in ("except", "plus"))
    return frozenset(usual - skipped | added)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _sunday_service_holidays(year: int) -> set[date]:
    """New Year's, Memorial, Independence, and Labor Days, Thanksgiving, and Christmas."""
    memorial_day = _nth_weekday(year, 6, 0, 1) - timedelta(days=7)
    return {date(year, 1, 1), memorial_day, date(year, 7, 4), _nth_weekday(year, 9, 0, 1),
            _nth_weekday(year, 11, 3, 4), date(year, 12, 25)}


def _common_names(calendars: set[frozenset[date]], span: list[date]) -> dict[frozenset[date], str]:
    """Names for the calendars most trips use."""
    holidays = {day for day in span if day in _sunday_service_holidays(day.year)}
    weekdays = frozenset(day for day in span if day.weekday() < 5) - holidays
    names = {
        weekdays: "weekdays",
        frozenset(day for day in span if day.weekday() == 5) - holidays: "saturdays",
        frozenset(day for day in span if day.weekday() == 6) | holidays: "sundays_and_holidays",
    }
    # Two calendars often split the weekdays: most of them, and a few that
    # include the days before New Year's. SEPTA doesn't say why; schools are
    # closed on the few, so that's what they're named for.
    before_new_year = {day for day in weekdays if day.month == 12 and day.day > 25}
    for most in calendars:
        few = weekdays - most
        if before_new_year and most < weekdays and before_new_year <= few and few in calendars:
            names[most], names[few] = "school_weekdays", "school_break_weekdays"
    return names


def _dates_name(dates: list[str], holidays: set[str]) -> str:
    if dates and set(dates) == holidays:
        return "holidays"
    if len(dates) > MAX_DATES_NAMED:
        return f"{len(dates)}_dates"
    return "_and_".join(f"{day:%b}_{day.day}".lower() for day in map(date.fromisoformat, dates))


def _rule_name(rule: dict, span: list[date]) -> str:
    """A name that says the rule: "saturdays_except_dec_5"."""
    if "only" in rule:
        return f"only_{_dates_name(rule['only'], set())}" if rule["only"] else "never"
    every = tuple(rule["every"])
    words = [WEEK_NAMES.get(every) or "_".join(every).lower()]
    words += [f"{key}_{_dates_name([rule[key]], set())}" for key in ("from", "until") if key in rule]
    usual = calendar_days({**rule, "except": [], "plus": []}, span)
    holidays = {str(day) for day in usual if day in _sunday_service_holidays(day.year)}
    if "except" in rule:
        words.append(f"except_{_dates_name(rule['except'], holidays)}")
    if "plus" in rule:
        words.append(f"plus_{_dates_name(rule['plus'], set())}")
    return "_".join(words)


def name_calendars(trips: Iterable[Trip], span: list[date]) -> dict[frozenset[date], str]:
    """A name for each set of days that trips run, those with the most trips first."""
    used = collections.Counter(trip.days for trip in trips)
    common = _common_names(set(used), span)
    names: dict[frozenset[date], str] = {}
    for days in sorted(used, key=lambda days: (-used[days], sorted(days))):
        name = unique = common.get(days) or _rule_name(calendar_rule(days, span), span)
        for n in itertools.count(2):
            if unique not in names.values():
                break
            unique = f"{name}_{n}"
        names[days] = unique
    return names


# --- Writing and reading the format -----------------------------------------


def _is_whole_number(trip_id: str) -> bool:
    """Whether the id survives being read as a number: not "0101", or "A7"."""
    return trip_id.isascii() and trip_id.isdigit() and str(int(trip_id)) == trip_id


def to_ranges(trip_ids: Iterable[str]) -> str:
    """["7", "1", "2", "3"] -> "1-3, 7" """
    runs: list[list[int]] = []
    for number in sorted(map(int, trip_ids)):
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)


def from_ranges(text: str) -> list[str]:
    """"1-3, 7" -> ["1", "2", "3", "7"]"""
    trip_ids = []
    for piece in text.split(", "):
        first, _, last = piece.partition("-")
        trip_ids += map(str, range(int(first), int(last or first) + 1))
    return trip_ids


def _span(schedule: dict) -> list[date]:
    first, last = (date.fromisoformat(schedule[key]) for key in ("first_day", "last_day"))
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def _entry(end: End, trips: dict[str, frozenset[date]], names: dict[frozenset[date], str]) -> dict:
    """One end, as published. `trips` is the days each of its trips runs."""
    numbers: dict[str, list[str]] = collections.defaultdict(list)
    others: dict[str, list[str]] = collections.defaultdict(list)
    for trip_id, days in trips.items():
        (numbers if _is_whole_number(trip_id) else others)[names[days]].append(trip_id)
    entry = {
        "sign": end.sign,
        "last_stop": {"id": end.stop, "name": end.stop_name},
        "trip_ids": {name: to_ranges(numbers[name]) for name in names.values() if name in numbers},
    }
    if others:
        entry["other_trip_ids"] = {
            name: sorted(others[name]) for name in names.values() if name in others}
    return entry


def pack(info: dict[str, str], trips: dict[str, Trip]) -> dict:
    """One schedule in the published format. unpack() reverses it."""
    span = _span(info)
    names = name_calendars(trips.values(), span)
    by_end: dict[End, dict[str, frozenset[date]]] = collections.defaultdict(dict)
    for trip_id, trip in trips.items():
        by_end[trip.end][trip_id] = trip.days

    def most_trips_first(end: End):
        return end.route, end.direction, -len(by_end[end]), end.sign, end.stop, end.stop_name

    routes: dict[str, dict[str, list[dict]]] = {}
    for end in sorted(by_end, key=most_trips_first):
        directions = routes.setdefault(end.route, {})
        directions.setdefault(f"{DIRECTION_PREFIX}{end.direction}", []).append(
            _entry(end, by_end[end], names))
    calendars = {name: calendar_rule(days, span) for days, name in names.items()}
    return {**info, "calendars": calendars, "routes": routes}


def unpack(schedule: dict) -> dict[str, Trip]:
    """Every trip of a published schedule, by id."""
    span = _span(schedule)
    days = {name: calendar_days(rule, span) for name, rule in schedule["calendars"].items()}
    trips: dict[str, Trip] = {}
    for route, directions in schedule["routes"].items():
        for direction, entries in directions.items():
            number = int(direction.removeprefix(DIRECTION_PREFIX))
            for entry in entries:
                stop = entry["last_stop"]
                end = End(route, number, entry["sign"], stop["id"], stop["name"])
                for name, text in entry["trip_ids"].items():
                    trips.update(dict.fromkeys(from_ranges(text), Trip(end, days[name])))
                for name, trip_ids in entry.get("other_trip_ids", {}).items():
                    trips.update(dict.fromkeys(trip_ids, Trip(end, days[name])))
    return trips


def check_packed(schedule: dict, trips: dict[str, Trip]) -> None:
    """Fail unless the packed schedule reads back as exactly `trips`."""
    if unpack(schedule) != trips:
        raise ValueError(f"{schedule['version']} does not read back as the same trips")


def _laid_out(value: object, indent: str = "") -> str:
    text = json.dumps(value, ensure_ascii=False)
    nested = isinstance(value, dict) or (
        isinstance(value, list) and any(isinstance(item, dict) for item in value))
    if not nested or len(text) <= MAX_LINE:
        return text
    deeper = indent + " "
    if isinstance(value, dict):
        opening, closing = "{}"
        lines = [f"{json.dumps(key, ensure_ascii=False)}: {_laid_out(item, deeper)}"
                 for key, item in value.items()]
    else:
        opening, closing = "[]"
        lines = [_laid_out(item, deeper) for item in value]
    body = f",\n{deeper}".join(lines)
    return f"{opening}\n{deeper}{body}\n{indent}{closing}"


def serialize(document: dict) -> bytes:
    """Short values on one line and long ones broken up, since people read this file too."""
    return (_laid_out(document) + "\n").encode("utf-8")


# --- Corrections, and the earlier schedules ---------------------------------


def headsign_overrides(path: str) -> dict[str, str]:
    """{sign as published: sign to show}. A malformed file fails the build."""
    data = build_septa_meta._load_json_object(path, "headsign overrides")
    for sign, corrected in data.items():
        if not (isinstance(corrected, str) and sign.strip() and corrected.strip()):
            raise ValueError(f"headsign overrides {path}: {sign!r} needs a sign to show")
    return data


def correct_headsigns(schedule: dict, overrides: dict[str, str]) -> dict:
    """The schedule with its signs corrected, joining ends that become one.

    Works on the published format, so a new correction reaches the earlier
    schedules too, whose feeds are no longer at hand.
    """
    info = {key: schedule[key] for key in ("version", "first_day", "last_day")}
    return pack(info, {
        trip_id: trip._replace(end=trip.end._replace(
            sign=overrides.get(trip.end.sign, trip.end.sign)))
        for trip_id, trip in unpack(schedule).items()
    })


def note_unused_overrides(schedule: dict, overrides: dict[str, str]) -> None:
    signs = {trip.end.sign for trip in unpack(schedule).values()}
    for sign in sorted(overrides.keys() - signs):
        print(f"::notice::headsign_overrides.json: no trip is signed {sign!r} any more.")


def still_needed(schedules: list[dict], first_day: str, today: str) -> list[dict]:
    """The published schedules to keep beside a new one that starts on `first_day`.

    Every one that hasn't started, then the latest that has. Not just the
    newest: SEPTA sometimes updates this season after publishing the next.
    """
    others = sorted((each for each in schedules if each["first_day"] != first_day),
                    key=lambda each: each["first_day"])
    started = [each for each in others if each["first_day"] <= today]
    return [each for each in others if each["first_day"] > today] + started[-1:]


def load_published(path: str) -> dict | None:
    """The last published copy. Anything wrong with it fails the build, since
    building without it would drop the earlier schedules."""
    document = build_septa_meta._load_json_object(path, "previous")
    if document.get("v") == 1 and len(document.get("feeds") or []) == 1:
        # The first format was only ever published with one schedule, the one
        # being rebuilt, so it has no earlier ones to carry over.
        return None
    if document.get("v") != SCHEMA_VERSION or not document.get("schedules"):
        raise ValueError(f"previous file {path} has v {document.get('v')!r} "
                         f"and {len(document.get('schedules') or [])} schedules")
    return document


# --- Putting it together ----------------------------------------------------


def build_schedule(bundle_path: str) -> dict:
    """The bundle's own schedule, as published."""
    feed = build_septa_meta.open_bus_feed(bundle_path)
    meta = build_septa_meta.feed_meta(feed)
    trips = read_trips(feed, _days_between(meta["start_date"], meta["end_date"]))
    info = {"version": meta["version"], "first_day": str(_parse_day(meta["start_date"])),
            "last_day": str(_parse_day(meta["end_date"]))}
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
    earlier = []
    if previous:
        earlier = still_needed(previous["schedules"], schedule["first_day"], today)
    note_unused_overrides(schedule, overrides)
    return {
        "v": SCHEMA_VERSION,
        "generated": generated.strftime("%Y-%m-%dT%H:%M:%SZ"),
        # The schedule just built comes first: is_current relies on it.
        "schedules": [correct_headsigns(each, overrides) for each in (schedule, *earlier)],
    }


def is_current(published: dict, septameta: dict) -> bool:
    """Whether the published file was built from septameta.json's feed."""
    return published["schedules"][0]["version"] == septameta["meta"]["version"]


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _report(document: dict, payload: bytes) -> None:
    for schedule in document["schedules"]:
        trips = unpack(schedule)
        ends = {trip.end for trip in trips.values()}
        others = sum(not _is_whole_number(trip_id) for trip_id in trips)
        print(
            f"{schedule['version']} from {schedule['first_day']}: {len(trips)} trips, "
            f"{len(schedule['routes'])} routes, {len({end[:2] for end in ends})} directions, "
            f"{len(ends)} ends, {len(schedule['calendars'])} calendars, "
            f"{others} trip ids that aren't whole numbers",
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
        type=lambda text: str(_parse_day(text)),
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
    today = args.today or now.astimezone(SERVICE_TIME_ZONE).date().isoformat()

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
