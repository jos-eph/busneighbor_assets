"""Unit tests for build_septa_trips. Stdlib only, no network."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import build_septa_meta  # noqa: E402
import build_septa_trips  # noqa: E402
from build_septa_trips import End, Trip  # noqa: E402

GENERATED = datetime(2026, 12, 12, 6, 0, tzinfo=timezone.utc)

# Filler routes keep the fixture above the MIN_ROUTES floor. Each has one trip.
FILLER_COUNT = build_septa_meta.MIN_ROUTES
FIRST_FILLER_TRIP = 900_000

# The schedule runs Friday, December 18, 2026 through Thursday, January 7, 2027.
START, END = "20261218", "20270107"
TODAY = "2026-12-18"
WEEKDAYS, SATURDAY, SUNDAY = "1111100", "0000010", "0000001"

CALENDAR = {"WK": (START, END, WEEKDAYS), "SA": (START, END, SATURDAY), "SU": (START, END, SUNDAY)}
# Christmas runs the Sunday schedule.
CHRISTMAS = [("WK", "20261225", "2"), ("SU", "20261225", "1")]

STOPS = {"s1": "Navy Yard", "s2": "Broad-Oregon Loop", "s3": "12th St & Vine St"}

NAVY_YARD = End("45", 0, "Navy Yard", "s1", "Navy Yard")
BROAD_OREGON = End("45", 0, "Broad-Oregon", "s2", "Broad-Oregon Loop")
VINE = End("45", 1, "12th-Vine", "s3", "12th St & Vine St")

# Route 45: (trip, direction, service, sign, last stop).
TRIPS = [
    ("101", 0, "WK", "Navy Yard", "s1"),
    ("102", 0, "WK", "Navy Yard", "s1"),
    ("105", 0, "SA", "Navy Yard", "s1"),
    ("110", 0, "WK", "Broad-Oregon", "s2"),
    ("200", 1, "SU", "12th-Vine", "s3"),
]


def make_feed(trips=None, *, start=START, end=END, version="v1", calendar=None,
              exceptions=None, fillers=FILLER_COUNT, leave_out=(), trips_extra="",
              stop_times_extra=""):
    trips = TRIPS if trips is None else trips
    if calendar is None:
        calendar = {name: (start, end, days) for name, (_, _, days) in CALENDAR.items()}
    exceptions = CHRISTMAS if exceptions is None else exceptions
    filler = [(str(FIRST_FILLER_TRIP + i), f"F{i}") for i in range(fillers)]
    files = {
        "routes.txt": "route_id,route_type,route_sort_order\n45,3,1\n",
        "feed_info.txt": (
            "feed_publisher_name,feed_lang,feed_start_date,feed_end_date,feed_version\n"
            f"SEPTA,en,{start},{end},{version}\n"
        ),
        "stops.txt": "stop_id,stop_name\n" + "".join(
            f"{stop},{name}\n" for stop, name in STOPS.items()),
        "calendar.txt": (
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
            "start_date,end_date\n"
            + "".join(f"{name},{','.join(days)},{first},{last}\n"
                      for name, (first, last, days) in calendar.items())
            + f"ALL,1,1,1,1,1,1,1,{start},{end}\n"
        ),
        "calendar_dates.txt": "service_id,date,exception_type\n" + "".join(
            f"{','.join(row)}\n" for row in exceptions),
        "trips.txt": (
            "route_id,service_id,trip_id,trip_headsign,direction_id\n"
            + "".join(f"45,{service},{trip},{sign},{direction}\n"
                      for trip, direction, service, sign, _ in trips)
            + "".join(f"{route},ALL,{trip},Downtown,0\n" for trip, route in filler)
            + trips_extra
        ),
        # The last stop is written first, and its sequence is 10, to prove that
        # the highest number wins: not the last row, and not the last as text.
        "stop_times.txt": (
            "trip_id,stop_id,stop_sequence\n"
            + "".join(f"{trip},{stop},10\n{trip},mid,9\n" for trip, *_, stop in trips)
            + "".join(f"{trip},s1,1\n" for trip, _ in filler)
            + stop_times_extra
        ),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, text in files.items():
            if name not in leave_out:
                # SEPTA's files start with a BOM.
                zf.writestr(name, "﻿" + text)
    return buffer.getvalue()


class BuildTestCase(unittest.TestCase):
    def setUp(self):
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        for quiet in (contextlib.redirect_stdout(self.stdout),
                      contextlib.redirect_stderr(self.stderr)):
            quiet.__enter__()
            self.addCleanup(quiet.__exit__, None, None, None)

    def build(self, feed_bytes, *, today=TODAY, previous=None, overrides=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bus.zip")
            with open(path, "wb") as handle:
                handle.write(feed_bytes)
            return build_septa_trips.build(path, GENERATED, today, previous, overrides)

    def schedule(self, *args, **kwargs):
        return self.build(*args, **kwargs)["schedules"][0]

    def entries(self, schedule, direction=0):
        return schedule["routes"]["45"][f"direction_{direction}"]

    def trips_on(self, schedule, end, day):
        """How many trips end at `end` on `day` (YYYYMMDD), read from the file alone."""
        day = build_septa_trips._parse_day(day)
        return sum(trip.end == end and day in trip.days
                   for trip in build_septa_trips.unpack(schedule).values())


class TestFormat(BuildTestCase):
    def test_header(self):
        document = self.build(make_feed())
        self.assertEqual(list(document), ["v", "generated", "schedules"])
        self.assertEqual((document["v"], document["generated"]), (2, "2026-12-12T06:00:00Z"))
        schedule, = document["schedules"]
        self.assertEqual((schedule["version"], schedule["first_day"], schedule["last_day"]),
                         ("v1", "2026-12-18", "2027-01-07"))

    def test_an_end(self):
        self.assertEqual(self.entries(self.schedule(make_feed()))[0], {
            "sign": "Navy Yard",
            "last_stop": {"id": "s1", "name": "Navy Yard"},
            "trip_ids": {"weekdays_except_dec_25": "101-102", "saturdays": "105"},
        })

    def test_trip_ids_that_are_not_whole_numbers_are_listed_separately(self):
        odd = ["0101", "1.0", "A-7", "٤"]
        trips = [(trip, 0, service, "Navy Yard", "s1")
                 for trip, service in [("7", "SA"), *((each, "SA") for each in odd), ("B", "WK")]]
        schedule = self.schedule(make_feed(trips))
        entry, = self.entries(schedule)
        self.assertEqual(entry["trip_ids"], {"saturdays": "7"})
        self.assertEqual(entry["other_trip_ids"],
                         {"saturdays": odd, "weekdays_except_dec_25": ["B"]})
        self.assertLessEqual({"7", "B", *odd}, build_septa_trips.unpack(schedule).keys())

    def test_other_trip_ids_is_left_out_when_there_are_none(self):
        self.assertNotIn(b"other_trip_ids", build_septa_trips.serialize(self.build(make_feed())))

    def test_ranges(self):
        for trip_ids, text in ((["7", "10", "8", "1", "9"], "1, 7-10"), (["1", "2"], "1-2"),
                               (["5"], "5")):
            with self.subTest(text=text):
                self.assertEqual(build_septa_trips.to_ranges(trip_ids), text)
                self.assertCountEqual(build_septa_trips.from_ranges(text), trip_ids)

    def test_the_written_file_is_the_same_document(self):
        document = self.build(make_feed())
        text = build_septa_trips.serialize(document).decode()
        self.assertEqual(json.loads(text), document)
        self.assertIn('\n    "saturdays": {"every": ["Sat"]},\n', text)

    def test_last_stop_is_the_highest_sequence(self):
        feed = self.schedule(make_feed())
        self.assertEqual([entry["last_stop"]["id"] for entry in self.entries(feed)], ["s1", "s2"])

    def test_most_trips_first(self):
        signs = [entry["sign"] for entry in self.entries(self.schedule(make_feed()))]
        self.assertEqual(signs, ["Navy Yard", "Broad-Oregon"])

    def test_tied_ends_order_by_sign_then_stop(self):
        trips = [("1", 0, "WK", "B", "s1"), ("2", 0, "WK", "A", "s2"), ("3", 0, "WK", "A", "s1")]
        entries = self.entries(self.schedule(make_feed(trips)))
        self.assertEqual([(e["sign"], e["last_stop"]["id"]) for e in entries],
                         [("A", "s1"), ("A", "s2"), ("B", "s1")])

    def test_reads_back_as_the_trips_it_was_given(self):
        trips = build_septa_trips.unpack(self.schedule(make_feed()))
        self.assertEqual({n: t.end for n, t in trips.items() if int(n) < FIRST_FILLER_TRIP}, {
            "101": NAVY_YARD, "102": NAVY_YARD, "105": NAVY_YARD, "110": BROAD_OREGON,
            "200": VINE,
        })

    def test_a_stop_missing_from_stops_has_an_empty_name(self):
        entry, = self.entries(self.schedule(make_feed([("1", 0, "WK", "Gone", "s9")])))
        self.assertEqual(entry["last_stop"], {"id": "s9", "name": ""})


class TestDays(BuildTestCase):
    def test_an_end_used_only_on_weekdays(self):
        feed = self.schedule(make_feed())
        self.assertEqual(self.trips_on(feed, BROAD_OREGON, "20261218"), 1)  # Friday
        self.assertEqual(self.trips_on(feed, BROAD_OREGON, "20261219"), 0)  # Saturday

    def test_an_end_whose_trips_follow_two_patterns(self):
        feed = self.schedule(make_feed())
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261218"), 2)  # Friday
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261219"), 1)  # Saturday

    def test_a_holiday_that_runs_sunday_service(self):
        feed = self.schedule(make_feed())
        christmas = "20261225"  # a Friday
        self.assertEqual(self.trips_on(feed, NAVY_YARD, christmas), 0)
        self.assertEqual(self.trips_on(feed, VINE, christmas), 1)

    def test_a_day_added_and_a_day_removed(self):
        feed = self.schedule(make_feed(
            exceptions=[("SA", "20261221", "1"), ("SA", "20261219", "2")]))
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261221"), 3)  # Monday, 2 + 1
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261219"), 0)
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261226"), 1)  # the next Saturday

    def test_service_that_runs_only_on_added_days(self):
        feed = self.schedule(make_feed(
            [("1", 0, "SPECIAL", "Navy Yard", "s1")],
            exceptions=[("SPECIAL", "20261231", "1")]))
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261231"), 1)
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261230"), 0)

    def test_across_new_year(self):
        feed = self.schedule(make_feed())
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261231"), 2)  # Thursday
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20270101"), 2)  # Friday
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20270102"), 1)  # Saturday

    def test_across_a_clock_change(self):
        # Clocks go forward on Sunday, March 14, 2027, a 23-hour day.
        feed = self.schedule(make_feed(start="20270312", end="20270316", exceptions=[]),
                             today="2027-03-12")
        self.assertEqual(
            [self.trips_on(feed, NAVY_YARD, f"202703{day}") for day in range(12, 17)],
            [2, 1, 0, 2, 2])

    def test_service_outside_the_schedule_is_ignored(self):
        calendar = {**CALENDAR, "WK": ("20261201", "20270131", WEEKDAYS)}
        feed = self.schedule(make_feed(calendar=calendar))
        runs = set().union(*(t.days for t in build_septa_trips.unpack(feed).values()))
        self.assertEqual((min(runs), max(runs)), (date(2026, 12, 18), date(2027, 1, 7)))

    def assert_kept_with_no_days(self, trips_kwargs):
        feed = self.schedule(make_feed(
            TRIPS + [("300", 0, "IDLE", "Independence", "s3")], **trips_kwargs))
        independence = End("45", 0, "Independence", "s3", STOPS["s3"])
        self.assertEqual(build_septa_trips.unpack(feed)["300"], Trip(independence, frozenset()))
        self.assertEqual(feed["calendars"]["never"], {"only": []})
        self.assertIn("1 of 106 trips don't run", self.stderr.getvalue())

    def test_a_trip_that_runs_only_after_the_schedule_ends(self):
        # June 2026's schedule ended on the 27th and listed trips for July 4.
        self.assert_kept_with_no_days({"exceptions": [("IDLE", "20270110", "1")]})

    def test_a_trip_whose_service_has_no_days_switched_on(self):
        # Common: standby buses for a Metro line are listed this way.
        self.assert_kept_with_no_days({"calendar": {**CALENDAR, "IDLE": (START, END, "0000000")}})

    def test_a_trip_whose_service_is_not_in_the_calendar(self):
        self.assert_kept_with_no_days({})


class TestCalendars(unittest.TestCase):
    # Sunday, November 22, 2026 through Saturday, January 30, 2027.
    SPAN = [date(2026, 11, 22) + timedelta(days=n) for n in range(70)]
    HOLIDAYS = {date(2026, 11, 26), date(2026, 12, 25), date(2027, 1, 1)}

    def on(self, *weekdays, first=SPAN[0], last=SPAN[-1]):
        return {day for day in self.SPAN if day.weekday() in weekdays and first <= day <= last}

    def check(self, days, name, rule):
        days = frozenset(days)
        self.assertEqual(build_septa_trips.calendar_rule(days, self.SPAN), rule)
        self.assertEqual(build_septa_trips.calendar_days(rule, self.SPAN), days)
        names = build_septa_trips.name_calendars([Trip(NAVY_YARD, days)], self.SPAN)
        self.assertEqual(names, {days: name})

    def test_every_week(self):
        self.check(self.on(5), "saturdays", {"every": ["Sat"]})
        self.check(self.on(0, 2), "mon_wed", {"every": ["Mon", "Wed"]})

    def test_holidays(self):
        dates = ["2026-11-26", "2026-12-25", "2027-01-01"]
        self.check(self.on(6) | self.HOLIDAYS, "sundays_and_holidays",
                   {"every": ["Sun"], "plus": dates})
        self.check(self.on(0, 1, 2, 3, 4) - self.HOLIDAYS, "weekdays",
                   {"every": ["Mon", "Tue", "Wed", "Thu", "Fri"], "except": dates})
        self.check(self.on(4) - self.HOLIDAYS, "fridays_except_holidays",
                   {"every": ["Fri"], "except": dates[1:]})

    def test_part_of_the_schedule(self):
        self.check(self.on(5, last=date(2026, 12, 19)), "saturdays_until_dec_19",
                   {"every": ["Sat"], "until": "2026-12-19"})
        self.check(self.on(5, first=date(2026, 12, 12)), "saturdays_from_dec_12",
                   {"every": ["Sat"], "from": "2026-12-12"})

    def test_days_skipped_and_added(self):
        self.check(self.on(5) - {date(2026, 12, 5)}, "saturdays_except_dec_5",
                   {"every": ["Sat"], "except": ["2026-12-05"]})
        self.check(self.on(5, first=date(2026, 12, 12)) | {date(2026, 11, 30)},
                   "saturdays_from_dec_12_plus_nov_30",
                   {"every": ["Sat"], "from": "2026-12-12", "plus": ["2026-11-30"]})

    def test_days_with_no_weekly_rule(self):
        self.check([], "never", {"only": []})
        self.check([date(2026, 12, 5)], "only_dec_5", {"only": ["2026-12-05"]})
        self.check(self.HOLIDAYS, "only_3_dates",
                   {"only": ["2026-11-26", "2026-12-25", "2027-01-01"]})

    def names(self, *calendars):
        trips = [Trip(NAVY_YARD, frozenset(days)) for days in calendars]
        return list(build_septa_trips.name_calendars(trips, self.SPAN).values())

    def test_weekdays_split_around_school_breaks(self):
        weekdays = self.on(0, 1, 2, 3, 4) - self.HOLIDAYS
        breaks = {day for day in weekdays if date(2026, 12, 23) <= day <= date(2027, 1, 1)}
        self.assertCountEqual(self.names(weekdays, weekdays - breaks, breaks),
                              ["weekdays", "school_weekdays", "school_break_weekdays"])

    def test_two_calendars_never_share_a_name(self):
        days = [date(2026, 12, n) for n in (1, 9, 12, 17)]
        self.assertCountEqual(self.names(days[:3], days[1:]), ["only_3_dates", "only_3_dates_2"])


class TestUnusableTrips(BuildTestCase):
    def assert_left_out(self, trip_id, **kwargs):
        feed = self.schedule(make_feed(**kwargs))
        self.assertNotIn(trip_id, build_septa_trips.unpack(feed))
        self.assertIn("Left out 1 of", self.stderr.getvalue())

    def test_no_stops(self):
        self.assert_left_out("300", trips_extra="45,WK,300,Navy Yard,0\n")

    def test_no_sign(self):
        self.assert_left_out("300", trips_extra="45,WK,300,,0\n",
                             stop_times_extra="300,s1,1\n")

    def test_no_direction(self):
        self.assert_left_out("300", trips_extra="45,WK,300,Navy Yard,\n",
                             stop_times_extra="300,s1,1\n")

    def test_no_id(self):
        self.assert_left_out("", trips_extra="45,WK,,Navy Yard,0\n",
                             stop_times_extra=",s1,1\n")

    def test_over_one_percent_fails(self):
        extra = "".join(f"45,WK,{300 + i},,0\n" for i in range(3))
        with self.assertRaisesRegex(ValueError, "no stops, sign, or direction"):
            self.build(make_feed(trips_extra=extra))


class TestBadFeeds(BuildTestCase):
    def assert_fails(self, message, *args, **kwargs):
        with self.assertRaisesRegex(ValueError, message):
            self.build(make_feed(*args, **kwargs))

    def test_too_few_routes(self):
        self.assert_fails("sanity floor", fillers=FILLER_COUNT - 2)

    def test_missing_calendars(self):
        for name in ("calendar.txt", "calendar_dates.txt"):
            with self.subTest(name=name):
                self.assert_fails(f"has no {name}", leave_out=[name])

    def test_a_calendar_with_most_days_switched_off(self):
        calendar = {**CALENDAR, "WK": (START, END, "0000000")}
        trips = [(str(n), 0, "WK", "Navy Yard", "s1") for n in range(1, 41)]
        self.assert_fails("possibly broken calendar", trips, calendar=calendar)

    def test_an_unknown_exception_type(self):
        self.assert_fails("exception_type", exceptions=[("WK", START, "3")])


class TestCheckPacked(unittest.TestCase):
    """The last line of defense: what's written must read back as what was read."""

    def setUp(self):
        self.trips = {"1": Trip(NAVY_YARD, frozenset({date(2026, 12, 18)})),
                      "2": Trip(NAVY_YARD, frozenset({date(2026, 12, 19)}))}
        info = {"version": "v1", "first_day": "2026-12-18", "last_day": "2026-12-19"}
        self.schedule = build_septa_trips.pack(info, self.trips)

    def assert_fails(self):
        with self.assertRaisesRegex(ValueError, "v1 does not read back as the same trips"):
            build_septa_trips.check_packed(self.schedule, self.trips)

    def test_a_faithful_schedule_passes(self):
        build_septa_trips.check_packed(self.schedule, self.trips)

    def test_a_lost_trip_fails(self):
        self.schedule["routes"]["45"]["direction_0"][0]["trip_ids"].popitem()
        self.assert_fails()

    def test_wrong_days_fail(self):
        name = next(iter(self.schedule["calendars"]))
        self.schedule["calendars"][name] = {"only": ["2026-12-18", "2026-12-19"]}
        self.assert_fails()


