"""Unit tests for readable_json. Stdlib only, no network."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from readable_json import laid_out, serialize  # noqa: E402

LONG_LINE = "_p~iF~ps|U_ulLnnqC_mqNvxq`@" * 3


class TestLaidOut(unittest.TestCase):
    def test_a_short_value_stays_on_one_line(self):
        self.assertEqual(laid_out({"v": 1, "routes": {}}), '{"v": 1, "routes": {}}')

    def test_a_long_list_of_ids_stays_on_one_line(self):
        self.assertNotIn("\n", laid_out([str(n) for n in range(1000, 1100)]))

    def test_a_list_of_encoded_lines_takes_a_line_each(self):
        self.assertEqual(len(laid_out([LONG_LINE, LONG_LINE]).splitlines()), 4)

    def test_it_reads_back_the_same(self):
        document = {"routes": {"70": [{"variants": [LONG_LINE, "a\\b"], "stops": ["1"] * 90}]}}
        self.assertEqual(json.loads(serialize(document)), document)


if __name__ == "__main__":
    unittest.main()
