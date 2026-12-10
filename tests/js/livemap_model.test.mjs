import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  abbreviate, ABBREVIATIONS, splitStyleLayers, decodePolyline, routesExtent, basemapFor,
  markerPointing, markerSvg, markerHalf, mapLabel, MARKER, youMarkerSvg, distanceToExtentM, extendExtent,
  milesText, YOU_MAX_DISTANCE_M,
  markerOffset,
} from '../../livemap_model.js';

const style = (name) => JSON.parse(readFileSync(new URL(`../../map_styles/style.${name}.json`, import.meta.url)));
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} ≉ ${b}`);
const colors = { fill: '#c2410c', tracked: '#0645ad', edge: '#ffffff', background: '#f1f1ee', text: '#1a1a1a' };

test('basemapFor: quiet dark in dark mode, quiet light in light', () => {
  assert.equal(basemapFor(true), 'quiet-dark');
  assert.equal(basemapFor(false), 'quiet-light');
});

test('abbreviate: the app\'s TextAbbreviator cases (last word only)', () => {
  assert.equal(abbreviate('Some Road'), 'Some Rd');
  assert.equal(abbreviate('Some Crescent'), 'Some Cres');
  assert.equal(abbreviate('Crescent Road'), 'Crescent Rd');
  assert.equal(abbreviate('Road Road'), 'Road Rd');
  assert.equal(abbreviate('Walnut Street'), 'Walnut St');
  assert.equal(abbreviate('Street of Dreams'), 'Street of Dreams');
  assert.equal(abbreviate('constructor'), 'constructor');
  assert.equal(abbreviate(42), 42);
  assert.equal(abbreviate(undefined), undefined);
});

test('ABBREVIATIONS has the app table\'s 46 words', () => {
  assert.equal(Object.keys(ABBREVIATIONS).length, 46);
});

test('splitStyleLayers: shapes and names apart, no background, nothing lost', () => {
  for (const name of ['quiet-light', 'quiet-dark']) {
    const s = style(name);
    const { baseIds, nameIds } = splitStyleLayers(s);
    const byId = Object.fromEntries(s.layers.map((l) => [l.id, l]));
    assert.ok(baseIds.every((id) => !['symbol', 'background'].includes(byId[id].type)));
    assert.ok(nameIds.every((id) => byId[id].type === 'symbol'));
    assert.ok(nameIds.length > 0 && baseIds.length > 0);
    const other = s.layers.filter((l) => l.type !== 'background').map((l) => l.id);
    assert.deepEqual([...baseIds, ...nameIds].sort(), other.sort());
  }
});

test('decodePolyline: Google\'s documented example', () => {
  const points = decodePolyline('_p~iF~ps|U_ulLnnqC_mqNvxq`@');
  assert.deepEqual(points, [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]]);
  assert.throws(() => decodePolyline('_p~iF~ps|U_'), /Truncated/);
});

test('routesExtent: padded box around every line; null when empty', () => {
  const box = routesExtent([[[-75.2, 39.9], [-75.1, 40.0]], [[-75.15, 40.1]]], 0.01);
  [-75.21, 39.89, -75.09, 40.11].forEach((v, i) => near(box[i], v));
  assert.equal(routesExtent([], 0.01), null);
  assert.equal(routesExtent([[]], 0.01), null);
});

test('markerPointing: compass words point their own way; others by the group\'s order', () => {
  assert.equal(markerPointing('Northbound', 1), 'up');
  assert.equal(markerPointing('Southbound', 0), 'down');
  assert.equal(markerPointing('Eastbound', 0), 'right');
  assert.equal(markerPointing('Westbound', 1), 'left');
  assert.equal(markerPointing('Inbound', 0), 'down');
  assert.equal(markerPointing('Outbound', 1), 'up');
  assert.equal(markerPointing('Loop', 2), null);
  assert.equal(markerPointing(null, -1), null);
});

test('markerSvg: a 14 px dot with a white edge and a rotated triangle', () => {
  const svg = markerSvg({ pointing: 'down', stale: false }, colors);
  assert.match(svg, /<circle r="7" fill="#c2410c" stroke="#ffffff" stroke-width="2"\/>/);
  assert.match(svg, /<polygon [^>]*fill="#ffffff" transform="rotate\(0\)"/);
  assert.match(markerSvg({ pointing: 'up', stale: false }, colors), /rotate\(180\)/);
  assert.match(markerSvg({ pointing: 'right', stale: false }, colors), /rotate\(270\)/);
  assert.doesNotMatch(markerSvg({ pointing: null, stale: false }, colors), /polygon/);
  assert.match(svg, /aria-hidden="true"/);
  assert.equal(markerHalf({}), MARKER.diameter / 2 + MARKER.edge);
});

