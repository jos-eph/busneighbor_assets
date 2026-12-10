import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { decodeFeed, FeedDecodeError } from '../../gtfsrt.js';
import { feed, header, vehicleEntity, alertEntity, vint, str, f32, f64, msg, bytes } from './helpers/pb_encode.mjs';

const T = 1_796_875_378;

test('decodes the vehicle fields the list and map use', () => {
  const out = decodeFeed(feed(header(T),
    vehicleEntity({ id: '8123', label: '8123', routeId: '23', directionId: 1, lat: 40.05, lon: -75.18, stopId: '17213', status: 1, timestamp: T - 20 }),
    vehicleEntity({ id: '8410', routeId: '23', directionId: 0, lat: 39.98, lon: -75.15, status: 2, timestamp: T - 45 })));
  assert.equal(out.headerTimestamp, T);
  assert.equal(out.vehicles.length, 2);
  const [a, b] = out.vehicles;
  assert.deepEqual({ ...a, lat: Math.round(a.lat * 100) / 100, lon: Math.round(a.lon * 100) / 100 }, {
    id: '8123', label: '8123', routeId: '23', directionId: 1, lat: 40.05, lon: -75.18,
    stopId: '17213', status: 'stopped', timestamp: T - 20,
  });
  assert.equal(b.label, null);
  assert.equal(b.status, 'in-transit');
  assert.equal(b.stopId, null);
});

test('decodes alerts: routes, English text, and active periods', () => {
  const out = decodeFeed(feed(header(T), alertEntity({
    id: 'D1', routeIds: ['23', '47', '23'],
    header: [['Desvío', 'es'], ['Detour', 'en']],
    description: [['Via 8th St']],
    periods: [[T - 60, T + 60], [undefined, T + 600]],
  })));
  assert.deepEqual(out.alerts, [{
    id: 'D1', routeIds: ['23', '47'], header: 'Detour', description: 'Via 8th St',
    activePeriods: [{ start: T - 60, end: T + 60 }, { start: null, end: T + 600 }], effect: null,
  }]);
});

test('decodes the alert effect: detours, closures, and moved stops by name, others as "other"', () => {
  const effects = [4, 1, 9, 7, 8].map((effect, i) => alertEntity({ id: String(i), routeIds: ['23'], effect }));
  const out = decodeFeed(feed(header(T), ...effects));
  assert.deepEqual(out.alerts.map((a) => a.effect), ['detour', 'no-service', 'stop-moved', 'other', 'other']);
});

test('skips unknown fields of every wire type, at every level', () => {
  const unknown = [vint(99, 7), f64(98, 1.5), str(97, 'x'), f32(96, 2.5)].flat();
  const vehicle = vehicleEntity({ id: '1', routeId: '17', lat: 39.9, lon: -75.1, timestamp: T });
  const out = decodeFeed(feed(unknown, header(T), unknown, vehicle, msg(2, str(1, 'e'), unknown, msg(4, unknown, msg(8, str(1, '2'))))));
  assert.equal(out.vehicles.length, 2);
  assert.equal(out.vehicles[0].routeId, '17');
  assert.equal(out.vehicles[1].id, '2');
});

test('an entity id stands in for a missing vehicle id', () => {
  const out = decodeFeed(feed(header(T), msg(2, str(1, 'entity-7'), msg(4, msg(1, str(5, '33'))))));
  assert.equal(out.vehicles[0].id, 'entity-7');
});

test('a header-only feed decodes to no vehicles', () => {
  const out = decodeFeed(feed(header(T)));
  assert.deepEqual(out, { headerTimestamp: T, vehicles: [], alerts: [] });
});

test('an empty buffer decodes to an empty feed', () => {
  assert.deepEqual(decodeFeed(new Uint8Array()), { headerTimestamp: null, vehicles: [], alerts: [] });
});

test('a truncated buffer throws a FeedDecodeError instead of hanging', () => {
  const whole = feed(header(T), vehicleEntity({ id: '1', routeId: '17', lat: 39.9, lon: -75.1, timestamp: T }));
  for (let cut = 1; cut < whole.length; cut++) {
    const part = whole.subarray(0, cut);
    try {
      decodeFeed(part);
    } catch (error) {
      assert.ok(error instanceof FeedDecodeError, `cut at ${cut}: ${error}`);
    }
  }
  assert.throws(() => decodeFeed(whole.subarray(0, whole.length - 3)), FeedDecodeError);
});

test('rejects a field length that runs past the message', () => {
  assert.throws(() => decodeFeed(new Uint8Array(bytes(2, [1, 2]).slice(0, 3))), FeedDecodeError);
});

test('rejects wire types 3 and 4 (groups) and an overlong varint', () => {
  assert.throws(() => decodeFeed(new Uint8Array([(5 << 3) | 3])), FeedDecodeError);
  assert.throws(() => decodeFeed(new Uint8Array([8, ...Array(11).fill(0xff)])), FeedDecodeError);
});

test('needs a Uint8Array', () => {
  assert.throws(() => decodeFeed('not bytes'), TypeError);
});

test('decodes saved feed samples', () => {
  const fixture = (name) => new Uint8Array(readFileSync(new URL(`fixtures/${name}`, import.meta.url)));
  const out = decodeFeed(fixture('rtVehiclePosition.pb'));
  assert.ok(out.vehicles.length > 100);
  assert.ok(out.vehicles.some((v) => v.routeId === '23'));
  const alerts = decodeFeed(fixture('rtServiceAlerts.pb'));
  assert.ok(alerts.alerts.length > 0);
});
