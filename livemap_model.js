// The live map's pure parts: label abbreviation, layer split, route-line geometry, the vehicle
// marker drawing, and the map's accessible name. No OpenLayers import, so Node can test it.
// Constants ported from the app name their Dart source.

/** The quiet web basemaps, automatic from the device's light or dark setting. */
export const BASEMAPS = Object.freeze({ light: 'quiet-light', dark: 'quiet-dark' });
export const basemapFor = (isDark) => (isDark ? BASEMAPS.dark : BASEMAPS.light);

// vector_tile_renderer TextAbbreviator._wordReplacements: only a label's last word is replaced.
export const ABBREVIATIONS = Object.freeze({
  Alley: 'Aly', Anex: 'Anx', Arcade: 'Arc', Avenue: 'Ave', Bayou: 'Byu', Bluff: 'Blf', Bluffs: 'Blfs',
  Boulevard: 'Blvd', Branch: 'Br', Brook: 'Brk', Brooks: 'Brks', Bypass: 'Byp', Camp: 'Cp',
  Canyon: 'Cyn', Causeway: 'Cswy', Center: 'Ctr', Centre: 'Ctr', Circle: 'Cir', Court: 'Ct',
  Creek: 'Crk', Crescent: 'Cres', Crossing: 'Xing', Dale: 'Dl', Divide: 'Dv', Drive: 'Dr',
  Estate: 'Est', Estates: 'Ests', Expressway: 'Expy', Fort: 'Ft', Freeway: 'Fwy', Heights: 'Hts',
  Highway: 'Hwy', Island: 'Is', Junction: 'Jct', Lake: 'Lk', Lane: 'Ln', Mountain: 'Mtn',
  Parkway: 'Pkwy', Place: 'Pl', Point: 'Pt', Street: 'St', Square: 'Sq', Station: 'Stn', Road: 'Rd',
  View: 'Vw', Way: 'Wy',
});

export function abbreviate(text) {
  if (typeof text !== 'string') return text;
  const parts = text.split(/\s+/);
  const last = parts.pop();
  parts.push(Object.hasOwn(ABBREVIATIONS, last) ? ABBREVIATIONS[last] : last);
  return parts.join(' ');
}

/** Splits a style's layers the way the app stacks them: shapes below the route lines, names above. */
export function splitStyleLayers(style) {
  const baseIds = [];
  const nameIds = [];
  for (const layer of style.layers) {
    if (layer.type === 'background') continue;
    (layer.type === 'symbol' ? nameIds : baseIds).push(layer.id);
  }
  return { baseIds, nameIds };
}

// build_route_pages.POLYLINE_PRECISION: septashapes.json polylines use 5 decimal places.
export const POLYLINE_PRECISION = 5;

/** Decodes an encoded polyline into [lon, lat] pairs (the order map code uses). */
export function decodePolyline(text, precision = POLYLINE_PRECISION) {
  const factor = 10 ** precision;
  const out = [];
  let index = 0;
  let lat = 0;
  let lon = 0;
  const next = () => {
    let result = 0;
    let shift = 0;
    let byte;
    do {
      if (index >= text.length) throw new Error('Truncated polyline');
      byte = text.charCodeAt(index++) - 63;
      result |= (byte & 0x1f) << shift;
      shift += 5;
    } while (byte >= 0x20);
    return result & 1 ? ~(result >> 1) : result >> 1;
  };
  while (index < text.length) {
    lat += next();
    lon += next();
    out.push([lon / factor, lat / factor]);
  }
  return out;
}

/** [minLon, minLat, maxLon, maxLat] around every line, padded by marginDeg; null when empty. */
export function routesExtent(lines, marginDeg) {
  let minLon = Infinity;
  let minLat = Infinity;
  let maxLon = -Infinity;
  let maxLat = -Infinity;
  for (const line of lines) {
    for (const [lon, lat] of line) {
      if (lon < minLon) minLon = lon;
      if (lon > maxLon) maxLon = lon;
      if (lat < minLat) minLat = lat;
      if (lat > maxLat) maxLat = lat;
    }
  }
  if (minLon === Infinity) return null;
  return [minLon - marginDeg, minLat - marginDeg, maxLon + marginDeg, maxLat + marginDeg];
}

// Route line: one width at every zoom (the map doesn't zoom), with a thin edge in the map's
// background so it stays distinct where it crosses a road.
export const ROUTE_LINE_WIDTH_PX = 3.5;
export const ROUTE_LINE_CASING_PX = 1;

