"""Unit tests for build_route_pages. Stdlib only, no network."""

import contextlib
import html
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_route_pages  # noqa: E402
import build_septa_shapes  # noqa: E402

LINE = [(39.95, -75.15), (39.96, -75.15), (39.97, -75.149)]
META = {
    "buses": {"route_list": ["L1", "47", " 23 ", "47", "<b>", "T1", "MANN", "310"]},
    "realtime": {"overrides": {"no_vehicle_positions": ["L1"]}},
    "directions": {"47": {"0": "Southbound", "1": "Northbound"}},
}
SOUTH = ["s1", "s2", "s3", "s4", "s5", "s6"]
SHAPES = {"routes": {
    "47": [
        {"dir": 0, "name": "Southbound", "primary": build_septa_shapes.encode_polyline(LINE),
         "stops": SOUTH},
        {"dir": 1, "name": "Northbound", "primary": build_septa_shapes.encode_polyline(LINE[::-1]),
         "stops": SOUTH[::-1]},
    ],
    "23": [{"dir": 0, "name": "", "stops": ["c1"]}],
    "MANN": [{"dir": 0, "name": "", "stops": ["c2"]}],
    "310": [{"dir": 0, "name": "Loop", "stops": ["l1", "l2", "l1b"]}],
}}
STOPS = {
    "stops": {
        "s1": ["Godfrey Loop - FS", 40.040, -75.130],
        "s2": ["5th St & Godfrey Av", 40.039, -75.130],
        "s3": ["5th St & Olney Av", 40.038, -75.130],
        "s4": ["5th St & Tabor Rd", 40.037, -75.130],
        "s5": ["5th St & Fisher Av", 40.036, -75.130],
        "s6": ["Whitman Plaza - 1", 39.915, -75.155],
        "c1": ["Whitman Plaza", 39.9151, -75.155],   # route 23, beside s6
        "c2": ["Shuttle stop", 40.0401, -75.130],     # a shuttle, beside s1
        "l1": ["Loop Start", 40.1, -75.2],
        "l2": ["Middle St & Far Av", 40.11, -75.2],
        "l1b": ["Loop Start - 2", 40.1, -75.2],
    },
    "rail_stations": [["Olney", 40.0381, -75.1302]],
}
NAMES = {"47": "Whitman Plaza to 5th-Godfrey", "23": "A & B <Loop>"}
PLACES = {"routes": {
    "47": {
        "areas": [{"name": "Olney", "in_philadelphia": True},
                  {"name": "Bella Vista", "in_philadelphia": True},
                  {"name": "Lower Moyamensing", "in_philadelphia": True}],
        "landmarks": ["Pennsylvania Hospital", "Whitman Plaza"],
    },
    "23": {"areas": [{"name": "Cheltenham Township", "in_philadelphia": False}],
           "landmarks": []},
}}


class OfferedRoutesTest(unittest.TestCase):
    def test_app_rule(self):
        self.assertEqual(build_route_pages.offered_routes(META), ["47", "23", "T1", "MANN", "310"])

    def test_empty_list_is_an_error(self):
        with self.assertRaises(ValueError):
            build_route_pages.offered_routes({"buses": {"route_list": ["L1"]},
                                              "realtime": META["realtime"]})


class JoinListTest(unittest.TestCase):
    def test_serial_comma(self):
        join = build_route_pages.join_list
        self.assertEqual(join(["A"]), "A")
        self.assertEqual(join(["A", "B"]), "A and B")
        self.assertEqual(join(["A", "B", "C"]), "A, B, and C")


class AreaLabelTest(unittest.TestCase):
    def test_city_suburbs_and_both(self):
        city = {"name": "Olney", "in_philadelphia": True}
        town = {"name": "Media", "in_philadelphia": False}
        label = build_route_pages.area_label
        self.assertEqual(label([city]), "Neighborhoods")
        self.assertEqual(label([town]), "Towns")
        self.assertEqual(label([city, town]), "Neighborhoods and towns")


