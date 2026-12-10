// The live map: a fixed picture of the page's routes and vehicles on a quiet basemap, drawn by
// OpenLayers from the lovmaps vector file. No pan or zoom: it fits the routes, and the page
// scrolls over it. It has no timer of its own: markers move when the list updates.
import {
  abbreviate, splitStyleLayers, decodePolyline, routesExtent, basemapFor, ROUTE_LINE_WIDTH_PX,
  ROUTE_LINE_CASING_PX, markerPointing, markerSvg, mapLabel, youMarkerSvg, distanceToExtentM, extendExtent,
  YOU_MAX_DISTANCE_M,
} from './livemap_model.js';

const BUNDLE_URL = '/vendor/openlayers/olmap.mjs';
const STYLESHEETS = ['/vendor/openlayers/ol.css', '/map_fonts.css'];
const STYLE_URL = (name) => `/map_styles/style.${name}.json`;
const TILES_PATH = '/tiles/philly.pmtiles';
const FONT_FAMILY = '"Atkinson Hyperlegible Next"';
// The weight the quiet styles' text-font uses.
const FONT_WEIGHTS = [400];

// Privacy settings that must never change. updateSource: false keeps our own PMTiles source
// instead of one built from the style. webfonts: false stops ol-mapbox-style from loading fonts
// from a public CDN; the fonts are self-hosted and declared in map_fonts.css.
const STYLE_OPTIONS = Object.freeze({ updateSource: false, webfonts: false });

// The map file stops at zoom 13 (about 0.9 m detail); a short route is overzoomed past it.
const MAX_ZOOM = 16;
const FIT_PADDING_PX = 24;
const DARK_QUERY = '(prefers-color-scheme: dark)';
// Stacking: the shared bus above other vehicles, the highlighted one above both, the visitor on top.
const Z_INDEX = Object.freeze({ vehicle: 1, tracked: 2, selected: 3, you: 4 });
// The page's design tokens (route.css) that the map draws with, so the two never disagree.
const TOKENS = Object.freeze({
  fill: '--bus-marker', tracked: '--tracked', edge: '--marker-edge', background: '--map-bg', text: '--text',
});

let bundlePromise = null;
const loadBundle = () => (bundlePromise ??= import(BUNDLE_URL));

function addStylesheets(doc) {
  for (const href of STYLESHEETS) {
    if (doc.querySelector(`link[data-livemap="${href}"]`)) continue;
    const link = doc.createElement('link');
    link.rel = 'stylesheet';
    link.href = href;
    link.dataset.livemap = href;
    doc.head.append(link);
  }
}

// Labels are measured when first drawn, so the fonts must be ready before the map exists.
const loadFonts = (doc) => Promise.all(FONT_WEIGHTS.map((w) => doc.fonts.load(`${w} 16px ${FONT_FAMILY}`)));

async function fetchStyle(name) {
  const response = await fetch(STYLE_URL(name), { credentials: 'omit' });
  if (!response.ok) throw new Error(`Map style: HTTP ${response.status}`);
  return response.json();
}

function readColors(element) {
  const computed = element.ownerDocument.defaultView.getComputedStyle(element);
  return Object.fromEntries(Object.entries(TOKENS).map(([key, token]) => [key, computed.getPropertyValue(token).trim()]));
}

/**
 * Shapes below the route lines, names above them. Both tile layers read the same source, so each
 * map piece is downloaded and decoded once.
 */
async function buildLayers(ol, style, source) {
  const { baseIds, nameIds } = splitStyleLayers(style);
  const base = new ol.VectorTileLayer({ source, renderMode: 'hybrid' });
  const names = new ol.VectorTileLayer({ source, renderMode: 'hybrid', declutter: true });
  await ol.applyStyle(base, style, baseIds, STYLE_OPTIONS);
  await ol.applyStyle(names, style, nameIds, STYLE_OPTIONS);
  ol.applyBackground(base, style);
  // Street names are shortened as the app does ("Walnut St"), once per feature: the renderer
  // reuses each feature's properties object across draws.
  const styleNames = names.getStyleFunction();
  const done = new WeakSet();
  names.setStyle((feature, resolution) => {
    const props = feature.getProperties();
    if (!done.has(props)) {
      if (typeof props.name === 'string') props.name = abbreviate(props.name);
      done.add(props);
    }
    return styleNames(feature, resolution);
  });
  return { base, names };
}

