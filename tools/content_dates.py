#!/usr/bin/env python3
"""Print, as JSON, the day each page source last changed in git, for the sitemap.

The sources are build_route_pages.py's ROUTE_PAGE_SOURCES and
FIXED_PAGE_SOURCES. A path with no history is left out, so its pages fall back
to the feed's date. Needs the full history (a shallow clone dates everything
to the newest commit).
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_route_pages  # noqa: E402


def sources() -> list[str]:
    paths = list(build_route_pages.ROUTE_PAGE_SOURCES)
    for group in build_route_pages.FIXED_PAGE_SOURCES.values():
        paths += group
    return sorted(set(paths))


def last_changed(path: str) -> str:
    result = subprocess.run(["git", "log", "-1", "--format=%cs", "--", path], cwd=ROOT,
                            capture_output=True, text=True, check=True)
    return result.stdout.strip()


def main() -> int:
    dates = {path: day for path in sources() if (day := last_changed(path))}
    print(json.dumps(dates, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