class BuildTest(unittest.TestCase):
    def build(self, only=None, **kwargs):
        out = Path(tempfile.mkdtemp())
        written, _ = build_route_pages.build(META, SHAPES, NAMES, out, only, PLACES, STOPS, **kwargs)
        return out, written

    def page(self, route_id, **kwargs):
        out, _ = self.build(**kwargs)
        return (out / f"{route_id}.html").read_text(encoding="utf-8")

    def test_writes_one_page_per_route(self):
        out, written = self.build()
        self.assertEqual(written, ["47", "23", "T1", "310"])  # no page for the shuttle
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["23.html", "310.html", "47.html", "T1.html"])

    def test_subset(self):
        _, written = self.build(["47"])
        self.assertEqual(written, ["47"])

    def test_subset_must_be_offered(self):
        with self.assertRaises(ValueError):
            self.build(["L1"])

    def test_page_content(self):
        page = self.page("47")
        self.assertIn("<title>SEPTA Route 47 Bus Tracker: Live Map, Whitman Plaza to 5th-Godfrey | "
                      "BusNeighbor</title>", page)
        self.assertEqual(page.count("Live Map"), 2)  # <title> and og:title
        self.assertIn('href="https://bus.dydx.org/route/47"', page)
        self.assertIn('<p class="route-sub">Whitman Plaza – 5th-Godfrey</p>', page)
        self.assertIn('<h2 id="live-heading">Route 47 buses right now</h2>', page)
        self.assertIn('<link rel="stylesheet" href="/route.css">', page)
        for old in ("/style.css", "/routepage.css", "/routelink.css", "route-picker", "shape-line",
                    "<svg", "What BusNeighbor shows"):
            self.assertNotIn(old, page)
        self.assertIn('<link rel="preconnect" href="https://phl-feed.secant.cc" crossorigin>', page)
        self.assertIn("initLiveSection(document.getElementById('live'), embeddedData(document));", page)
        self.assertIn("openLinkedDisclosure(document);", page)
        self.assertIn('href="/share.html?routes=47"', page)
        self.assertIn('href="https://bus.dydx.org/go?routes=47"', page)
        self.assertIn("utm_source%3Dbusneighbor_route", page)
        self.assertNotIn("$", page)
        self.assertNotIn("#include", page)
        self.assertIn("not affiliated with, endorsed by, or operated by SEPTA", page)

    def test_heading_order(self):
        for route_id in ("47", "T1"):
            page = self.page(route_id)
            headings = re.findall(r"<(h[1-6])[^>]*>(.*?)</\1>", page)
            self.assertEqual([tag for tag, _ in headings], ["h1", "h2", "h2", "h2", "h2"])
            self.assertEqual(headings[0][1], f"SEPTA Route {route_id}")
            self.assertRegex(headings[1][1], rf"^Route {route_id} \w+ right now$")
            self.assertEqual(headings[2][1], f"About Route {route_id}")
            self.assertTrue(headings[3][1].startswith("Track"))
            self.assertEqual(headings[4][1], "Questions")

    def test_about(self):
        page = self.page("47")
        self.assertIn("<p>Runs between Godfrey Loop and Whitman Plaza, mostly along 5th Street. "
                      "Near its stops: Pennsylvania Hospital and Whitman Plaza. "
                      "Regional Rail stations near its stops: Olney.</p>", page)
        self.assertIn("<p>Loops from Loop Start.</p>", self.page("310"))

    def test_trolley(self):
        shapes = {"routes": {"T1": [{"dir": 0, "name": "Westbound", "stops": ["s1", "s6"]}]}}
        out = Path(tempfile.mkdtemp())
        build_route_pages.build(META, shapes, NAMES, out, ["T1"], {}, STOPS)
        page = (out / "T1.html").read_text(encoding="utf-8")
        self.assertIn("The Route T1 trolley line runs between", page)
        self.assertIn("Route T1 trolleys right now", page)
        self.assertIn("Live trolleys need JavaScript.", page)
        self.assertIn("<title>SEPTA Route T1 Trolley Tracker: Live Map | BusNeighbor</title>", page)

    def test_about_is_at_most_sixty_words_in_whole_sentences(self):
        facts = build_route_pages.Facts(
            ends=("A " * 20, "B " * 20), streets=[f"Street {n}" for n in range(12)], centers=[],
            rail=["Olney"] * 10, connections=[], stop_lists=[])
        text = build_route_pages.about_text("47", "bus", facts, {"landmarks": ["X", "Y", "Z", "W"]})
        self.assertLessEqual(len(text.split()), build_route_pages.ABOUT_MAX_WORDS)
        self.assertTrue(text.endswith("."))
        self.assertNotIn("mostly along", text)
        self.assertNotIn("W", text.replace("Whitman", ""))  # at most three landmarks

    def test_details(self):
        page = self.page("47")
        self.assertIn('<details id="stops-southbound"><summary><span class="summary-label">'
                      'Southbound stops</span> <span class="summary-count">(6)</span></summary>', page)
        self.assertIn('<details id="stops-northbound">', page)
        self.assertIn("<li>5th Street &amp; Godfrey Avenue</li>", page)
        self.assertIn('<details id="neighborhoods"><summary><span class="summary-label">'
                      'Neighborhoods</span> <span class="summary-count">(3)</span></summary>'
                      '<p class="details-text">Olney, Bella Vista, and Lower Moyamensing.</p>', page)
        self.assertIn('<details id="connections">', page)
        self.assertIn("Routes that stop within 100 meters of a Route 47 stop.", page)
        towns = self.page("23")
        self.assertIn('<span class="summary-label">Towns</span>', towns)
        unnamed = self.page("310")
        self.assertIn('<details id="stops-loop">', unnamed)

    def test_unnamed_direction_gets_an_id_and_a_label(self):
        page = self.page("23")
        self.assertIn('<details id="stops-1"><summary><span class="summary-label">Stops to Whitman Plaza'
                      '</span>', page)

    def test_details_ids_are_unique(self):
        out, _ = self.build()
        for path in out.iterdir():
            ids = re.findall(r'<details id="([^"]+)"', path.read_text(encoding="utf-8"))
            self.assertEqual(len(ids), len(set(ids)), path.name)

    def test_connections(self):
        page = self.page("47")
        # 23 has a page in this build, so it's a link; the shuttle never appears.
        self.assertIn('<p class="route-links"><a href="/route/23">23</a></p>', page)
        self.assertNotIn("MANN", page)

    def test_connection_without_a_page_is_not_a_link(self):
        out = Path(tempfile.mkdtemp())
        build_route_pages.build(META, SHAPES, NAMES, out, ["47"], PLACES, STOPS)
        page = (out / "47.html").read_text(encoding="utf-8")
        self.assertIn('<p class="route-links">23</p>', page)
        self.assertNotIn('href="/route/23"', page)

    def test_route_label(self):
        self.assertEqual(build_route_pages.route_label("L1_OWL"), "L1 Owl")
        self.assertEqual(build_route_pages.route_label("47"), "47")

    def test_every_route_link_has_a_page(self):
        out, written = self.build()
        for path in out.iterdir():
            for target in re.findall(r'href="/route/([^"]+)"', path.read_text(encoding="utf-8")):
                self.assertIn(target, written)

    def test_schedule_link_and_independence(self):
        out, _ = self.build()
        for path in out.iterdir():
            page = path.read_text(encoding="utf-8")
            route_id = path.stem
            self.assertIn(f'<a href="https://www.septa.org/schedules/{route_id}" '
                          f'rel="noopener external">Route {route_id} schedule on septa.org</a>',
                          page)
            paragraph = page[page.rindex("<p>", 0, page.index("schedule on septa.org</a>")):]
            self.assertTrue(paragraph.startswith(
                "<p>BusNeighbor is an independent app and doesn't publish schedules."))

    def test_questions(self):
        page = self.page("47")
        self.assertIn("<details><summary>Where is the Route 47 bus right now?</summary><p>The top of "
                      "this page shows every Route 47 bus", page)
        self.assertIn("updated every 30 seconds while the page is open", page)
        self.assertNotIn("up to three", page)

    def test_description(self):
        page = self.page("47")
        description = re.search(r'<meta name="description" content="([^"]*)">', page).group(1)
        self.assertEqual(description, "Where&#x27;s the Route 47 bus right now? Track SEPTA Route 47 "
                         "buses between Godfrey Loop and Whitman Plaza on a live map.")
        self.assertIn(f'<meta property="og:description" content="{description}">', page)

    def test_description_drops_whole_sentences(self):
        def text(first, last):
            facts = build_route_pages.Facts(ends=(first, last), streets=[], centers=[],
                                            rail=[], connections=[], stop_lists=[])
            return build_route_pages.description_text("47", "bus", facts)

        short = text("A", "B")
        self.assertEqual(short, "Where's the Route 47 bus right now? Track SEPTA Route 47 buses "
                         "between A and B on a live map. Each bus's next stop, updated every 30 seconds.")
        huge = text("A" * 80, "B" * 80)
        self.assertNotIn("between", huge)
        for description in (short, huge):
            self.assertTrue(description.startswith("Where's the Route"))
            self.assertLessEqual(len(description), build_route_pages.MAX_DESCRIPTION)
            self.assertNotIn("…", description)

    def test_every_description_fits(self):
        out, _ = self.build()
        for path in out.iterdir():
            page = path.read_text(encoding="utf-8")
            description = html.unescape(
                re.search(r'<meta name="description" content="([^"]*)">', page).group(1))
            self.assertTrue(description.startswith("Where's the Route"), path.name)
            self.assertLessEqual(len(description), build_route_pages.MAX_DESCRIPTION, path.name)

    def test_refresh_text_follows_live_config(self):
        config = Path(tempfile.mkdtemp()) / "live-config.json"
        for configured, said in ((45, 45), (20, 30), ("60", 30), (True, 30)):
            config.write_text(json.dumps({"refreshSeconds": configured}), encoding="utf-8")
            self.assertEqual(build_route_pages.advertised_refresh_secs(config), said)
        config.write_text("{broken", encoding="utf-8")
        self.assertEqual(build_route_pages.advertised_refresh_secs(config), 30)
        self.assertEqual(build_route_pages.advertised_refresh_secs(config.with_name("missing.json")), 30)
        config.write_text(json.dumps({"refreshSeconds": 45}), encoding="utf-8")
        page = self.page("47", refresh_secs=build_route_pages.advertised_refresh_secs(config))
        self.assertIn("updated every 45 seconds while the page is open", page)
        self.assertNotIn("30 seconds", page)

    def test_shipped_live_config_is_read(self):
        self.assertEqual(build_route_pages.advertised_refresh_secs(),
                         max(30, json.loads(build_route_pages.LIVE_CONFIG.read_text())["refreshSeconds"]))

    def test_structured_data(self):
        page = self.page("47")
        block = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)
        document = json.loads(block.group(1))
        types = [item["@type"] for item in document["@graph"]]
        self.assertEqual(types, ["BreadcrumbList", "MobileApplication", "FAQPage"])
        crumbs = document["@graph"][0]["itemListElement"]
        self.assertEqual([c["item"] for c in crumbs], ["https://bus.dydx.org/",
                                                       "https://bus.dydx.org/routes.html",
                                                       "https://bus.dydx.org/route/47"])
        faq = document["@graph"][2]["mainEntity"]
        shown = re.findall(r"<details><summary>(.*?)</summary>", page)
        self.assertEqual([q["name"] for q in faq], [html.unescape(q) for q in shown])
        self.assertTrue(faq[2]["acceptedAnswer"]["text"].endswith("Route 47 schedule on septa.org."))
        self.assertNotIn("<", "".join(q["acceptedAnswer"]["text"] for q in faq))

    def test_embedded_live_data(self):
        out = Path(tempfile.mkdtemp())
        data_dir = out / "live-data"
        build_route_pages.build(META, SHAPES, NAMES, out / "route", None, PLACES, STOPS, data_dir)
        self.assertEqual(sorted(p.stem for p in data_dir.iterdir()),
                         sorted(p.stem for p in (out / "route").iterdir()))
        page = (out / "route" / "47.html").read_text(encoding="utf-8")
        block = re.search(r'<script type="application/json" id="live-data">(.*?)</script>', page, re.S)
        data = json.loads(block.group(1))
        self.assertEqual(data, json.loads((data_dir / "47.json").read_text(encoding="utf-8")))
        self.assertEqual(set(data), {"routes", "vehicleNoun", "directions", "terminals", "stopOrder",
                                     "stopNames", "lines", "scheduleUrls"})
        self.assertEqual(data["routes"], ["47"])
        self.assertEqual(data["directions"], {"47": META["directions"]["47"]})
        self.assertEqual(data["terminals"], {"47": {"0": "Whitman Plaza", "1": "Godfrey Loop"}})
        self.assertEqual(data["stopOrder"], {"47": {"0": SOUTH, "1": SOUTH[::-1]}})
        self.assertEqual(data["stopNames"]["s2"], "5th St & Godfrey Av")
        self.assertEqual(len(data["lines"]["47"]), 2)
        self.assertEqual(data["scheduleUrls"], {"47": "https://www.septa.org/schedules/47"})

    def test_the_map_gets_extra_pieces_after_each_main_line(self):
        piece = build_septa_shapes.encode_polyline([LINE[1], (39.96, -75.16)])
        shapes = json.loads(json.dumps(SHAPES))
        shapes["routes"]["47"][0]["extra_pieces"] = [
            {"line": piece, "share": 0.3, "trips_per_day": 22.4}]
        out = Path(tempfile.mkdtemp())
        data_dir = out / "live-data"
        build_route_pages.build(META, shapes, NAMES, out, ["47"], PLACES, stops=STOPS,
                                live_data_dir=data_dir)
        lines = json.loads((data_dir / "47.json").read_text(encoding="utf-8"))["lines"]["47"]
        south, north = SHAPES["routes"]["47"]
        self.assertEqual(lines, [south["primary"], piece, north["primary"]])

    def test_embedded_data_cannot_close_its_script(self):
        stops = json.loads(json.dumps(STOPS))
        stops["stops"]["s2"][0] = "</script><b>"
        out = Path(tempfile.mkdtemp())
        build_route_pages.build(META, SHAPES, NAMES, out, ["47"], PLACES, stops)
        page = (out / "47.html").read_text(encoding="utf-8")
        self.assertNotIn("</script><b>", page)
        block = re.search(r'id="live-data">(.*?)</script>', page, re.S).group(1)
        self.assertEqual(json.loads(block)["stopNames"]["s2"], "</script><b>")

    def test_paused_cover(self):
        out, _ = self.build()
        for path in out.iterdir():
            page = path.read_text(encoding="utf-8")
            covers = re.findall(r'<div class="live-map-paused"([^>]*)>(.*?)</div>', page)
            self.assertEqual(len(covers), 1, path.name)
            self.assertIn('aria-hidden="true"', covers[0][0])
            self.assertEqual(re.sub(r"<[^>]+>", "", covers[0][1]), "Paused")
            self.assertNotIn("localStorage", page)
        self.assertNotIn("localStorage", (ROOT / "livepage.js").read_text(encoding="utf-8"))

    def test_new_text_never_names_the_agency(self):
        # Text this layout added; the existing agency mentions (h1, title, footer, schedule) stay.
        new_text = [
            build_route_pages.where_answer("47", "bus", 30),
            build_route_pages.about_text("47", "bus", build_route_pages.derive_facts(
                "47", build_route_pages.Sources(SHAPES["routes"], STOPS["stops"],
                                                STOPS["rail_stations"], PLACES["routes"],
                                                ["47", "23"])), PLACES["routes"]["47"]),
            (ROOT / "partials" / "live-header.html").read_text(encoding="utf-8"),
            (ROOT / "partials" / "live-section.html").read_text(encoding="utf-8"),
            (ROOT / "partials" / "live-footer-nav.html").read_text(encoding="utf-8"),
            "Free, with no ads, accounts, or tracking. Built for VoiceOver and TalkBack",
            "Make one link for several routes",
        ]
        page = self.page("47")
        for text in new_text:
            self.assertNotIn("SEPTA", text)
        self.assertIn(new_text[-2], page)
        self.assertIn(new_text[-1], page)

    def test_place_names_are_escaped(self):
        places = {"routes": {"47": {"areas": [{"name": "A & B <Town>", "in_philadelphia": False}],
                                    "landmarks": ["A & B <Mall>"]}}}
        out = Path(tempfile.mkdtemp())
        build_route_pages.build(META, SHAPES, NAMES, out, ["47"], places, STOPS)
        page = (out / "47.html").read_text(encoding="utf-8")
        self.assertIn("A &amp; B &lt;Mall&gt;", page)
        self.assertIn("A &amp; B &lt;Town&gt;", page)
        self.assertNotIn("<Mall>", page)
        self.assertNotIn("<Town>", page)

    def test_credits(self):
        page = self.page("47")
        self.assertIn("by Abaca Labs, via OpenDataPhilly", page)
        self.assertIn('Landmarks: © <a href="https://www.openstreetmap.org/copyright">'
                      'OpenStreetMap contributors</a>.', page)
        towns = self.page("23")
        self.assertNotIn("Abaca Labs", towns)
        self.assertIn("Towns: U.S. Census Bureau.", towns)
        self.assertNotIn("Landmarks: ©", towns)

    def test_no_facts_no_details(self):
        page = self.page("T1")
        self.assertNotIn("<details id=", page)
        self.assertIn("<p>Route T1 trolleys are shown live above, with their next stops.</p>", page)
        self.assertNotIn("$", page)

    def test_committed_places_file(self):
        places = build_route_pages._load(str(build_route_pages.PLACES))
        for route_id, entry in places["routes"].items():
            self.assertRegex(route_id, build_route_pages.ROUTE_ID)
            self.assertTrue(entry["areas"] or entry["landmarks"])
            for area in entry["areas"]:
                self.assertIsInstance(area["name"], str)
                self.assertIsInstance(area["in_philadelphia"], bool)

    def test_names_are_escaped(self):
        page = self.page("23")
        self.assertIn("A &amp; B &lt;Loop&gt;", page)
        self.assertNotIn("<Loop>", page)


