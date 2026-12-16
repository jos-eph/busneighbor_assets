"""Write one web page per offered route, for the Pages build.

Reads septameta.json (which routes, and each direction's heading word),
septashapes.json (each route's line and stops), route_names.json (each route's
name; route_name_overrides.json spells out the abbreviations), route_stops.json
(stop names and positions), route_places.json (areas and landmarks),
route_aliases.json (the numbers renamed routes used to have), and
live-config.json (how often pages refresh, for the page text), and writes
<output-dir>/<route>.html from route_page.html. Offered means the app's rule:
buses.route_list, minus realtime.overrides.no_vehicle_positions, in catalog
order. Shuttle ids get no page.

Each page embeds the route data its live section needs. With --live-data-dir,
the same data is also written to <live-data-dir>/<route>.json, which the
shared-link page (/go) reads.

Optionally also writes the index of route pages (--index, from
routes_page.html) and the sitemap (--sitemap: the fixed entries in
sitemap.xml, the index, and every route page).

With --changes-dir, the schedule changes route_changes.py found shape the build too
(route_change_pages.py): an ended route keeps a page at its address, a changed route's
page carries a dated note, and --changes-page writes /changes.html.
"""

import argparse
import html
import json
import re
import string
import sys
from xml.sax.saxutils import escape as xml_escape
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import build_site
import route_change_pages as changes_lib
import route_facts as facts_lib

SITE = "https://bus.dydx.org"
TEMPLATE = Path(__file__).with_name("route_page.html")
INDEX_TEMPLATE = Path(__file__).with_name("routes_page.html")
STATIC_SITEMAP = Path(__file__).with_name("sitemap.xml")
INDEX_URL = f"{SITE}/routes.html"
PLACES = Path(__file__).with_name("route_places.json")
NAME_OVERRIDES = Path(__file__).with_name("route_name_overrides.json")
ALIASES = Path(__file__).with_name("route_aliases.json")
LIVE_CONFIG = Path(__file__).with_name("live-config.json")
NEIGHBORHOODS_LICENSE = "https://creativecommons.org/licenses/by/4.0/"
NEIGHBORHOODS_SOURCE = ("https://github.com/opendataphilly/open-geo-data/tree/master/"
                        "philadelphia-neighborhoods")
OSM_COPYRIGHT = "https://www.openstreetmap.org/copyright"
SCHEDULE_URL = "https://www.septa.org/schedules/{route}"
GENERIC_IMAGE = f"{SITE}/images/og-image.png"
GENERIC_IMAGE_ALT = ("The BusNeighbor app icon, a bus with the Liberty Bell in its window, beside the "
                     "words BusNeighbor: Live Philly buses for everyone.")
STORE_URLS = (
    "https://apps.apple.com/app/busneighbor/id6812131455",
    "https://play.google.com/store/apps/details?id=org.dydx.busneighbor_flutter",
)

# Search results show about this many characters of a description.
MAX_DESCRIPTION = 155

# The About paragraph stays short: whole sentences, at most this many words.
ABOUT_MAX_WORDS = 60
ABOUT_MAX_LANDMARKS = 3

# What the page text says about refreshing: never faster than this (the data
# provider publishes about every 30 seconds), and never faster than
# live-config.json actually refreshes, so slowing the pages there keeps the
# text true after the next build.
MIN_ADVERTISED_REFRESH_SECS = 30

# Replacement buses for rail lines. They stay in the app's picker but get no
# page and never appear as a connection.
SHUTTLES = frozenset({"MANN", "T_BUS", "D1_BUS", "D2_BUS", "M1_BUS", "FOX_BUS", "NOR_BUS",
                      "WTR_BUS"})

# Same pattern as routelink.js and the app's link parser.
ROUTE_ID = re.compile(r"^[A-Za-z0-9_-]{1,16}$")

TROLLEYS = frozenset({"T1", "T2", "T3", "T4", "T5", "G1", "D1", "D2"})

