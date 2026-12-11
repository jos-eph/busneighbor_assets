"""Tests for the daily release run's early exit."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import check_source_fresh as fresh

RECORDED = 'start_date: 20261122\netag: W/"abc"\nlast_modified: Sun, 22 Nov 2026 05:00:00 GMT\n'


class ParseRecordedTest(unittest.TestCase):
    def test_reads_both_validators(self):
        self.assertEqual(fresh.parse_recorded(RECORDED), {
            "etag": 'W/"abc"',
            "last_modified": "Sun, 22 Nov 2026 05:00:00 GMT",
        })

    def test_ignores_empty_values_and_other_lines(self):
        self.assertEqual(fresh.parse_recorded("etag:\nsource_url: x\n"), {})


class UnchangedTest(unittest.TestCase):
    def test_same_etag(self):
        self.assertTrue(fresh.unchanged({"etag": 'W/"abc"'}, {"etag": 'W/"abc"'}))

    def test_different_etag_wins_over_same_date(self):
        self.assertFalse(fresh.unchanged(
            {"etag": '"new"', "last_modified": "d"},
            {"etag": '"old"', "last_modified": "d"}))

    def test_last_modified_when_no_etag(self):
        self.assertTrue(fresh.unchanged({"last_modified": "d"}, {"last_modified": "d"}))
        self.assertFalse(fresh.unchanged({"last_modified": "e"}, {"last_modified": "d"}))

    def test_nothing_recorded_means_changed(self):
        self.assertFalse(fresh.unchanged({"etag": '"x"'}, {}))

    def test_no_headers_means_changed(self):
        self.assertFalse(fresh.unchanged({}, {"etag": '"x"'}))
        self.assertFalse(fresh.unchanged({"etag": "", "last_modified": ""}, {}))


class MainTest(unittest.TestCase):
    def run_main(self, recorded_text, headers=None, error=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "source.txt")
            if recorded_text is not None:
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(recorded_text)
            fake = mock.Mock(side_effect=error) if error else mock.Mock(return_value=headers)
            out = io.StringIO()
            with mock.patch.object(fresh, "head", fake), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                fresh.main(["--source-url", "https://example.invalid/g.zip",
                            "--recorded", path])
            return out.getvalue().splitlines()

    def test_unchanged_prints_false(self):
        lines = self.run_main(RECORDED, {"etag": 'W/"abc"', "last_modified": ""})
        self.assertEqual(lines[0], "changed=false")
        self.assertEqual(lines[1], 'etag=W/"abc"')

    def test_missing_record_prints_true(self):
        lines = self.run_main(None, {"etag": '"x"', "last_modified": ""})
        self.assertEqual(lines[0], "changed=true")

    def test_failed_request_prints_true(self):
        lines = self.run_main(RECORDED, error=OSError("offline"))
        self.assertEqual(lines, ["changed=true", "etag=", "last_modified="])


if __name__ == "__main__":
    unittest.main()