class NameOverridesTest(unittest.TestCase):
    def test_applies_only_while_feed_name_matches(self):
        overrides = {"names": {"47": {"name": "Whitman Plaza to 5th-Godfrey Loop",
                                      "feed_name": "Whitman Plaza to 5th-Godfrey"},
                               "23": {"name": "Old name, spelled out", "feed_name": "Old name"}}}
        named = build_route_pages.apply_name_overrides(NAMES, overrides)
        self.assertEqual(named["47"], "Whitman Plaza to 5th-Godfrey Loop")
        self.assertEqual(named["23"], NAMES["23"])  # the feed renamed it since

    def test_committed_file(self):
        overrides = build_route_pages._load(str(build_route_pages.NAME_OVERRIDES))
        for route_id, entry in overrides["names"].items():
            self.assertRegex(route_id, build_route_pages.ROUTE_ID)
            self.assertNotEqual(entry["name"], entry["feed_name"])


class IndexAndSitemapTest(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        self.routes, self.src = build_route_pages.build(META, SHAPES, NAMES, self.out / "route",
                                                        None, PLACES, STOPS)

    def test_index_lists_every_page(self):
        path = self.out / "routes.html"
        build_route_pages.build_index(self.routes, NAMES, self.src, path)
        page = path.read_text(encoding="utf-8")
        links = re.findall(r'<a href="/route/([^"]+)">', page)
        self.assertEqual(links, self.routes)
        self.assertNotIn("#include", page)
        self.assertNotIn("$", page)
        self.assertIn("Whitman Plaza to 5th-Godfrey", page)
        self.assertIn("Along 5th Street", page)
        self.assertIn("A &amp; B &lt;Loop&gt;", page)
        self.assertIn(">Route T1<", page)  # no name: falls back to the number
        self.assertIn(f"these {len(self.routes)} routes", page)

    def test_sitemap(self):
        fixed = ["https://bus.dydx.org/", "https://bus.dydx.org/support.html"]
        xml = build_route_pages.sitemap_xml(fixed, self.routes, "2026-11-14")
        locs = re.findall(r"<loc>([^<]+)</loc>", xml)
        self.assertEqual(locs, fixed + ["https://bus.dydx.org/routes.html"]
                         + [f"https://bus.dydx.org/route/{r}" for r in self.routes])
        self.assertEqual(xml.count("<lastmod>2026-11-14</lastmod>"), len(self.routes) + 1)
        self.assertNotIn("MANN", xml)
        self.assertNotIn("lastmod", build_route_pages.sitemap_xml(fixed, self.routes, ""))

    def test_fixed_sitemap_entries(self):
        entries = build_route_pages.fixed_sitemap_entries()
        self.assertIn("https://bus.dydx.org/", entries)
        self.assertIn("https://bus.dydx.org/share.html", entries)

    def test_main_writes_index_and_sitemap(self):
        files = {}
        for name, document in (("meta", META), ("shapes", {**SHAPES, "generated": "2026-11-14T12:00:00Z"}),
                               ("names", NAMES), ("stops", STOPS), ("places", PLACES)):
            files[name] = self.out / f"{name}.json"
            files[name].write_text(json.dumps(document), encoding="utf-8")
        argv = [f"--{k}={v}" for k, v in files.items()]
        argv += [f"--output-dir={self.out / 'site' / 'route'}", f"--index={self.out / 'site' / 'routes.html'}",
                 f"--sitemap={self.out / 'site' / 'sitemap.xml'}"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build_route_pages.main(argv), 0)
        self.assertTrue((self.out / "site" / "routes.html").exists())
        xml = (self.out / "site" / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn("<loc>https://bus.dydx.org/route/47</loc><lastmod>2026-11-14</lastmod>", xml)


class AliasTest(unittest.TestCase):
    ALIASES = {"v": 1, "routes": {"T1": {"former": ["10"]}, "47": {"former": ["99"]}}}

    def build(self, aliases, names=NAMES):
        out = Path(tempfile.mkdtemp())
        routes, src = build_route_pages.build(META, SHAPES, names, out, None, PLACES, STOPS,
                                              aliases=aliases)
        return out, routes, src

    def test_aliased_page(self):
        out, _, _ = self.build(self.ALIASES, {**NAMES, "T1": "13th St to 63rd-Malvern"})
        page = (out / "T1.html").read_text(encoding="utf-8")
        title = re.search(r"<title>([^<]*)</title>", page).group(1)
        self.assertTrue(title.startswith("SEPTA Route T1 (formerly 10) Trolley Tracker: Live Map"))
        self.assertIn('<p class="route-sub">13th St – 63rd-Malvern · formerly Route 10</p>', page)
        description = re.search(r'<meta name="description" content="([^"]*)">', page).group(1)
        self.assertTrue(description.startswith(
            "Where&#x27;s the Route T1 trolley right now? Formerly Route 10. Track"), description)
        self.assertIn("<summary>Is Route T1 the old Route 10?</summary><p>Yes. Route T1 used to be "
                      "Route 10. BusNeighbor uses the name the agency uses now, T1.</p>", page)
        faq = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page,
                                   re.S).group(1).replace("<\\/", "</"))
        questions = [q["name"] for g in faq["@graph"] if g["@type"] == "FAQPage"
                     for q in g["mainEntity"]]
        self.assertIn("Is Route T1 the old Route 10?", questions)

    def test_no_name_still_says_formerly(self):
        out, _, _ = self.build(self.ALIASES)
        self.assertIn('<p class="route-sub">Formerly Route 10</p>',
                      (out / "T1.html").read_text(encoding="utf-8"))

    def test_name_that_already_says_it_gets_no_alias(self):
        names = {**NAMES, "47": "Whitman Plaza to 5th-Godfrey (Route 99)"}
        with_alias, _, _ = self.build(self.ALIASES, names)
        without, _, _ = self.build({}, names)
        self.assertEqual((with_alias / "47.html").read_bytes(), (without / "47.html").read_bytes())

    def test_routes_without_an_alias_are_unchanged(self):
        with_alias, _, _ = self.build({"routes": {"T1": {"former": ["10"]}}})
        without, _, _ = self.build({})
        for route in ("47", "23", "310"):
            self.assertEqual((with_alias / f"{route}.html").read_bytes(),
                             (without / f"{route}.html").read_bytes(), route)

    def test_description_keeps_the_alias_over_the_ends(self):
        facts = build_route_pages.Facts(ends=("A" * 40, "B" * 40), streets=[], centers=[],
                                        rail=[], connections=[], stop_lists=[])
        text = build_route_pages.description_text("T5", "trolley", facts, former="36")
        self.assertIn("Formerly Route 36.", text)
        self.assertNotIn("between", text)
        self.assertLessEqual(len(text), build_route_pages.MAX_DESCRIPTION)

    def test_index_shows_the_former_number(self):
        out, routes, src = self.build(self.ALIASES)
        path = out / "routes.html"
        build_route_pages.build_index(routes, NAMES, src, path)
        page = path.read_text(encoding="utf-8")
        self.assertIn('>Route T1</span> <span class="index-former">(formerly 10)</span></a>', page)
        self.assertEqual(page.count("index-former"), 2)

    def test_shipped_aliases(self):
        """With the real file, every alias sits early in its title and every description fits."""
        aliases = json.loads(build_route_pages.ALIASES.read_text(encoding="utf-8"))
        ids = list(aliases["routes"])
        meta = {"buses": {"route_list": ids}, "realtime": {"overrides": {}}}
        names = {r: "Somewhere Long Transit Center to Another Long Transit Center" for r in ids}
        out = Path(tempfile.mkdtemp())
        build_route_pages.build(meta, {"routes": {}}, names, out, None, {"routes": {}},
                                {"stops": {}}, aliases=aliases)
        for route_id, entry in aliases["routes"].items():
            self.assertTrue(entry["source"].startswith("https://"), route_id)
            self.assertNotIn(entry["former"][0], ids, route_id)  # no collision with a current id
            page = (out / f"{route_id}.html").read_text(encoding="utf-8")
            title = html.unescape(re.search(r"<title>([^<]*)</title>", page).group(1))
            alias = f"(formerly {entry['former'][0]})"
            self.assertIn(alias, title)
            self.assertLess(title.index(alias) + len(alias), 60, route_id)
            description = html.unescape(
                re.search(r'<meta name="description" content="([^"]*)">', page).group(1))
            self.assertLessEqual(len(description), build_route_pages.MAX_DESCRIPTION, route_id)



