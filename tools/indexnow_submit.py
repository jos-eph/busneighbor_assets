#!/usr/bin/env python3
"""Tell search engines which pages changed, through IndexNow (Bing, and the engines it feeds).

Compares the sitemap that was live before a deploy with the one being deployed, and lists the
URLs that are new, have a newer lastmod, or gained a lastmod. Only those are sent, so a deploy
that changes nothing sends nothing. An old sitemap that's missing or unreadable lists nothing:
never "send everything".

  --old OLD --new NEW --dry-run     print the list
  --old OLD --new NEW --output F    write the list, one URL a line
  --submit F                        send the list in F

Sending logs only the count and the HTTP status, and exits 0 even when the request fails: a
missed notice costs nothing, since search engines still read the sitemap. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HOST = "bus.dydx.org"
ENDPOINT = "https://api.indexnow.org/indexnow"
KEY_FILE = Path(__file__).resolve().parent.parent / "indexnow.txt"
KEY_LOCATION = f"https://{HOST}/indexnow.txt"
MAX_URLS = 10_000
TIMEOUT_SECONDS = 30
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def parse_sitemap(xml_text: str) -> dict[str, str] | None:
    """loc -> lastmod ("" when absent), in document order; None when it can't be read."""
    if not xml_text.strip():
        return None
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    entries = {}
    for url in root.iter(f"{NS}url"):
        loc = (url.findtext(f"{NS}loc") or "").strip()
        if loc:
            entries[loc] = (url.findtext(f"{NS}lastmod") or "").strip()
    return entries


def changed_urls(old_xml: str, new_xml: str) -> list[str]:
    old = parse_sitemap(old_xml)
    new = parse_sitemap(new_xml)
    if old is None or new is None:
        return []
    return [loc for loc, lastmod in new.items()
            if loc not in old or (lastmod and lastmod > old[loc])]


def payload(urls: list[str], key: str) -> dict:
    return {"host": HOST, "key": key, "keyLocation": KEY_LOCATION, "urlList": urls[:MAX_URLS]}


def submit(urls: list[str], key: str) -> int | None:
    """POSTs the list; the HTTP status, or None when the request didn't complete."""
    body = json.dumps(payload(urls, key)).encode("utf-8")
    request = urllib.request.Request(ENDPOINT, data=body, method="POST",
                                     headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except (urllib.error.URLError, OSError):
        return None


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--old", help="the sitemap that was live")
    parser.add_argument("--new", help="the sitemap being deployed")
    parser.add_argument("--dry-run", action="store_true", help="print the list")
    parser.add_argument("--output", help="write the list here")
    parser.add_argument("--submit", help="send the list in this file")
    parser.add_argument("--key-file", default=str(KEY_FILE))
    args = parser.parse_args(argv)

    if args.submit:
        urls = [line.strip() for line in _read(args.submit).splitlines() if line.strip()]
        if not urls:
            print("IndexNow: nothing changed; nothing sent.")
            return 0
        key = _read(args.key_file).strip()
        status = submit(urls, key)
        print(f"IndexNow: sent {min(len(urls), MAX_URLS)} URLs; HTTP status {status or 'none'}.")
        return 0

    if not (args.old and args.new):
        parser.error("give --old and --new, or --submit")
    urls = changed_urls(_read(args.old), _read(args.new))
    if args.output:
        Path(args.output).write_text("".join(f"{url}\n" for url in urls), encoding="utf-8")
    if args.dry_run:
        for url in urls:
            print(url)
    elif args.output:
        print(f"IndexNow: {len(urls)} changed URLs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