class TestHeadsignOverrides(BuildTestCase):
    MISSPELLED = [
        ("1", 0, "WK", "Navy Yrad", "s1"),
        ("4", 0, "SA", "Navy Yrad", "s1"),
        ("2", 0, "WK", "Navy Yard", "s1"),
        ("3", 0, "WK", "Broad-Oregon", "s2"),
        ("6", 0, "WK", "Broad-Oregon", "s2"),
    ]
    CORRECTION = {"Navy Yrad": "Navy Yard"}

    def assert_corrected(self, feed):
        navy_yard, broad_oregon = self.entries(feed)  # 3 trips now beats 2
        self.assertEqual((navy_yard["sign"], list(navy_yard["trip_ids"].values())),
                         ("Navy Yard", ["1-2", "4"]))
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261218"), 2)  # Friday, one of each
        self.assertEqual(self.trips_on(feed, NAVY_YARD, "20261219"), 1)  # Saturday
        self.assertEqual(broad_oregon["sign"], "Broad-Oregon")

    def test_ends_that_become_one_are_merged(self):
        self.assert_corrected(
            self.schedule(make_feed(self.MISSPELLED), overrides=self.CORRECTION))

    def test_a_new_correction_reaches_an_earlier_schedule(self):
        previous = self.build(make_feed(self.MISSPELLED, version="old"))
        document = self.build(make_feed(start="20261221"), previous=previous,
                              overrides=self.CORRECTION)
        self.assert_corrected(document["schedules"][1])

    def test_the_same_sign_at_two_stops_stays_two_ends(self):
        trips = [("1", 0, "WK", "Navy Yrad", "s1"), ("2", 0, "WK", "Navy Yard", "s2")]
        feed = self.schedule(make_feed(trips), overrides=self.CORRECTION)
        self.assertEqual([e["last_stop"]["id"] for e in self.entries(feed)], ["s1", "s2"])

    def test_an_unused_correction_is_a_notice(self):
        self.build(make_feed(), overrides={"Atlantis": "Atlantic"})
        self.assertIn("::notice::", self.stdout.getvalue())
        self.assertIn("Atlantis", self.stdout.getvalue())

    def test_the_committed_file_is_valid(self):
        overrides = build_septa_trips.headsign_overrides(
            build_septa_trips.DEFAULT_HEADSIGN_OVERRIDES_PATH)
        self.assertEqual(overrides["5th-Godrey"], "5th-Godfrey")

    def test_malformed_corrections_fail(self):
        for text in ('{"A": 1}', '{"A": ""}', '{"": "A"}', '[]', '{'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "overrides.json")
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
                with self.assertRaises(ValueError):
                    build_septa_trips.headsign_overrides(path)