class BreadcrumbTest(unittest.TestCase):
    def visible(self, page):
        nav = re.search(r'<nav class="breadcrumbs" aria-label="Breadcrumb">(.*?)</nav>', page, re.S)
        return [(text, href) for href, text in re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>',
                                                           nav.group(1))]

    def listed(self, page):
        data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page,
                                    re.S).group(1).replace("<\\/", "</"))
        graph = data.get("@graph", [data])
        crumbs = next(g for g in graph if g["@type"] == "BreadcrumbList")["itemListElement"]
        return [(c["name"], c["item"].removeprefix(build_route_pages.SITE)) for c in crumbs]

    def test_route_page_matches_structured_data(self):
        out = Path(tempfile.mkdtemp())
        build_route_pages.build(META, SHAPES, NAMES, out, ["47"], PLACES, STOPS)
        page = (out / "47.html").read_text(encoding="utf-8")
        self.assertEqual(self.visible(page), self.listed(page))
        self.assertEqual(self.visible(page)[-1], ("Route 47", "/route/47"))
        self.assertIn('aria-current="page">Route 47</a>', page)

    def test_index_matches_structured_data(self):
        out = Path(tempfile.mkdtemp())
        routes, src = build_route_pages.build(META, SHAPES, NAMES, out / "route", None, PLACES,
                                              STOPS)
        build_route_pages.build_index(routes, NAMES, src, out / "routes.html")
        page = (out / "routes.html").read_text(encoding="utf-8")
        self.assertEqual(self.visible(page), [("BusNeighbor", "/"), ("Routes", "/routes.html")])
        self.assertEqual(self.visible(page), self.listed(page))