# What each page is made from, for the sitemap's dates (--content-dates; tools/content_dates.py
# reads these). Paths are relative to the repository; a folder stands for everything in it.
ROUTE_PAGE_SOURCES = (
    "route_page.html", "routes_page.html", "build_route_pages.py", "route_facts.py",
    "route_aliases.json", "route_name_overrides.json", "route_places.json", "partials",
    "route.css", "routepage.css", "gtfsrt.js", "livesettings.js", "livelist.js", "livelocate.js",
    "livemap_model.js", "livemap.js", "livepage.js", "routepage.js", "live-config.json",
    "routefind.js", "share.js", "routelink.js", "route_change_pages.py",
)
FIXED_PAGE_SOURCES = {
    f"{SITE}/": ("index.html", "partials", "style.css", "routefind.js"),
    f"{SITE}/support.html": ("SUPPORT.md", "template.html", "style.css"),
    f"{SITE}/bn_privacy.html": ("PRIVACY_POLICY.md", "template.html", "style.css"),
    f"{SITE}/share.html": ("share.html", "partials", "style.css", "routelink.js", "routeqr.js",
                           "routelink.css"),
}


def offered_routes(meta: dict) -> list[str]:
    hidden = set(meta.get("realtime", {}).get("overrides", {}).get("no_vehicle_positions", []))
    routes = []
    for entry in meta["buses"]["route_list"]:
        route_id = entry.strip() if isinstance(entry, str) else ""
        if ROUTE_ID.match(route_id) and route_id not in hidden and route_id not in routes:
            routes.append(route_id)
    if not routes:
        raise ValueError("no offered routes")
    return routes


def advertised_refresh_secs(config: Path = LIVE_CONFIG) -> int:
    """The refresh the page text claims: live-config.json's, but never under the minimum."""
    try:
        configured = json.loads(config.read_text(encoding="utf-8")).get("refreshSeconds", 0)
    except (OSError, ValueError, AttributeError):
        configured = 0
    if isinstance(configured, bool) or not isinstance(configured, (int, float)):
        configured = 0
    return max(MIN_ADVERTISED_REFRESH_SECS, round(configured))


def vehicle_noun(route_id: str) -> str:
    return "trolley" if route_id in TROLLEYS else "bus"


def join_list(items: list[str]) -> str:
    """Items as a phrase with the serial comma: "A, B, and C"."""
    if len(items) <= 2:
        return " and ".join(items)
    return f"{', '.join(items[:-1])}, and {items[-1]}"


def plural(vehicle: str) -> str:
    return "buses" if vehicle == "bus" else f"{vehicle}s"


def route_label(route_id: str) -> str:
    """How a route id reads in text: 'L1_OWL' → 'L1 Owl'."""
    head, _, tail = route_id.partition("_")
    return f"{head} {tail.capitalize()}" if tail else head


def area_label(areas: list[dict]) -> str:
    in_city = [a["in_philadelphia"] for a in areas]
    if all(in_city):
        return "Neighborhoods"
    if not any(in_city):
        return "Towns"
    return "Neighborhoods and towns"


@dataclass(frozen=True)
class Sources:
    """Everything a page is built from, shared by every route."""
    shapes: dict                   # septashapes.json "routes"
    stops: dict                    # route_stops.json "stops"
    rail_stations: list            # route_stops.json "rail_stations"
    places: dict                   # route_places.json "routes"
    offered: list[str]             # offered routes, in catalog order
    built: frozenset[str] = frozenset()  # routes that get a page in this build
    directions: dict = field(default_factory=dict)  # septameta.json "directions"
    refresh_secs: int = MIN_ADVERTISED_REFRESH_SECS  # what the page text claims
    aliases: dict = field(default_factory=dict)  # route id -> former ids, route_aliases.json
    og_cards: Path | None = None   # tools/build_og_cards.py's output; a missing card → generic image


@dataclass(frozen=True)
class Facts:
    ends: tuple[str, str] | None
    streets: list[str]
    centers: list[str]
    rail: list[str]
    connections: list[str]
    stop_lists: list[dict]


def derive_facts(route_id: str, src: Sources) -> Facts:
    directions = src.shapes.get(route_id, [])
    stations = facts_lib.stations(directions, src.stops, src.rail_stations)
    linkable = [r for r in src.offered if r not in SHUTTLES]
    return Facts(
        ends=facts_lib.end_points(directions, src.stops),
        streets=facts_lib.main_streets(directions, src.stops),
        centers=stations["centers"],
        rail=stations["rail"],
        connections=facts_lib.connections(route_id, linkable, src.shapes, src.stops),
        stop_lists=facts_lib.stop_lists(directions, src.stops),
    )


