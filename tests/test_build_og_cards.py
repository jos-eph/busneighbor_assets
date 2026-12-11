"""Tests for tools/build_og_cards.py. The drawing tests need Pillow (requirements-site.txt) and
skip without it; the color and geometry checks don't."""
import hashlib
import io
import contextlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import build_og_cards as cards  # noqa: E402
import build_route_pages  # noqa: E402
import build_septa_shapes  # noqa: E402

MIN_TEXT_CONTRAST = 4.5
LINE = [(39.95, -75.15), (39.96, -75.15), (39.97, -75.149)]
META = {"buses": {"route_list": ["47", "T5", "MANN"]}, "realtime": {"overrides": {}}}
SHAPES = {"routes": {
    "47": [{"dir": 0, "primary": build_septa_shapes.encode_polyline(LINE), "stops": []}],
    "T5": [{"dir": 0, "primary": build_septa_shapes.encode_polyline(LINE[::-1]), "stops": []}],
}}
NAMES = {"47": "Whitman Plaza to 5th-Godfrey",
         "T5": "A Very Long Name That Has To Wrap Onto A Second Line And Then Some More Words"}
ALIASES = {"routes": {"T5": {"former": ["36"]}}}


class ColorTest(unittest.TestCase):
    def test_colors_come_from_the_stylesheet(self):
        palette = cards.colors()
        self.assertEqual(palette["background"], "#f3f1ec")
        self.assertEqual(palette["accent"], "#0072b2")

    def test_every_text_color_is_readable(self):
        palette = cards.colors()
        for name in ("text", "muted", "accent_text"):
            self.assertGreaterEqual(cards.contrast(palette[name], palette["background"]),
                                    MIN_TEXT_CONTRAST, name)
        self.assertGreaterEqual(cards.contrast(palette["on_accent"], palette["accent"]),
                                MIN_TEXT_CONTRAST)

    def test_missing_variable_is_an_error(self):
        with self.assertRaises(ValueError):
            cards.css_color("hero", ":root { --text: #000000; }")


class GeometryTest(unittest.TestCase):
    def test_decode_reverses_encode(self):
        decoded = cards.decode_polyline(build_septa_shapes.encode_polyline(LINE))
        for (a, b), (c, d) in zip(decoded, LINE):
            self.assertAlmostEqual(a, c, places=5)
            self.assertAlmostEqual(b, d, places=5)

    def test_fit_keeps_one_scale_and_stays_in_the_box(self):
        box = (0, 0, 500, 500)
        [points] = cards.fit([[(40.0, -75.2), (40.1, -75.2), (40.1, -75.0)]], box, 20)
        for x, y in points:
            self.assertTrue(20 - 1e-6 <= x <= 480 + 1e-6 and 20 - 1e-6 <= y <= 480 + 1e-6)
        # North is up, east is right.
        self.assertGreater(points[0][1], points[1][1])
        self.assertGreater(points[2][0], points[1][0])

    def test_fit_handles_a_single_point(self):
        [points] = cards.fit([[(40.0, -75.0)]], (0, 0, 500, 500), 20)
        self.assertEqual(points, [(250.0, 250.0)])


class PreviewImageTest(unittest.TestCase):
    def test_pages_use_a_card_only_when_it_exists(self):
        out = Path(tempfile.mkdtemp())
        (out / "og").mkdir()
        (out / "og" / "47.png").write_bytes(b"png")
        build_route_pages.build(META, SHAPES, NAMES, out / "route", None, {"routes": {}},
                                {"stops": {}}, og_cards=out / "og")
        with_card = (out / "route" / "47.html").read_text(encoding="utf-8")
        self.assertIn('<meta property="og:image" content="https://bus.dydx.org/og/route/47.png">',
                      with_card)
        self.assertIn("Route 47&#x27;s path, with the words SEPTA Route 47, Whitman Plaza to "
                      "5th-Godfrey, live on BusNeighbor.", with_card)
        without = (out / "route" / "T5.html").read_text(encoding="utf-8")
        self.assertIn(f'<meta property="og:image" content="{build_route_pages.GENERIC_IMAGE}">',
                      without)

    def test_no_cards_dir_means_the_generic_image(self):
        out = Path(tempfile.mkdtemp())
        build_route_pages.build(META, SHAPES, NAMES, out, ["47"], {"routes": {}}, {"stops": {}})
        self.assertIn(build_route_pages.GENERIC_IMAGE, (out / "47.html").read_text(encoding="utf-8"))


@unittest.skipIf(cards.Image is None, "Pillow isn't installed (requirements-site.txt)")
class DrawingTest(unittest.TestCase):
    MAX_BYTES = 150_000

    def draw(self):
        out = Path(tempfile.mkdtemp())
        written = cards.build(META, SHAPES, NAMES, ALIASES, out)
        return out, written

    def test_one_card_per_page_within_size(self):
        out, written = self.draw()
        self.assertEqual(written, ["47", "T5"])
        for route in written:
            path = out / f"{route}.png"
            self.assertLessEqual(path.stat().st_size, self.MAX_BYTES)
            with cards.Image.open(path) as image:
                self.assertEqual(image.size, (cards.WIDTH, cards.HEIGHT))

    def test_same_inputs_same_bytes(self):
        first, _ = self.draw()
        second, _ = self.draw()
        for route in ("47", "T5"):
            self.assertEqual((first / f"{route}.png").read_bytes(),
                             (second / f"{route}.png").read_bytes())

    def test_committed_share_card_is_current(self):
        path = Path(tempfile.mkdtemp()) / "share.png"
        with contextlib.redirect_stdout(io.StringIO()):
            cards.main(["--share", str(path)])
        committed = ROOT / "images" / "og-share.png"
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                         hashlib.sha256(committed.read_bytes()).hexdigest(),
                         "run: python tools/build_og_cards.py --share images/og-share.png")


if __name__ == "__main__":
    unittest.main()
