"""Pages about schedule changes, from route_changes.py's files.

A route that leaves the feed keeps a page at its address, which says so and names the
routes that stop near its old stops. A changed route's page carries a dated note for
a while, and /changes.html lists the latest schedule change. A route that comes back
gets its normal page again: the current route list always wins.

The pages depend on the date, so the site's daily rebuild is what retires them.
"""

from __future__ import annotations

import html
import json
import string
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import build_site

SITE = "https://bus.dydx.org"
ENDED_TEMPLATE = Path(__file__).with_name("ended_route_page.html")
CHANGES_TEMPLATE = Path(__file__).with_name("changes_page.html")
CHANGES_URL = f"{SITE}/changes.html"

# How long an ended route's page stays in search, and a changed route's note stays up.
ENDED_SEARCH_DAYS = 365
NOTE_DAYS = 90

# What these pages are made from, for the sitemap's dates.
ENDED_PAGE_SOURCES = ("ended_route_page.html", "route_change_pages.py", "partials", "style.css",
                      "routepage.css", "routefind.js")
CHANGES_PAGE_SOURCES = ("changes_page.html", "route_change_pages.py", "partials", "style.css",
                        "routepage.css")


@dataclass(frozen=True)
class Change:
    """One schedule change: route_changes_<date>.json."""
    effective: date
    data: dict

    @property
    def empty(self) -> bool:
        return not any(self.data[k] for k in ("ended", "added", "renamed", "changed"))


@dataclass(frozen=True)
class Ended:
    route_id: str
    entry: dict
    change: Change