def runs_sentences(route_id: str, vehicle: str, facts: Facts) -> list[str]:
    """Where the route runs, longest first: with its main streets, then without."""
    if not facts.ends:
        return []
    first, last = facts.ends
    verb = "loops from" if first == last else "runs between"
    where = first if first == last else f"{first} and {last}"
    lead = f"The Route {route_id} trolley line {verb}" if vehicle == "trolley" else verb.capitalize()
    plain = f"{lead} {where}"
    sentences = [f"{plain}."]
    if facts.streets:
        sentences.insert(0, f"{plain}, mostly along {join_list(facts.streets)}.")
    return sentences


def about_text(route_id: str, vehicle: str, facts: Facts, places: dict) -> str:
    """One paragraph of at most ABOUT_MAX_WORDS words, in whole sentences: where the route
    runs, then the places near its stops. The least useful sentences go first."""
    landmarks = places.get("landmarks", [])[:ABOUT_MAX_LANDMARKS]
    extras = []
    if landmarks:
        extras.append(f"Near its stops: {join_list(landmarks)}.")
    if facts.rail:
        extras.append(f"Regional Rail stations near its stops: {join_list(facts.rail)}.")

    def words(sentences: list[str]) -> int:
        return len(" ".join(sentences).split())

    candidates = runs_sentences(route_id, vehicle, facts) or [
        f"Route {route_id} {plural(vehicle)} are shown live above, with their next stops."]
    chosen = [candidates[-1]]
    for runs in candidates:
        if words([runs]) <= ABOUT_MAX_WORDS:
            chosen = [runs]
            break
    for extra in extras:
        if words(chosen + [extra]) > ABOUT_MAX_WORDS:
            break
        chosen.append(extra)
    return html.escape(" ".join(chosen), quote=False)


def _details(details_id: str, label: str, count: int, body: str) -> str:
    return (f'<details id="{details_id}"><summary><span class="summary-label">{label}</span> '
            f'<span class="summary-count">({count})</span></summary>{body}</details>')


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def stop_details(facts: Facts) -> list[str]:
    """Each direction's stops, folded away, with an id a link can open (#stops-southbound)."""
    blocks, used = [], set()
    for index, direction in enumerate(facts.stop_lists, start=1):
        stops = direction["stops"]
        name = direction["name"]
        label = f"{name} stops" if name else f"Stops to {facts_lib.place_name(stops[-1])}"
        details_id = f"stops-{_slug(name) or index}"
        if details_id in used:
            details_id = f"{details_id}-{index}"
        used.add(details_id)
        items = "".join(f"<li>{html.escape(stop)}</li>" for stop in stops)
        blocks.append(_details(details_id, html.escape(label), len(stops),
                               f'<ol class="stop-list">{items}</ol>'))
    return blocks


def about_details(route_id: str, facts: Facts, places: dict, built: frozenset[str]) -> str:
    """Stops, areas, and connecting routes, each folded away."""
    blocks = stop_details(facts)
    areas = places.get("areas", [])
    if areas:
        names = join_list([html.escape(a["name"]) for a in areas])
        blocks.append(_details("neighborhoods", area_label(areas), len(areas),
                               f'<p class="details-text">{names}.</p>'))
    if facts.connections:
        links = []
        for other in facts.connections:
            label = html.escape(route_label(other))
            links.append(f'<a href="/route/{other}">{label}</a>' if other in built else label)
        note = (f"Routes that stop within {facts_lib.CONNECTION_RADIUS_M} meters of a "
                f"Route {route_id} stop.")
        blocks.append(_details("connections", "Connecting routes", len(facts.connections),
                               f'<p class="route-links">{", ".join(links)}</p>'
                               f'<p class="details-note">{note}</p>'))
    return "\n      ".join(blocks)


def source_note(places: dict) -> str:
    """Credits for the area and landmark names, in the footer."""
    areas = places.get("areas", [])
    credits = []
    if any(a["in_philadelphia"] for a in areas):
        credits.append(f'Neighborhoods: <a href="{NEIGHBORHOODS_SOURCE}">Philadelphia '
                       f'Neighborhoods</a> by Abaca Labs, via OpenDataPhilly, '
                       f'<a href="{NEIGHBORHOODS_LICENSE}" rel="license">CC BY 4.0</a>.')
    if any(not a["in_philadelphia"] for a in areas):
        credits.append("Towns: U.S. Census Bureau.")
    if places.get("landmarks"):
        credits.append(f'Landmarks: © <a href="{OSM_COPYRIGHT}">OpenStreetMap contributors</a>.')
    return f'<p>{" ".join(credits)}</p>' if credits else ""


