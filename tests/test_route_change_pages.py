"""Unit tests for the pages about schedule changes. Stdlib only, no network."""

import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_route_pages  # noqa: E402
import route_change_pages  # noqa: E402
from tests.test_build_route_pages import META, NAMES, PLACES, SHAPES, STOPS  # noqa: E402

EFFECTIVE = date(2027, 2, 22)


def change_file(**lists) -> dict:
    return {"v": 1, "from_feed": "20261122", "to_feed": "20270222", "effective_date": "2027-02-22",
            "detailed": True, "added": [], "ended": [], "renamed": [], "changed": [], **lists}


ENDED_1 = {"id": "1", "name": "Alpha Line", "ends": ["Alpha & 1st", "Alpha & 9th"],
           "nearby": ["47", "23", "99"]}
CHANGED_47 = {"id": "47", "ends_before": ["Godfrey Loop", "Whitman Plaza"],
              "ends_after": ["Godfrey Loop", "8th Street & Moore Street"],
              "stops_added": ["A", "B", "C"], "stops_removed": ["D"], "length_change_pct": -8}


def changes(*files) -> list:
    return [route_change_pages.Change(date.fromisoformat(f["effective_date"]), f) for f in files]


class Built:
    """A build of the test routes as of a day, with the given change files."""

    def __init__(self, files, today, meta=META):
        self.out = Path(tempfile.mkdtemp())
        self.pages = build_route_pages.change_pages_for(meta, changes(*files), today)
        self.routes, self.src = build_route_pages.build(
            meta, SHAPES, {**NAMES, "1": "Alpha Line"}, self.out / "route", None, PLACES, STOPS,
            change_pages=self.pages)
        self.has_changes_page = build_route_pages.write_changes_page(
            self.pages, NAMES, self.src.built, self.out / "changes.html")
        self.sitemap = build_route_pages.sitemap_xml(
            [], self.routes, "2027-02-20", None,
            build_route_pages.change_sitemap_entries(self.pages, None, self.has_changes_page))

    def page(self, route_id: str) -> str:
        return (self.out / "route" / f"{route_id}.html").read_text(encoding="utf-8")