class TestEarlierSchedules(BuildTestCase):
    SEASON_END = "20270131"

    def publish(self, releases):
        """Build each (start, version, today) from the one before it."""
        document = None
        for start, version, today in releases:
            document = self.build(make_feed(start=start, end=self.SEASON_END, version=version,
                                            exceptions=[]),
                                  today=today, previous=document)
        return document

    def kept(self, releases):
        return [each["version"] for each in self.publish(releases)["schedules"]]

    def test_the_first_file_has_one_schedule(self):
        self.assertEqual(self.kept([(START, "v1", TODAY)]), ["v1"])

    def test_ordinary_updates_keep_only_the_last_two(self):
        self.assertEqual(self.kept([
            ("20261218", "v1", "2026-12-17"),
            ("20261221", "v2", "2026-12-21"),
            ("20261228", "v3", "2026-12-28"),
        ]), ["v3", "v2"])

    def test_a_correction_replaces_its_own_schedule_only(self):
        self.assertEqual(self.kept([
            ("20261218", "v1", "2026-12-18"),
            ("20261228", "v2", "2026-12-22"),
            ("20261228", "v2 corrected", "2026-12-23"),
        ]), ["v2 corrected", "v1"])

    def test_two_that_have_not_started_are_kept_with_the_one_in_effect(self):
        self.assertEqual(self.kept([
            ("20261218", "now", "2026-12-18"),
            ("20270104", "next season", "2026-12-19"),
            ("20261228", "next week", "2026-12-20"),
        ]), ["next week", "next season", "now"])

    def test_next_season_survives_updates_to_this_one(self):
        # The order SEPTA published in, in February 2025.
        self.assertEqual(self.kept([
            ("20261218", "this season", "2026-12-18"),
            ("20270104", "next season", "2026-12-19"),
            ("20261223", "first update", "2026-12-20"),
            ("20261228", "second update", "2026-12-27"),
        ]), ["second update", "next season", "first update"])

    def test_a_schedule_that_starts_today_has_started(self):
        self.assertEqual(self.kept([
            ("20261218", "v1", "2026-12-18"),
            ("20261221", "v2", "2026-12-19"),
            ("20261228", "v3", "2026-12-21"),
        ]), ["v3", "v2"])

    def test_an_earlier_schedule_is_copied_whole(self):
        first = self.build(make_feed(version="v1"))
        second = self.build(make_feed(start="20261221", version="v2"), previous=first)
        self.assertEqual(second["schedules"][1], first["schedules"][0])

    def test_a_trip_whose_end_moved_has_its_own_in_each_schedule(self):
        first = self.build(make_feed([("101", 0, "WK", "Navy Yard", "s1")]))
        second = self.build(
            make_feed([("101", 0, "WK", "Broad-Oregon", "s2")], start="20261221"),
            previous=first)
        self.assertEqual(
            [build_septa_trips.unpack(each)["101"].end for each in second["schedules"]],
            [BROAD_OREGON, NAVY_YARD])

    def test_rebuilding_from_its_own_output_changes_nothing(self):
        releases = [("20261218", "v1", "2026-12-18"), ("20261221", "v2", "2026-12-21")]
        document = self.publish(releases)
        again = self.build(make_feed(start="20261221", end=self.SEASON_END, version="v2",
                                     exceptions=[]),
                           today="2026-12-21", previous=document)
        self.assertTrue(build_septa_trips.same_content(document, again))