def where_answer(route_id: str, vehicle: str, refresh_secs: int) -> str:
    """The answer to "Where is the Route N bus right now?", now that the page itself shows it."""
    return (f"The top of this page shows every Route {route_id} {vehicle} that's reporting its "
            f"position, with its next stop and how old its position is, updated every "
            f"{refresh_secs} seconds while the page is open. Press Show me to see where you are "
            f"on the map. The free BusNeighbor app shows Route {route_id} {plural(vehicle)} on a "
            f"full map, with detours.")


def former_id(route_id: str, name: str, aliases: dict) -> str:
    """The former number a page shows, or "" when there's none or the name already says it
    (D1's name ends "(Route 101)")."""
    former = (aliases.get(route_id) or [""])[0]
    return "" if not former or f"Route {former}" in name else former


def questions(route_id: str, vehicle: str, refresh_secs: int,
              former: str = "") -> list[tuple[str, str]]:
    """The page's questions, each with its answer as HTML."""
    schedule = SCHEDULE_URL.format(route=route_id)
    renamed = [(f"Is Route {route_id} the old Route {former}?",
                html.escape(f"Yes. Route {route_id} used to be Route {former}. BusNeighbor uses "
                            f"the name the agency uses now, {route_id}.", quote=False))
               ] if former else []
    return [
        (f"Where is the Route {route_id} {vehicle} right now?",
         html.escape(where_answer(route_id, vehicle, refresh_secs), quote=False)),
        *renamed,
        (f"Does BusNeighbor show Route {route_id} detours?",
         f"Yes. When Route {route_id} is detoured, BusNeighbor shows where the {vehicle} goes "
         f"instead, on the map and as a card that lists the streets it takes, turn by turn."),
        (f"Where can I find the Route {route_id} schedule?",
         f"BusNeighbor is an independent app and doesn't publish schedules. SEPTA, which runs "
         f"Route {route_id}, posts schedules and fares on its own website: "
         f'<a href="{schedule}" rel="noopener external">Route {route_id} schedule on '
         f"septa.org</a>."),
    ]


def questions_html(faq: list[tuple[str, str]]) -> str:
    return "\n      ".join(f"<details><summary>{html.escape(q)}</summary><p>{a}</p></details>"
                           for q, a in faq)


def plain_text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", fragment)).split())


def description_text(route_id: str, vehicle: str, facts: Facts,
                     refresh_secs: int = MIN_ADVERTISED_REFRESH_SECS, former: str = "") -> str:
    """The meta description: the question a searcher asks, then what the page does. Whole
    sentences only, dropping the least useful to fit: the refresh sentence, then the ends,
    then the former number."""
    question = f"Where's the Route {route_id} {vehicle} right now?"
    extra = f" Each {vehicle}'s next stop, updated every {refresh_secs} seconds."
    between = f" between {facts.ends[0]} and {facts.ends[1]}" if facts.ends and \
        facts.ends[0] != facts.ends[1] else ""
    candidates = []
    for renamed in dict.fromkeys([f" Formerly Route {former}." if former else "", ""]):
        for ends in dict.fromkeys([between, ""]):
            core = (f"{question}{renamed} Track SEPTA Route {route_id} {plural(vehicle)}{ends} "
                    f"on a live map.")
            candidates += [core + extra, core]
    return next((text for text in candidates if len(text) <= MAX_DESCRIPTION), candidates[-1])


def structured_data(route_id: str, url: str, faq: list[tuple[str, str]] = ()) -> str:
    """JSON-LD: where the page sits on the site, the app it's about, and its questions."""
    graph = [
        {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "BusNeighbor", "item": f"{SITE}/"},
                {"@type": "ListItem", "position": 2, "name": "Routes", "item": INDEX_URL},
                {"@type": "ListItem", "position": 3, "name": f"Route {route_id}", "item": url},
            ],
        },
        {
            "@type": "MobileApplication",
            "name": "BusNeighbor",
            "url": f"{SITE}/",
            "applicationCategory": "TravelApplication",
            "operatingSystem": "iOS, Android",
            "isAccessibleForFree": True,
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            "sameAs": list(STORE_URLS),
        },
    ]
    if faq:
        graph.append({
            "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q,
                            "acceptedAnswer": {"@type": "Answer", "text": plain_text(a)}}
                           for q, a in faq],
        })
    document = {"@context": "https://schema.org", "@graph": graph}
    # "</" can't end the script element early once it's escaped.
    return json.dumps(document, indent=2, ensure_ascii=False).replace("</", "<\\/")