test('markerSvg: stale is hollow and dashed; the shared bus is larger in its own color', () => {
  const stale = markerSvg({ pointing: 'down', stale: true }, colors);
  assert.match(stale, /<circle r="7" fill="#f1f1ee" stroke="#c2410c" stroke-width="2" stroke-dasharray="2 2"\/>/);
  assert.match(stale, /<polygon [^>]*fill="#c2410c"/);
  const tracked = markerSvg({ pointing: 'down', stale: false, tracked: true }, colors);
  assert.match(tracked, /<circle r="10" fill="#0645ad" stroke="#ffffff" stroke-width="3"\/>/);
});

test('markerSvg: route labels only when asked, escaped', () => {
  assert.doesNotMatch(markerSvg({ pointing: 'down', stale: false }, colors), /<text/);
  assert.match(markerSvg({ pointing: 'down', stale: false, label: 'L1<' }, colors), />L1&#60;<\/text>/);
});

test('mapLabel: one and several, buses and trolleys, pointing at the list below', () => {
  assert.equal(mapLabel(['23'], 6), 'Map of Route 23 showing 6 buses. The list below has the same information.');
  assert.equal(mapLabel(['23'], 1), 'Map of Route 23 showing 1 bus. The list below has the same information.');
  assert.equal(mapLabel(['10', '15'], 2, 'trolley'), 'Map of Routes 10, 15 showing 2 trolleys. The list below has the same information.');
});

test('markerSvg: a vehicle picked in the list is larger and ringed in the text color', () => {
  const picked = markerSvg({ pointing: 'down', stale: false, selected: true }, colors);
  assert.match(picked, /<circle r="10" fill="#c2410c" stroke="#ffffff" stroke-width="3"\/>/);
  assert.match(picked, /<circle r="16.25" fill="none" stroke="#1a1a1a" stroke-width="2.5"\/>/);
  assert.equal(markerHalf({ selected: true }), 10 + 3 + MARKER.ringGap + MARKER.ringWidth);
  // The ring comes first, so the marker draws over it.
  assert.ok(picked.indexOf('fill="none"') < picked.indexOf('fill="#c2410c"'));
});

test('youMarkerSvg: a dot in the text color with a halo and the word You', () => {
  const svg = youMarkerSvg(colors);
  assert.match(svg, /fill="#1a1a1a" fill-opacity="0.18"/);
  assert.match(svg, />You<\/text>/);
  assert.match(svg, /aria-hidden="true"/);
});

test('distanceToExtentM: zero inside, meters to the nearest edge outside', () => {
  const box = [-75.2, 39.9, -75.1, 40.1];
  assert.equal(distanceToExtentM([-75.15, 40.0], box), 0);
  // 0.01 degree of latitude is about 1,112 m.
  assert.ok(Math.abs(distanceToExtentM([-75.15, 40.11], box) - 1112) < 5);
  // 0.05 degree of longitude at 40° N is about 4,260 m: inside the 3-mile limit.
  const east = distanceToExtentM([-75.05, 40.0], box);
  assert.ok(Math.abs(east - 4260) < 20 && east < YOU_MAX_DISTANCE_M);
  assert.deepEqual(extendExtent(box, [-75.05, 40.2]), [-75.2, 39.9, -75.05, 40.2]);
});

test('milesText: tenths under 10 miles, whole miles after', () => {
  assert.equal(milesText(1609.344), '1 mile');
  assert.equal(milesText(644), '0.4 miles');
  assert.equal(milesText(15_000), '9.3 miles');
  assert.equal(milesText(40_000), '25 miles');
});

test('mapLabel: names the highlighted vehicle and the visitor', () => {
  assert.equal(mapLabel(['23'], 6, 'bus', { selected: '8472' }), 'Map of Route 23 showing 6 buses, with bus 8472 highlighted. The list below has the same information.');
  assert.equal(mapLabel(['23'], 6, 'bus', { selected: '8472', you: true }), 'Map of Route 23 showing 6 buses, with bus 8472 highlighted and your location. The list below has the same information.');
  assert.equal(mapLabel(['23'], 6, 'bus', { you: true }), 'Map of Route 23 showing 6 buses, with your location. The list below has the same information.');
});

test('markerOffset puts the dot, not the middle of a labeled marker, on the position', () => {
  // An overlay is centered on its element; the dot sits height / 2 from the element's left edge.
  const dotX = (width, height) => -width / 2 + markerOffset(width, height)[0] + height / 2;
  assert.deepEqual(markerOffset(24, 24), [0, 0]);
  for (const svg of [youMarkerSvg(colors), markerSvg({ pointing: 'up', stale: false, label: '47' }, colors)]) {
    const width = Number(svg.match(/ width="([\d.]+)"/)[1]);
    const height = Number(svg.match(/ height="([\d.]+)"/)[1]);
    assert.ok(width > height, 'a labeled marker is wider than tall');
    assert.equal(dotX(width, height), 0);
  }
});
