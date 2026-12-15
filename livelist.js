// "Live now": which vehicles are out on this page's routes, where, and how fresh, plus the
// routes' alerts. liveListModel and the text helpers are pure (tested in Node); mountLiveList owns
// the DOM, the timers, and fetching. Feed text is untrusted: the DOM is built with textContent only.
import { decodeFeed } from './gtfsrt.js';
import { DEFAULT_SETTINGS } from './livesettings.js';

// The mirror's browser paths: the same whole-system files the app reads, so a request never
// reveals which routes a rider looks at.
export const FEED_URLS = Object.freeze({
  vehicles: 'https://phl-feed.secant.cc/web/septa/rtVehiclePosition.pb',
  alerts: 'https://phl-feed.secant.cc/web/septa/rtServiceAlerts.pb',
});

// How often the list refreshes, how long an untouched page runs, whether Refresh is offered and
// how soon it may fetch again, and how old alerts may get all come from /live-config.json
// (livesettings.js), one file for every page. A Refresh press inside the throttle fetches nothing:
// the page shows "Updating…" for THROTTLED_REPLAY_MS (the app's throttledReplayDuration) and
// repeats its summary.
export const THROTTLED_REPLAY_MS = 600;
// The ticker counts down once a second while the window is in front; it never fetches.
export const TICKER_STEP_MS = 1_000;
// The ticker's "Updated … ago" turns amber at the app's freshCeilingSecs.
export const TICKER_AGING_SECS = 60;
// After failing to update for this long, the last good positions are no longer shown.
export const FAILURE_GRACE_MS = 5 * 60_000;
// A vehicle whose report trails the feed's own time by more than this is stale. The app's
// vehicleReportStaleSecs (config_constants.dart), so the website and the app agree.
export const STALE_AFTER_SECS = 60;
// Alerts shown before "Show N more alerts".
export const ALERTS_SHOWN = 2;
// An alert header this short is the agency's category label ("Construction"), not news.
export const CATEGORY_LABEL_MAX_WORDS = 2;
// Times are shown in the agency's zone; a viewer elsewhere also sees the zone's name.
export const AGENCY_TIME_ZONE = 'America/New_York';
// Alert effects listed first: the ones that change where a rider boards.
const FIRST_EFFECTS = new Set(['detour', 'no-service', 'stop-moved']);
const SECONDS_PER_MINUTE = 60;
const INPUT_EVENTS = ['pointerdown', 'keydown', 'wheel', 'touchstart'];

export const STATES = Object.freeze({
  loading: 'loading',
  live: 'live',
  noVehicles: 'no-vehicles',
  unavailable: 'unavailable',
  paused: 'paused',
});

export const pluralNoun = (noun, count = 2) => (count === 1 ? noun : noun === 'bus' ? 'buses' : `${noun}s`);

// A non-breaking space keeps a unit on the line with its number when the text wraps.
const UNIT_SPACE = '\u00a0';

// The ticker wraps only between its two halves, never inside "next in 6 s".
const unbroken = (phrase) => phrase.replaceAll(' ', UNIT_SPACE);
const tickerHalves = (first, second) => `${unbroken(first)}${UNIT_SPACE}· ${unbroken(second)}`;

/** The age as shown ("5 s", "4 min") and as spoken ("position 5 seconds old"). */
export function ageText(ageSecs) {
  if (ageSecs === null) return { short: '?', spoken: 'position age unknown' };
  const secs = Math.max(0, Math.floor(ageSecs));
  if (secs < SECONDS_PER_MINUTE) {
    return { short: `${secs}${UNIT_SPACE}s`, spoken: `position ${secs} ${secs === 1 ? 'second' : 'seconds'} old` };
  }
  const mins = Math.floor(secs / SECONDS_PER_MINUTE);
  return { short: `${mins}${UNIT_SPACE}min`, spoken: `position ${mins} ${mins === 1 ? 'minute' : 'minutes'} old` };
}

function clockText(epochSecs, viewerZone, withSeconds) {
  const options = { timeZone: AGENCY_TIME_ZONE, hour: 'numeric', minute: '2-digit' };
  if (withSeconds) options.second = '2-digit';
  if (viewerZone && viewerZone !== AGENCY_TIME_ZONE) options.timeZoneName = 'short';
  return new Intl.DateTimeFormat('en-US', options).format(new Date(epochSecs * 1000));
}

