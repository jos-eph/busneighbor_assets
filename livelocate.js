// "Show me": puts the visitor on the live map. The position stays in the browser: it's never sent
// anywhere, saved, or put in a link, and only the latest one is kept, in the page's memory. Only
// the choice to use Show me is remembered, so a visitor who allowed location isn't asked to press
// it on every page. The text helpers are pure (tested in Node); mountShowMe owns the button, the
// status line, and the position watch.
import { milesText } from './livemap_model.js';

// Remembered on this device for every route and shared-link page: '1' while Show me is on.
export const SHOW_ME_KEY = 'busneighbor.showMe';
// The app's locationPermissionRequestTimeout: long enough to read the browser's question.
export const LOCATE_TIMEOUT_MS = 30_000;
// Turning Show me back on within this long puts the visitor back where they last were at once,
// while the browser finds them again.
export const LOCATE_MAX_AGE_MS = 15_000;
// maximumAge 0: always a fresh position from the browser, never one cached from earlier (which
// can be a coarse network fix, far from where the visitor is).
const LOCATE_OPTIONS = Object.freeze({ enableHighAccuracy: true, maximumAge: 0, timeout: LOCATE_TIMEOUT_MS });
// GeolocationPositionError codes.
const PERMISSION_DENIED = 1;
const TIMEOUT = 3;

const LABELS = Object.freeze({ off: 'Show me', on: 'Stop showing me' });

/** What a failed Show me says. */
export function locateErrorText(code, { secure = true } = {}) {
  if (!secure) return 'Show me works only on a secure (https) page.';
  if (code === PERMISSION_DENIED) return 'Location is off for this page. To use Show me, allow location for this site in your browser\'s settings.';
  if (code === TIMEOUT) return 'Couldn\'t find your location in time. Try again.';
  return 'Couldn\'t find your location.';
}

/** What Show me says once it has a position: on the map, or how far from the route. */
export function locateResultText({ shown, distanceM }, routes) {
  if (shown) return 'You\'re on the map.';
  const where = routes.length === 1 ? `Route ${routes[0]}` : 'these routes';
  return `You're ${milesText(distanceM)} from ${where}, too far to show on the map.`;
}

function stored(view) {
  try {
    return view.localStorage.getItem(SHOW_ME_KEY) === '1';
  } catch {
    return false;
  }
}

function store(view, on) {
  try {
    if (on) view.localStorage.setItem(SHOW_ME_KEY, '1');
    else view.localStorage.removeItem(SHOW_ME_KEY);
  } catch {
    // Storage blocked: Show me lasts for this page only.
  }
}

/**
 * @param {object} options
 * @param {HTMLButtonElement} options.button `.live-locate`
 * @param {HTMLElement} options.status `.live-locate-status`, the visible result line
 * @param {() => Promise<{setYou: Function}|undefined>} options.getMap loads the map if needed
 * @param {(text: string) => void} options.announce the live list's status region
 * @param {string[]} options.routes
 * @param {() => number} [options.now] the clock, in ms (tests)
 * @returns {{start: () => void, stop: () => void, setAvailable: (on: boolean) => void, destroy: () => void}}
 */
export function mountShowMe({ button, status, getMap, announce, routes, now = () => Date.now() }) {
  const doc = button.ownerDocument;
  const view = doc.defaultView;
  const geolocation = view.navigator.geolocation;
  let wanted = false; // on, even while the watch is suspended for a hidden page
  let watchId = null;
  let lastText = null;
  let available = true;
  // Each start and stop begins a new session. A position or a map update that finishes after the
  // session it belongs to has ended is dropped, so turning Show me off and on quickly can't leave
  // the map without the visitor (or with them after they turned it off).
  let session = 0;
  let located = false; // this session has drawn the visitor at least once
  let lastFix = null; // { lon, lat, at }: the most recent position, kept only in this page

  function say(text, { speak }) {
    status.hidden = !text;
    status.textContent = text ?? '';
    if (speak && text && text !== lastText) announce(text);
    lastText = text;
  }

  function setLabel() {
    button.textContent = wanted ? LABELS.on : LABELS.off;
  }

  function watch() {
    if (watchId !== null || !geolocation) return;
    const mine = session;
    watchId = geolocation.watchPosition((position) => {
      lastFix = { lon: position.coords.longitude, lat: position.coords.latitude, at: now() };
      show(lastFix, mine);
    }, (error) => onError(error, mine), LOCATE_OPTIONS);
  }

  function unwatch() {
    if (watchId !== null) geolocation.clearWatch(watchId);
    watchId = null;
  }

  async function show(fix, mine) {
    if (!wanted || mine !== session) return;
    const map = await getMap();
    if (!map || !wanted || mine !== session) return;
    button.removeAttribute('aria-busy');
    located = true;
    const result = map.setYou({ lon: fix.lon, lat: fix.lat });
    say(locateResultText(result, routes), { speak: true });
  }

  function onError(error, mine) {
    if (mine !== session) return;
    const denied = error?.code === PERMISSION_DENIED;
    // Once the visitor is on the map, a slow or missing update (a timeout while standing still,
    // a moment without a signal) leaves them where they were; the watch carries on.
    if (located && !denied) return;
    stop({ remember: !denied });
    if (denied) store(view, false);
    say(locateErrorText(error?.code, { secure: view.isSecureContext }), { speak: true });
  }

  function start() {
    if (!available) return;
    if (!geolocation || !view.isSecureContext) {
      say(locateErrorText(null, { secure: view.isSecureContext }), { speak: true });
      return;
    }
    session += 1;
    located = false;
    wanted = true;
    store(view, true);
    setLabel();
    button.setAttribute('aria-busy', 'true');
    say('Finding you…', { speak: false });
    watch();
    const mine = session;
    if (lastFix && now() - lastFix.at <= LOCATE_MAX_AGE_MS) {
      show(lastFix, mine);
    } else {
      // A quick off and on can skip stop's clearing: take an old position off until a new one comes.
      getMap().then((map) => { if (mine === session && !located) map?.setYou(null); }).catch(() => {});
    }
  }

  function stop({ remember = false } = {}) {
    session += 1;
    const mine = session;
    wanted = false;
    located = false;
    unwatch();
    if (!remember) store(view, false);
    setLabel();
    button.removeAttribute('aria-busy');
    say(null, { speak: false });
    getMap().then((map) => { if (mine === session) map?.setYou(null); }).catch(() => {});
  }

  function onClick() {
    if (wanted) stop();
    else start();
  }

  // The watch is suspended while the page is hidden and picks up again when it's back.
  function onVisibility() {
    if (!wanted) return;
    if (doc.visibilityState === 'visible') watch();
    else unwatch();
  }

  button.addEventListener('click', onClick);
  doc.addEventListener('visibilitychange', onVisibility);
  setLabel();

  // Someone who turned Show me on before, and allowed location, gets it without a press. The
  // browser is never asked here: only an existing "allowed" counts.
  if (stored(view) && geolocation && view.isSecureContext && view.navigator.permissions?.query) {
    view.navigator.permissions.query({ name: 'geolocation' })
      .then((permission) => { if (permission.state === 'granted' && !wanted && available) start(); })
      .catch(() => {});
  }

  return {
    start,
    stop,
    // Off while the map is hidden or gone: the button hides and the watch stops, but the stored
    // choice stays for the next page.
    setAvailable(on) {
      available = on;
      button.hidden = !on;
      if (!on && wanted) stop({ remember: true });
    },
    destroy() {
      unwatch();
      button.removeEventListener('click', onClick);
      doc.removeEventListener('visibilitychange', onVisibility);
    },
  };
}