function routeLineStyle(ol, colors) {
  return [
    new ol.Style({ stroke: new ol.Stroke({ color: colors.background, width: ROUTE_LINE_WIDTH_PX + 2 * ROUTE_LINE_CASING_PX, lineCap: 'round', lineJoin: 'round' }) }),
    new ol.Style({ stroke: new ol.Stroke({ color: colors.fill, width: ROUTE_LINE_WIDTH_PX, lineCap: 'round', lineJoin: 'round' }) }),
  ];
}

/**
 * Mounts the map into `container` and follows the live list.
 * @param {HTMLElement} container an empty, sized element
 * @param {object} options
 * @param {{onUpdate: Function}} options.liveList the controller mountLiveList returned
 * @param {string[]} options.routes route ids, in page order
 * @param {Object<string, string[]>} options.lines route id → encoded polylines
 * @param {string} [options.vehicleNoun]
 * @param {() => void} [options.onFail] called once if the map's tiles can't be loaded
 * @returns {Promise<{show: () => void, destroy: () => void}>}
 */
export async function mountLiveMap(container, { liveList, routes, lines, vehicleNoun = 'bus', onFail = () => {} }) {
  const doc = container.ownerDocument;
  const view = doc.defaultView;
  const darkQuery = view.matchMedia(DARK_QUERY);
  addStylesheets(doc);
  let basemap = basemapFor(darkQuery.matches);
  const [ol, style] = await Promise.all([loadBundle(), fetchStyle(basemap), loadFonts(doc)]);

  const routeLines = routes.flatMap((routeId) => (lines[routeId] ?? []).map((encoded) => ({ routeId, coords: decodePolyline(encoded) })));
  const lonLatExtent = routesExtent(routeLines.map((l) => l.coords), 0);
  if (!lonLatExtent) throw new Error('No route lines to show');
  let fitLonLat = lonLatExtent;

  const source = new ol.PMTilesVectorSource({ url: new URL(TILES_PATH, doc.baseURI).href });
  // A map that can't load its first tiles is removed; the list below has the same information.
  let tileLoaded = false;
  let failed = false;
  source.on('tileloadend', () => { tileLoaded = true; });
  source.on('tileloaderror', () => {
    if (tileLoaded || failed) return;
    failed = true;
    onFail();
  });
  const routeSource = new ol.VectorSource({
    features: routeLines.map(({ routeId, coords }) => new ol.Feature({
      routeId, geometry: new ol.LineString(coords.map((c) => ol.fromLonLat(c))),
    })),
  });
  const initial = ol.transformExtent(lonLatExtent, 'EPSG:4326', 'EPSG:3857');
  const center = [(initial[0] + initial[2]) / 2, (initial[1] + initial[3]) / 2];
  const mapView = new ol.View({ center, zoom: 11, maxZoom: MAX_ZOOM });
  let colors = readColors(container);
  const routeLayer = new ol.VectorLayer({ source: routeSource, style: routeLineStyle(ol, colors) });
  const layers = await buildLayers(ol, style, source);

  const map = new ol.Map({
    target: container,
    view: mapView,
    layers: [layers.base, routeLayer, layers.names],
    // A picture, not a widget: no controls, no gestures, nothing focusable. Attribution is plain
    // text beside the map (and linked in the footer).
    controls: [],
    interactions: [],
  });
  const fit = () => {
    map.updateSize();
    mapView.fit(ol.transformExtent(fitLonLat, 'EPSG:4326', 'EPSG:3857'), { padding: Array(4).fill(FIT_PADDING_PX), duration: 0 });
  };
  fit();
  const resizeObserver = new view.ResizeObserver(() => fit());
  resizeObserver.observe(container);

  // Markers: one Overlay per vehicle, kept across updates and moved in place.
  const overlays = new Map();
  const showLabels = routes.length > 1;
  let lastSnapshot = null;
  let you = null; // [lon, lat] while Show me is on and the visitor is near the route
  let youOverlay = null;
  function drawMarkers(snapshot) {
    lastSnapshot = snapshot;
    const seen = new Set();
    let selectedLabel = null;
    for (const pin of snapshot.pins) {
      const id = `${pin.routeId}/${pin.id}`;
      seen.add(id);
      const selected = snapshot.selected === id;
      if (selected) selectedLabel = pin.label;
      const svg = markerSvg({
        pointing: markerPointing(pin.heading, pin.directionIndex),
        stale: pin.stale,
        tracked: pin.tracked,
        selected,
        label: showLabels ? pin.routeId : null,
      }, colors);
      let overlay = overlays.get(id);
      if (!overlay) {
        const element = doc.createElement('div');
        element.className = 'live-marker';
        overlay = new ol.Overlay({ element, positioning: 'center-center', stopEvent: false });
        map.addOverlay(overlay);
        overlays.set(id, overlay);
      }
      const element = overlay.getElement();
      if (element.dataset.svg !== svg) {
        element.innerHTML = svg;
        element.dataset.svg = svg;
        const z = selected ? Z_INDEX.selected : pin.tracked ? Z_INDEX.tracked : Z_INDEX.vehicle;
        element.parentElement?.style.setProperty('z-index', String(z));
      }
      placeOverlay(overlay, [pin.lon, pin.lat]);
    }
    for (const [id, overlay] of overlays) {
      if (seen.has(id)) continue;
      map.removeOverlay(overlay);
      overlays.delete(id);
    }
    container.setAttribute('aria-label', mapLabel(routes, snapshot.pins.length, vehicleNoun, { selected: selectedLabel, you: Boolean(you) }));
  }

  // A label widens the SVG to the right; keep the dot itself on the position.
  function placeOverlay(overlay, lonLat) {
    const svgNode = overlay.getElement().firstElementChild;
    const half = Number(svgNode.getAttribute('height')) / 2;
    overlay.setOffset([half - Number(svgNode.getAttribute('width')) / 2, 0]);
    overlay.setPosition(ol.fromLonLat(lonLat));
  }

  function drawYou() {
    if (!you) {
      if (youOverlay) map.removeOverlay(youOverlay);
      youOverlay = null;
      return;
    }
    if (!youOverlay) {
      const element = doc.createElement('div');
      element.className = 'live-marker live-you';
      youOverlay = new ol.Overlay({ element, positioning: 'center-center', stopEvent: false });
      map.addOverlay(youOverlay);
      element.parentElement?.style.setProperty('z-index', String(Z_INDEX.you));
    }
    youOverlay.getElement().innerHTML = youMarkerSvg(colors);
    placeOverlay(youOverlay, you);
  }

  function relabel() {
    if (lastSnapshot) drawMarkers(lastSnapshot);
    else container.setAttribute('aria-label', mapLabel(routes, 0, vehicleNoun, { you: Boolean(you) }));
  }

  const unsubscribe = liveList.onUpdate(drawMarkers);
  if (!lastSnapshot) relabel();

  // Light or dark follows the device, live.
  async function onSchemeChange() {
    const next = basemapFor(darkQuery.matches);
    if (next === basemap) return;
    const nextLayers = await buildLayers(ol, await fetchStyle(next), source);
    basemap = next;
    colors = readColors(container);
    map.getLayers().setAt(0, nextLayers.base);
    map.getLayers().setAt(2, nextLayers.names);
    routeLayer.setStyle(routeLineStyle(ol, colors));
    if (lastSnapshot) drawMarkers(lastSnapshot);
    drawYou();
  }
  const onSchemeEvent = () => onSchemeChange().catch((error) => console.error('Map light or dark change failed', error));
  darkQuery.addEventListener('change', onSchemeEvent);

  return {
    // After the container is shown again: measure and fit.
    show: fit,
    /**
     * Puts the visitor on the map, or takes them off with null. Near the route, the map grows
     * to hold them; farther than YOU_MAX_DISTANCE_M it stays on the route.
     * @param {{lon: number, lat: number}|null} position
     * @returns {{shown: boolean, distanceM: number}|null}
     */
    setYou(position) {
      if (!position) {
        you = null;
        fitLonLat = lonLatExtent;
        drawYou();
        fit();
        relabel();
        return null;
      }
      const point = [position.lon, position.lat];
      const distanceM = distanceToExtentM(point, lonLatExtent);
      const shown = distanceM <= YOU_MAX_DISTANCE_M;
      you = shown ? point : null;
      const nextFit = shown ? extendExtent(lonLatExtent, point) : lonLatExtent;
      const refit = nextFit.some((v, i) => v !== fitLonLat[i]);
      fitLonLat = nextFit;
      drawYou();
      if (refit) fit();
      relabel();
      return { shown, distanceM };
    },
    destroy() {
      darkQuery.removeEventListener('change', onSchemeEvent);
      resizeObserver.disconnect();
      unsubscribe();
      map.setTarget(null);
    },
  };
}