/**
 * The wait before the next timed refresh, after this many failed fetches in a row. A header-only
 * feed (the provider frozen) is not a failure: buses should reappear as soon as it resumes.
 */
export function refreshDelayMs(failuresInARow, settings = DEFAULT_SETTINGS) {
  if (failuresInARow <= 0) return settings.refreshMs;
  const waits = settings.failedRefreshMs;
  return waits[Math.min(failuresInARow, waits.length) - 1];
}

export const TICKER_PHASES = Object.freeze({
  loading: 'loading',
  refreshing: 'refreshing',
  waiting: 'waiting',
  background: 'background',
  idle: 'idle',
});

/**
 * The ticker under "Live now": when the data arrived and when the next refresh comes.
 * @param {{phase: string, updatedAgoSecs?: number|null, nextInSecs?: number|null, failing?: boolean}} input
 * @returns {{text: string, tone: 'normal'|'aging'|'failed'|'paused', progress: number}} progress:
 *   the share of the wait gone by, for the bar under the text (0 to 1)
 */
export function tickerModel({ phase, updatedAgoSecs = null, nextInSecs = null, waitSecs = null, failing = false }) {
  const share = waitSecs && nextInSecs !== null ? Math.min(1, Math.max(0, 1 - nextInSecs / waitSecs)) : 0;
  const progress = Math.round(share * 100) / 100;
  const next = nextInSecs === null ? '' : `${Math.max(0, Math.ceil(nextInSecs))}${UNIT_SPACE}s`;
  switch (phase) {
    case TICKER_PHASES.refreshing:
      return { text: 'Updating…', tone: 'normal', progress: 1 };
    case TICKER_PHASES.background:
      return { text: 'Paused while this window isn\'t in front', tone: 'paused', progress: 0 };
    case TICKER_PHASES.idle:
      return { text: 'Paused to save data', tone: 'paused', progress: 0 };
    case TICKER_PHASES.waiting: {
      if (failing) return { text: tickerHalves('Couldn\'t update', `trying again in ${next}`), tone: 'failed', progress };
      if (updatedAgoSecs === null) return { text: unbroken(`Next update in ${next}`), tone: 'normal', progress };
      const ago = updatedAgoSecs < 2 ? 'just now' : `${ageText(updatedAgoSecs).short} ago`;
      return { text: tickerHalves(`Updated ${ago}`, `next in ${next}`), tone: updatedAgoSecs >= TICKER_AGING_SECS ? 'aging' : 'normal', progress };
    }
    default:
      return { text: 'Loading…', tone: 'normal', progress: 0 };
  }
}

/** The line shown above the last good positions while updates fail. */
export const errorText = (epochSecs, viewerZone) => `Couldn't update. Showing positions from ${clockText(epochSecs, viewerZone, false)}.`;

export function noVehiclesText(routes, noun) {
  return routes.length === 1
    ? `No Route ${routes[0]} ${pluralNoun(noun)} are reporting right now.`
    : `No ${pluralNoun(noun)} on these routes are reporting right now.`;
}

export const emptyDirectionText = (word, noun) => `No ${word.toLowerCase()} ${pluralNoun(noun)} are reporting right now.`;

function compareLabels(a, b) {
  const na = Number(a.label);
  const nb = Number(b.label);
  if (Number.isFinite(na) && Number.isFinite(nb) && na !== nb) return na - nb;
  return String(a.label).localeCompare(String(b.label), 'en', { numeric: true });
}

// Where a vehicle is along its trip: the index of its stop in the direction's stop list, half a
// stop earlier while it's still on its way to that stop. Unknown stops sort last.
function progressOf(order, stopId, atStop) {
  const index = order && stopId ? order.indexOf(stopId) : -1;
  if (index < 0) return Infinity;
  return atStop ? index : index - 0.5;
}

const byProgress = (a, b) => a.progress - b.progress || compareLabels(a, b);

function isActive(alert, nowSecs) {
  if (alert.activePeriods.length === 0) return true;
  return alert.activePeriods.some((p) => (p.start ?? 0) <= nowSecs && (p.end ?? Infinity) >= nowSecs);
}

function alertStart(alert, nowSecs) {
  const started = alert.activePeriods.filter((p) => (p.start ?? 0) <= nowSecs).map((p) => p.start ?? -Infinity);
  return started.length ? Math.max(...started) : -Infinity;
}

const isCategoryLabel = (text) => text.trim().split(/\s+/).length <= CATEGORY_LABEL_MAX_WORDS;

