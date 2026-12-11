"""Unit tests for route_changes. Stdlib only, no network."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_septa_shapes  # noqa: E402
import route_changes  # noqa: E402

# About 111 m between neighboring stops, north to south along one street.
STEP = 0.001


def column(prefix: str, lon: float, count: int, street: str, start: float = 40.0) -> dict:
    """count stops named "<street> & <n> St", one STEP apart, keyed <prefix><n>."""
    return {f"{prefix}{n}": [f"{street} & {n} St", start + n * STEP, lon] for n in range(count)}


def direction(stop_ids: list[str], stops: dict, number: int = 0) -> dict:
    line = [(stops[s][1], stops[s][2]) for s in stop_ids]
    return {"dir": str(number), "name": "", "primary": build_septa_shapes.encode_polyline(line),
            "stops": list(stop_ids)}


def both_ways(stop_ids: list[str], stops: dict) -> list[dict]:
    return [direction(stop_ids, stops, 0), direction(stop_ids[::-1], stops, 1)]


def meta(routes: list[str], hidden: tuple = (), start: str = "20261122") -> dict:
    return {"meta": {"start_date": start}, "buses": {"route_list": list(routes)},
            "realtime": {"overrides": {"no_vehicle_positions": list(hidden)}}}


# The old feed: route 1 runs up Alpha Street; 2 shares most of it; 3 runs a block away;
# 4 is far off. 5 and 6 are on their own streets.
STOPS = {
    **column("a", -75.100, 10, "Alpha St"),
    **column("b", -75.1005, 10, "Beta St"),          # about 43 m west of Alpha
    **column("c", -75.110, 10, "Gamma St"),          # about 850 m west
    **column("d", -75.200, 10, "Delta St"),
    **column("e", -75.300, 20, "Epsilon St"),
    **column("f", -75.400, 10, "Phi St"),
}
A = [f"a{n}" for n in range(10)]
B = [f"b{n}" for n in range(8)]            # near 8 of route 1's 10 stops
C = [f"c{n}" for n in range(10)]
D = [f"d{n}" for n in range(10)]
E = [f"e{n}" for n in range(20)]
F = [f"f{n}" for n in range(10)]
OLD_SHAPES = {"1": both_ways(A, STOPS), "2": both_ways(B, STOPS), "3": both_ways(C, STOPS),
              "4": both_ways(D, STOPS), "5": both_ways(E, STOPS), "6": both_ways(F, STOPS)}
OLD_NAMES = {"1": "Alpha Line", "2": "Beta Line", "3": "Gamma Line", "4": "Delta Line",
             "5": "Epsilon Line", "6": "Phi Line", "7": "Old Seven"}


def feed(routes, shapes=None, names=None, stops=STOPS, start="20261122", hidden=()) -> route_changes.Feed:
    return route_changes.Feed(date=start, meta=meta(routes, hidden, start),
                              names=dict(names if names is not None else OLD_NAMES),
                              shapes=shapes, stops=stops)


OLD = feed(["1", "2", "3", "4", "5", "6", "7", "MANN"], OLD_SHAPES)


def new_feed(**changes) -> route_changes.Feed:
    shapes = {**OLD_SHAPES, **changes.pop("shapes", {})}
    for gone in changes.pop("without", ()):
        shapes.pop(gone, None)
    routes = changes.pop("routes")
    return feed(routes, shapes, changes.pop("names", OLD_NAMES), start="20270222", **changes)


class DiffTest(unittest.TestCase):
    def test_added_ended_and_dates(self):
        new = new_feed(routes=["2", "3", "4", "5", "6", "8"], without=["1"],
                       shapes={"8": both_ways(D, STOPS)}, names={**OLD_NAMES, "8": "New Eight"})
        got = route_changes.diff_feeds(OLD, new)
        self.assertEqual((got["from_feed"], got["to_feed"], got["effective_date"]),
                         ("20261122", "20270222", "2027-02-22"))
        self.assertTrue(got["detailed"])
        self.assertEqual(got["added"], [{"id": "8", "name": "New Eight"}])
        self.assertEqual([e["id"] for e in got["ended"]], ["1", "7"])
        one = got["ended"][0]
        self.assertEqual(one["name"], "Alpha Line")
        self.assertEqual(sorted(one["ends"]), ["Alpha Street & 0 Street", "Alpha Street & 9 Street"])
        self.assertEqual(got["changed"], [])

    def test_nearby_routes_rank_by_shared_stops(self):
        got = route_changes.diff_feeds(OLD, new_feed(routes=["3", "4", "2", "5", "6"],
                                                     without=["1"]))
        # Beta Street is beside 8 of Alpha Street's 10 stops (and within 150 m of a ninth);
        # Gamma and Delta are too far.
        self.assertEqual(got["ended"][0]["nearby"], ["2"])
        self.assertEqual(got["ended"][0]["nearby_covers_pct"], 90)

    def test_a_route_the_feed_only_hides_has_not_ended(self):
        got = route_changes.diff_feeds(OLD, new_feed(routes=["1", "2", "3", "4", "5", "6", "7"],
                                                     hidden=("1",)))
        self.assertEqual(got["ended"], [])

    def test_routes_without_pages_never_end_or_arrive(self):
        old = feed(["1", "MANN", "L1"], OLD_SHAPES, hidden=("L1",))
        new = feed(["1", "FOX_BUS"], OLD_SHAPES, start="20270222")
        got = route_changes.diff_feeds(old, new)
        self.assertEqual((got["ended"], got["added"]), ([], []))

    def test_same_name_is_a_rename(self):
        names = {**OLD_NAMES, "61": "Alpha Line"}
        del names["1"]
        got = route_changes.diff_feeds(OLD, new_feed(
            routes=["61", "2", "3", "4", "5", "6", "7"], without=["1"],
            shapes={"61": OLD_SHAPES["1"]}, names=names))
        self.assertEqual(got["renamed"], [{"from": "1", "to": "61", "name": "Alpha Line"}])
        self.assertEqual((got["ended"], got["added"]), ([], []))

    def test_a_new_end_is_a_change(self):
        shorter = A[:7]
        got = route_changes.diff_feeds(OLD, new_feed(
            routes=["1", "2", "3", "4", "5", "6", "7"], shapes={"1": both_ways(shorter, STOPS)}))
        entry = got["changed"][0]
        self.assertEqual(entry["id"], "1")
        self.assertEqual(sorted(entry["ends_after"]),
                         ["Alpha Street & 0 Street", "Alpha Street & 6 Street"])
        # Three stops, gone in both directions.
        self.assertEqual(len(entry["stops_removed"]), 6)
        self.assertLess(entry["length_change_pct"], 0)

    def test_two_stops_are_noise_and_four_are_a_change(self):
        two = E[:5] + E[7:]          # the ends and the length stay the same
        four = E[:5] + E[9:]
        quiet = route_changes.diff_feeds(OLD, new_feed(
            routes=["1", "2", "3", "4", "5", "6", "7"], shapes={"5": [direction(two, STOPS)]}))
        self.assertEqual([c["id"] for c in quiet["changed"]], ["5"],
                         "the other direction is gone entirely, so that counts")
        quiet = route_changes.diff_feeds(OLD, new_feed(
            routes=["1", "2", "3", "4", "5", "6", "7"],
            shapes={"5": [direction(two, STOPS), direction(E[::-1], STOPS, 1)]}))
        self.assertEqual(quiet["changed"], [])
        loud = route_changes.diff_feeds(OLD, new_feed(
            routes=["1", "2", "3", "4", "5", "6", "7"],
            shapes={"5": [direction(four, STOPS), direction(E[::-1], STOPS, 1)]}))
        self.assertEqual(loud["changed"][0]["stops_removed"],
                         ["Epsilon Street & 5 Street", "Epsilon Street & 6 Street",
                          "Epsilon Street & 7 Street", "Epsilon Street & 8 Street"])
        self.assertEqual(loud["changed"][0]["stops_added"], [])

    def test_a_longer_path_alone_is_a_change(self):
        detour = dict(STOPS)
        path = [(STOPS[s][1], STOPS[s][2]) for s in F]
        path.insert(5, (40.0045, -75.39))        # a long jog east between two stops
        shape = {"dir": "0", "name": "", "primary": build_septa_shapes.encode_polyline(path),
                 "stops": F}
        got = route_changes.diff_feeds(OLD, new_feed(
            routes=["1", "2", "3", "4", "5", "6", "7"],
            shapes={"6": [shape, OLD_SHAPES["6"][1]]}, stops=detour))
        self.assertEqual(got["changed"][0]["id"], "6")
        self.assertGreaterEqual(got["changed"][0]["length_change_pct"], 10)

    def test_routes_only_without_lines_and_stops(self):
        old = feed(["1", "2", "7"], None)
        new = feed(["2", "9"], None, names={"9": "Nine"}, stops=None, start="20270222")
        got = route_changes.diff_feeds(old, new)
        self.assertFalse(got["detailed"])
        self.assertEqual(got["ended"], [
            {"id": "1", "name": "Alpha Line", "ends": [], "nearby": [], "nearby_covers_pct": 0},
            {"id": "7", "name": "Old Seven", "ends": [], "nearby": [], "nearby_covers_pct": 0}])
        self.assertEqual(got["added"], [{"id": "9", "name": "Nine"}])
        self.assertEqual(got["changed"], [])
        self.assertIn("Routes only", route_changes.summary(got))


class NearbyRoutesTest(unittest.TestCase):
    # Far enough apart that a stop beside one is near only that one.
    WIDE = 0.002

    def line(self, count: int) -> list[tuple[float, float]]:
        return [(40.0 + n * self.WIDE, -75.0) for n in range(count)]

    def routes(self, spans: dict) -> tuple[dict, dict]:
        """Routes with a stop beside each listed index of the ended route."""
        stops, shapes = {}, {}
        for route_id, indexes in spans.items():
            ids = []
            for n in indexes:
                ids.append(f"{route_id}{n}")
                stops[ids[-1]] = [route_id, 40.0 + n * self.WIDE, -75.0005]
            shapes[route_id] = [{"dir": "0", "stops": ids}]
        return shapes, stops

    def test_each_pick_covers_the_most_stops_left(self):
        # P and Q both cover 10 stops, but Q repeats half of P's, so R's 6 new ones come first.
        spans = {"P": range(0, 10), "Q": range(5, 15), "R": range(15, 21), "S": [21]}
        shapes, stops = self.routes(spans)
        got = route_changes.nearby_routes(self.line(22), ["P", "Q", "R", "S"], shapes, stops)
        self.assertEqual(got, (["P", "R", "Q"], 95))

    def test_ties_go_to_the_earlier_route(self):
        shapes, stops = self.routes({"P": range(0, 5), "Q": range(5, 10)})
        got = route_changes.nearby_routes(self.line(10), ["Q", "P"], shapes, stops)
        self.assertEqual(got, (["Q", "P"], 100))

    def test_each_pick_must_add_enough(self):
        # 100 stops: a pick must add 5. Q adds only 4 after P.
        shapes, stops = self.routes({"P": range(0, 30), "Q": range(26, 34)})
        self.assertEqual(route_changes.nearby_routes(self.line(100), ["P", "Q"], shapes, stops),
                         (["P"], 30))
        # 10 stops: a pick must add 3, even though 5% would be 1.
        shapes, stops = self.routes({"P": range(0, 2)})
        self.assertEqual(route_changes.nearby_routes(self.line(10), ["P"], shapes, stops), ([], 0))

    def test_no_stops_no_suggestions(self):
        self.assertEqual(route_changes.nearby_routes([], ["2"], OLD_SHAPES, STOPS), ([], 0))


class FilesTest(unittest.TestCase):
    def write(self, folder: Path, date: str, routes, shapes=None, names=None, stops=None):
        folder.mkdir(parents=True)
        (folder / f"septameta_{date}.json").write_text(json.dumps(meta(routes, start=date)))
        if names is not None:
            (folder / f"route_names_{date}.json").write_text(json.dumps(names))
        if shapes is not None:
            (folder / f"septashapes_{date}.json").write_text(json.dumps({"routes": shapes}))
        if stops is not None:
            (folder / f"route_stops_{date}.json").write_text(json.dumps({"stops": stops}))

    def test_cli_writes_the_same_file_each_time(self):
        root = Path(tempfile.mkdtemp())
        self.write(root / "old", "20261122", ["1", "2"], OLD_SHAPES, OLD_NAMES, STOPS)
        self.write(root / "new", "20270222", ["2"], OLD_SHAPES, OLD_NAMES, STOPS)
        outputs = []
        for n in range(2):
            out = root / f"out{n}.json"
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                route_changes.main(["--old-dir", str(root / "old"), "--new-dir", str(root / "new"),
                                    "--output", str(out)])
            outputs.append(out.read_bytes())
        self.assertEqual(outputs[0], outputs[1])
        got = json.loads(outputs[0])
        self.assertEqual([e["id"] for e in got["ended"]], ["1"])
        self.assertEqual(got["ended"][0]["nearby"], ["2"])
        self.assertIn("1 ended", printed.getvalue())

    def test_missing_files_mean_routes_only(self):
        root = Path(tempfile.mkdtemp())
        self.write(root / "old", "20261101", ["1"])
        loaded = route_changes.load_feed(root / "old")
        self.assertEqual((loaded.date, loaded.names, loaded.detailed), ("20261101", {}, False))

    def test_one_septameta_per_folder(self):
        root = Path(tempfile.mkdtemp())
        with self.assertRaises(ValueError):
            route_changes.load_feed(root)


if __name__ == "__main__":
    unittest.main()
