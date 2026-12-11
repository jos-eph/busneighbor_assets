// Share buttons for the live pages: the phone's share sheet when there is one, else the
// clipboard, else the link in a text field to copy by hand. Links are always rebuilt from
// checked values (a route page's own id, a bus in the feed, a /go link's validated selection),
// never copied from the address bar, and carry no tracking parameters.
import { buildLink, parseRoutes, parseTrack, LINK_BASE } from './routelink.js';

export const ROUTE_PAGE_BASE = 'https://bus.dydx.org/route/';

function fallbackField(statusEl, url) {
  const doc = statusEl.ownerDocument;
  const field = doc.createElement('input');
  field.type = 'text';
  field.readOnly = true;
  field.value = url;
  field.className = 'live-share-field';
  field.setAttribute('aria-label', 'Link to copy');
  statusEl.replaceChildren(doc.createTextNode('Copy this link. '), field);
  field.focus();
  field.select();
}

/**
 * Shares {title, url}. Returns what happened: 'shared', 'canceled', 'copied', or 'shown'.
 * @param {{title: string, url: string}} link
 * @param {Navigator} nav
 * @param {HTMLElement} statusEl a role="status" region for "Link copied."
 */
export async function shareLink({ title, url }, nav, statusEl) {
  statusEl.replaceChildren();
  if (typeof nav?.share === 'function') {
    try {
      await nav.share({ title, url });
      return 'shared';
    } catch (error) {
      // The person closed the sheet: nothing to say. Anything else falls through to copying.
      if (error?.name === 'AbortError') return 'canceled';
    }
  }
  if (typeof nav?.clipboard?.writeText === 'function') {
    try {
      await nav.clipboard.writeText(url);
      statusEl.textContent = 'Link copied.';
      return 'copied';
    } catch {
      // Clipboard refused (permissions, an insecure page): show the link instead.
    }
  }
  fallbackField(statusEl, url);
  return 'shown';
}

/** A route page's address, without anything the visitor's own address carried. */
export const routeShareUrl = (routeId) => `${ROUTE_PAGE_BASE}${encodeURIComponent(routeId)}`;

/**
 * The /go link for one bus, or null when the bus wouldn't make a valid link. The link is
 * parsed back the way /go reads it, so what's shared is exactly what opens.
 */
export function busShareUrl(route, vehicle) {
  const url = buildLink(LINK_BASE, [route], [{ route, vehicle }]);
  const search = new URL(url).search;
  const routes = parseRoutes(search);
  const track = parseTrack(search);
  if (routes.malformed || !track || track.malformed || track.pairs.length !== 1) return null;
  const [pair] = track.pairs;
  return routes.routes[0] === route && pair.route === route && pair.vehicle === vehicle ? url : null;
}

/** The link /go shares: its validated routes and buses only, or null when none passed. */
export function goShareUrl(model) {
  if (!model?.routes?.length) return null;
  return buildLink(LINK_BASE, model.routes, model.track?.length ? model.track : null);
}

/** The highlighted vehicle in a live-list snapshot, as {route, vehicle}, or null. */
export function highlightedVehicle(snapshot) {
  const key = snapshot?.selected;
  if (!key) return null;
  const pin = (snapshot.pins ?? []).find((p) => `${p.routeId}/${p.id}` === key);
  return pin ? { route: pin.routeId, vehicle: String(pin.id) } : null;
}

const capitalized = (word) => word.charAt(0).toUpperCase() + word.slice(1);

/**
 * Wires a live section's share buttons. On a route page: [data-share="route"] shares the page,
 * and [data-share="bus"] (shown only while a vehicle is highlighted) shares that vehicle. On
 * /go: [data-share="go"] shares the link's validated selection.
 */
export function mountShareButtons(section, { routeId = null, goModel = null, liveList = null,
  vehicleNoun = 'bus', nav = section.ownerDocument.defaultView.navigator } = {}) {
  const doc = section.ownerDocument;
  const status = section.querySelector('.live-share-status.for-page');
  const busStatus = section.querySelector('.live-share-status.for-bus');
  const routeButton = section.querySelector('[data-share="route"]');
  const busButton = section.querySelector('[data-share="bus"]');
  const goButton = section.querySelector('[data-share="go"]');

  if (routeButton && status && routeId) {
    routeButton.hidden = false;
    routeButton.addEventListener('click', () => shareLink({ title: doc.title, url: routeShareUrl(routeId) }, nav, status));
  }

  const goUrl = goShareUrl(goModel);
  if (goButton && status && goUrl) {
    goButton.hidden = false;
    goButton.addEventListener('click', () => shareLink({ title: goModel.title, url: goUrl }, nav, status));
  }

  if (busButton && busStatus && liveList) {
    let current = null;
    liveList.onUpdate((snapshot) => {
      const bus = highlightedVehicle(snapshot);
      const url = bus && busShareUrl(bus.route, bus.vehicle);
      current = url ? { bus, url } : null;
      busButton.hidden = current === null;
      if (!current) busStatus.replaceChildren();
    });
    busButton.addEventListener('click', () => {
      if (!current) return;
      const { bus, url } = current;
      shareLink({ title: `${capitalized(vehicleNoun)} ${bus.vehicle} on Route ${bus.route}`, url }, nav, busStatus);
    });
  }
}
