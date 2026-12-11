#!/usr/bin/env python3
"""Decide whether the daily release run needs to build at all.

SEPTA reissues the same GTFS bundle for weeks at a time, so most daily runs
would download and rebuild it only to publish nothing. This compares the
bundle's ETag (or, without one, its Last-Modified) from a HEAD request with
the values the last completed build recorded, and prints `key=value` lines
for the workflow: changed, etag, and last_modified.

Anything uncertain means "changed": no recorded values, no header, or a
failed request. The run then builds exactly as it would have without this
check.

Stdlib only, like the rest of the release workflow.
"""

from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request

HEAD_TIMEOUT_SECONDS = 60


def parse_recorded(text: str) -> dict[str, str]:
    """Read `etag:` and `last_modified:` lines, ignoring everything else."""
    recorded = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        key = key.strip()
        if sep and key in ("etag", "last_modified"):
            value = value.strip()
            if value:
                recorded[key] = value
    return recorded


def unchanged(current: dict[str, str], recorded: dict[str, str]) -> bool:
    """True only when a validator is present on both sides and matches.

    The ETag decides when the server sends one; Last-Modified is the
    fallback. Weak ETags (W/"...") compare as plain strings.
    """
    if current.get("etag"):
        return current["etag"] == recorded.get("etag")
    if current.get("last_modified"):
        return current["last_modified"] == recorded.get("last_modified")
    return False


def head(url: str) -> dict[str, str]:
    request = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(request, timeout=HEAD_TIMEOUT_SECONDS) as response:
        return {
            "etag": (response.headers.get("ETag") or "").strip(),
            "last_modified": (response.headers.get("Last-Modified") or "").strip(),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--recorded", required=True,
                        help="the last build's source file; may be missing")
    args = parser.parse_args(argv)

    try:
        with open(args.recorded, encoding="utf-8") as handle:
            recorded = parse_recorded(handle.read())
    except OSError:
        recorded = {}

    try:
        current = head(args.source_url)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(f"::warning::HEAD {args.source_url} failed ({exc}); building anyway.",
              file=sys.stderr)
        current = {}

    changed = not unchanged(current, recorded)
    print(f"changed={'true' if changed else 'false'}")
    print(f"etag={current.get('etag', '')}")
    print(f"last_modified={current.get('last_modified', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
