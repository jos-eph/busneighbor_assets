// The shared-link page (/go?routes=…, and "Share my bus" links /go?routes=47&track=47:3112), in
// the route pages' layout: the shared bus first, live, then one way to open it in the app.
// goPageModel is pure (tested in Node); initGoPage fills go.html.
import { parseRoutes, parseTrack, goPageContent, offeredRoutes, ROUTE_LIST_URL } from './routelink.js';
import { initLiveSection } from './livepage.js';

const ROUTE_DATA_URL = (id) => `/live-data/${encodeURIComponent(id)}.json`;
const SITE_NAME = 'BusNeighbor';

function joinWithAnd(items) {
  if (items.length <= 2) return items.join(' and ');
  return `${items.slice(0, -1).join(', ')}, and ${items[items.length - 1]}`;
}

const routesPhrase = (routes) => (routes.length === 1 ? `Route ${routes[0]}` : `Routes ${joinWithAnd(routes)}`);

/**
 * What the page says for a link. `offered` is the catalog's route ids, or null when it couldn't
 * load (then nothing live is shown, and the app link still works).
 * @returns {{title: string, subtitle: string, appHeading: string, badge: string|null,
 *   routes: string[], track: {route: string, vehicle: string}[], href: string|null, hint: string|null}}
 */
export function goPageModel(search, offered) {
  const content = goPageContent(search, offered);
  const base = { badge: null, routes: [], track: [], href: content.href, hint: content.hint };
  const failed = {
    ...base, title: content.summary, subtitle: '', appHeading: 'Get BusNeighbor',
  };
  if (content.href === null || offered === null) {
    // The catalog didn't load: the link may be fine, but there's nothing to show live.
    return content.href === null ? failed : {
      ...base, title: 'Open this link in BusNeighbor', subtitle: content.summary, appHeading: 'Open this link in BusNeighbor',
    };
  }
  const available = new Set(offered);
  const trackResult = parseTrack(search);
  const track = (trackResult?.pairs ?? []).filter((bus) => available.has(bus.route));
  const linked = parseRoutes(search).routes.filter((id) => available.has(id));
  // A tracking link shows its buses' routes first, then the rest of the sender's routes.
  const busRoutes = [...new Set(track.map((bus) => bus.route))];
  const routes = [...busRoutes, ...linked.filter((id) => !busRoutes.includes(id))];
  if (track.length) {
    const one = track.length === 1;
    return {
      ...base,
      routes,
      track,
      badge: busRoutes.length === 1 ? busRoutes[0] : null,
      // The agency's name is in the shared-bus title so people recognize it (owner, 2026-12-10).
      title: one ? `SEPTA Bus ${track[0].vehicle} on Route ${track[0].route}` : `Shared SEPTA buses on ${routesPhrase(busRoutes)}`,
      subtitle: one ? 'Someone shared this bus with you.' : 'Someone shared these buses with you.',
      appHeading: one ? `Follow bus ${track[0].vehicle} in BusNeighbor` : 'Follow these buses in BusNeighbor',
    };
  }
  return {
    ...base,
    routes,
    badge: routes.length === 1 ? routes[0] : null,
    title: routesPhrase(routes),
    subtitle: routes.length === 1 ? 'Someone shared this route with you.' : 'Someone shared these routes with you.',
    appHeading: routes.length === 1 ? `Track Route ${routes[0]} in BusNeighbor` : 'Track these routes in BusNeighbor',
  };
}

/** One page's live data from each route's file, merged in the page's route order. */
export function mergeRouteData(routes, files, track) {
  const merged = {
    routes: [], vehicleNoun: 'bus', directions: {}, terminals: {}, stopOrder: {}, stopNames: {}, lines: {}, scheduleUrls: {}, track,
  };
  routes.forEach((id, i) => {
    const file = files[i];
    if (!file) return;
    merged.routes.push(id);
    for (const key of ['directions', 'terminals', 'stopOrder', 'lines', 'scheduleUrls']) Object.assign(merged[key], file[key] ?? {});
    Object.assign(merged.stopNames, file.stopNames ?? {});
  });
  // "bus" unless every route is a trolley route.
  const nouns = new Set(files.filter(Boolean).map((f) => f.vehicleNoun));
  if (nouns.size === 1) merged.vehicleNoun = [...nouns][0];
  merged.track = track.filter((bus) => merged.routes.includes(bus.route));
  return merged;
}

async function fetchJson(url) {
  // no-cache revalidates on every load, so a new route list or route data shows up at once.
  const response = await fetch(url, { cache: 'no-cache', credentials: 'omit' });
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response.json();
}

/**
 * @param {Document} doc go.html
 * @param {object} [overrides] options passed through to the live list (tests and replayed feeds)
 */
export async function initGoPage(doc = document, overrides = {}) {
  const search = doc.defaultView.location.search;
  let offered = null;
  try {
    offered = offeredRoutes(await fetchJson(ROUTE_LIST_URL));
  } catch (error) {
    console.error('Route list failed to load', error);
  }
  const model = goPageModel(search, offered);

  // textContent only: everything here comes from the URL.
  doc.getElementById('go-title').textContent = model.title;
  doc.getElementById('go-sub').textContent = model.subtitle;
  doc.getElementById('app-heading').textContent = model.appHeading;
  doc.title = `${model.title} – ${SITE_NAME}`;
  const badge = doc.querySelector('.route-badge');
  badge.hidden = model.badge === null;
  badge.textContent = model.badge ?? '';
  const open = doc.getElementById('go-open');
  open.hidden = model.href === null;
  if (model.href) open.href = model.href;
  doc.getElementById('go-hint').textContent = model.hint ?? '';
  const more = doc.getElementById('go-route-links');
  more.replaceChildren(...model.routes.map((id) => {
    const link = doc.createElement('a');
    link.href = `/route/${encodeURIComponent(id)}`;
    link.textContent = `More about Route ${id}`;
    return link;
  }));

  const section = doc.getElementById('live');
  if (!model.routes.length) {
    section.hidden = true;
    return null;
  }
  const files = await Promise.all(model.routes.map((id) => fetchJson(ROUTE_DATA_URL(id)).catch((error) => {
    console.error(`Route ${id} data failed to load`, error);
    return null;
  })));
  const data = mergeRouteData(model.routes, files, model.track);
  if (!data.routes.length) {
    section.hidden = true;
    return null;
  }
  return initLiveSection(section, data, overrides);
}