class TestMain(BuildTestCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.out = os.path.join(self.tmp, "out")

    def write(self, name, content):
        path = os.path.join(self.tmp, name)
        if not isinstance(content, (bytes, str)):
            content = json.dumps(content)
        with open(path, "wb") as handle:
            handle.write(content if isinstance(content, bytes) else content.encode())
        return path

    def run_main(self, *args):
        return build_septa_trips.main(["--output-dir", self.out, *args])

    def output(self):
        with open(os.path.join(self.out, "septatrips.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_writes_the_file_with_the_previous_schedule(self):
        first = self.write("first.zip", make_feed(version="v1"))
        self.assertEqual(self.run_main("--gtfs-zip", first, "--today", START), 0)
        previous = self.write("previous.json", self.output())
        second = self.write("second.zip", make_feed(start="20261221", version="v2"))
        self.assertEqual(self.run_main(
            "--gtfs-zip", second, "--previous", previous, "--today", START), 0)
        self.assertEqual([each["version"] for each in self.output()["schedules"]], ["v2", "v1"])

    def test_today_is_the_date_in_philadelphia(self):
        # 02:00 UTC on the 21st is still the 20th there.
        bundle = self.write("bus.zip", make_feed())
        instant = datetime(2026, 12, 21, 2, 0, tzinfo=timezone.utc)
        with mock.patch.object(build_septa_trips, "datetime", wraps=datetime) as clock, \
                mock.patch.object(build_septa_trips, "build",
                                  wraps=build_septa_trips.build) as build:
            clock.now.return_value = instant
            self.run_main("--gtfs-zip", bundle)
        self.assertEqual(build.call_args.args[2], "2026-12-20")

    def test_an_unusable_previous_file_fails_and_writes_nothing(self):
        bundle = self.write("bus.zip", make_feed())
        unusable = {
            "missing": os.path.join(self.tmp, "nowhere.json"),
            "truncated": self.write("a.json", '{"v": 2'),
            "not an object": self.write("b.json", "[]"),
            "unknown version": self.write("c.json", {"v": 3, "schedules": [{}]}),
            "no schedules": self.write("d.json", {"v": 2, "schedules": []}),
            "several schedules in the first format": self.write("e.json", {"v": 1, "feeds": [{}, {}]}),
        }
        for what, previous in unusable.items():
            with self.subTest(what):
                with self.assertRaises(ValueError):
                    self.run_main("--gtfs-zip", bundle, "--previous", previous)
                self.assertFalse(os.path.exists(os.path.join(self.out, "septatrips.json")))

    def test_the_first_format_has_nothing_to_carry_over(self):
        bundle = self.write("bus.zip", make_feed())
        previous = self.write("previous.json", {"v": 1, "feeds": [{}]})
        self.assertEqual(self.run_main("--gtfs-zip", bundle, "--previous", previous), 0)
        self.assertEqual(len(self.output()["schedules"]), 1)

    def test_compare_ignores_generated(self):
        a = self.write("a.json", {"v": 2, "generated": "a", "schedules": []})
        b = self.write("b.json", {"v": 2, "generated": "b", "schedules": []})
        c = self.write("c.json", {"v": 2, "generated": "a", "schedules": [{}]})
        self.assertEqual(self.run_main("--compare", a, b), 0)
        self.assertEqual(self.run_main("--compare", a, c), 1)

    def test_is_current_goes_by_the_first_schedule(self):
        published = self.write("trips.json", {
            "schedules": [{"version": "v2"}, {"version": "v1"}]})
        current = self.write("current.json", {"meta": {"version": "v2"}})
        behind = self.write("behind.json", {"meta": {"version": "v1"}})
        self.assertEqual(self.run_main("--is-current", published, current), 0)
        self.assertEqual(self.run_main("--is-current", published, behind), 1)


if __name__ == "__main__":
    unittest.main()