// ---------------------------------------------------------------------------------------------
// The vehicle marker: a filled circle with a white edge and a white triangle for its direction.
// Sizes are CSS px.

export const MARKER = Object.freeze({
  diameter: 14,
  edge: 2,
  // The shared bus on a tracking link: larger, in its own color.
  trackedDiameter: 20,
  trackedEdge: 3,
  // The triangle's half-width and height, as fractions of the circle's radius.
  triangleHalfWidth: 0.5,
  triangleHeight: 0.85,
  staleDash: '2 2',
  // Route numbers beside markers when a page shows several routes.
  labelGap: 3,
  labelFontPx: 12,
  labelHaloPx: 3,
  // A vehicle picked in the list: the tracked size, ringed in the text color with a gap.
  selectedDiameter: 20,
  selectedEdge: 3,
  ringGap: 2,
  ringWidth: 2.5,
});

// The visitor's own position after Show me: a dot in the text color, a soft halo, and "You".
export const YOU_MARKER = Object.freeze({
  diameter: 12,
  edge: 2.5,
  haloDiameter: 30,
  haloOpacity: 0.18,
  label: 'You',
});

// Show me puts the visitor on the map only within this distance of the route's lines' box;
// farther away the map stays on the route and the page says how far it is. 3 miles.
export const YOU_MAX_DISTANCE_M = 4_828;
export const METERS_PER_MILE = 1_609.344;
const EARTH_RADIUS_M = 6_371_008.8;

// Compass words point the triangle their own way. Other words (Inbound, Loop) point down for
// the route's first direction and up for its second, matching the groups' order in the list.
const POINTING_BY_WORD = Object.freeze({ Northbound: 'up', Southbound: 'down', Eastbound: 'right', Westbound: 'left' });
const POINTING_BY_INDEX = Object.freeze(['down', 'up']);
const ROTATION = Object.freeze({ down: 0, left: 90, up: 180, right: 270 });

/** Which way a marker's triangle points: 'up', 'down', 'left', 'right', or null for none. */
export function markerPointing(heading, directionIndex) {
  if (heading && Object.hasOwn(POINTING_BY_WORD, heading)) return POINTING_BY_WORD[heading];
  return POINTING_BY_INDEX[directionIndex] ?? null;
}

const round = (n) => Math.round(n * 100) / 100;
const escapeXml = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

const isLarge = (pin) => Boolean(pin.tracked || pin.selected);

/** The marker's half-size, for centering it on the vehicle. */
export function markerHalf(pin) {
  const large = isLarge(pin);
  const half = (large ? MARKER.trackedDiameter : MARKER.diameter) / 2 + (large ? MARKER.trackedEdge : MARKER.edge);
  return pin.selected ? half + MARKER.ringGap + MARKER.ringWidth : half;
}

/**
 * A marker as inline SVG, centered on (0, 0).
 * @param {{pointing: string|null, stale: boolean, tracked?: boolean, label?: string|null}} pin
 * @param {{fill: string, tracked: string, edge: string, background: string, text: string}} colors CSS colors
 */
