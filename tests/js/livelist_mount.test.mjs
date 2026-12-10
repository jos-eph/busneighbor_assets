// mountLiveList against a minimal fake document and an injected clock: when the list fetches,
// when it pauses, and which buttons it shows.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mountLiveList, STATES } from '../../livelist.js';
import { parseLiveSettings, DEFAULT_SETTINGS } from '../../livesettings.js';
import { feed, header, vehicleEntity } from './helpers/pb_encode.mjs';

const T = 1_796_875_378; // 2026-12-09 11:02:58 PM in Philadelphia
const SECOND_MS = 1_000;
const VEHICLES_URL = 'test:vehicles';
const ALERTS_URL = 'test:alerts';
const PART_SELECTORS = [
  '.live-ticker', '.live-ticker-text', '.live-ticker-bar span', '.live-refresh', '.live-resume',
  '.live-announce', '.live-error', '.live-error-text', '.live-retry', '.live-alerts', '.live-body',
  '.live-tracked',
];

class FakeElement {
  constructor(tag) {
    this.tagName = tag;
    this.className = '';
    this.hidden = false;
    this.dataset = {};
    this.style = {};
    this.children = [];
    this.attributes = new Map();
    this.listeners = new Map();
    this.text = '';
    const classes = new Set();
    this.classList = {
      toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)),
      contains: (name) => classes.has(name),
    };
  }

  get textContent() { return this.text; }
  set textContent(value) { this.text = String(value); this.children = []; }
  get firstChild() { return this.children[0] ?? null; }
  append(...nodes) { this.children.push(...nodes); }
  prepend(...nodes) { this.children.unshift(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  removeAttribute(name) { this.attributes.delete(name); }
  addEventListener(type, fn) { this.listeners.set(type, fn); }
  removeEventListener(type) { this.listeners.delete(type); }
  click() { this.listeners.get('click')?.({ target: this }); }
  querySelectorAll() { return []; }
  // Class selectors only ('.live-where'), depth first, as the rendered rows need.
  querySelector(selector) {
    for (const child of this.children) {
      if (typeof child === 'string') continue;
      if (child.className.split(' ').includes(selector.slice(1))) return child;
      const found = child.querySelector(selector);
      if (found) return found;
    }
    return null;
  }
  closest() { return null; }
  contains() { return false; }
  focus() {}
}

/** A window in front, a section with every part, and a clock that runs timers in order. */
function harness(settings, { track = [], vehicles = [] } = {}) {
  const timers = new Map();
  let nextId = 1;
  let now = T * SECOND_MS;
  const clock = {
    now: () => now,
    setTimeout(fn, ms) { const id = nextId++; timers.set(id, { at: now + ms, fn }); return id; },
    clearTimeout(id) { timers.delete(id); },
  };
  const viewListeners = new Map();
  const view = {
    addEventListener(type, fn) { viewListeners.set(type, fn); },
    removeEventListener(type) { viewListeners.delete(type); },
  };
  const docListeners = new Map();
  let focused = true;
  const doc = {
    visibilityState: 'visible',
    hasFocus: () => focused,
    defaultView: view,
    createElement: (tag) => new FakeElement(tag),
    addEventListener(type, fn) { docListeners.set(type, fn); },
    removeEventListener(type) { docListeners.delete(type); },
  };
  const parts = Object.fromEntries(PART_SELECTORS.map((selector) => [selector, new FakeElement('div')]));
  const root = new FakeElement('section');
  root.ownerDocument = doc;
  root.querySelector = (selector) => parts[selector] ?? null;

  const fetched = [];
  const fetchBytes = async (url) => {
    fetched.push(url);
    return feed(header(Math.floor(now / SECOND_MS)), ...vehicles.map(vehicleEntity));
  };
  // Lets a fetch's promise chain settle between timers.
  const settle = () => new Promise((resolve) => setImmediate(resolve));

  globalThis.document = doc;
  const list = mountLiveList(root, {
    routes: ['23'], directions: { 23: { 0: 'Southbound', 1: 'Northbound' } },
    feeds: { vehicles: VEHICLES_URL, alerts: ALERTS_URL }, fetchBytes, clock, settings, track,
  });

  return {
    root,
    part: (selector) => parts[selector],
    vehicleFetches: () => fetched.filter((url) => url === VEHICLES_URL).length,
    settle,
    async advance(ms) {
      const until = now + ms;
      for (;;) {
        const due = [...timers.entries()].filter(([, t]) => t.at <= until).sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        timers.delete(due[0]);
        now = due[1].at;
        due[1].fn();
        await settle();
      }
      now = until;
    },
    async blur() { focused = false; viewListeners.get('blur')(); await settle(); },
    async focus() { focused = true; viewListeners.get('focus')(); await settle(); },
    destroy: () => list.destroy(),
  };
}

const withRefreshButton = parseLiveSettings({ refreshButton: true }).settings;
const withoutRefreshButton = parseLiveSettings({ refreshButton: false }).settings;

test('mount: no fetches while behind another window, then exactly one on return', async () => {
  const page = harness(withRefreshButton);
  await page.settle();
  assert.equal(page.vehicleFetches(), 1);
  await page.blur();
  await page.advance(60 * SECOND_MS);
  assert.equal(page.vehicleFetches(), 1);
  await page.focus();
  assert.equal(page.vehicleFetches(), 2);
  await page.advance(SECOND_MS);
  assert.equal(page.vehicleFetches(), 2);
  page.destroy();
});

test('mount: a blur marks the section as in the background', async () => {
  const page = harness(withRefreshButton);
  await page.settle();
  assert.equal(page.root.dataset.activity, 'foreground');
  await page.blur();
  assert.equal(page.root.dataset.activity, 'background');
  page.destroy();
});

test('mount: two Refresh presses 2 s apart fetch once', async () => {
  const page = harness(withRefreshButton);
  await page.settle();
  const before = page.vehicleFetches();
  page.part('.live-refresh').click();
  await page.settle();
  await page.advance(2 * SECOND_MS);
  page.part('.live-refresh').click();
  await page.advance(SECOND_MS);
  assert.equal(page.vehicleFetches() - before, 1);
  page.destroy();
});

test('mount: refreshButton false hides Refresh and Try again', async () => {
  const page = harness(withoutRefreshButton);
  await page.settle();
  assert.equal(page.part('.live-refresh').hidden, true);
  assert.equal(page.part('.live-retry').hidden, true);
  page.destroy();

  const shown = harness(withRefreshButton);
  await shown.settle();
  assert.equal(shown.part('.live-refresh').hidden, false);
  assert.equal(shown.part('.live-retry').hidden, false);
  shown.destroy();
});

for (const [name, settings] of [['Refresh button on', withRefreshButton], ['Refresh button off', withoutRefreshButton]]) {
  test(`mount: untouched for the idle pause, then Resume fetches once (${name})`, async () => {
    const page = harness(settings);
    await page.settle();
    await page.advance(settings.idlePauseMs);
    assert.equal(page.root.dataset.state, STATES.paused);
    assert.equal(page.part('.live-resume').hidden, false);
    const paused = page.vehicleFetches();
    await page.advance(settings.idlePauseMs);
    assert.equal(page.vehicleFetches(), paused);
    page.part('.live-resume').click();
    await page.settle();
    assert.equal(page.vehicleFetches(), paused + 1);
    assert.notEqual(page.root.dataset.state, STATES.paused);
    page.destroy();
  });
}

test('mount: the built-in defaults keep the Refresh button', () => {
  assert.equal(DEFAULT_SETTINGS.refreshButton, true);
});

// Everything a fake element would read as text, its own and its children's.
const textOf = (node) => (typeof node === 'string' ? node : node.text + node.children.map(textOf).join(''));

test('mount: the shared vehicle\'s card has no age, which would stand still between refreshes', async () => {
  const shared = { id: '3582', label: '3582', routeId: '23', directionId: 0, lat: 40, lon: -75.1, timestamp: T };
  const page = harness(withoutRefreshButton, { track: [{ route: '23', vehicle: '3582' }], vehicles: [shared] });
  await page.settle();
  const cards = page.part('.live-tracked').children;
  assert.equal(cards.length, 1);
  const text = textOf(cards[0]);
  assert.match(text, /Bus 3582/);
  assert.match(text, /Route 23 · Southbound/);
  assert.doesNotMatch(text, /\bago\b|\bold\b| s\b/);
  page.destroy();
});