/**
 * The routes' active alerts, verbatim and once each: detours, closures, and moved stops first,
 * then the most recently started. A header that's only a category label is left out.
 */
export function alertsFor(alertFeed, routes) {
  if (!alertFeed) return [];
  const nowSecs = alertFeed.headerTimestamp ?? 0;
  const seen = new Set();
  const out = [];
  for (const alert of alertFeed.alerts) {
    const matched = routes.filter((r) => alert.routeIds.includes(r));
    if (!matched.length || !isActive(alert, nowSecs)) continue;
    const header = alert.header && !isCategoryLabel(alert.header) && alert.header !== alert.description ? alert.header : null;
    if (!header && !alert.description) continue;
    const key = alert.id ?? `${alert.header}\n${alert.description}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      routes: matched, header, description: alert.description,
      first: FIRST_EFFECTS.has(alert.effect), start: alertStart(alert, nowSecs),
    });
  }
  out.sort((a, b) => Number(b.first) - Number(a.first) || b.start - a.start);
  return out.map(({ routes: r, header, description }) => ({ routes: r, header, description }));
}

/**
 * Builds what the section shows from decoded feeds. Pure: no clock, no DOM.
 * @param {object} input
 * @param {{headerTimestamp:number|null, vehicles:object[]}|null} input.vehicleFeed null when the fetch failed
 * @param {{headerTimestamp:number|null, alerts:object[]}|null} input.alertFeed
 * @param {string[]} input.routes the page's routes, in page order
 * @param {Object<string, Object<string,string>>} input.directions route → direction_id → word
 * @param {Object<string, Object<string,string>>} [input.terminals] route → direction_id → last stop
 * @param {Object<string, Object<string,string[]>>} [input.stopOrder] route → direction_id → stop ids in trip order
 * @param {Object<string,string>} [input.stopNames] stop_id → name
 * @param {{route:string, vehicle:string}[]} [input.track] the buses a shared link follows
 */
export function liveListModel({
  vehicleFeed, alertFeed, routes, directions, terminals = {}, stopOrder = {}, stopNames = {}, track = [],
}) {
  const alerts = alertsFor(alertFeed, routes);
  const tracked = (rowFor) => track.map(({ route, vehicle }) => ({ routeId: route, vehicle, row: rowFor(route, vehicle) }));
  if (!vehicleFeed || vehicleFeed.headerTimestamp === null) {
    return { state: STATES.unavailable, routes: [], alerts, pins: [], vehicleCount: 0, tracked: tracked(() => null) };
  }
  const feedTime = vehicleFeed.headerTimestamp;
  const wanted = new Set(routes);
  const trackedKeys = new Set(track.map(({ route, vehicle }) => `${route}/${vehicle}`));
  const pins = [];
  const byRoute = new Map(routes.map((r) => [r, new Map()]));
  for (const v of vehicleFeed.vehicles) {
    if (!wanted.has(v.routeId) || v.lat === null || v.lon === null) continue;
    const key = v.directionId === null ? 'none' : String(v.directionId);
    const order = Object.keys(directions[v.routeId] ?? {});
    const ageSecs = v.timestamp === null ? null : Math.max(0, feedTime - v.timestamp);
    const atStop = v.status === 'stopped';
    const label = v.label ?? v.id ?? '?';
    const row = {
      id: v.id,
      label,
      routeId: v.routeId,
      directionId: v.directionId,
      directionIndex: order.indexOf(key),
      heading: directions[v.routeId]?.[key] ?? null,
      terminal: terminals[v.routeId]?.[key] ?? null,
      stopName: v.stopId ? (stopNames[v.stopId] ?? null) : null,
      atStop,
      progress: progressOf(stopOrder[v.routeId]?.[key], v.stopId, atStop),
      timestamp: v.timestamp,
      age: ageText(ageSecs),
      stale: ageSecs === null || ageSecs > STALE_AFTER_SECS,
      tracked: trackedKeys.has(`${v.routeId}/${v.id}`) || trackedKeys.has(`${v.routeId}/${label}`),
      lat: v.lat,
      lon: v.lon,
    };
    const groups = byRoute.get(v.routeId);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
    pins.push(row);
  }
  const sections = routes.map((routeId) => {
    const groups = byRoute.get(routeId);
    // Every direction the route runs keeps its heading, even with no vehicles in it.
    const order = Object.keys(directions[routeId] ?? {});
    const keys = [...order, ...[...groups.keys()].filter((k) => !order.includes(k)).sort()];
    return {
      routeId,
      directions: keys.map((key) => ({
        directionId: key === 'none' ? null : Number(key),
        name: directions[routeId]?.[key] ?? 'Direction not reported',
        terminal: terminals[routeId]?.[key] ?? null,
        rows: (groups.get(key) ?? []).sort(byProgress),
      })),
    };
  });
  const reported = pins.map((p) => p.timestamp).filter((t) => t !== null);
  return {
    state: pins.length ? STATES.live : STATES.noVehicles,
    feedTime,
    // The newest position the page shows: the error line names its time.
    newestReport: reported.length ? Math.max(...reported) : feedTime,
    routes: sections,
    alerts,
    pins,
    vehicleCount: pins.length,
    tracked: tracked((route, vehicle) => pins.find((p) => p.routeId === route && (p.id === vehicle || p.label === vehicle)) ?? null),
  };
}

// ---------------------------------------------------------------------------------------------
// DOM

const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

const hidden = (text) => el('span', 'visually-hidden', text);

function capitalize(word) {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

function whereText(row) {
  if (!row.stopName) return 'location not reported';
  return `${row.atStop ? 'at' : 'next stop'} ${row.stopName}`;
}

function ageNode(row) {
  const span = el('span', 'live-age');
  const shown = el('span', null, row.age.short);
  shown.setAttribute('aria-hidden', 'true');
  span.append(shown, hidden(`, ${row.age.spoken}`));
  return span;
}

/** The key a pin and its row share, for highlighting one on the map. */
export const pinKey = (pin) => `${pin.routeId}/${pin.id}`;

function rowNode(row, noun, { selectable, selected }) {
  const li = el('li', ['live-row', row.stale && 'is-stale', row.tracked && 'is-tracked'].filter(Boolean).join(' '));
  const vehicle = el('span', 'live-vehicle');
  if (selectable) {
    // The number is a toggle that highlights this vehicle on the map.
    const button = el('button', 'live-vehicle-button');
    button.type = 'button';
    button.dataset.key = pinKey(row);
    button.setAttribute('aria-pressed', String(selected === pinKey(row)));
    button.setAttribute('aria-describedby', 'live-select-hint');
    button.append(hidden(`${capitalize(noun)} `), row.label);
    vehicle.append(button);
  } else {
    vehicle.append(hidden(`${capitalize(noun)} `), row.label);
  }
  li.classList.toggle('is-selected', selectable && selected === pinKey(row));
  if (row.tracked) vehicle.append(hidden(', the shared one'), el('span', 'live-shared-tag', 'Shared'));
  li.append(vehicle, el('span', 'live-where', `${whereText(row)}`), ageNode(row));
  li.querySelector('.live-where').prepend(hidden(', '));
  return li;
}

function directionHeading(tag, group) {
  const heading = el(tag, 'live-direction');
  heading.append(el('span', 'live-direction-word', group.name));
  if (group.terminal) heading.append(` to ${group.terminal}`);
  return heading;
}

/**
 * Mounts the list into `root`, the "Live now" section holding the server-rendered skeleton:
 * `.live-ticker` (with `.live-ticker-text` and `.live-ticker-bar`), `.live-refresh`,
 * `.live-resume`, `.live-announce`, `.live-error` (with `.live-error-text` and `.live-retry`),
 * `.live-alerts`, `.live-body`, and on shared links `.live-tracked`.
 *
 * Refreshing follows the settings: every settings.refreshMs, longer after failures, and only while
 * the window is in front. A hidden tab, a minimized window, or a window behind another app stops
 * at once and the ticker says so; coming back refreshes at once if the next refresh was due.
 * @param {HTMLElement} root
 * @param {object} options
 * @param {string[]} options.routes
 * @param {Object<string, Object<string,string>>} options.directions
 * @param {Object<string, Object<string,string>>} [options.terminals]
 * @param {Object<string, Object<string,string[]>>} [options.stopOrder]
 * @param {Object<string,string>} [options.stopNames]
 * @param {Object<string,string>} [options.scheduleUrls] route → the agency's schedule page
 * @param {{route:string, vehicle:string}[]} [options.track]
 * @param {string} [options.vehicleNoun] "bus" or "trolley"
 * @param {{vehicles: string|(() => string), alerts: string|(() => string)}} [options.feeds]
 * @param {(url: string) => Promise<Uint8Array>} [options.fetchBytes]
 * @param {{now: () => number, setTimeout: Function, clearTimeout: Function}} [options.clock]
 * @param {object} [options.settings] from livesettings.js; the defaults when absent
 * @returns {{refresh: () => Promise<void>, onUpdate: (fn: Function) => () => void,
 *   onSelect: (fn: Function) => () => void, setSelectable: (on: boolean) => void,
 *   announce: (text: string) => void, destroy: () => void}}
 */
export function mountLiveList(root, options) {
  const {
    routes, directions, terminals = {}, stopOrder = {}, stopNames = {}, scheduleUrls = {}, track = [],
    vehicleNoun = 'bus', feeds = FEED_URLS, fetchBytes = defaultFetchBytes, settings = DEFAULT_SETTINGS,
    clock = { now: () => Date.now(), setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id) },
  } = options;
  const doc = root.ownerDocument;
  const view = doc.defaultView;
  const viewerZone = new Intl.DateTimeFormat().resolvedOptions().timeZone;
  const parts = {
    ticker: root.querySelector('.live-ticker'),
    tickerText: root.querySelector('.live-ticker-text'),
    tickerBar: root.querySelector('.live-ticker-bar span'),
    refresh: root.querySelector('.live-refresh'),
    resume: root.querySelector('.live-resume'),
    announce: root.querySelector('.live-announce'),
    error: root.querySelector('.live-error'),
    errorText: root.querySelector('.live-error-text'),
    retry: root.querySelector('.live-retry'),
    alerts: root.querySelector('.live-alerts'),
    body: root.querySelector('.live-body'),
    tracked: root.querySelector('.live-tracked'),
  };
  const listeners = new Set();
  const selectListeners = new Set();
  let timer = null;
  let tickerTimer = null;
  let replayTimer = null;
  let lastInput = clock.now();
  let lastAlertsAt = -Infinity;
  let lastManualAt = -Infinity;
  let alertFeed = null;
  let state = STATES.loading;
  let inFlight = null;
  let shown = null; // the model on screen
  let lastGood = null; // { model, at }
  let failingSince = null;
  let failures = 0; // failed fetches in a row
  let nextAt = null; // when the next timed refresh is due
  let waitMs = settings.refreshMs;
  let replaying = false;
  let selectable = true;
  let selected = null; // pinKey of the vehicle highlighted on the map

  const urlOf = (source) => (typeof source === 'function' ? source() : source);
  // In front: the tab is showing and its window has focus. hasFocus() is false while another app
  // or window is in front, even when this one is still visible behind it.
  const isForeground = () => doc.visibilityState === 'visible' && (typeof doc.hasFocus !== 'function' || doc.hasFocus());

  function clearTimers() {
    clock.clearTimeout(timer);
    clock.clearTimeout(tickerTimer);
    timer = null;
    tickerTimer = null;
  }

  function schedule() {
    waitMs = refreshDelayMs(failures, settings);
    nextAt = clock.now() + waitMs;
    resumeTimers();
  }

  // Starts the refresh and ticker timers for the time left, when the window is in front.
  function resumeTimers() {
    clearTimers();
    if (state === STATES.paused || nextAt === null || !isForeground()) {
      drawTicker();
      return;
    }
    timer = clock.setTimeout(tick, Math.max(0, nextAt - clock.now()));
    stepTicker();
  }

  function stepTicker() {
    drawTicker();
    tickerTimer = clock.setTimeout(stepTicker, TICKER_STEP_MS);
  }

  function tickerPhase() {
    if (inFlight || replaying) return TICKER_PHASES.refreshing;
    if (state === STATES.paused) return TICKER_PHASES.idle;
    if (!lastGood && failures === 0) return TICKER_PHASES.loading;
    if (!isForeground()) return TICKER_PHASES.background;
    return TICKER_PHASES.waiting;
  }

  function drawTicker() {
    if (!parts.ticker) return;
    const phase = tickerPhase();
    const now = clock.now();
    const ticker = tickerModel({
      phase,
      updatedAgoSecs: lastGood ? (now - lastGood.at) / 1000 : null,
      nextInSecs: nextAt === null ? null : (nextAt - now) / 1000,
      waitSecs: waitMs / 1000,
      failing: failures > 0,
    });
    parts.tickerText.textContent = ticker.text;
    parts.ticker.dataset.tone = ticker.tone;
    root.dataset.activity = phase === TICKER_PHASES.background ? 'background' : 'foreground';
    if (parts.tickerBar) parts.tickerBar.style.width = `${Math.round(ticker.progress * 100)}%`;
  }

  function tick() {
    timer = null;
    if (clock.now() - lastInput >= settings.idlePauseMs) {
      pause();
      return;
    }
    load({ userAsked: false });
  }

  async function load({ userAsked }) {
    if (inFlight) return inFlight;
    clearTimers();
    // Never disabled: a disabled button drops focus in some screen readers.
    parts.refresh.setAttribute('aria-busy', 'true');
    inFlight = (async () => {
      const wantAlerts = userAsked || clock.now() - lastAlertsAt >= settings.alertsMaxAgeMs;
      const [vehicleResult, alertResult] = await Promise.allSettled([
        fetchBytes(urlOf(feeds.vehicles)).then(decodeFeed),
        wantAlerts ? fetchBytes(urlOf(feeds.alerts)).then(decodeFeed) : Promise.resolve(null),
      ]);
      if (alertResult.status === 'fulfilled' && alertResult.value) {
        alertFeed = alertResult.value;
        lastAlertsAt = clock.now();
      }
      const vehicleFeed = vehicleResult.status === 'fulfilled' ? vehicleResult.value : null;
      failures = vehicleFeed ? 0 : failures + 1;
      const model = liveListModel({ vehicleFeed, alertFeed, routes, directions, terminals, stopOrder, stopNames, track });
      settle(model, userAsked);
    })();
    drawTicker();
    try {
      await inFlight;
    } finally {
      inFlight = null;
      parts.refresh.removeAttribute('aria-busy');
      if (state !== STATES.paused) schedule();
    }
  }

  // Decides what to show after a fetch: the new data, the last good data with an error line, or,
  // after FAILURE_GRACE_MS of failures, nothing.
  function settle(model, userAsked) {
    if (model.state !== STATES.unavailable) {
      failingSince = null;
      lastGood = { model, at: clock.now() };
      showError(null);
      render(model);
      if (userAsked) announce(summaryText(model));
      return;
    }
    failingSince ??= clock.now();
    const withinGrace = clock.now() - failingSince < FAILURE_GRACE_MS;
    if (lastGood && withinGrace) {
      const text = errorText(lastGood.model.newestReport, viewerZone);
      showError(text);
      render({ ...lastGood.model, alerts: model.alerts.length ? model.alerts : lastGood.model.alerts });
      if (userAsked) announce(text);
      return;
    }
    if (withinGrace) {
      const text = 'Couldn\'t load live positions.';
      showError(text);
      render({ ...model, state: STATES.unavailable });
      if (userAsked) announce(text);
      return;
    }
    showError(null);
    render({ ...model, state: STATES.noVehicles });
    if (userAsked) announce(noVehiclesText(routes, vehicleNoun));
  }

  const summaryText = (model) => (model.state === STATES.live
    ? `Updated. ${model.vehicleCount} ${pluralNoun(vehicleNoun, model.vehicleCount)}.`
    : `Updated. ${noVehiclesText(routes, vehicleNoun)}`);

  function announce(text) {
    // The only live region. It speaks after Refresh, Try again, Resume, or Show me, never on a
    // timed refresh, so screen readers aren't interrupted every 20 seconds. The ticker is not a
    // live region for the same reason.
    parts.announce.textContent = '';
    parts.announce.textContent = text;
  }

  function showError(text) {
    parts.error.hidden = text === null;
    parts.errorText.textContent = text ?? '';
    // Without a Refresh button there's no Try again either: the timed retries carry on.
    parts.retry.hidden = !settings.refreshButton;
  }

  function setState(next) {
    state = next;
    root.dataset.state = next;
    parts.resume.hidden = next !== STATES.paused;
    parts.refresh.hidden = next === STATES.paused || !settings.refreshButton;
  }

  function render(model) {
    shown = model;
    setState(model.state);
    if (selected && !model.pins.some((p) => pinKey(p) === selected)) selected = null;
    if (model.state === STATES.live) {
      renderList(model);
    } else if (model.state === STATES.noVehicles) {
      renderNoVehicles();
    } else {
      parts.body.replaceChildren();
    }
    renderAlerts(model.alerts);
    renderTracked(model);
    drawTicker();
    notify();
  }

  function renderNoVehicles() {
    const p = el('p', 'live-message', noVehiclesText(routes, vehicleNoun));
    const schedule = routes.length === 1 ? scheduleUrls[routes[0]] : null;
    if (schedule) {
      const link = el('a', null, `Route ${routes[0]} schedule`);
      link.href = schedule;
      link.rel = 'noopener external';
      p.append(' The data provider\'s website has the ', link, '.');
    }
    parts.body.replaceChildren(p);
  }

  function pause() {
    clearTimers();
    selected = null;
    render({ ...(shown ?? { alerts: [], tracked: [] }), state: STATES.paused, pins: [], vehicleCount: 0, tracked: track.map(({ route, vehicle }) => ({ routeId: route, vehicle, row: null })) });
    parts.body.replaceChildren(el('p', 'live-message', 'Paused to save data.'));
  }

  function renderList(model) {
    const showRoute = routes.length > 1;
    const blocks = [];
    for (const section of model.routes) {
      const wrap = el('div', 'live-route');
      if (showRoute) wrap.append(el('h3', 'live-route-name', `Route ${section.routeId}`));
      for (const group of section.directions) {
        wrap.append(directionHeading(showRoute ? 'h4' : 'h3', group));
        if (!group.rows.length) {
          wrap.append(el('p', 'live-empty', emptyDirectionText(group.name, vehicleNoun)));
          continue;
        }
        const list = el('ul', 'live-rows');
        list.append(...group.rows.map((row) => rowNode(row, vehicleNoun, { selectable, selected })));
        wrap.append(list);
      }
      blocks.push(wrap);
    }
    parts.body.replaceChildren(...blocks);
  }

  // Highlighting changes only the pressed states and the map, never the list's order or focus.
  function select(key) {
    selected = selected === key ? null : key;
    for (const button of parts.body.querySelectorAll('.live-vehicle-button')) {
      const on = button.dataset.key === selected;
      button.setAttribute('aria-pressed', String(on));
      button.closest('.live-row').classList.toggle('is-selected', on);
    }
    notify();
    for (const fn of selectListeners) fn(selected);
  }

  function onBodyClick(event) {
    const button = event.target.closest?.('.live-vehicle-button');
    if (button && parts.body.contains(button)) select(button.dataset.key);
  }

  function renderAlerts(alerts) {
    if (!alerts.length) {
      parts.alerts.hidden = true;
      parts.alerts.replaceChildren();
      return;
    }
    const wasOpen = parts.alerts.dataset.open === 'true';
    const items = alerts.map((alert) => {
      const item = el('div', 'live-alert');
      if (routes.length > 1) item.append(el('p', 'live-alert-routes', `Route ${alert.routes.join(', ')}`));
      if (alert.header) item.append(el('p', 'live-alert-header', alert.header));
      if (alert.description) item.append(el('p', 'live-alert-text', alert.description));
      return item;
    });
    const extra = items.slice(ALERTS_SHOWN);
    const nodes = [el('h3', 'live-alerts-title', `${alerts.length} ${alerts.length === 1 ? 'alert' : 'alerts'}`), ...items];
    if (extra.length) {
      for (const item of extra) item.hidden = !wasOpen;
      const more = el('button', 'text-button live-alerts-more', `Show ${extra.length} more ${extra.length === 1 ? 'alert' : 'alerts'}`);
      more.type = 'button';
      more.hidden = wasOpen;
      more.addEventListener('click', () => {
        for (const item of extra) item.hidden = false;
        parts.alerts.dataset.open = 'true';
        more.hidden = true;
        extra[0].tabIndex = -1;
        extra[0].focus();
      });
      nodes.push(more);
    }
    parts.alerts.replaceChildren(...nodes);
    parts.alerts.hidden = false;
  }

  function renderTracked(model) {
    if (!parts.tracked || !track.length) return;
    const cards = model.tracked.map(({ routeId, vehicle, row }) => {
      const card = el('div', 'tracked-card');
      const title = el('p', 'tracked-title');
      title.append(el('span', 'tracked-dot'), `${capitalize(vehicleNoun)} ${vehicle}`);
      title.firstChild.setAttribute('aria-hidden', 'true');
      card.append(title);
      if (!row) {
        const why = state === STATES.paused ? 'Press Resume to see where it is.'
          : state === STATES.unavailable ? 'Its position couldn\'t be loaded.'
            : `It isn't reporting right now. It may have finished its trip.`;
        card.append(el('p', 'tracked-where', why));
        return card;
      }
      card.append(el('p', 'tracked-where', capitalize(whereText(row))));
      const meta = el('p', 'tracked-meta', `Route ${routeId}`);
      // No age here: it would stand still between refreshes. The list's row for this vehicle
      // shows it.
      if (row.heading) meta.append(` · ${row.heading}${row.terminal ? ` to ${row.terminal}` : ''}`);
      card.append(meta);
      return card;
    });
    parts.tracked.replaceChildren(...cards);
  }

  function notify() {
    for (const fn of listeners) fn(snapshot());
  }

  function snapshot() {
    return { state, pins: shown?.pins ?? [], vehicleCount: shown?.vehicleCount ?? 0, routes, selected };
  }

  function onInput() {
    lastInput = clock.now();
  }

  // Tab shown or hidden, window focused or not.
  function onActivity() {
    if (!isForeground()) {
      clearTimers();
      drawTicker();
      return;
    }
    if (state === STATES.paused || inFlight) return;
    lastInput = clock.now();
    if (nextAt === null || clock.now() >= nextAt) load({ userAsked: false });
    else resumeTimers();
  }

  function onRefresh() {
    lastInput = clock.now();
    if (inFlight) return;
    if (!settings.refreshButton) return;
    if (clock.now() - lastManualAt < settings.refreshButtonMinMs) {
      // The app's throttle: show the update happening, then repeat what's on screen.
      replaying = true;
      parts.refresh.setAttribute('aria-busy', 'true');
      drawTicker();
      clock.clearTimeout(replayTimer);
      replayTimer = clock.setTimeout(() => {
        replaying = false;
        parts.refresh.removeAttribute('aria-busy');
        drawTicker();
        if (shown) announce(parts.error.hidden ? summaryText(shown) : parts.errorText.textContent);
      }, THROTTLED_REPLAY_MS);
      return;
    }
    lastManualAt = clock.now();
    load({ userAsked: true });
  }

  function onResume() {
    lastInput = clock.now();
    setState(STATES.loading);
    load({ userAsked: true });
  }

  parts.refresh.addEventListener('click', onRefresh);
  parts.retry.addEventListener('click', onRefresh);
  parts.resume.addEventListener('click', onResume);
  parts.body.addEventListener('click', onBodyClick);
  doc.addEventListener('visibilitychange', onActivity);
  view.addEventListener('focus', onActivity);
  view.addEventListener('blur', onActivity);
  for (const type of INPUT_EVENTS) view.addEventListener(type, onInput, { passive: true, capture: true });
  setState(STATES.loading);
  // A page opened in a background tab waits until it's shown. A visible page loads at once even
  // without focus, so the first view is never empty.
  if (doc.visibilityState === 'visible') load({ userAsked: false });
  else drawTicker();

  return {
    refresh: () => load({ userAsked: true }),
    onUpdate(fn) {
      listeners.add(fn);
      if (shown) fn(snapshot());
      return () => listeners.delete(fn);
    },
    onSelect(fn) {
      selectListeners.add(fn);
      return () => selectListeners.delete(fn);
    },
    // Off when the map is gone: the numbers are plain text again.
    setSelectable(on) {
      if (selectable === on) return;
      selectable = on;
      if (!on) selected = null;
      if (shown?.state === STATES.live) renderList(shown);
      notify();
    },
    announce,
    destroy() {
      clearTimers();
      clock.clearTimeout(replayTimer);
      parts.refresh.removeEventListener('click', onRefresh);
      parts.retry.removeEventListener('click', onRefresh);
      parts.resume.removeEventListener('click', onResume);
      parts.body.removeEventListener('click', onBodyClick);
      doc.removeEventListener('visibilitychange', onActivity);
      view.removeEventListener('focus', onActivity);
      view.removeEventListener('blur', onActivity);
      for (const type of INPUT_EVENTS) view.removeEventListener(type, onInput, { capture: true });
      listeners.clear();
      selectListeners.clear();
    },
  };
}

// Production fetch: revalidate with the mirror (its ETag makes an unchanged feed a 304), and
// decode whatever comes back, every time.
async function defaultFetchBytes(url) {
  const response = await fetch(url, { cache: 'no-cache', credentials: 'omit' });
  if (!response.ok) throw new Error(`HTTP ${response.status} for ${url}`);
  return new Uint8Array(await response.arrayBuffer());
}