class SitemapDatesTest(unittest.TestCase):
    FIXED = ["https://bus.dydx.org/", "https://bus.dydx.org/support.html"]

    def lastmods(self, dates):
        xml = build_route_pages.sitemap_xml(self.FIXED, ["47"], "2026-11-23", dates)
        return dict(re.findall(r"<loc>([^<]+)</loc>(?:<lastmod>([^<]+)</lastmod>)?", xml))

    def test_without_dates_nothing_changes(self):
        self.assertEqual(build_route_pages.sitemap_xml(self.FIXED, ["47"], "2026-11-23", None),
                         build_route_pages.sitemap_xml(self.FIXED, ["47"], "2026-11-23"))

    def test_route_pages_take_the_newest(self):
        got = self.lastmods({"route_page.html": "2026-12-10", "route_facts.py": "2026-11-17"})
        self.assertEqual(got["https://bus.dydx.org/route/47"], "2026-12-10")
        self.assertEqual(got["https://bus.dydx.org/routes.html"], "2026-12-10")

    def test_the_feed_date_is_the_floor(self):
        got = self.lastmods({"route_facts.py": "2026-11-17", "unrelated.py": "2027-01-01"})
        self.assertEqual(got["https://bus.dydx.org/route/47"], "2026-11-23")

    def test_fixed_pages_get_their_own_dates(self):
        got = self.lastmods({"index.html": "2026-12-10", "SUPPORT.md": "2026-09-18",
                             "template.html": "2026-11-14", "style.css": "2026-11-17"})
        self.assertEqual(got["https://bus.dydx.org/"], "2026-12-10")
        self.assertEqual(got["https://bus.dydx.org/support.html"], "2026-11-17")

    def test_fixed_page_without_dates_has_none(self):
        self.assertEqual(self.lastmods({})["https://bus.dydx.org/support.html"], "")

    def test_every_fixed_entry_has_sources(self):
        for loc in build_route_pages.fixed_sitemap_entries():
            self.assertIn(loc, build_route_pages.FIXED_PAGE_SOURCES)
        for group in [build_route_pages.ROUTE_PAGE_SOURCES,
                      *build_route_pages.FIXED_PAGE_SOURCES.values()]:
            for path in group:
                self.assertTrue((ROOT / path).exists(), path)