def live_data(route_id: str, vehicle: str, src: Sources) -> dict:
    """Everything the live section needs for one route: the heading word and last stop of each
    direction, its stops in trip order and their names, and its line."""
    patterns = src.shapes.get(route_id, [])
    terminals, stop_order = {}, {}
    for pattern in patterns:
        direction = str(pattern.get("dir"))
        stop_ids = pattern.get("stops") or []
        if stop_ids:
            stop_order[direction] = stop_ids
        known = [s for s in stop_ids if s in src.stops]
        if known:
            terminals[direction] = facts_lib.place_name(
                facts_lib.clean_stop_name(src.stops[known[-1]][0]))
    stop_ids = sorted({s for p in patterns for s in p.get("stops") or []})
    return {
        "routes": [route_id],
        "vehicleNoun": vehicle,
        "directions": {route_id: src.directions.get(route_id, {})},
        "terminals": {route_id: terminals},
        "stopOrder": {route_id: stop_order},
        "stopNames": {s: src.stops[s][0] for s in stop_ids if s in src.stops},
        "lines": {route_id: [line for p in patterns for line in _drawn_lines(p)]},
        "scheduleUrls": {route_id: SCHEDULE_URL.format(route=route_id)},
    }


def _drawn_lines(pattern: dict) -> list[str]:
    """A direction's main line, then what its other paths add to it."""
    main = [pattern["primary"]] if pattern.get("primary") else []
    return main + [piece["line"] for piece in pattern.get("extra_pieces", [])]


def live_data_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def preview_image(route_id: str, name: str, src: Sources) -> tuple[str, str]:
    """The link preview's image and alt text: the route's own card if it was drawn."""
    if src.og_cards is None or not (src.og_cards / f"{route_id}.png").is_file():
        return GENERIC_IMAGE, GENERIC_IMAGE_ALT
    named = f", {name}" if name else ""
    return (f"{SITE}/og/route/{route_id}.png",
            f"Route {route_id}'s path, with the words SEPTA Route {route_id}{named}, live on "
            f"BusNeighbor.")


def render_page(template: string.Template, route_id: str, name: str, src: Sources,
                data: dict | None = None, change_note: str = "") -> str:
    vehicle = vehicle_noun(route_id)
    facts = derive_facts(route_id, src)
    places = src.places.get(route_id, {})
    named = f", {name}" if name else ""
    former = former_id(route_id, name, src.aliases)
    was = f" (formerly {former})" if former else ""
    title = f"SEPTA Route {route_id}{was} {vehicle.title()} Tracker: Live Map{named} | BusNeighbor"
    url = f"{SITE}/route/{route_id}"
    faq = questions(route_id, vehicle, src.refresh_secs, former)
    subtitle = name.replace(" to ", " – ") if name else ""
    if former:
        subtitle = f"{subtitle} · formerly Route {former}" if subtitle else f"Formerly Route {former}"
    data = data if data is not None else live_data(route_id, vehicle, src)
    image, image_alt = preview_image(route_id, name, src)
    return template.substitute(
        og_image=image,
        og_image_alt=html.escape(image_alt),
        change_note=f"\n\n    {change_note}" if change_note else "",
        title=html.escape(title),
        description=html.escape(description_text(route_id, vehicle, facts, src.refresh_secs,
                                                 former)),
        url=url,
        go_url=f"{SITE}/go?routes={route_id}",
        route_id=route_id,
        subtitle=f'<p class="route-sub">{html.escape(subtitle)}</p>' if subtitle else "",
        live_heading=f"Route {route_id} {plural(vehicle)} right now",
        map_label=f"Map of Route {route_id}.",
        live_plural=plural(vehicle),
        tracked="",
        share_page=('<button type="button" class="button live-share" data-share="route" hidden>'
                    'Share this route</button>\n        '),
        share_bus=(f'<button type="button" class="button live-share" data-share="bus" hidden>'
                   f'Share this {vehicle}</button>\n        '),
        about=about_text(route_id, vehicle, facts, places),
        details=about_details(route_id, facts, places, src.built),
        questions=questions_html(faq),
        source_note=source_note(places),
        structured_data=structured_data(route_id, url, faq),
        live_data=live_data_json(data).replace("</", "<\\/"),
    )


