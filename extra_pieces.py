"""The parts of a direction's other paths that its main line doesn't cover.

A direction's trips don't all take its main line. Drawing every path whole would
stack them on the same streets, so this keeps only what each one adds, and says
how much of the direction's service uses it. Stdlib only.
"""

from __future__ import annotations

import collections
import itertools
import math
from dataclasses import dataclass
from datetime import date

Point = tuple[float, float]  # meters east, meters north

# Closer than this is the same street. The app merges a route's own lines at the
# same distance (routeSameStreetPx), so it draws no doubled streets.
SAME_STREET_METERS = 20.0
# Shorter than this is a wobble or a wide turn, not a street of its own.
MIN_PIECE_METERS = 60.0
# How often a path is checked against the lines already kept.
STEP_METERS = 10.0


@dataclass(frozen=True)
class Path:
    """One shape, and the days its trips run: a day appears once per trip."""

    points: list[Point]
    run_days: list[date]


@dataclass(frozen=True)
class ExtraPiece:
    points: list[Point]
    share: float  # of the direction's scheduled runs
    trips_per_day: float  # on the days it has any


class _Streets:
    """Line segments, filed by square so a lookup checks only nearby ones."""

    def __init__(self) -> None:
        self._squares: dict[tuple[int, int], list[tuple[Point, Point]]] = (
            collections.defaultdict(list))

    @staticmethod
    def _square(value: float) -> int:
        return math.floor(value / SAME_STREET_METERS)

    def add(self, points: list[Point]) -> None:
        for a, b in zip(points, points[1:]):
            # Squares within reach of the segment's box, so a point looks in one.
            columns, rows = (
                range(self._square(min(a[axis], b[axis]) - SAME_STREET_METERS),
                      self._square(max(a[axis], b[axis]) + SAME_STREET_METERS) + 1)
                for axis in (0, 1))
            for column in columns:
                for row in rows:
                    self._squares[column, row].append((a, b))

    def nearest(self, point: Point) -> Point | None:
        """The nearest place on the kept lines, or None if they're all on other streets."""
        nearby = self._squares.get((self._square(point[0]), self._square(point[1])), ())
        places = (_nearest_on_segment(point, a, b) for a, b in nearby)
        place = min(places, key=lambda on_line: math.dist(point, on_line), default=None)
        if place is None or math.dist(point, place) > SAME_STREET_METERS:
            return None
        return place


def _nearest_on_segment(p: Point, a: Point, b: Point) -> Point:
    dx, dy = b[0] - a[0], b[1] - a[1]
    squared = dx * dx + dy * dy
    t = 0.0 if squared == 0 else ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / squared
    t = max(0.0, min(1.0, t))
    return a[0] + t * dx, a[1] + t * dy


def _walk(points: list[Point]) -> list[Point]:
    """The path's points, with more added so none is over STEP_METERS from the next."""
    out = []
    for a, b in zip(points, points[1:]):
        steps = max(1, math.ceil(math.dist(a, b) / STEP_METERS))
        out += [(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
                for i in range(steps)]
    return out + points[-1:]


def _length(points: list[Point]) -> float:
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def _uncovered(places: list[Point | None]) -> list[tuple[int, int]]:
    """Start and end (exclusive) of each run of points that no kept line is near."""
    return [
        (run[0], run[-1] + 1)
        for alone, group in itertools.groupby(range(len(places)), lambda i: places[i] is None)
        if alone and (run := list(group))
    ]


def find_extra_pieces(main: Path, others: list[Path]) -> list[ExtraPiece]:
    """What the other paths, most used first, add to the main one. A path that
    never runs adds nothing."""
    paths = [main, *(path for path in others if path.run_days)]
    streets = []
    for path in paths:
        streets.append(_Streets())
        streets[-1].add(path.points)
    total = sum(len(path.run_days) for path in paths)

    pieces = []
    kept = _Streets()
    kept.add(main.points)
    for path in paths[1:]:
        walked = _walk(path.points)
        places = [kept.nearest(point) for point in walked]
        for start, end in _uncovered(places):
            piece = walked[start:end]
            if _length(piece) < MIN_PIECE_METERS:
                continue
            days = _days_on(piece, paths, streets)
            # Its neighbors are on a kept line, unless the path starts or ends here.
            # Reaching to them leaves no gap where the streets meet.
            pieces.append(ExtraPiece(
                points=[*places[max(start - 1, 0):start], *piece, *places[end:end + 1]],
                share=len(days) / total,
                trips_per_day=len(days) / len(set(days)),
            ))
        kept.add(path.points)
    return pieces


def _days_on(piece: list[Point], paths: list[Path], streets: list[_Streets]) -> list[date]:
    """The days of every run along the piece, whichever path it's on. Where that
    changes along the way, the middle value speaks for the whole piece."""
    by_point = [
        [path for path, its_streets in zip(paths, streets)
         if its_streets.nearest(point)]
        for point in piece
    ]
    by_point.sort(key=lambda users: sum(len(path.run_days) for path in users))
    return [day for path in by_point[len(by_point) // 2] for day in path.run_days]