class EndedPageTest(unittest.TestCase):
    def test_ended_route_gets_a_page_with_nearby_routes(self):
        built = Built([change_file(ended=[ENDED_1])], EFFECTIVE + timedelta(days=3))
        page = built.page("1")
        self.assertIn("<h1>SEPTA Route 1 isn't running</h1>", page)
        self.assertIn("SEPTA's schedules have left out Route 1 since February 22, 2027. It ran "
                      "between Alpha &amp; 1st and Alpha &amp; 9th.", page)
        self.assertIn("<title>SEPTA Route 1 (Alpha Line) Isn&#x27;t Running | BusNeighbor</title>",
                      page)
        # 99 isn't a page now, so it isn't offered.
        self.assertIn('<a href="/route/47">', page)
        self.assertIn('<a href="/route/23">', page)
        self.assertNotIn("/route/99", page)
        self.assertIn('<link rel="canonical" href="https://bus.dydx.org/route/1">', page)
        self.assertNotIn("noindex", page)
        self.assertIn('href="/changes.html"', page)
        # 99 has no page, so the share the three cover together no longer holds.
        self.assertIn("<p>These routes stop near Route 1's old stops. Each page shows where they "
                      "are right now.</p>", page)
        self.assertNotIn("<!-- #include", page)
        self.assertIn("<loc>https://bus.dydx.org/route/1</loc><lastmod>2027-02-22</lastmod>",
                      built.sitemap)

    def test_the_share_the_nearby_routes_cover(self):
        both = {**ENDED_1, "nearby": ["47", "23"], "nearby_covers_pct": 64}
        page = Built([change_file(ended=[both])], EFFECTIVE).page("1")
        self.assertIn("Between them, these routes stop near 64% of Route 1's old stops. Each page "
                      "shows where they are right now.", page)
        one = {**ENDED_1, "nearby": ["47"], "nearby_covers_pct": 30}
        page = Built([change_file(ended=[one])], EFFECTIVE).page("1")
        self.assertIn("This route stops near 30% of Route 1's old stops. Its page shows", page)

    def test_no_nearby_routes_points_to_the_list(self):
        alone = {**ENDED_1, "nearby": []}
        page = Built([change_file(ended=[alone])], EFFECTIVE).page("1")
        self.assertIn("No route stops near many of Route 1's old stops", page)
        self.assertIn('<a href="/routes.html">routes list</a>', page)

    def test_a_route_offered_again_gets_its_normal_page(self):
        back = change_file(ended=[{**ENDED_1, "id": "47"}])
        built = Built([back], EFFECTIVE)
        self.assertIn('id="live"', built.page("47"))
        self.assertNotIn("isn't running", built.page("47"))

    def test_a_later_change_that_adds_it_back_wins(self):
        later = {**change_file(added=[{"id": "1", "name": "Alpha Line"}]),
                 "effective_date": "2027-09-05", "to_feed": "20270905"}
        built = Built([change_file(ended=[ENDED_1]), later], date(2027, 9, 6))
        self.assertFalse((built.out / "route" / "1.html").exists())
        self.assertNotIn("/route/1<", built.sitemap)

    def test_leaves_search_after_a_year(self):
        files = [change_file(ended=[ENDED_1])]
        last_day = Built(files, EFFECTIVE + timedelta(days=365))
        self.assertNotIn("noindex", last_day.page("1"))
        self.assertIn("/route/1</loc>", last_day.sitemap)
        after = Built(files, EFFECTIVE + timedelta(days=366))
        self.assertIn('<meta name="robots" content="noindex">', after.page("1"))
        self.assertNotIn("/route/1</loc>", after.sitemap)

    def test_before_the_change_starts(self):
        built = Built([change_file(ended=[ENDED_1])], EFFECTIVE - timedelta(days=5))
        page = built.page("1")
        self.assertIn("<h1>SEPTA Route 1 is leaving the schedule</h1>", page)
        self.assertIn("SEPTA's schedule starting February 22, 2027 leaves out Route 1. It runs "
                      "between", page)
        self.assertIn("<loc>https://bus.dydx.org/route/1</loc></url>", built.sitemap)

    def test_trolley_wording(self):
        page = Built([change_file(ended=[{**ENDED_1, "id": "D2"}])], EFFECTIVE).page("D2")
        self.assertIn("this page will show its trolleys live again", page)

    def test_finder_lists_ended_pages(self):
        built = Built([change_file(ended=[ENDED_1])], EFFECTIVE)
        index = build_route_pages.route_index(built.routes, {"1": "Alpha Line"}, {},
                                              built.pages.ended)
        self.assertEqual(index[-1], {"id": "1", "name": "Alpha Line", "former": []})


class ChangeNoteTest(unittest.TestCase):
    def test_note_for_ninety_days(self):
        files = [change_file(changed=[CHANGED_47])]
        page = Built(files, EFFECTIVE + timedelta(days=90)).page("47")
        self.assertIn('<p class="change-note">Schedule change on February 22, 2027. New ends: '
                      'Godfrey Loop and 8th Street &amp; Moore Street. 3 stops added and 1 removed. '
                      '<a href="/changes.html">All route changes</a></p>', page)
        self.assertLess(page.index("change-note"), page.index('id="live"'))
        self.assertNotIn("change-note", Built(files, EFFECTIVE + timedelta(days=91)).page("47"))

    def test_sentences(self):
        say = route_change_pages.change_sentences
        base = {"ends_before": ["A", "B"], "ends_after": ["A", "B"], "stops_added": [],
                "stops_removed": [], "length_change_pct": 0}
        self.assertEqual(say({**base, "ends_after": ["C", "C"]}), ["Now loops from C."])
        self.assertEqual(say({**base, "ends_after": ["B", "A"]}), [])
        self.assertEqual(say({**base, "stops_added": ["X"]}), ["1 stop added."])
        self.assertEqual(say({**base, "stops_removed": ["X", "Y"]}), ["2 stops removed."])
        self.assertEqual(say({**base, "length_change_pct": 12}), ["Path 12% longer."])
        self.assertEqual(say({**base, "length_change_pct": -15, "stops_added": ["X"]}),
                         ["1 stop added."])


class NoChangesTest(unittest.TestCase):
    def test_no_files_and_empty_files_change_nothing(self):
        def pages(built: Built) -> dict:
            return {p.name: p.read_bytes() for p in (built.out / "route").iterdir()}

        plain = Built([], EFFECTIVE)
        quiet = Built([change_file()], EFFECTIVE)
        self.assertEqual(pages(plain), pages(quiet))
        self.assertEqual(plain.sitemap, quiet.sitemap)
        self.assertFalse(plain.has_changes_page or quiet.has_changes_page)

        out = Path(tempfile.mkdtemp())
        routes, _ = build_route_pages.build(META, SHAPES, {**NAMES, "1": "Alpha Line"}, out, None,
                                            PLACES, STOPS)
        self.assertEqual(pages(plain), {p.name: p.read_bytes() for p in out.iterdir()})