@dataclass(frozen=True)
class ChangePages:
    """What the schedule changes add to a build."""
    changes: list                  # route_change_pages.Change, oldest first
    today: date
    ended: dict                    # route id -> route_change_pages.Ended, for ended-route pages

    @property
    def shown(self):
        return changes_lib.shown_change(self.changes)


def change_pages_for(meta: dict, changes: list, today: date | None = None) -> ChangePages:
    """The schedule changes as of today (UTC unless given): an ended route gets a page unless
    the route list offers it again."""
    ended = changes_lib.ended_routes(changes, frozenset(offered_routes(meta)))
    return ChangePages(changes, today or datetime.now(timezone.utc).date(), ended)


def build(meta: dict, shapes: dict, names: dict, output_dir: Path, only: list[str] | None,
          places: dict, stops: dict, live_data_dir: Path | None = None,
          refresh_secs: int = MIN_ADVERTISED_REFRESH_SECS,
          aliases: dict | None = None, og_cards: Path | None = None,
          change_pages: ChangePages | None = None) -> tuple[list[str], Sources]:
    offered = offered_routes(meta)
    routes = [r for r in offered if r not in SHUTTLES]
    if only:
        unknown = [r for r in only if r not in routes]
        if unknown:
            raise ValueError(f"not offered: {', '.join(unknown)}")
        routes = [r for r in routes if r in only]
    change_pages = change_pages or change_pages_for(meta, [])
    changes, today = change_pages.changes, change_pages.today
    ended = {} if only else change_pages.ended
    built = frozenset(routes)
    src = Sources(
        shapes=shapes.get("routes", {}),
        stops=stops.get("stops", {}),
        rail_stations=stops.get("rail_stations", []),
        places=places.get("routes", {}),
        offered=offered,
        built=built,
        directions=meta.get("directions", {}),
        refresh_secs=refresh_secs,
        aliases=former_ids(changes_lib.with_renames(aliases or {}, changes)),
        og_cards=og_cards,
    )
    # Shared pieces (header, live section, footer) first, then the per-route values.
    source = build_site.expand_includes(TEMPLATE.read_text(encoding="utf-8"))
    template = string.Template(source)
    output_dir.mkdir(parents=True, exist_ok=True)
    if live_data_dir:
        live_data_dir.mkdir(parents=True, exist_ok=True)
    notes = changes_lib.change_notes(changes, today, built)
    for route_id in routes:
        data = live_data(route_id, vehicle_noun(route_id), src)
        page = render_page(template, route_id, names.get(route_id, ""), src, data,
                           notes.get(route_id, ""))
        (output_dir / f"{route_id}.html").write_text(page, encoding="utf-8")
        if live_data_dir:
            (live_data_dir / f"{route_id}.json").write_text(live_data_json(data) + "\n",
                                                            encoding="utf-8")
    if ended:
        ended_template = changes_lib.load_template(changes_lib.ENDED_TEMPLATE)
        for route_id, entry in ended.items():
            if ROUTE_ID.match(route_id):
                page = changes_lib.render_ended(ended_template, entry, today, names, built,
                                                change_pages.shown, vehicle_noun(route_id))
                (output_dir / f"{route_id}.html").write_text(page, encoding="utf-8")
    return routes, src


def changes_link(change_pages: ChangePages) -> str:
    """The routes list's pointer to /changes.html, while the latest change is recent."""
    shown = change_pages.shown
    if shown is None or not changes_lib.recent(shown, change_pages.today, changes_lib.NOTE_DAYS):
        return ""
    return (f'          <p class="index-changes"><a href="/changes.html">Route changes on '
            f'{changes_lib.long_date(shown.effective)}</a></p>\n')


def write_changes_page(change_pages: ChangePages, names: dict, built: frozenset[str],
                       path: Path) -> bool:
    """/changes.html, when any change changed something."""
    shown = change_pages.shown
    if shown is None:
        return False
    page = changes_lib.render_changes(changes_lib.load_template(changes_lib.CHANGES_TEMPLATE),
                                      shown, names, built, frozenset(change_pages.ended))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    return True


