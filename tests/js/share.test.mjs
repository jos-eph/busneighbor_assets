// Share buttons: the share sheet, the clipboard, or the link to copy by hand, and the links
// they make.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  shareLink, busShareUrl, goShareUrl, routeShareUrl, highlightedVehicle, mountShareButtons,
} from '../../share.js';
import { goPageModel } from '../../gopage.js';
import { parseTrack, parseRoutes } from '../../routelink.js';

class FakeNode {
  constructor(tag, text = '') {
    this.tag = tag;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.hidden = true;
    this.focused = false;
    this.selected = false;
  }

  replaceChildren(...nodes) {
    this.children = nodes;
    this.textContent = nodes.map((n) => n.textContent ?? '').join('');
  }

  setAttribute(name, value) { this.attributes[name] = value; }

  addEventListener(type, fn) { this.listeners[type] = fn; }

  focus() { this.focused = true; }

  select() { this.selected = true; }
}

function statusRegion() {
  const doc = {
    createElement: (tag) => new FakeNode(tag),
    createTextNode: (text) => new FakeNode('#text', text),
  };
  const status = new FakeNode('p');
  status.ownerDocument = doc;
  return status;
}

const LINK = { title: 'Route 23', url: 'https://bus.dydx.org/route/23' };

test('the share sheet, when there is one', async () => {
  const shared = [];
  const status = statusRegion();
  const nav = { share: async (data) => shared.push(data), clipboard: { writeText: async () => assert.fail() } };
  assert.equal(await shareLink(LINK, nav, status), 'shared');
  assert.deepEqual(shared, [LINK]);
  assert.equal(status.textContent, '');
});

test('closing the share sheet says nothing', async () => {
  const status = statusRegion();
  const abort = Object.assign(new Error('closed'), { name: 'AbortError' });
  const nav = { share: async () => { throw abort; }, clipboard: { writeText: async () => assert.fail() } };
  assert.equal(await shareLink(LINK, nav, status), 'canceled');
  assert.equal(status.textContent, '');
});

test('a refused share sheet falls back to the clipboard', async () => {
  const copied = [];
  const status = statusRegion();
  const refused = Object.assign(new Error('no'), { name: 'NotAllowedError' });
  const nav = { share: async () => { throw refused; }, clipboard: { writeText: async (t) => copied.push(t) } };
  assert.equal(await shareLink(LINK, nav, status), 'copied');
  assert.deepEqual(copied, [LINK.url]);
});

test('the clipboard only', async () => {
  const copied = [];
  const status = statusRegion();
  assert.equal(await shareLink(LINK, { clipboard: { writeText: async (t) => copied.push(t) } }, status), 'copied');
  assert.deepEqual(copied, [LINK.url]);
  assert.equal(status.textContent, 'Link copied.');
});

test('neither: the link in a selected text field', async () => {
  const status = statusRegion();
  assert.equal(await shareLink(LINK, {}, status), 'shown');
  const [text, field] = status.children;
  assert.equal(text.textContent, 'Copy this link. ');
  assert.equal(field.value, LINK.url);
  assert.equal(field.readOnly, true);
  assert.equal(field.attributes['aria-label'], 'Link to copy');
  assert.ok(field.focused && field.selected);
});

test('a refused clipboard shows the field', async () => {
  const status = statusRegion();
  const nav = { clipboard: { writeText: async () => { throw new Error('denied'); } } };
  assert.equal(await shareLink(LINK, nav, status), 'shown');
});

test('route links are the canonical address', () => {
  assert.equal(routeShareUrl('T5'), 'https://bus.dydx.org/route/T5');
});

test('a bus link opens the same bus on /go', () => {
  const url = busShareUrl('47', '3582');
  assert.equal(url, 'https://bus.dydx.org/go?routes=47&track=47:3582');
  const search = new URL(url).search;
  assert.deepEqual(parseRoutes(search).routes, ['47']);
  assert.deepEqual(parseTrack(search).pairs, [{ route: '47', vehicle: '3582' }]);
  const model = goPageModel(search, ['23', '47']);
  assert.deepEqual(model.track, [{ route: '47', vehicle: '3582' }]);
  assert.deepEqual(model.routes, ['47']);
});

test('no bus link for a vehicle id the link format can not carry', () => {
  assert.equal(busShareUrl('47', 'ABC'), null);
  assert.equal(busShareUrl('47', '123456'), null);
  assert.equal(busShareUrl('<b>', '3582'), null);
});

test('/go shares only what passed validation', () => {
  const model = goPageModel('?routes=23,ZZZ', ['23', '47']);
  assert.equal(goShareUrl(model), 'https://bus.dydx.org/go?routes=23');
  const tracked = goPageModel('?routes=23&track=47:3582,ZZZ:1', ['23', '47']);
  assert.equal(goShareUrl(tracked), 'https://bus.dydx.org/go?routes=47,23&track=47:3582');
  assert.equal(goShareUrl(goPageModel('?routes=ZZZ', ['23'])), null);
  assert.equal(goShareUrl(null), null);
});

test('highlightedVehicle reads the selected pin', () => {
  const pins = [{ routeId: '23', id: '8631' }, { routeId: '23', id: '8632' }];
  assert.deepEqual(highlightedVehicle({ selected: '23/8632', pins }), { route: '23', vehicle: '8632' });
  assert.equal(highlightedVehicle({ selected: '23/9999', pins }), null);
  assert.equal(highlightedVehicle({ selected: null, pins }), null);
});

function fakeSection() {
  const nodes = {
    '.live-share-status.for-page': statusRegion(),
    '.live-share-status.for-bus': statusRegion(),
    '[data-share="route"]': new FakeNode('button'),
    '[data-share="bus"]': new FakeNode('button'),
    '[data-share="go"]': null,
  };
  return { nodes, section: { ownerDocument: { title: 'Route 23 page' }, querySelector: (s) => nodes[s] ?? null } };
}

test('the bus button shows only while a reporting bus is highlighted', async () => {
  const { nodes, section } = fakeSection();
  let update;
  const liveList = { onUpdate: (fn) => { update = fn; } };
  const shared = [];
  const nav = { share: async (data) => shared.push(data) };
  mountShareButtons(section, { routeId: '23', liveList, vehicleNoun: 'trolley', nav });
  const bus = nodes['[data-share="bus"]'];
  const route = nodes['[data-share="route"]'];
  assert.equal(route.hidden, false);
  update({ selected: null, pins: [] });
  assert.equal(bus.hidden, true);
  update({ selected: '23/8631', pins: [{ routeId: '23', id: '8631' }] });
  assert.equal(bus.hidden, false);
  await bus.listeners.click();
  assert.deepEqual(shared.at(-1), { title: 'Trolley 8631 on Route 23', url: 'https://bus.dydx.org/go?routes=23&track=23:8631' });
  // The bus left the feed: the list drops the highlight and the button goes.
  update({ selected: null, pins: [] });
  assert.equal(bus.hidden, true);
  await route.listeners.click();
  assert.deepEqual(shared.at(-1), { title: 'Route 23 page', url: 'https://bus.dydx.org/route/23' });
});
