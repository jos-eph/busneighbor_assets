#!/usr/bin/env python3
"""Draw the link-preview cards: one 1200 × 630 PNG per route page, and the shared-link card.

A route's card has its badge, "SEPTA Route <id>", its name, its former number when the page
shows one, and its line from septashapes.json, in the homepage's light colors (read from
style.css). The shared-link card (--share) says what a /go link is. Same inputs, same bytes.

Needs Pillow (requirements-site.txt). The deploy runs this before the route pages and goes on
without cards if it fails: a page whose card is missing keeps the generic image.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # the colors and their checks need no Pillow; drawing does
    Image = ImageDraw = ImageFont = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_route_pages  # noqa: E402

WIDTH, HEIGHT = 1200, 630
SCALE = 2  # drawn at twice the size, then reduced, for smooth edges
MARGIN = 64
LEFT_WIDTH = 540
MAP_BOX = (636, 65, 1136, 565)  # left, top, right, bottom: 500 × 500
MAP_PADDING = 24
LINE_WIDTH = 10
END_DOT_RADIUS = 13
END_DOT_RING = 5
BADGE_HEIGHT = 112
BADGE_PADDING = 28
BADGE_RADIUS = 18
ICON_SIZE = 72
ICON_CORNER = 0.22  # corner radius as a share of the icon's side
NAME_MAX_LINES = 2
PALETTE_COLORS = 96  # the cards use few colors; quantizing keeps each file small

FONT = ROOT / "fonts" / "AtkinsonHyperlegibleNext-Regular.otf"
ICON = ROOT / "images" / "icon-192.png"
STYLE = ROOT / "style.css"


def css_color(name: str, css: str) -> str:
    """The first (light-scheme) value of a CSS custom property, e.g. --hero."""
    match = re.search(rf"--{re.escape(name)}:\s*(#[0-9a-fA-F]{{6}})\b", css)
    if not match:
        raise ValueError(f"style.css has no --{name}")
    return match.group(1).lower()


def colors(css: str | None = None) -> dict[str, str]:
    css = css if css is not None else STYLE.read_text(encoding="utf-8")
    return {
        "background": css_color("hero", css),
        "text": css_color("text", css),
        "muted": css_color("muted", css),
        "accent_text": css_color("accent", css),
        "accent": css_color("route", css),
        "on_accent": "#ffffff",
    }


def luminance(hex_color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def decode_polyline(text: str, precision: int = 5) -> list[tuple[float, float]]:
    """Google encoded polyline → [(lat, lon), …]."""
    points, index, lat, lon = [], 0, 0, 0
    factor = 10 ** precision
    while index < len(text):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                byte = ord(text[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        points.append((lat / factor, lon / factor))
    return points


def fit(lines: list[list[tuple[float, float]]], box: tuple[int, int, int, int],
        padding: int) -> list[list[tuple[float, float]]]:
    """Lines of (lat, lon) as pixel points in box, one scale for both axes, centered."""
    points = [p for line in lines for p in line]
    if not points:
        return []
    mid_lat = (min(p[0] for p in points) + max(p[0] for p in points)) / 2
    squash = math.cos(math.radians(mid_lat))
    xs = [p[1] * squash for p in points]
    ys = [p[0] for p in points]
    left, top, right, bottom = box
    width, height = right - left - 2 * padding, bottom - top - 2 * padding
    span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
    scale = min(width / span_x if span_x else math.inf, height / span_y if span_y else math.inf)
    if scale == math.inf:
        scale = 0
    cx, cy = (left + right) / 2, (top + bottom) / 2
    mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    return [[(cx + (lon * squash - mx) * scale, cy - (lat - my) * scale) for lat, lon in line]
            for line in lines]


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), size * SCALE)


def wrap(draw: ImageDraw.ImageDraw, text: str, face, width: float, max_lines: int) -> list[str]:
    """Whole words in at most max_lines lines; a cut last line ends with "…"."""
    lines: list[str] = []
    words = text.split()
    while words and len(lines) < max_lines:
        line = words.pop(0)
        while words and draw.textlength(f"{line} {words[0]}", font=face) <= width:
            line = f"{line} {words.pop(0)}"
        lines.append(line)
    if words:
        last = lines[-1].split()
        while len(last) > 1 and draw.textlength(" ".join(last) + "…", font=face) > width:
            last.pop()
        lines[-1] = " ".join(last) + "…"
    return lines


def s(value: float) -> float:
    return value * SCALE


def app_icon(size: int) -> Image.Image:
    """The app icon at size (card pixels), with its corners rounded like a home-screen icon."""
    side = int(s(size))
    icon = Image.open(ICON).convert("RGBA").resize((side, side), Image.LANCZOS)
    mask = Image.new("L", (side, side), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), radius=side * ICON_CORNER,
                                           fill=255)
    icon.putalpha(mask)
    return icon


def footer(card: Image.Image, draw: ImageDraw.ImageDraw, palette: dict, text: str) -> None:
    icon = app_icon(ICON_SIZE)
    top = HEIGHT - MARGIN - ICON_SIZE
    card.paste(icon, (int(s(MARGIN)), int(s(top))), icon)
    face = font(32)
    draw.text((s(MARGIN + ICON_SIZE + 20), s(top + ICON_SIZE / 2)), text, font=face,
              fill=palette["text"], anchor="lm")


def finish(card: Image.Image, path: Path) -> None:
    small = card.resize((WIDTH, HEIGHT), Image.LANCZOS).convert("RGB")
    small = small.quantize(colors=PALETTE_COLORS, method=Image.Quantize.MEDIANCUT,
                           dither=Image.Dither.NONE)
    path.parent.mkdir(parents=True, exist_ok=True)
    small.save(path, format="PNG", optimize=True)


def route_card(route_id: str, name: str, former: str, lines: list[str], path: Path,
               palette: dict) -> None:
    card = Image.new("RGB", (int(s(WIDTH)), int(s(HEIGHT))), palette["background"])
    draw = ImageDraw.Draw(card)

    badge_face = font(76)
    badge_width = max(draw.textlength(route_id, font=badge_face) / SCALE + 2 * BADGE_PADDING,
                      BADGE_HEIGHT * 1.25)
    draw.rounded_rectangle((s(MARGIN), s(MARGIN), s(MARGIN + badge_width), s(MARGIN + BADGE_HEIGHT)),
                           radius=s(BADGE_RADIUS), fill=palette["accent"])
    draw.text((s(MARGIN + badge_width / 2), s(MARGIN + BADGE_HEIGHT / 2)), route_id,
              font=badge_face, fill=palette["on_accent"], anchor="mm")

    y = MARGIN + BADGE_HEIGHT + 36
    draw.text((s(MARGIN), s(y)), f"SEPTA Route {route_id}", font=font(56), fill=palette["text"],
              anchor="lt")
    y += 56 + 22
    name_face = font(38)
    for line in wrap(draw, name, name_face, s(LEFT_WIDTH), NAME_MAX_LINES) if name else []:
        draw.text((s(MARGIN), s(y)), line, font=name_face, fill=palette["muted"], anchor="lt")
        y += 50
    if former:
        y += 8
        draw.text((s(MARGIN), s(y)), f"formerly Route {former}", font=font(34),
                  fill=palette["accent_text"], anchor="lt")

    paths = fit([decode_polyline(p) for p in lines if p], MAP_BOX, MAP_PADDING)
    for points in paths:
        scaled = [(s(x), s(y)) for x, y in points]
        if len(scaled) > 1:
            draw.line(scaled, fill=palette["accent"], width=int(s(LINE_WIDTH)), joint="curve")
        for x, y in (scaled[0], scaled[-1]):
            r = s(LINE_WIDTH / 2)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=palette["accent"])
    if paths:
        for x, y in (paths[0][0], paths[0][-1]):
            outer, inner = s(END_DOT_RADIUS), s(END_DOT_RADIUS - END_DOT_RING)
            draw.ellipse((s(x) - outer, s(y) - outer, s(x) + outer, s(y) + outer), fill=palette["accent"])
            draw.ellipse((s(x) - inner, s(y) - inner, s(x) + inner, s(y) + inner), fill=palette["on_accent"])

    footer(card, draw, palette, "Live map · bus.dydx.org")
    finish(card, path)


def share_card(path: Path, palette: dict) -> None:
    card = Image.new("RGB", (int(s(WIDTH)), int(s(HEIGHT))), palette["background"])
    draw = ImageDraw.Draw(card)
    icon_size = 160
    icon = app_icon(icon_size)
    card.paste(icon, (int(s(MARGIN)), int(s(MARGIN))), icon)
    y = MARGIN + icon_size + 48
    for line in wrap(draw, "Live SEPTA buses, shared with you", font(64), s(WIDTH - 2 * MARGIN), 2):
        draw.text((s(MARGIN), s(y)), line, font=font(64), fill=palette["text"], anchor="lt")
        y += 80
    draw.text((s(MARGIN), s(y + 8)), "Open the link to see them on a live map.", font=font(40),
              fill=palette["muted"], anchor="lt")
    draw.line((s(MARGIN), s(HEIGHT - MARGIN), s(WIDTH - MARGIN), s(HEIGHT - MARGIN)),
              fill=palette["accent"], width=int(s(LINE_WIDTH)))
    draw.text((s(WIDTH - MARGIN), s(HEIGHT - MARGIN - 24)), "bus.dydx.org", font=font(34),
              fill=palette["text"], anchor="rb")
    finish(card, path)


def build(meta: dict, shapes: dict, names: dict, aliases: dict, output_dir: Path,
          only: list[str] | None = None) -> list[str]:
    palette = colors()
    routes = [r for r in build_route_pages.offered_routes(meta) if r not in build_route_pages.SHUTTLES]
    if only:
        routes = [r for r in routes if r in only]
    former_ids = build_route_pages.former_ids(aliases)
    by_route = shapes.get("routes", {})
    for route_id in routes:
        name = names.get(route_id, "")
        former = build_route_pages.former_id(route_id, name, former_ids)
        lines = [p["primary"] for p in by_route.get(route_id, []) if p.get("primary")]
        route_card(route_id, name, former, lines, output_dir / f"{route_id}.png", palette)
    return routes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--meta")
    parser.add_argument("--shapes")
    parser.add_argument("--names")
    parser.add_argument("--name-overrides", default=str(build_route_pages.NAME_OVERRIDES))
    parser.add_argument("--aliases", default=str(build_route_pages.ALIASES))
    parser.add_argument("--output-dir", help="one <route>.png per route page here")
    parser.add_argument("--routes", help="comma-separated subset")
    parser.add_argument("--share", help="also draw the shared-link card here")
    args = parser.parse_args(argv)
    if args.output_dir:
        if not (args.meta and args.shapes and args.names):
            parser.error("--output-dir needs --meta, --shapes, and --names")
        load = build_route_pages._load
        names = build_route_pages.apply_name_overrides(load(args.names), load(args.name_overrides))
        only = [r.strip() for r in args.routes.split(",")] if args.routes else None
        written = build(load(args.meta), load(args.shapes), names, load(args.aliases),
                        Path(args.output_dir), only)
        print(f"drew {len(written)} route cards")
    if args.share:
        share_card(Path(args.share), colors())
        print(f"drew {args.share}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