export function markerSvg(pin, colors) {
  const large = isLarge(pin);
  const r = (large ? MARKER.trackedDiameter : MARKER.diameter) / 2;
  const edge = large ? MARKER.trackedEdge : MARKER.edge;
  const fill = pin.tracked ? colors.tracked : colors.fill;
  const half = markerHalf(pin);
  // Picked in the list: a ring in the text color, clear of the marker's own edge.
  const ring = pin.selected
    ? [`<circle r="${round(r + edge + MARKER.ringGap + MARKER.ringWidth / 2)}" fill="none" stroke="${colors.text}" stroke-width="${MARKER.ringWidth}"/>`]
    : [];
  const parts = pin.stale
    // Stale: hollow, with a dashed edge in the marker color.
    ? [`<circle r="${r}" fill="${colors.background}" stroke="${fill}" stroke-width="${edge}" stroke-dasharray="${MARKER.staleDash}"/>`]
    : [`<circle r="${r}" fill="${fill}" stroke="${colors.edge}" stroke-width="${edge}"/>`];
  if (pin.pointing) {
    const w = round(r * MARKER.triangleHalfWidth);
    const hgt = r * MARKER.triangleHeight;
    const top = round(-hgt / 2);
    const tip = round(hgt / 2);
    const ink = pin.stale ? fill : colors.edge;
    parts.push(`<polygon points="${-w},${top} ${w},${top} 0,${tip}" fill="${ink}" transform="rotate(${ROTATION[pin.pointing]})"/>`);
  }
  let width = 2 * half;
  let label = '';
  if (pin.label) {
    const x = half + MARKER.labelGap;
    label = `<text x="${x}" y="0" dominant-baseline="central" font-family="system-ui, sans-serif" font-size="${MARKER.labelFontPx}" font-weight="700" fill="${colors.text}" stroke="${colors.background}" stroke-width="${MARKER.labelHaloPx}" paint-order="stroke" stroke-linejoin="round">${escapeXml(pin.label)}</text>`;
    // Room for up to six characters; the SVG doesn't clip (overflow visible).
    width += MARKER.labelGap + 6 * MARKER.labelFontPx * 0.6;
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${round(width)}" height="${round(2 * half)}" viewBox="${round(-half)} ${round(-half)} ${round(width)} ${round(2 * half)}" overflow="visible" aria-hidden="true" focusable="false">${ring.join('')}${parts.join('')}${label}</svg>`;
}

/** The visitor's marker as inline SVG, centered on (0, 0), with "You" to its right. */
export function youMarkerSvg(colors) {
  const half = YOU_MARKER.haloDiameter / 2;
  const r = YOU_MARKER.diameter / 2;
  const x = r + YOU_MARKER.edge + MARKER.labelGap;
  const width = half + x + 4 * MARKER.labelFontPx * 0.6;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${round(width)}" height="${2 * half}" viewBox="${-half} ${-half} ${round(width)} ${2 * half}" overflow="visible" aria-hidden="true" focusable="false">`
    + `<circle r="${half}" fill="${colors.text}" fill-opacity="${YOU_MARKER.haloOpacity}"/>`
    + `<circle r="${r}" fill="${colors.text}" stroke="${colors.edge}" stroke-width="${YOU_MARKER.edge}"/>`
    + `<text x="${x}" y="0" dominant-baseline="central" font-family="system-ui, sans-serif" font-size="${MARKER.labelFontPx}" font-weight="700" fill="${colors.text}" stroke="${colors.background}" stroke-width="${MARKER.labelHaloPx}" paint-order="stroke" stroke-linejoin="round">${YOU_MARKER.label}</text></svg>`;
}

/**
 * The offset that puts a marker's dot on its position. Overlays are centered on their element,
 * and a label widens the SVG to the right of a dot that's `height / 2` from its left edge, so the
 * element moves right by the difference.
 */
export const markerOffset = (width, height) => [width / 2 - height / 2, 0];

/** Meters from [lon, lat] to the nearest point of [minLon, minLat, maxLon, maxLat]; 0 inside. */
export function distanceToExtentM([lon, lat], [minLon, minLat, maxLon, maxLat]) {
  const nearLon = Math.min(Math.max(lon, minLon), maxLon);
  const nearLat = Math.min(Math.max(lat, minLat), maxLat);
  const toRad = Math.PI / 180;
  // Equirectangular: well under 1% off at city distances.
  const dx = (lon - nearLon) * toRad * Math.cos(((lat + nearLat) / 2) * toRad);
  const dy = (lat - nearLat) * toRad;
  return Math.hypot(dx, dy) * EARTH_RADIUS_M;
}

/** The extent grown to hold [lon, lat]. */
export const extendExtent = ([minLon, minLat, maxLon, maxLat], [lon, lat]) => [
  Math.min(minLon, lon), Math.min(minLat, lat), Math.max(maxLon, lon), Math.max(maxLat, lat),
];

/** "0.4 miles", "5 miles": tenths under 10 miles. */
export function milesText(meters) {
  const miles = meters / METERS_PER_MILE;
  const shown = miles < 10 ? Math.round(miles * 10) / 10 : Math.round(miles);
  return `${shown} ${shown === 1 ? 'mile' : 'miles'}`;
}

/**
 * The map's accessible name, regenerated on each update.
 * @param {{selected?: string|null, you?: boolean}} [extra] the highlighted vehicle's number, and
 *   whether the visitor is on the map
 */
export function mapLabel(routeIds, count, noun = 'bus', { selected = null, you = false } = {}) {
  const routes = routeIds.length === 1 ? `Route ${routeIds[0]}` : `Routes ${routeIds.join(', ')}`;
  const plural = noun === 'bus' ? 'buses' : `${noun}s`;
  const vehicles = count === 1 ? `1 ${noun}` : `${count} ${plural}`;
  const extras = [selected && `${noun} ${selected} highlighted`, you && 'your location'].filter(Boolean);
  const also = extras.length ? `, with ${extras.join(' and ')}` : '';
  return `Map of ${routes} showing ${vehicles}${also}. The list below has the same information.`;
}
