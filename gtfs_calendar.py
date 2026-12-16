"""Which days each service in the bus feed runs. Stdlib only."""

from __future__ import annotations

import collections
import csv
import io
import zipfile
from datetime import date, datetime, timedelta

WEEKDAY_COLUMNS = (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
)
SERVICE_ADDED, SERVICE_REMOVED = "1", "2"


def parse_day(text: str) -> date:
    return datetime.strptime(text, "%Y%m%d").date()


def days_between(first: str, last: str) -> list[date]:
    start, end = parse_day(first), parse_day(last)
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def _rows(feed: zipfile.ZipFile, name: str):
    # utf-8-sig: SEPTA's GTFS text files carry a BOM.
    with feed.open(name) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))


def service_days(feed: zipfile.ZipFile) -> dict[str, set[date]]:
    """service_id -> the days it runs: calendar.txt, then its exceptions."""
    missing = {"calendar.txt", "calendar_dates.txt"} - set(feed.namelist())
    if missing:
        raise ValueError(f"the bus feed has no {' or '.join(sorted(missing))}")
    runs: dict[str, set[date]] = collections.defaultdict(set)
    for row in _rows(feed, "calendar.txt"):
        runs[row["service_id"]].update(
            day for day in days_between(row["start_date"], row["end_date"])
            if row[WEEKDAY_COLUMNS[day.weekday()]] == "1"
        )
    for row in _rows(feed, "calendar_dates.txt"):
        day, kind = parse_day(row["date"]), row["exception_type"]
        if kind == SERVICE_ADDED:
            runs[row["service_id"]].add(day)
        elif kind == SERVICE_REMOVED:
            runs[row["service_id"]].discard(day)
        else:
            raise ValueError(f"calendar_dates.txt has exception_type {kind!r}")
    return runs
