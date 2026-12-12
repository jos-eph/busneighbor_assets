"""Unit tests for check_trip_coverage. Stdlib only, no network."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import check_trip_coverage  # noqa: E402


def schedule(version, first_day, trip_ids, route="45", direction=0):
    return {
        "version": version, "first_day": first_day, "last_day": first_day,
        "calendars": {"daily": {"only": [first_day]}},
        "routes": {route: {f"direction_{direction}": [{
            "sign": "Navy Yard", "last_stop": {"id": "s1", "name": "Navy Yard"},
            "trip_ids": {"daily": trip_ids}, "other_trip_ids": {"daily": ["A7"]}}]}},
    }


# Trips 1-60 now, and 1001-1060 in the schedule after it.
DOCUMENT = {"v": 2, "schedules": [
    schedule("v2", "2027-02-21", "1001-1060"),
    schedule("v1", "2026-11-22", "1-60"),
]}


def bus(trip, route="45", direction=0):
    return [trip, route, direction]


def positions(*vehicles):
    return {"fields": ["trip_id", "route_id", "direction_id"], "vehicles": list(vehicles)}


class TestTally(unittest.TestCase):
    def tally(self, *vehicles):
        trips = check_trip_coverage.scheduled_trips(DOCUMENT)
        total, unplaced = check_trip_coverage.tally(positions(*vehicles), trips)
        return total, dict(unplaced)

    def test_a_scheduled_trip_is_placed(self):
        self.assertEqual(self.tally(bus("1"), bus("60")), (2, {}))

    def test_a_trip_only_in_the_other_schedule_is_placed(self):
        self.assertEqual(self.tally(bus("1060")), (1, {}))

    def test_an_unknown_trip_is_not(self):
        self.assertEqual(self.tally(bus("61")), (1, {"45": 1}))

    def test_the_wrong_route_is_not(self):
        self.assertEqual(self.tally(bus("1", route="79")), (1, {"79": 1}))

    def test_the_wrong_direction_is_not(self):
        self.assertEqual(self.tally(bus("1", direction=1)), (1, {"45": 1}))

    def test_no_direction_given_matches_on_the_route(self):
        self.assertEqual(self.tally(bus("1", direction=None)), (1, {}))

    def test_a_trip_id_that_is_not_a_number_can_be_placed(self):
        self.assertEqual(self.tally(bus("A7")), (1, {}))

    def test_a_bus_with_no_route_is_not_placed(self):
        self.assertEqual(self.tally(bus("extra-1", route=None)), (1, {"no route": 1}))

    def test_a_bus_with_no_trip_is_not_counted(self):
        self.assertEqual(self.tally(bus(None), bus(""), bus("1")), (1, {}))


class TestMain(unittest.TestCase):
    def run_main(self, vehicles, document=DOCUMENT):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
            paths = []
            for name, content in (("positions", positions(*vehicles)), ("trips", document)):
                paths.append(os.path.join(tmp, f"{name}.json"))
                with open(paths[-1], "w", encoding="utf-8") as handle:
                    json.dump(content, handle)
            code = check_trip_coverage.main(["--positions", paths[0], "--trips", paths[1]])
        return code, out.getvalue()

    def buses(self, placed, unplaced):
        return [bus("1")] * placed + [bus("9999")] * unplaced

    def test_all_placed(self):
        code, out = self.run_main(self.buses(60, 0))
        self.assertEqual(code, 0)
        self.assertIn("::notice::60 of 60 buses have a destination (100.0%)", out)
        self.assertIn("v1 from 2026-11-22", out)

    def test_exactly_the_minimum_passes(self):
        self.assertEqual(self.run_main(self.buses(90, 10))[0], 0)

    def test_just_under_the_minimum_fails_and_names_the_routes(self):
        code, out = self.run_main(self.buses(89, 11))
        self.assertEqual(code, 1)
        self.assertIn("::error::89 of 100", out)
        self.assertIn("45 (11)", out)

    def test_too_few_buses_to_judge(self):
        few = check_trip_coverage.MIN_BUSES - 1
        code, out = self.run_main(self.buses(0, few))
        self.assertEqual(code, 0)
        self.assertIn("too few to judge", out)

    def test_enough_buses_to_judge(self):
        self.assertEqual(self.run_main(self.buses(0, check_trip_coverage.MIN_BUSES))[0], 1)

    def test_an_unknown_format_fails(self):
        with self.assertRaisesRegex(ValueError, "unsupported v 3"):
            self.run_main(self.buses(60, 0), {**DOCUMENT, "v": 3})


if __name__ == "__main__":
    unittest.main()
