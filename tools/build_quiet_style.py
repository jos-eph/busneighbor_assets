#!/usr/bin/env python3
"""Writes the quiet web basemaps, light and dark, for the route pages' fixed map.

Option A of the route-page redesign asks for a muted, low-contrast basemap: water, parks, and
roads in quiet tones, labels for major streets and neighborhoods only, and no boundaries, stops,
or points of interest. These styles are written from the constants below, not derived from the
app's styles, so the website ships none of the app's map design. Stdlib only:

    python3 tools/build_quiet_style.py            # writes map_styles/style.quiet-*.json
    python3 tools/build_quiet_style.py --check    # exits 1 if the files are out of date

Layer filters use the OpenMapTiles layer names of the lovmaps file.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "map_styles"

# WCAG 2.2 AA: text needs 4.5:1; the route line and markers, as graphics, need 3:1.
MIN_TEXT_CONTRAST = 4.5
MIN_GRAPHIC_CONTRAST = 3.0

PALETTES = {
    "quiet-light": {
        "background": "#F1F1EE",
        "water": "#D3E2EC",
        "park": "#E3EADB",
        "road_minor": "#E0E0DA",
        "road_major": "#CFCFC8",
        "label": "#62625C",
        # The page's --bus-marker token: the route line and markers drawn over this map.
        "route": "#C2410C",
    },
    "quiet-dark": {
        "background": "#1E2125",
        "water": "#1A2A37",
        "park": "#1F2A22",
        "road_minor": "#2B2F34",
        "road_major": "#3A3F46",
        "label": "#A3A9AF",
        "route": "#F07A3A",
    },
}

LABEL_FONT = ["Atkinson Hyperlegible Next Regular"]
SOURCE = "osm"


def _match(prop, values):
    return ["match", ["get", prop], values, True, False]


def style(name, colors):
    """The MapLibre style (v8) for one palette."""
    halo = colors["background"]
    label_paint = {"text-color": colors["label"], "text-halo-color": halo, "text-halo-width": 1.5}
    return {
        "version": 8,
        "name": name,
        "metadata": {"busneighbor:basemap": name},
        "sources": {SOURCE: {"type": "vector"}},
        "layers": [
            {"id": "background", "type": "background", "paint": {"background-color": colors["background"]}},
            {"id": "water", "type": "fill", "source": SOURCE, "source-layer": "water",
             "paint": {"fill-color": colors["water"]}},
            {"id": "park", "type": "fill", "source": SOURCE, "source-layer": "landcover",
             "filter": _match("class", ["park", "grass", "wood"]),
             "paint": {"fill-color": colors["park"]}},
            {"id": "road-minor", "type": "line", "source": SOURCE, "source-layer": "transportation",
             "filter": _match("class", ["secondary", "tertiary", "minor"]),
             "layout": {"line-cap": "round", "line-join": "round"},
             "paint": {"line-color": colors["road_minor"],
                       "line-width": ["interpolate", ["linear"], ["zoom"], 11, 0.5, 14, 1.2, 16, 2]}},
            {"id": "road-major", "type": "line", "source": SOURCE, "source-layer": "transportation",
             "filter": _match("class", ["motorway", "trunk", "primary"]),
             "layout": {"line-cap": "round", "line-join": "round"},
             "paint": {"line-color": colors["road_major"],
                       "line-width": ["interpolate", ["linear"], ["zoom"], 10, 1, 13, 2, 16, 4]}},
            {"id": "label-neighborhood", "type": "symbol", "source": SOURCE, "source-layer": "place",
             "filter": _match("class", ["suburb", "neighbourhood", "quarter"]),
             "layout": {"text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": 11,
                        "text-transform": "uppercase", "text-letter-spacing": 0.08, "text-padding": 12,
                        "text-max-width": 8},
             "paint": label_paint},
            {"id": "label-road-major", "type": "symbol", "source": SOURCE, "source-layer": "transportation_name",
             "filter": ["all", ["has", "name"], _match("class", ["motorway", "trunk", "primary"])],
             "layout": {"symbol-placement": "line", "text-field": ["get", "name"], "text-font": LABEL_FONT,
                        "text-size": 12, "text-padding": 24},
             "paint": label_paint},
        ],
    }


def _channel(value):
    c = value / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_color):
    rgb = [int(hex_color[i:i + 2], 16) for i in (1, 3, 5)]
    r, g, b = (_channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def contrast_problems(colors):
    """Every color pair below its WCAG minimum, as readable lines; empty when all pass."""
    problems = []
    for key, minimum in (("label", MIN_TEXT_CONTRAST), ("route", MIN_GRAPHIC_CONTRAST)):
        for ground in ("background", "water", "park", "road_major"):
            ratio = contrast(colors[key], colors[ground])
            # Labels sit on a halo of the background, so only the background counts for them.
            if key == "label" and ground != "background":
                continue
            if ratio < minimum:
                problems.append(f"{key} {colors[key]} on {ground} {colors[ground]}: {ratio:.2f} < {minimum}")
    return problems


def render(name):
    return json.dumps(style(name, PALETTES[name]), indent=1, ensure_ascii=False) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if the written files differ")
    args = parser.parse_args(argv)
    stale = []
    for name, colors in PALETTES.items():
        problems = contrast_problems(colors)
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        path = OUT / f"style.{name}.json"
        text = render(name)
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                stale.append(path.name)
        else:
            path.write_text(text, encoding="utf-8")
            print(f"{path.relative_to(HERE.parent)}: {len(text.encode())} bytes")
    if stale:
        print(f"Out of date: {', '.join(stale)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