def change_sitemap_entries(change_pages: ChangePages, dates: dict | None,
                           has_changes_page: bool) -> list[tuple[str, str]]:
    """(url, lastmod) for the ended-route pages still in search, and /changes.html while its
    change is recent. A change that hasn't started yet has no date to give."""
    today = change_pages.today

    def day(change, sources) -> str:
        if change.effective > today:
            return ""
        floor = change.effective.isoformat()
        return floor if dates is None else newest_date(sources, dates, floor)

    entries = [(f"{SITE}/route/{route_id}", day(e.change, changes_lib.ENDED_PAGE_SOURCES))
               for route_id, e in change_pages.ended.items()
               if ROUTE_ID.match(route_id)
               and changes_lib.recent(e.change, today, changes_lib.ENDED_SEARCH_DAYS)]
    shown = change_pages.shown
    if has_changes_page and changes_lib.recent(shown, today, changes_lib.NOTE_DAYS):
        entries.append((changes_lib.CHANGES_URL, day(shown, changes_lib.CHANGES_PAGE_SOURCES)))
    return entries


def index_entry(route_id: str, name: str, src: Sources) -> str:
    """One line of the index: the route's number and name, and its main streets."""
    streets = facts_lib.main_streets(src.shapes.get(route_id, []), src.stops)
    along = (f'<span class="index-streets">Along {join_list([html.escape(s) for s in streets])}</span>'
             if streets else "")
    former = former_id(route_id, name, src.aliases)
    was = f' <span class="index-former">(formerly {html.escape(former)})</span>' if former else ""
    return (f'<li><a href="/route/{route_id}"><span class="route-tag">{html.escape(route_id)}</span> '
            f'<span class="index-name">{html.escape(name or f"Route {route_id}")}</span>{was}</a>'
            f'{along}</li>')


def index_structured_data() -> str:
    document = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "BusNeighbor", "item": f"{SITE}/"},
            {"@type": "ListItem", "position": 2, "name": "Routes", "item": INDEX_URL},
        ],
    }
    return json.dumps(document, indent=2).replace("</", "<\\/")


def build_index(routes: list[str], names: dict, src: Sources, path: Path,
                changes: str = "") -> None:
    source = build_site.expand_includes(INDEX_TEMPLATE.read_text(encoding="utf-8"))
    entries = "\n            ".join(index_entry(r, names.get(r, ""), src) for r in routes)
    page = string.Template(build_site.fill_store_tag(source)).substitute(
        url=INDEX_URL, count=len(routes), entries=entries, structured_data=index_structured_data(),
        changes_link=changes)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")


def newest_date(sources, dates: dict, floor: str = "") -> str:
    """The newest of floor and the dates of the sources that have one; "" when none do."""
    return max([floor] + [dates[p] for p in sources if dates.get(p)])


def route_index(routes: list[str], names: dict, aliases: dict,
                ended: dict | None = None) -> list[dict]:
    """route-index.json, for the route finder: each page's id, name, and former ids, then the
    ended routes' pages. A former id with "finder": false (a letter SEPTA now uses for a rail
    line) is left out."""
    entries = aliases.get("routes", {})

    def former(route_id: str) -> list[str]:
        entry = entries.get(route_id)
        return list(entry["former"]) if entry and entry.get("finder", True) else []

    index = [{"id": r, "name": names.get(r, "") or f"Route {r}", "former": former(r)}
             for r in routes]
    index += [{"id": r, "name": names.get(r) or e.entry.get("name") or f"Route {r}", "former": []}
              for r, e in (ended or {}).items() if ROUTE_ID.match(r)]
    return index


def sitemap_xml(fixed: list[str], routes: list[str], lastmod: str,
                dates: dict | None = None, extra: list[tuple[str, str]] = ()) -> str:
    """The fixed pages, then the index and every route page, stamped with the feed's date.

    The feed date, not the build date: the daily deploy would otherwise mark
    every page changed every day. With dates (source path -> YYYY-MM-DD, from
    git), a route page's date is the newer of the feed's and its sources'
    last change, and each fixed page gets its own sources' date. extra adds
    (url, lastmod) pairs: the pages about schedule changes.
    """
    def stamp(day: str) -> str:
        return f"<lastmod>{xml_escape(day)}</lastmod>" if day else ""

    route_day = lastmod if dates is None else newest_date(ROUTE_PAGE_SOURCES, dates, lastmod)
    lines = [f"  <url><loc>{xml_escape(loc)}</loc>"
             f"{'' if dates is None else stamp(newest_date(FIXED_PAGE_SOURCES.get(loc, ()), dates))}"
             f"</url>" for loc in fixed]
    lines += [f"  <url><loc>{xml_escape(loc)}</loc>{stamp(route_day)}</url>"
              for loc in [INDEX_URL] + [f"{SITE}/route/{r}" for r in routes]]
    lines += [f"  <url><loc>{xml_escape(loc)}</loc>{stamp(day)}</url>" for loc, day in extra]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "\n".join(lines) + "\n</urlset>\n")


