"""Unit tests for build_site. Stdlib only, no network."""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import build_site  # noqa: E402


class ExpandIncludesTest(unittest.TestCase):
    def setUp(self):
        self.partials = Path(tempfile.mkdtemp())
        (self.partials / "piece.html").write_text("<p>one</p>\n\n<p>two</p>\n", encoding="utf-8")

    def expand(self, text):
        return build_site.expand_includes(text, self.partials)

    def test_replaces_marker_with_indent(self):
        self.assertEqual(self.expand("<main>\n  <!-- #include piece.html -->\n</main>"),
                         "<main>\n  <p>one</p>\n\n  <p>two</p>\n</main>")

    def test_unknown_partial_fails(self):
        with self.assertRaisesRegex(ValueError, "unknown partial"):
            self.expand("<!-- #include missing.html -->")

    def test_nested_include_fails(self):
        (self.partials / "outer.html").write_text("<!-- #include piece.html -->", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "nesting"):
            self.expand("<!-- #include outer.html -->")

    def test_marker_not_alone_on_its_line_fails(self):
        with self.assertRaisesRegex(ValueError, "not replaced"):
            self.expand("<p>x <!-- #include piece.html --></p>")

    def test_path_outside_partials_is_not_a_marker(self):
        with self.assertRaisesRegex(ValueError, "not replaced"):
            self.expand("<!-- #include ../secret.html -->")


class RealPagesTest(unittest.TestCase):
    """The site's own pages assemble, and each carries the shared footer."""

    def test_pages_assemble(self):
        out = Path(tempfile.mkdtemp())
        build_site.build(out)
        for page in build_site.PAGES:
            text = (out / page).read_text(encoding="utf-8")
            self.assertNotIn("#include", text, page)
            self.assertIn("not affiliated with, endorsed by, or operated by SEPTA", text, page)
            self.assertEqual(text.count("<footer"), 1, page)

    def test_footer_links_to_the_link_maker(self):
        out = Path(tempfile.mkdtemp())
        build_site.build(out)
        for page in build_site.PAGES:
            text = (out / page).read_text(encoding="utf-8")
            self.assertIn('<a href="/share.html">Route links</a>', text, page)

    def test_homepage_links_to_route_pages_and_the_link_maker(self):
        text = (build_site.ROOT / "index.html").read_text(encoding="utf-8")
        self.assertRegex(text, r'href="/route/[A-Za-z0-9_-]+"')
        self.assertIn('href="/routes.html"', text)
        self.assertIn('href="/share.html"', text)

    def test_structured_data_parses(self):
        for page in ("index.html", "share.html"):
            text = (build_site.ROOT / page).read_text(encoding="utf-8")
            blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
            self.assertEqual(len(blocks), 1, page)
            json.loads(blocks[0])

    def test_homepage_names_the_site(self):
        text = (build_site.ROOT / "index.html").read_text(encoding="utf-8")
        block = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
        sites = [n for n in json.loads(block.group(1))["@graph"] if n["@type"] == "WebSite"]
        self.assertEqual(len(sites), 1)
        self.assertEqual(sites[0]["url"], "https://bus.dydx.org/")
        self.assertEqual(sites[0]["name"], "BusNeighbor")

    def test_not_found_page(self):
        out = Path(tempfile.mkdtemp())
        build_site.build(out)
        text = (out / "404.html").read_text(encoding="utf-8")
        self.assertEqual(text.count('<meta name="robots" content="noindex">'), 1)
        self.assertIn("data-route-finder", text)
        for url in re.findall(r'(?:href|src)="([^"]*)"', text):
            self.assertTrue(url.startswith(("/", "#", "https://", "mailto:")), url)

    def test_store_tags_and_app_banner(self):
        out = Path(tempfile.mkdtemp())
        build_site.build(out)
        home = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("referrer=utm_source%3Dbusneighbor_site", home)
        self.assertNotIn("$store_tag", home)
        self.assertEqual(home.count('<meta name="apple-itunes-app" content="app-id=6812131455">'), 1)
        go = (out / "go.html").read_text(encoding="utf-8")
        self.assertEqual(go.count('<meta name="apple-itunes-app" content="app-id=6812131455">'), 1)
        self.assertEqual(go.count("apple-itunes-app"), 1)
        self.assertEqual(set(re.findall(r"utm_source%3D[a-z_]+", go)), {"utm_source%3Dbusneighbor_share"})
        # Structured data names the stores without tags.
        block = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', home,
                                     re.S).group(1))
        app = next(n for n in block["@graph"] if n["@type"] == "MobileApplication")
        self.assertEqual(app["downloadUrl"], app["sameAs"])
        self.assertEqual(app["sameAs"], [
            "https://apps.apple.com/app/busneighbor/id6812131455",
            "https://play.google.com/store/apps/details?id=org.dydx.busneighbor_flutter"])

    def test_link_maker_explains_itself_without_javascript(self):
        text = (build_site.ROOT / "share.html").read_text(encoding="utf-8")
        self.assertIn('<meta property="og:image"', text)
        self.assertIn('<h2 id="how">How it works</h2>', text)
        self.assertIn('<h2 id="questions">Questions</h2>', text)

    def test_store_badges_on_pages_that_offer_the_app(self):
        out = Path(tempfile.mkdtemp())
        build_site.build(out)
        for page in ("index.html", "go.html"):
            text = (out / page).read_text(encoding="utf-8")
            self.assertIn("apps.apple.com/app/busneighbor/id6812131455", text, page)
            self.assertIn("details?id=org.dydx.busneighbor_flutter", text, page)

    def test_link_maker_offers_a_qr_code(self):
        text = (build_site.ROOT / "share.html").read_text(encoding="utf-8")
        self.assertIn("<title>Make a Link or QR Code for Your Bus Routes | BusNeighbor</title>", text)
        for element in ('id="qr-section"', 'id="link-qr"', 'id="qr-print"', 'id="qr-download"',
                        'id="print-sign"', 'id="print-title"', 'id="print-qr"', 'id="print-link"'):
            self.assertIn(element, text)