class ChangesPageTest(unittest.TestCase):
    def test_sections_and_sitemap(self):
        files = [change_file(ended=[ENDED_1], added=[{"id": "310", "name": "New Loop"}],
                             renamed=[{"from": "36", "to": "T1", "name": "City Hall"}],
                             changed=[CHANGED_47])]
        built = Built(files, EFFECTIVE + timedelta(days=1))
        page = (built.out / "changes.html").read_text(encoding="utf-8")
        self.assertIn("<h1>Route changes on February 22, 2027</h1>", page)
        for heading in ("Ended", "New", "Renamed", "Changed"):
            self.assertIn(f">{heading}</h2>", page)
        self.assertIn('<a href="/route/1"><span class="route-tag">1</span>', page)
        self.assertIn('<span class="index-former">(formerly 36)</span>', page)
        self.assertIn("3 stops added and 1 removed.", page)
        self.assertNotIn("<!-- #include", page)
        self.assertIn("<loc>https://bus.dydx.org/changes.html</loc>", built.sitemap)
        later = Built(files, EFFECTIVE + timedelta(days=91))
        self.assertNotIn("changes.html", later.sitemap)
        self.assertEqual(build_route_pages.changes_link(later.pages), "")
        self.assertIn('href="/changes.html">Route changes on February 22, 2027</a>',
                      build_route_pages.changes_link(built.pages))

    def test_the_latest_change_that_changed_something(self):
        quiet = {**change_file(), "effective_date": "2027-03-01"}
        shown = route_change_pages.shown_change(changes(change_file(ended=[ENDED_1]), quiet))
        self.assertEqual(shown.effective, EFFECTIVE)


class RenameTest(unittest.TestCase):
    def test_renames_join_the_former_numbers(self):
        files = changes(change_file(renamed=[{"from": "36", "to": "T5", "name": "x"}]),
                        {**change_file(renamed=[{"from": "T5", "to": "T9", "name": "x"}]),
                         "effective_date": "2027-09-01"})
        aliases = {"routes": {"T5": {"former": ["36"], "source": "s"}, "47": {"former": ["G"]}}}
        got = route_change_pages.with_renames(aliases, files)["routes"]
        self.assertEqual(got["T5"], {"former": ["36"], "source": "s"})
        self.assertEqual(got["T9"], {"former": ["T5"]})
        self.assertEqual(got["47"], {"former": ["G"]})
        self.assertEqual(aliases["routes"]["T5"]["former"], ["36"], "the input is untouched")


class LoadTest(unittest.TestCase):
    def test_reads_the_folder_in_date_order(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "route_changes_20270222.json").write_text(json.dumps(change_file()))
        (folder / "route_changes_20261122.json").write_text(json.dumps(
            {**change_file(), "effective_date": "2026-11-22"}))
        (folder / "other.json").write_text("{}")
        got = route_change_pages.load_changes(folder)
        self.assertEqual([c.effective for c in got], [date(2026, 11, 22), EFFECTIVE])
        self.assertEqual(route_change_pages.load_changes(None), [])


class WiringTest(unittest.TestCase):
    def test_sources_exist_and_the_deploy_watches_them(self):
        workflow = (ROOT / ".github" / "workflows" / "deploy-privacy-policy.yml").read_text()
        for path in {*route_change_pages.ENDED_PAGE_SOURCES,
                     *route_change_pages.CHANGES_PAGE_SOURCES}:
            self.assertTrue((ROOT / path).exists(), path)
        for path in ("route_change_pages.py", "ended_route_page.html", "changes_page.html"):
            self.assertIn(f"- '{path}'", workflow)
        self.assertIn("--changes-dir /tmp/route-changes --changes-page _site/changes.html", workflow)

    def test_the_release_run_writes_the_files_the_deploy_reads(self):
        release = (ROOT / ".github" / "workflows" / "release-septa-meta.yml").read_text()
        self.assertIn("python route_changes.py --old-dir", release)
        self.assertIn('OUT="${WORK}/route_changes_${NEW#septameta-}.json"', release)


if __name__ == "__main__":
    unittest.main()
