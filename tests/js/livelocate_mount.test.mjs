// mountShowMe against a fake browser: turning Show me off and on, positions that arrive late,
// and errors after the visitor is on the map.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mountShowMe, LOCATE_MAX_AGE_MS, SHOW_ME_KEY } from '../../livelocate.js';

const HOME = { lon: -75.1765, lat: 40.0346 };
const ERROR = Object.freeze({ PERMISSION_DENIED: 1, TIMEOUT: 3 });

class FakeGeolocation {
  constructor() {
    this.watches = new Map();
    this.nextId = 1;
    this.options = null;
  }

  watchPosition(success, error, options) {
    const id = this.nextId++;
    this.watches.set(id, { success, error });
    this.options = options;
    return id;
  }

  clearWatch(id) { this.watches.delete(id); }

  /** The watch most recently started, still active. */
  get active() { return [...this.watches.values()].at(-1); }

  report({ lon, lat }) { this.active.success({ coords: { longitude: lon, latitude: lat, accuracy: 10 } }); }

  fail(code) { this.active.error({ code }); }
}

function page() {
  let clock = 1_000_000;
  const listeners = new Map();
  const storage = new Map();
  const geolocation = new FakeGeolocation();
  const view = {
    isSecureContext: true,
    navigator: { geolocation },
    localStorage: {
      getItem: (k) => storage.get(k) ?? null,
      setItem: (k, v) => storage.set(k, v),
      removeItem: (k) => storage.delete(k),
    },
  };
  const doc = {
    defaultView: view,
    visibilityState: 'visible',
    addEventListener: (type, fn) => listeners.set(type, fn),
    removeEventListener: (type) => listeners.delete(type),
  };
  const attributes = new Map();
  const button = {
    ownerDocument: doc,
    textContent: '',
    hidden: false,
    setAttribute: (k, v) => attributes.set(k, v),
    removeAttribute: (k) => attributes.delete(k),
    addEventListener: (type, fn) => listeners.set(`button:${type}`, fn),
    removeEventListener: (type) => listeners.delete(`button:${type}`),
  };
  const status = { hidden: true, textContent: '' };
  // The map takes a turn of the event loop to come back, as the real one does once loaded.
  const you = [];
  const map = {
    setYou(position) {
      you.push(position);
      return position ? { shown: true, distanceM: 0 } : null;
    },
  };
  const getMap = () => new Promise((resolve) => setImmediate(() => resolve(map)));
  const showMe = mountShowMe({ button, status, getMap, announce: () => {}, routes: ['23'], now: () => clock });
  return {
    showMe, geolocation, status, button, storage,
    click: () => listeners.get('button:click')(),
    // Where the map has the visitor now: the last setYou call.
    onMap: () => you.at(-1) ?? null,
    calls: you,
    advance: (ms) => { clock += ms; },
    settle: () => new Promise((resolve) => setImmediate(() => setImmediate(resolve))),
  };
}

test('Show me asks the browser for a fresh, precise position', () => {
  const p = page();
  p.click();
  assert.equal(p.geolocation.options.enableHighAccuracy, true);
  assert.equal(p.geolocation.options.maximumAge, 0);
});

test('on, off, and on again: the visitor is on the map each time it is on', async () => {
  const p = page();
  p.click();
  p.geolocation.report(HOME);
  await p.settle();
  assert.deepEqual(p.onMap(), HOME);
  assert.equal(p.status.textContent, 'You\'re on the map.');

  p.click(); // off
  await p.settle();
  assert.equal(p.onMap(), null);
  assert.equal(p.button.textContent, 'Show me');

  p.click(); // on again: the last position comes back at once, before the browser reports
  await p.settle();
  assert.deepEqual(p.onMap(), HOME);
  assert.equal(p.status.textContent, 'You\'re on the map.');
});

test('a position still on its way when Show me is turned off and on doesn\'t undo the new session', async () => {
  const p = page();
  p.click();
  p.geolocation.report(HOME); // in flight: the map hasn't come back yet
  p.click(); // off
  p.click(); // on again, before either finishes
  await p.settle();
  await p.settle();
  assert.deepEqual(p.onMap(), HOME, 'the map has the visitor');
  assert.equal(p.status.textContent, 'You\'re on the map.');
  assert.equal(p.button.textContent, 'Stop showing me');
});

test('a position still on its way when Show me is turned off is never drawn', async () => {
  const p = page();
  p.click();
  p.geolocation.report(HOME);
  p.click(); // off before the map comes back
  await p.settle();
  await p.settle();
  assert.equal(p.onMap(), null);
  assert.equal(p.status.hidden, true);
});

test('on again after a while: the old position comes off until the browser reports', async () => {
  const p = page();
  p.click();
  p.geolocation.report(HOME);
  await p.settle();
  p.advance(LOCATE_MAX_AGE_MS + 1);
  p.click(); // off
  p.click(); // on at once, but the last position is too old to reuse
  await p.settle();
  await p.settle();
  assert.equal(p.onMap(), null);
  assert.equal(p.status.textContent, 'Finding you…');
  const moved = { lon: -75.17, lat: 40.03 };
  p.geolocation.report(moved);
  await p.settle();
  assert.deepEqual(p.onMap(), moved);
});

test('a timeout after the visitor is on the map keeps them there', async () => {
  const p = page();
  p.click();
  p.geolocation.report(HOME);
  await p.settle();
  p.geolocation.fail(ERROR.TIMEOUT); // standing still: no new position within the timeout
  await p.settle();
  assert.deepEqual(p.onMap(), HOME);
  assert.equal(p.button.textContent, 'Stop showing me');
  assert.equal(p.status.textContent, 'You\'re on the map.');
  const moved = { lon: -75.17, lat: 40.03 };
  p.geolocation.report(moved); // the watch carries on
  await p.settle();
  assert.deepEqual(p.onMap(), moved);
});

test('a timeout before any position turns Show me off and says so', async () => {
  const p = page();
  p.click();
  p.geolocation.fail(ERROR.TIMEOUT);
  await p.settle();
  assert.equal(p.button.textContent, 'Show me');
  assert.equal(p.status.textContent, 'Couldn\'t find your location in time. Try again.');
  assert.equal(p.storage.get(SHOW_ME_KEY), '1'); // still wanted next time
});

test('location refused, even after a position, turns Show me off and forgets it', async () => {
  const p = page();
  p.click();
  p.geolocation.report(HOME);
  await p.settle();
  p.geolocation.fail(ERROR.PERMISSION_DENIED);
  await p.settle();
  assert.equal(p.onMap(), null);
  assert.equal(p.button.textContent, 'Show me');
  assert.equal(p.storage.has(SHOW_ME_KEY), false);
  assert.match(p.status.textContent, /^Location is off for this page/);
});