def fixed_sitemap_entries(static: Path = STATIC_SITEMAP) -> list[str]:
    return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", static.read_text(encoding="utf-8"))


def apply_name_overrides(names: dict, overrides: dict) -> dict:
    """The feed's names, with each override whose feed name still matches applied."""
    named = dict(names)
    for route_id, entry in overrides.get("names", {}).items():
        if names.get(route_id) == entry["feed_name"]:
            named[route_id] = entry["name"]
    return named


def former_ids(aliases: dict) -> dict:
    """route_aliases.json's routes as route id -> former ids."""
    return {route_id: list(entry["former"]) for route_id, entry in aliases.get("routes", {}).items()}


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meta", required=True)
    parser.add_argument("--shapes", required=True)
    parser.add_argument("--names", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--stops", required=True, help="route_stops.json")
    parser.add_argument("--places", default=str(PLACES))
    parser.add_argument("--name-overrides", default=str(NAME_OVERRIDES))
    parser.add_argument("--aliases", default=str(ALIASES),
                        help="route_aliases.json, the numbers renamed routes used to have")
    parser.add_argument("--live-config", default=str(LIVE_CONFIG),
                        help="live-config.json, for the refresh the page text states")
    parser.add_argument("--live-data-dir", help="also write each route's live data here")
    parser.add_argument("--routes", help="comma-separated subset to build")
    parser.add_argument("--index", help="also write the index of route pages here")
    parser.add_argument("--sitemap", help="also write the sitemap here")
    parser.add_argument("--route-index", help="also write the route finder's list here")
    parser.add_argument("--og-cards-dir",
                        help="where tools/build_og_cards.py drew <route>.png; pages use their card "
                             "when it's there")
    parser.add_argument("--content-dates",
                        help="JSON of source path -> YYYY-MM-DD last changed, for the sitemap")
    parser.add_argument("--changes-dir",
                        help="route_changes_<date>.json files, from the dated releases")
    parser.add_argument("--changes-page", help="also write /changes.html here")
    parser.add_argument("--today", type=date.fromisoformat,
                        help="YYYY-MM-DD to build as of; defaults to today in UTC")
    args = parser.parse_args(argv)
    only = [r.strip() for r in args.routes.split(",")] if args.routes else None
    shapes = _load(args.shapes)
    changes = changes_lib.load_changes(Path(args.changes_dir) if args.changes_dir else None)
    # An ended route keeps the name it had, spelled out the same way.
    names = apply_name_overrides({**changes_lib.former_names(changes), **_load(args.names)},
                                 _load(args.name_overrides))
    aliases = changes_lib.with_renames(_load(args.aliases), changes)
    meta = _load(args.meta)
    change_pages = change_pages_for(meta, [] if only else changes, args.today)
    written, src = build(
        meta, shapes, names, Path(args.output_dir), only, _load(args.places),
        _load(args.stops), Path(args.live_data_dir) if args.live_data_dir else None,
        advertised_refresh_secs(Path(args.live_config)), aliases,
        Path(args.og_cards_dir) if args.og_cards_dir else None, change_pages)
    print(f"wrote {len(written)} route pages and {len(change_pages.ended)} ended-route pages")
    has_changes_page = bool(args.changes_page) and write_changes_page(
        change_pages, names, src.built, Path(args.changes_page))
    if has_changes_page:
        print(f"wrote {args.changes_page}")
    if args.index:
        build_index(written, names, src, Path(args.index),
                    changes_link(change_pages) if has_changes_page else "")
        print(f"wrote {args.index}")
    if args.route_index:
        Path(args.route_index).write_text(
            json.dumps(route_index(written, names, aliases, change_pages.ended),
                       ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print(f"wrote {args.route_index}")
    if args.sitemap:
        dates = _load(args.content_dates) if args.content_dates else None
        xml = sitemap_xml(fixed_sitemap_entries(), written, shapes.get("generated", "")[:10], dates,
                          change_sitemap_entries(change_pages, dates, has_changes_page))
        Path(args.sitemap).write_text(xml, encoding="utf-8")
        print(f"wrote {args.sitemap}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
