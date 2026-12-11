"""Tests for tools/indexnow_submit.py. Nothing here sends a request."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import indexnow_submit as indexnow  # noqa: E402

HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
TAIL = "</urlset>\n"


def sitemap(*entries):
    lines = []
    for loc, lastmod in entries:
        stamp = f"<lastmod>{lastmod}</lastmod>" if lastmod else ""
        lines.append(f"  <url><loc>{loc}</loc>{stamp}</url>\n")
    return HEAD + "".join(lines) + TAIL


A, B, C = "https://bus.dydx.org/route/23", "https://bus.dydx.org/route/47", "https://bus.dydx.org/"


class ChangedUrlsTest(unittest.TestCase):
    def test_new_newer_and_same(self):
        old = sitemap((A, "2026-11-23"), (B, "2026-11-23"))
        new = sitemap((A, "2026-12-10"), (B, "2026-11-23"), ("https://bus.dydx.org/route/T5", "2026-11-23"))
        self.assertEqual(indexnow.changed_urls(old, new), [A, "https://bus.dydx.org/route/T5"])

    def test_removed_and_older_urls_are_not_sent(self):
        old = sitemap((A, "2026-12-10"), (B, "2026-11-23"))
        self.assertEqual(indexnow.changed_urls(old, sitemap((A, "2026-11-01"))), [])

    def test_gaining_a_date_counts(self):
        self.assertEqual(indexnow.changed_urls(sitemap((C, "")), sitemap((C, "2026-12-10"))), [C])
        self.assertEqual(indexnow.changed_urls(sitemap((C, "")), sitemap((C, ""))), [])

    def test_an_empty_or_broken_old_sitemap_sends_nothing(self):
        new = sitemap((A, "2026-12-10"))
        for old in ("", "   ", "<html>not a sitemap", "<urlset"):
            self.assertEqual(indexnow.changed_urls(old, new), [], old)

    def test_the_shipped_key(self):
        key = (ROOT / "indexnow.txt").read_text(encoding="utf-8")
        self.assertRegex(key, r"^[0-9a-f]{32}$")


class PayloadTest(unittest.TestCase):
    def test_shape(self):
        self.assertEqual(indexnow.payload([A, B], "k" * 32), {
            "host": "bus.dydx.org",
            "key": "k" * 32,
            "keyLocation": "https://bus.dydx.org/indexnow.txt",
            "urlList": [A, B],
        })

    def test_at_most_ten_thousand(self):
        urls = [f"https://bus.dydx.org/route/{i}" for i in range(10_001)]
        self.assertEqual(len(indexnow.payload(urls, "k")["urlList"]), 10_000)


class MainTest(unittest.TestCase):
    def run_main(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(indexnow.main(argv), 0)
        return out.getvalue()

    def test_dry_run_and_output(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "old.xml").write_text(sitemap((A, "2026-11-23")), encoding="utf-8")
        (tmp / "new.xml").write_text(sitemap((A, "2026-12-10"), (B, "")), encoding="utf-8")
        printed = self.run_main(["--old", str(tmp / "old.xml"), "--new", str(tmp / "new.xml"),
                                 "--dry-run", "--output", str(tmp / "list.txt")])
        self.assertEqual(printed.splitlines(), [A, B])
        self.assertEqual((tmp / "list.txt").read_text(encoding="utf-8"), f"{A}\n{B}\n")

    def test_missing_old_file_lists_nothing(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "new.xml").write_text(sitemap((A, "2026-12-10")), encoding="utf-8")
        self.assertEqual(self.run_main(["--old", str(tmp / "none.xml"), "--new", str(tmp / "new.xml"),
                                        "--dry-run"]), "")

    def test_submit_sends_the_list_and_never_fails(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "list.txt").write_text(f"{A}\n\n{B}\n", encoding="utf-8")
        (tmp / "key.txt").write_text("abc", encoding="utf-8")
        with mock.patch.object(indexnow, "submit", return_value=202) as sent:
            printed = self.run_main(["--submit", str(tmp / "list.txt"), "--key-file", str(tmp / "key.txt")])
        sent.assert_called_once_with([A, B], "abc")
        self.assertEqual(printed.strip(), "IndexNow: sent 2 URLs; HTTP status 202.")
        with mock.patch.object(indexnow, "submit", return_value=None):
            self.assertIn("status none", self.run_main(["--submit", str(tmp / "list.txt"),
                                                         "--key-file", str(tmp / "key.txt")]))

    def test_empty_list_sends_nothing(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "list.txt").write_text("", encoding="utf-8")
        with mock.patch.object(indexnow, "submit") as sent:
            self.assertIn("nothing sent", self.run_main(["--submit", str(tmp / "list.txt")]))
        sent.assert_not_called()

    def test_request_errors_become_no_status(self):
        with mock.patch.object(indexnow.urllib.request, "urlopen",
                               side_effect=indexnow.urllib.error.URLError("offline")):
            self.assertIsNone(indexnow.submit([A], "k"))


if __name__ == "__main__":
    unittest.main()
