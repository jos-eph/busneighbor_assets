import { test } from 'node:test';
import assert from 'node:assert/strict';
import { goPageModel, mergeRouteData } from '../../gopage.js';

const offered = ['17', '21', '23', '47', '52'];

test('Share my bus: one bus, its route first, named in the title and the app section', () => {
  const m = goPageModel('?routes=47&track=47:3582', offered);
  assert.equal(m.title, 'SEPTA Bus 3582 on Route 47');
  assert.equal(m.subtitle, 'Someone shared this bus with you.');
  assert.equal(m.appHeading, 'Follow bus 3582 in BusNeighbor');
  assert.equal(m.badge, '47');
  assert.deepEqual(m.routes, ['47']);
  assert.deepEqual(m.track, [{ route: '47', vehicle: '3582' }]);
  assert.equal(m.href, 'busneighbor://go?routes=47&track=47:3582');
  assert.match(m.hint, /adds the bus to your map/);
});

test('a tracking link that also carries other routes lists the bus\'s route first', () => {
  const m = goPageModel('?routes=23,47&track=47:3582', offered);
  assert.deepEqual(m.routes, ['47', '23']);
  assert.equal(m.badge, '47');
});

test('several buses: a plural title, no single badge when their routes differ', () => {
  const m = goPageModel('?track=47:3582,21:1234', offered);
  assert.equal(m.title, 'Shared SEPTA buses on Routes 47 and 21');
  assert.equal(m.badge, null);
  assert.equal(m.appHeading, 'Follow these buses in BusNeighbor');
});

test('route links: one route or several, in the link\'s order; unknown routes dropped', () => {
  assert.equal(goPageModel('?routes=23', offered).title, 'Route 23');
  const m = goPageModel('?routes=52,99,23,17', offered);
  assert.equal(m.title, 'Routes 52, 23, and 17');
  assert.deepEqual(m.routes, ['52', '23', '17']);
  assert.equal(m.badge, null);
  assert.equal(m.appHeading, 'Track these routes in BusNeighbor');
});

test('broken or empty links show the problem and nothing live', () => {
  for (const search of ['?routes=%3Cb%3E', '?routes=47&track=nope', '', '?routes=99']) {
    const m = goPageModel(search, offered);
    assert.equal(m.href, null, search);
    assert.deepEqual(m.routes, [], search);
    assert.equal(m.appHeading, 'Get BusNeighbor', search);
  }
});

test('without the route list, the link still opens the app but nothing is live', () => {
  const m = goPageModel('?routes=47&track=47:3582', null);
  assert.deepEqual(m.routes, []);
  assert.ok(m.href);
});

test('mergeRouteData: page order, missing files skipped, tracked buses only on loaded routes', () => {
  const file = (id, noun = 'bus') => ({
    routes: [id], vehicleNoun: noun, directions: { [id]: { 0: 'Eastbound' } }, terminals: { [id]: { 0: 'End' } },
    stopOrder: { [id]: { 0: ['1'] } }, stopNames: { [`s${id}`]: `Stop ${id}` }, lines: { [id]: ['x'] },
    scheduleUrls: { [id]: `u${id}` },
  });
  const track = [{ route: '47', vehicle: '1' }, { route: '21', vehicle: '2' }];
  const m = mergeRouteData(['47', '21', '23'], [file('47'), null, file('23')], track);
  assert.deepEqual(m.routes, ['47', '23']);
  assert.deepEqual(Object.keys(m.directions).sort(), ['23', '47']);
  assert.deepEqual(m.stopNames, { s47: 'Stop 47', s23: 'Stop 23' });
  assert.deepEqual(m.track, [{ route: '47', vehicle: '1' }]);
  assert.equal(m.vehicleNoun, 'bus');
  assert.equal(mergeRouteData(['T1'], [file('T1', 'trolley')], []).vehicleNoun, 'trolley');
});
