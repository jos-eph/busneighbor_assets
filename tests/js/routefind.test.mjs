// The route finder and the 404 page's advice.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  findRoute, normalizeQuery, notFoundAdvice, mountFinder, showNoRoute, routeIndexLoader,
} from '../../routefind.js';

const INDEX = [
  { id: 'T5', name: '13th St to 80th St/Eastwick', former: ['36'] },
  { id: '23', name: '11th-Market to Chestnut Hill', former: [] },
  { id: 'D1', name: '69th Street Transit Center to Media (Route 101)', former: ['101'] },
  { id: '81', name: 'Broad-Erie to Cheltenham-Ogontz', former: ['XH'] },
  { id: '90', name: 'A', former: ['77X'] },
  { id: '91', name: 'B', former: ['77X'] },
];

test('findRoute matches ids, then former numbers', () => {
  const cases = [
    ['23', '23'], [' Route 23 ', '23'], ['rt t5', 'T5'], ['#T5', 'T5'], ['t5', 'T5'],
    ['route #23', '23'], ['rt23', '23'], ['Rte. 23', '23'], ['36', 'T5'], ['101', 'D1'],
    ['xh', '81'],
  ];
  for (const [query, id] of cases) assert.deepEqual(findRoute(query, INDEX), { id }, query);
});

test('findRoute returns null for nothing, an unknown route, or an ambiguous former number', () => {
  for (const query of ['999', '', '   ', '#', '77X', null, undefined]) {
    assert.equal(findRoute(query, INDEX), null, String(query));
  }
});

test('normalizeQuery keeps ids that only start like the word route', () => {
  assert.equal(normalizeQuery('R'), 'R');
  assert.equal(normalizeQuery('route'), 'ROUTE');
});

test('notFoundAdvice: each kind', () => {
  assert.deepEqual(notFoundAdvice('/route/t5', INDEX), { kind: 'redirect', id: 'T5' });
  assert.deepEqual(notFoundAdvice('/route/T5/', INDEX), { kind: 'redirect', id: 'T5' });
  assert.deepEqual(notFoundAdvice('/route/36', INDEX), { kind: 'renamed', id: 'T5', former: '36' });
  assert.deepEqual(notFoundAdvice('/route/xh', INDEX), { kind: 'renamed', id: '81', former: 'XH' });
  assert.deepEqual(notFoundAdvice('/route/999', INDEX), { kind: 'unknown-route', query: '999' });
  assert.deepEqual(notFoundAdvice('/route/77X', INDEX), { kind: 'unknown-route', query: '77X' });
  for (const path of ['/nothing.html', '/route/', '/route/a/b', '/route/%E0%A4%A', '/route/<b>', '']) {
    assert.deepEqual(notFoundAdvice(path, INDEX), { kind: 'page' }, path);
  }
});

class FakeNode {
  constructor(tag, text = '') {
    this.tag = tag;
    this.textContent = text;
    this.children = [];
  }

  replaceChildren(...nodes) {
    this.children = nodes;
    this.textContent = nodes.map((n) => n.textContent).join('');
  }
}

function fakePage(value) {
  const listeners = {};
  const assigned = [];
  const input = { value };
  const status = new FakeNode('p');
  let submitted = 0;
  const form = {
    querySelector: (selector) => (selector.startsWith('input') ? input : status),
    addEventListener: (type, fn) => { listeners[type] = fn; },
    submit: () => { submitted += 1; },
  };
  const doc = {
    createElement: (tag) => new FakeNode(tag),
    createTextNode: (text) => new FakeNode('#text', text),
    defaultView: { location: { assign: (url) => assigned.push(url) } },
  };
  const submit = () => listeners.submit({ preventDefault() {} });
  return { form, doc, input, status, assigned, submit, submitted: () => submitted };
}

test('mountFinder goes to the route a visitor types', async () => {
  const page = fakePage('36');
  mountFinder(page.form, INDEX, page.doc);
  await page.submit();
  assert.deepEqual(page.assigned, ['/route/T5']);
  assert.equal(page.status.textContent, '');
});

test('mountFinder says when there is no such route, as text', async () => {
  const page = fakePage('<img src=x>');
  mountFinder(page.form, async () => INDEX, page.doc);
  await page.submit();
  assert.deepEqual(page.assigned, []);
  assert.equal(page.status.textContent, 'No route <img src=x>. See all routes.');
  assert.equal(page.status.children[0].tag, '#text');
  assert.equal(page.status.children[1].href, '/routes.html');
});

test('mountFinder asks for a route when the box is empty', async () => {
  const page = fakePage('  ');
  mountFinder(page.form, INDEX, page.doc);
  await page.submit();
  assert.equal(page.status.textContent, 'Type a route, like 23 or T5. See all routes.');
});

test('mountFinder falls back to the plain form when the list cannot load', async () => {
  const page = fakePage('23');
  mountFinder(page.form, async () => { throw new Error('offline'); }, page.doc);
  await page.submit();
  assert.equal(page.submitted(), 1);
  assert.deepEqual(page.assigned, []);
});

test('showNoRoute replaces what was there', () => {
  const page = fakePage('');
  showNoRoute(page.status, '1', page.doc);
  showNoRoute(page.status, '2', page.doc);
  assert.equal(page.status.textContent, 'No route 2. See all routes.');
});

test('routeIndexLoader fetches once, and again after a failure', async () => {
  const calls = [];
  let fail = true;
  const fetchImpl = async (url) => {
    calls.push(url);
    if (fail) return { ok: false, status: 503 };
    return { ok: true, json: async () => INDEX };
  };
  const load = routeIndexLoader(fetchImpl);
  await assert.rejects(load());
  fail = false;
  assert.equal((await load()).length, INDEX.length);
  await load();
  assert.deepEqual(calls, ['/route-index.json', '/route-index.json']);
});
