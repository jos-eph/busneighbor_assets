"""Tests for tools/build_quiet_style.py. Run: python3 -m unittest discover -s tests -v"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_quiet_style as bqs  # noqa: E402


class QuietStyleTest(unittest.TestCase):
    def test_contrast_meets_wcag_for_labels_and_the_route_line(self):
        for name, colors in bqs.PALETTES.items():
            with self.subTest(name=name):
                self.assertEqual(bqs.contrast_problems(colors), [])
                self.assertGreaterEqual(bqs.contrast(colors["label"], colors["background"]), bqs.MIN_TEXT_CONTRAST)

    def test_contrast_matches_known_values(self):
        self.assertAlmostEqual(bqs.contrast("#000000", "#FFFFFF"), 21.0, places=2)
        self.assertAlmostEqual(bqs.contrast("#777777", "#FFFFFF"), 4.48, places=2)

    def test_no_boundaries_stops_or_points_of_interest(self):
        for name in bqs.PALETTES:
            layers = bqs.style(name, bqs.PALETTES[name])["layers"]
            source_layers = {layer.get("source-layer") for layer in layers}
            self.assertFalse(source_layers & {"boundary", "poi"}, name)

    def test_every_font_is_one_the_page_declares(self):
        css = (ROOT / "map_fonts.css").read_text()
        declared = {int(w) for w in re.findall(r"font-weight:\s*(\d+)", css)}
        weights = {"Regular": 400, "SemiBold": 600}
        for name in bqs.PALETTES:
            for layer in bqs.style(name, bqs.PALETTES[name])["layers"]:
                for font in layer.get("layout", {}).get("text-font", []):
                    self.assertIn(weights[font.rsplit(" ", 1)[1]], declared, font)

    def test_written_files_are_current(self):
        self.assertEqual(bqs.main(["--check"]), 0)


if __name__ == "__main__":
    unittest.main()