def load_changes(folder: Path | None) -> list[Change]:
    """Every route_changes_*.json in the folder, oldest first."""
    if folder is None:
        return []
    changes = []
    for path in sorted(folder.glob("route_changes_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        changes.append(Change(date.fromisoformat(data["effective_date"]), data))
    return sorted(changes, key=lambda c: c.effective)


def long_date(day: date) -> str:
    """February 22, 2027."""
    return f"{day:%B} {day.day}, {day.year}"


def join_list(items: list[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return f"{', '.join(items[:-1])}, and {items[-1]}"


def ended_routes(changes: list[Change], built: frozenset[str]) -> dict[str, Ended]:
    """Routes whose latest change ended them and that have no page of their own now."""
    latest: dict[str, Ended | None] = {}
    for change in changes:
        for entry in change.data["ended"]:
            latest[entry["id"]] = Ended(entry["id"], entry, change)
        for entry in change.data["added"]:
            latest[entry["id"]] = None
        for entry in change.data["renamed"]:
            latest[entry["from"]] = None
    return {r: e for r, e in latest.items() if e is not None and r not in built}


def renames(changes: list[Change]) -> dict[str, list[str]]:
    """New route id -> the ids it had before, oldest first."""
    found: dict[str, list[str]] = {}
    for change in changes:
        for entry in change.data["renamed"]:
            found.setdefault(entry["to"], [])
            if entry["from"] not in found[entry["to"]]:
                found[entry["to"]].append(entry["from"])
    return found


def former_names(changes: list[Change]) -> dict[str, str]:
    """The names the change files give routes that have left the feed, newest last."""
    names = {}
    for change in changes:
        for entry in change.data["ended"]:
            if entry.get("name"):
                names[entry["id"]] = entry["name"]
    return names


def with_renames(aliases: dict, changes: list[Change]) -> dict:
    """route_aliases.json's document, with the renames the feed showed added to it."""
    routes = {r: dict(entry) for r, entry in aliases.get("routes", {}).items()}
    for route_id, before in renames(changes).items():
        entry = routes.setdefault(route_id, {"former": []})
        entry["former"] = list(entry["former"]) + [r for r in reversed(before)
                                                   if r not in entry["former"]]
    return {**aliases, "routes": routes}


def shown_change(changes: list[Change]) -> Change | None:
    """The change /changes.html describes: the latest one that changed anything."""
    return next((c for c in reversed(changes) if not c.empty), None)


def recent(change: Change, today: date, days: int) -> bool:
    return today <= change.effective + timedelta(days=days)


def change_sentences(entry: dict) -> list[str]:
    """What changed about a route, as short sentences: "New ends: A and B.", "3 stops added."."""
    sentences = []
    before, after = entry["ends_before"], entry["ends_after"]
    if set(before) != set(after) and after:
        sentences.append(f"Now loops from {after[0]}." if after[0] == after[1]
                         else f"New ends: {after[0]} and {after[1]}.")
    added, removed = len(entry["stops_added"]), len(entry["stops_removed"])
    if added and removed:
        sentences.append(f"{added} stop{'s' if added != 1 else ''} added and {removed} removed.")
    elif added or removed:
        count = added or removed
        sentences.append(f"{count} stop{'s' if count != 1 else ''} "
                         f"{'added' if added else 'removed'}.")
    pct = entry["length_change_pct"]
    if not sentences and pct:
        sentences.append(f"Path {abs(pct)}% {'longer' if pct > 0 else 'shorter'}.")
    return sentences


def change_notes(changes: list[Change], today: date, built: frozenset[str]) -> dict[str, str]:
    """Route id -> the note its page shows, for the routes a recent change changed."""
    shown = shown_change(changes)
    notes = {}
    for change in changes:
        if not recent(change, today, NOTE_DAYS):
            continue
        for entry in change.data["changed"]:
            sentences = change_sentences(entry)
            if entry["id"] not in built or not sentences:
                continue
            text = f"Schedule change on {long_date(change.effective)}. {' '.join(sentences)}"
            link = (' <a href="/changes.html">All route changes</a>'
                    if change is shown else "")
            notes[entry["id"]] = (f'<p class="change-note">{html.escape(text)}{link}</p>')
    return notes


def _route_item(route_id: str, name: str, built: frozenset[str], extra: str = "",
                linked: bool | None = None, former: str = "") -> str:
    """One line in the routes list's style: number and name (and former number), linked to the
    route's page, then any detail below them."""
    was = f' <span class="index-former">(formerly {html.escape(former)})</span>' if former else ""
    label = (f'<span class="route-tag">{html.escape(route_id)}</span> '
             f'<span class="index-name">{html.escape(name or f"Route {route_id}")}</span>{was}')
    if linked if linked is not None else route_id in built:
        label = f'<a href="/route/{route_id}">{label}</a>'
    return f"<li>{label}{extra}</li>"


def nearby_html(ended: Ended, names: dict, built: frozenset[str]) -> str:
    """The routes to try instead, or the routes list when no route covers much."""
    nearby = [r for r in ended.entry["nearby"] if r in built]
    route_id = html.escape(ended.route_id)
    if not nearby:
        return (f"<p>No route stops near many of Route {route_id}'s old stops. "
                f'Find another on the <a href="/routes.html">routes list</a>.</p>')
    covered = ended.entry.get("nearby_covers_pct")
    if covered is None or len(nearby) < len(ended.entry["nearby"]):
        lead = (f"These routes stop near Route {route_id}'s old stops." if len(nearby) > 1
                else f"This route stops near Route {route_id}'s old stops.")
    elif len(nearby) > 1:
        lead = f"Between them, these routes stop near {covered}% of Route {route_id}'s old stops."
    else:
        lead = f"This route stops near {covered}% of Route {route_id}'s old stops."
    items = "\n            ".join(_route_item(r, names.get(r, ""), built) for r in nearby)
    after = "Each page" if len(nearby) > 1 else "Its page"
    return (f"<p>{lead} {after} shows where they are right now.</p>\n"
            f'          <ul class="route-index">\n            {items}\n          </ul>')


def ended_structured_data(route_id: str, url: str) -> str:
    document = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "BusNeighbor", "item": f"{SITE}/"},
            {"@type": "ListItem", "position": 2, "name": "Routes", "item": f"{SITE}/routes.html"},
            {"@type": "ListItem", "position": 3, "name": f"Route {route_id}", "item": url},
        ],
    }
    return json.dumps(document, indent=2).replace("</", "<\\/")


def render_ended(template: string.Template, ended: Ended, today: date, names: dict,
                 built: frozenset[str], shown: Change | None, vehicle: str) -> str:
    route_id = ended.route_id
    day = long_date(ended.change.effective)
    started = ended.change.effective <= today
    name = names.get(route_id) or ended.entry.get("name") or ""
    named = f" ({name})" if name else ""
    if started:
        heading = f"SEPTA Route {route_id} isn't running"
        title = f"SEPTA Route {route_id}{named} Isn't Running | BusNeighbor"
        lede = f"SEPTA's schedules have left out Route {route_id} since {day}."
    else:
        heading = f"SEPTA Route {route_id} is leaving the schedule"
        title = f"SEPTA Route {route_id}{named} Is Leaving the Schedule | BusNeighbor"
        lede = f"SEPTA's schedule starting {day} leaves out Route {route_id}."
    ends = ended.entry.get("ends") or []
    if len(ends) == 2 and ends[0] != ends[1]:
        lede += f" It {'ran' if started else 'runs'} between {ends[0]} and {ends[1]}."
    nearby = [r for r in ended.entry["nearby"] if r in built]
    description = lede + (f" Nearby routes: {join_list(nearby)}." if nearby else "") + \
        " Track them live on BusNeighbor."
    more = (f'<p><a href="/changes.html">Every route change on {day}</a></p>'
            if shown is ended.change else "")
    url = f"{SITE}/route/{route_id}"
    robots = ('<meta name="robots" content="noindex">\n  '
              if not recent(ended.change, today, ENDED_SEARCH_DAYS) else "")
    return template.substitute(
        robots=robots,
        title=html.escape(title),
        description=html.escape(description),
        url=url,
        route_id=html.escape(route_id),
        heading=html.escape(heading, quote=False),
        lede=html.escape(lede, quote=False),
        comes_back=html.escape(f"If Route {route_id} comes back, this page will show its "
                               f"{'trolleys' if vehicle == 'trolley' else 'buses'} live again.",
                               quote=False),
        nearby=nearby_html(ended, names, built),
        more=more,
        structured_data=ended_structured_data(route_id, url),
    )


def _section(heading_id: str, heading: str, items: list[str]) -> str:
    if not items:
        return ""
    body = "\n            ".join(items)
    return (f'<section aria-labelledby="{heading_id}">\n'
            f'          <h2 id="{heading_id}">{heading}</h2>\n'
            f'          <ul class="route-index">\n            {body}\n          </ul>\n'
            f'        </section>')


def render_changes(template: string.Template, change: Change, names: dict,
                   built: frozenset[str], ended_pages: frozenset[str]) -> str:
    data = change.data
    day = long_date(change.effective)
    ended = [_route_item(e["id"], names.get(e["id"]) or e.get("name", ""), built,
                         linked=e["id"] in ended_pages or e["id"] in built)
             for e in data["ended"]]
    added = [_route_item(e["id"], names.get(e["id"]) or e.get("name", ""), built)
             for e in data["added"]]
    renamed = [_route_item(e["to"], names.get(e["to"]) or e.get("name", ""), built,
                           former=e["from"])
               for e in data["renamed"]]
    changed = []
    for entry in data["changed"]:
        sentences = change_sentences(entry)
        if sentences:
            changed.append(_route_item(
                entry["id"], names.get(entry["id"], ""), built,
                f'<span class="index-streets">{html.escape(" ".join(sentences))}</span>'))
    sections = [_section("ended-routes", "Ended", ended), _section("new-routes", "New", added),
                _section("renamed-routes", "Renamed", renamed),
                _section("changed-routes", "Changed", changed)]
    return template.substitute(
        title=html.escape(f"SEPTA Route Changes, {day} | BusNeighbor"),
        description=html.escape(f"Every SEPTA bus and trolley route that ended, started, was "
                                f"renamed, or changed with the schedule starting {day}."),
        url=CHANGES_URL,
        heading=html.escape(f"Route changes on {day}"),
        day=html.escape(day),
        sections="\n        ".join(s for s in sections if s),
    )


def load_template(path: Path) -> string.Template:
    source = build_site.expand_includes(path.read_text(encoding="utf-8"))
    return string.Template(build_site.fill_store_tag(source))