class RouteIndexTest(unittest.TestCase):
    def test_matches_the_pages_and_keeps_finder_false_out(self):
        aliases = {"routes": {"T1": {"former": ["10"]}, "47": {"former": ["G"], "finder": False}}}
        out = Path(tempfile.mkdtemp())
        routes, _ = build_route_pages.build(META, SHAPES, NAMES, out, None, PLACES, STOPS,
                                            aliases=aliases)
        index = build_route_pages.route_index(routes, NAMES, aliases)
        self.assertEqual([e["id"] for e in index], routes)
        self.assertEqual(sorted(p.stem for p in out.iterdir()), sorted(e["id"] for e in index))
        by_id = {e["id"]: e for e in index}
        self.assertEqual(by_id["T1"], {"id": "T1", "name": "Route T1", "former": ["10"]})
        self.assertEqual(by_id["47"]["former"], [])
        self.assertEqual(by_id["47"]["name"], "Whitman Plaza to 5th-Godfrey")

    def test_main_writes_it(self):
        tmp = Path(tempfile.mkdtemp())
        files = {}
        for name, document in (("meta", META), ("shapes", SHAPES), ("names", NAMES),
                               ("stops", STOPS), ("places", PLACES)):
            files[name] = tmp / f"{name}.json"
            files[name].write_text(json.dumps(document), encoding="utf-8")
        argv = [f"--{k}={v}" for k, v in files.items()]
        argv += [f"--output-dir={tmp / 'route'}", f"--route-index={tmp / 'route-index.json'}"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build_route_pages.main(argv), 0)
        index = json.loads((tmp / "route-index.json").read_text(encoding="utf-8"))
        self.assertEqual([e["id"] for e in index], ["47", "23", "T1", "310"])
        self.assertEqual(index[2]["former"], ["10"])  # from the shipped route_aliases.json



class StoreLinksTest(unittest.TestCase):
    def test_route_page_banner_and_tags(self):
        out = Path(tempfile.mkdtemp())
        build_route_pages.build(META, SHAPES, NAMES, out, ["47"], PLACES, STOPS)
        page = (out / "47.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'<meta name="apple-itunes-app" content="([^"]*)">', page),
                         ["app-id=6812131455, app-argument=https://bus.dydx.org/go?routes=47"])
        self.assertEqual(set(re.findall(r"utm_source%3D[a-z_]+", page)),
                         {"utm_source%3Dbusneighbor_route"})

    def test_routes_index_uses_the_site_tag(self):
        out = Path(tempfile.mkdtemp())
        routes, src = build_route_pages.build(META, SHAPES, NAMES, out / "route", None, PLACES, STOPS)
        build_route_pages.build_index(routes, NAMES, src, out / "routes.html")
        page = (out / "routes.html").read_text(encoding="utf-8")
        self.assertIn("referrer=utm_source%3Dbusneighbor_site", page)
        self.assertNotIn("store_tag", page)


if __name__ == "__main__":
    unittest.main()
