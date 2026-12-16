"""Unit tests for extra_pieces. Stdlib only, no network. Points are in meters."""

import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from extra_pieces import Path, find_extra_pieces  # noqa: E402

MON, TUE = date(2026, 12, 21), date(2026, 12, 22)
# The main line runs 1 km east along one street.
MAIN = [(0, 0), (1000, 0)]


def pieces(*others, main_days=(MON,) * 3):
    return find_extra_pieces(
        Path(MAIN, list(main_days)), [Path(points, list(days)) for points, days in others])


class TestWhatIsKept(unittest.TestCase):
    def test_a_branch_keeps_only_the_part_off_the_main_line(self):
        piece, = pieces(([(0, 0), (500, 0), (500, 400)], [MON]))
        self.assertEqual(piece.points[0], (500, 0))  # joined where the streets meet
        self.assertEqual(piece.points[-1], (500, 400))

    def test_a_short_turn_adds_nothing(self):
        self.assertEqual(pieces(([(0, 0), (600, 0)], [MON])), [])

    def test_a_longer_trip_adds_the_part_past_the_end(self):
        piece, = pieces(([(0, 0), (1500, 0)], [MON]))
        self.assertEqual((piece.points[0], piece.points[-1]), ((1000, 0), (1500, 0)))

    def test_a_path_that_leaves_and_comes_back_joins_at_both_ends(self):
        piece, = pieces(([(0, 0), (300, 0), (300, 200), (700, 200), (700, 0), (1000, 0)], [MON]))
        self.assertEqual((piece.points[0], piece.points[-1]), ((300, 0), (700, 0)))

    def test_a_path_that_leaves_twice_gives_two_pieces(self):
        self.assertEqual(len(pieces((
            [(0, 0), (200, 0), (200, 200), (400, 200), (400, 0),
             (600, 0), (600, 200), (800, 200), (800, 0)], [MON]))), 2)

    def test_the_other_side_of_the_street_is_the_same_street(self):
        self.assertEqual(pieces(([(0, 15), (1000, 15)], [MON])), [])

    def test_the_next_street_over_is_not(self):
        self.assertEqual(len(pieces(([(0, 25), (1000, 25)], [MON]))), 1)

    def test_a_detour_under_60_m_is_left_out(self):
        self.assertEqual(pieces(([(0, 0), (500, 0), (500, 70)], [MON])), [])

    def test_two_branches_on_one_street_keep_it_once(self):
        longer, shorter = [(500, 0), (500, 400)], [(500, 0), (500, 300)]
        self.assertEqual(len(pieces((longer, [MON]), (shorter, [MON]))), 1)

    def test_a_path_that_never_runs_adds_nothing(self):
        self.assertEqual(pieces(([(500, 0), (500, 400)], [])), [])


class TestHowMuchItIsUsed(unittest.TestCase):
    def test_share_is_of_all_the_directions_runs(self):
        piece, = pieces(([(500, 0), (500, 400)], [MON]))
        self.assertEqual(piece.share, 0.25)  # 1 of 4

    def test_share_counts_every_path_on_the_street(self):
        first, second = pieces(
            ([(500, 0), (500, 400)], [MON, MON]),
            ([(500, 0), (500, 400), (900, 400)], [MON]))
        self.assertEqual(first.share, 0.5)  # 3 of 6, though its own path has 2
        self.assertAlmostEqual(second.share, 1 / 6)

    def test_where_use_changes_along_a_piece_the_middle_speaks_for_it(self):
        piece, = pieces(
            ([(500, 0), (500, 1000)], [MON]),
            ([(500, 0), (500, 200)], [MON, MON]))
        self.assertEqual(piece.share, 1 / 6)

    def test_trips_per_day_counts_only_days_with_service(self):
        piece, = pieces(
            ([(500, 0), (500, 400)], [MON, MON, MON, TUE]), main_days=[MON, TUE] * 50)
        self.assertEqual(piece.trips_per_day, 2)


if __name__ == "__main__":
    unittest.main()