class LivePagesTest(unittest.TestCase):
    """The shared-link page and the route pages share the live section and the legal lines."""

    def test_go_page_fills_the_live_section(self):
        out = Path(tempfile.mkdtemp())
        build_site.build(out)
        text = (out / "go.html").read_text(encoding="utf-8")
        self.assertNotIn("$", text)
        self.assertEqual(text.count('<div class="live-tracked"></div>'), 1)
        self.assertIn('<h2 id="live-heading">Live now</h2>', text)
        self.assertIn('<meta name="robots" content="noindex">', text)
        self.assertIn("import { initGoPage } from '/gopage.js';", text)
        self.assertIn("utm_source%3Dbusneighbor_share", text)
        self.assertEqual(text.count('class="live-map-paused"'), 1)

    def test_other_pages_need_no_values(self):
        for page in build_site.PAGES:
            if page not in build_site.PAGE_VALUES:
                text = (build_site.ROOT / page).read_text(encoding="utf-8")
                self.assertNotIn("live-section.html", text, page)

    def test_legal_lines_match_the_footer(self):
        def paragraphs(text):
            return [" ".join(p.split()) for p in re.findall(r"<p>(.*?)</p>", text, re.S)]

        legal = paragraphs((build_site.PARTIALS / "legal.html").read_text(encoding="utf-8"))
        footer = paragraphs((build_site.PARTIALS / "footer.html").read_text(encoding="utf-8"))
        self.assertTrue(legal)
        self.assertEqual(footer[:len(legal)], legal)


class DeployCopiesTest(unittest.TestCase):
    """The deploy copies site files by name, so a new script or stylesheet must be listed."""

    WORKFLOW = build_site.ROOT / ".github" / "workflows" / "deploy-privacy-policy.yml"
    TEMPLATES = build_site.PAGES + ("route_page.html", "routes_page.html")
    PAGE_REF = re.compile(r"""(?:src|href)="/([\w.-]+\.(?:js|css))"|(?:from|import\()\s*'/([\w.-]+\.js)'""")
    SCRIPT_IMPORT = re.compile(r"""from\s+'\./([\w./-]+)'""")

    def copied(self):
        names, folders = set(), set()
        for line in self.WORKFLOW.read_text(encoding="utf-8").splitlines():
            words = line.split()
            if words[:1] != ["cp"]:
                continue
            if words[1] == "-r":
                folders.update(words[2:-1])
            else:
                names.update(words[1:-1])
        return names, folders

    def test_every_referenced_file_is_copied(self):
        names, folders = self.copied()
        for page in self.TEMPLATES:
            text = (build_site.ROOT / page).read_text(encoding="utf-8")
            for match in self.PAGE_REF.finditer(text):
                name = match.group(1) or match.group(2)
                self.assertIn(name, names, f"{page} uses /{name}, which the deploy doesn't copy")

    def test_release_runs_drive_the_daily_rebuild(self):
        deploy = self.WORKFLOW.read_text(encoding="utf-8")
        release = (self.WORKFLOW.parent / "release-septa-meta.yml").read_text(encoding="utf-8")
        name = re.search(r"^name: (.+)$", release, re.MULTILINE).group(1)
        self.assertIn(f'workflows: ["{name}"]', deploy)
        self.assertRegex(release, r"cron: '\d+ \d+ \* \* \*'", "the release run must stay daily")
        self.assertNotIn("cron:", deploy, "the release run already rebuilds the site daily")

    def test_cards_get_a_python_their_wheels_are_pinned_for(self):
        workflow = self.WORKFLOW.read_text(encoding="utf-8")
        version = re.search(r"python-version: '3\.(\d+)'", workflow)
        self.assertIsNotNone(version, "the deploy must pin Python for the card step")
        pins = (build_site.ROOT / "requirements-site.txt").read_text(encoding="utf-8")
        self.assertIn(f"CPython 3.{version.group(1)}", pins)
        self.assertLess(workflow.index("python-version:"), workflow.index("name: Draw the link-preview cards"))

    def test_files_a_script_imports_are_copied(self):
        names, folders = self.copied()
        for script in sorted(n for n in names if n.endswith(".js")):
            text = (build_site.ROOT / script).read_text(encoding="utf-8")
            for path in self.SCRIPT_IMPORT.findall(text):
                top = path.split("/")[0]
                self.assertTrue(path in names or top in folders,
                                f"{script} imports ./{path}, which the deploy doesn't copy")


if __name__ == "__main__":
    unittest.main()
