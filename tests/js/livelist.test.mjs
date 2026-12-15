import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  liveListModel, alertsFor, ageText, errorText, noVehiclesText, emptyDirectionText,
  STATES, STALE_AFTER_SECS, refreshDelayMs, tickerModel, TICKER_PHASES, pinKey,
} from '../../livelist.js';
import { parseLiveSettings } from '../../livesettings.js';

const T = 1_796_875_378; // 2026-12-09 11:02:58 PM in Philadelphia
const directions = { 23: { 0: 'Southbound', 1: 'Northbound' }, 47: { 0: 'Southbound', 1: 'Northbound' } };
const terminals = { 23: { 0: '11th Street & Market Street', 1: 'Chestnut Hill Loop' } };
const stopNames = { 10: 'Broad St & Erie Av', 20: 'Germantown Av & Chelten Av', 30: '12th St & Market St' };
const stopOrder = { 23: { 0: ['20', '10', '30'], 1: ['30', '10', '20'] } };

const vehicle = (over) => ({
  id: '1', label: '1', routeId: '23', directionId: 0, lat: 40, lon: -75.1,
  stopId: null, status: null, timestamp: T, ...over,
});
const vehicles = (...list) => ({ headerTimestamp: T, vehicles: list, alerts: [] });
const model = (vehicleFeed, over = {}) => liveListModel({
  vehicleFeed, alertFeed: null, routes: ['23'], directions, terminals, stopOrder, stopNames, ...over,
});
const alert = (over) => ({ id: 'a', routeIds: ['23'], header: null, description: 'Text', activePeriods: [], effect: null, ...over });

test('ageText: seconds under a minute, then whole minutes, with a spoken form', () => {
  assert.deepEqual(ageText(0), { short: '0\u00a0s', spoken: 'position 0 seconds old' });
  assert.deepEqual(ageText(1), { short: '1\u00a0s', spoken: 'position 1 second old' });
  assert.deepEqual(ageText(59.9), { short: '59\u00a0s', spoken: 'position 59 seconds old' });
  assert.deepEqual(ageText(60), { short: '1\u00a0min', spoken: 'position 1 minute old' });
  assert.deepEqual(ageText(179), { short: '2\u00a0min', spoken: 'position 2 minutes old' });
  assert.deepEqual(ageText(-4), { short: '0\u00a0s', spoken: 'position 0 seconds old' });
  assert.deepEqual(ageText(null), { short: '?', spoken: 'position age unknown' });
});

test('errorText: the agency\'s clock; the zone only for viewers elsewhere', () => {
  assert.equal(errorText(T, 'America/New_York'), 'Couldn\'t update. Showing positions from 11:02 PM.');
  assert.equal(errorText(T, 'America/Chicago'), 'Couldn\'t update. Showing positions from 11:02 PM EST.');
});

test('refresh waits: the setting, then 1, 2, and 3 times it after failures in a row', () => {
  assert.deepEqual([0, 1, 2, 3, 9].map((n) => refreshDelayMs(n)), [20_000, 20_000, 40_000, 60_000, 60_000]);
  const slow = parseLiveSettings({ refreshSeconds: 45 }).settings;
  assert.deepEqual([0, 1, 2, 3].map((n) => refreshDelayMs(n, slow)), [45_000, 45_000, 90_000, 135_000]);
});

// The pieces a line can break between, each written with plain spaces.
const unbreakable = (text) => text.split(' ').map((piece) => piece.replaceAll('\u00a0', ' '));

test('tickerModel: when the data came and when the next refresh comes', () => {
  const waiting = (over) => tickerModel({ phase: TICKER_PHASES.waiting, waitSecs: 20, ...over });
  const fresh = waiting({ updatedAgoSecs: 6.4, nextInSecs: 13.2 });
  assert.deepEqual({ ...fresh, text: unbreakable(fresh.text) },
    { text: ['Updated 6 s ago ·', 'next in 14 s'], tone: 'normal', progress: 0.34 });
  assert.deepEqual(unbreakable(waiting({ updatedAgoSecs: 0.5, nextInSecs: 20 }).text), ['Updated just now ·', 'next in 20 s']);
  // Amber from the app's 60 seconds.
  assert.deepEqual(waiting({ updatedAgoSecs: 75, nextInSecs: 5 }).tone, 'aging');
  assert.deepEqual(unbreakable(waiting({ updatedAgoSecs: 75, nextInSecs: 5 }).text), ['Updated 1 min ago ·', 'next in 5 s']);
  const failed = waiting({ updatedAgoSecs: 30, nextInSecs: 40, waitSecs: 40, failing: true });
  assert.deepEqual({ ...failed, text: unbreakable(failed.text) },
    { text: ['Couldn\'t update ·', 'trying again in 40 s'], tone: 'failed', progress: 0 });
  assert.deepEqual(unbreakable(waiting({ nextInSecs: 3 }).text), ['Next update in 3 s']);
});

test('tickerModel: loading, updating, and the two kinds of pause', () => {
  assert.deepEqual(tickerModel({ phase: TICKER_PHASES.loading }), { text: 'Loading…', tone: 'normal', progress: 0 });
  assert.deepEqual(tickerModel({ phase: TICKER_PHASES.refreshing }), { text: 'Updating…', tone: 'normal', progress: 1 });
  assert.deepEqual(tickerModel({ phase: TICKER_PHASES.background, updatedAgoSecs: 5, nextInSecs: 3 }),
    { text: 'Paused while this window isn\'t in front', tone: 'paused', progress: 0 });
  assert.equal(tickerModel({ phase: TICKER_PHASES.idle }).text, 'Paused to save data');
});

test('pinKey: route and vehicle id, the same for a pin and its row', () => {
  assert.equal(pinKey({ routeId: '23', id: '8472' }), '23/8472');
});

test('messages name the route and the vehicle noun', () => {
  assert.equal(noVehiclesText(['23'], 'bus'), 'No Route 23 buses are reporting right now.');
  assert.equal(noVehiclesText(['T1'], 'trolley'), 'No Route T1 trolleys are reporting right now.');
  assert.equal(noVehiclesText(['23', '47'], 'bus'), 'No buses on these routes are reporting right now.');
  assert.equal(emptyDirectionText('Southbound', 'bus'), 'No southbound buses are reporting right now.');
});

test('every direction keeps its group, in the route\'s order, with its terminal', () => {
  const m = model(vehicles(vehicle({ directionId: 1 })));
  const groups = m.routes[0].directions;
  assert.deepEqual(groups.map((d) => [d.name, d.terminal, d.rows.length]), [
    ['Southbound', '11th Street & Market Street', 0], ['Northbound', 'Chestnut Hill Loop', 1],
  ]);
});

test('within a direction, vehicles are in trip order; on the way to a stop comes before at it', () => {
  const m = model(vehicles(
    vehicle({ id: 'a', label: 'a', stopId: '30', status: 'stopped' }),
    vehicle({ id: 'b', label: 'b', stopId: '10', status: 'stopped' }),
    vehicle({ id: 'c', label: 'c', stopId: '10', status: 'in-transit' }),
    vehicle({ id: 'd', label: 'd', stopId: '99' }),
    vehicle({ id: 'e', label: 'e', stopId: '20', status: 'stopped' }),
  ));
  assert.deepEqual(m.routes[0].directions[0].rows.map((r) => r.label), ['e', 'c', 'b', 'a', 'd']);
});

test('ties and unknown stops fall back to vehicle-number order', () => {
  const m = model(vehicles(
    vehicle({ id: 'x', label: '8410' }), vehicle({ id: 'y', label: '900' }), vehicle({ id: 'z', label: '10001' }),
  ));
  assert.deepEqual(m.routes[0].directions[0].rows.map((r) => r.label), ['900', '8410', '10001']);
});

test('only the page\'s routes are listed', () => {
  const m = model(vehicles(vehicle({ routeId: '47' }), vehicle({ routeId: '23', id: '2', label: '2' })));
  assert.equal(m.vehicleCount, 1);
  assert.equal(m.pins[0].routeId, '23');
});

test('stop names: "at" when stopped, otherwise "next stop"; none when unknown', () => {
  const m = model(vehicles(
    vehicle({ id: '1', label: '1', stopId: '10', status: 'stopped' }),
    vehicle({ id: '2', label: '2', stopId: '30', status: 'in-transit' }),
    vehicle({ id: '3', label: '3', stopId: '99' }),
  ));
  const rows = m.routes[0].directions[0].rows;
  assert.deepEqual(rows.map((r) => [r.stopName, r.atStop]), [
    ['Broad St & Erie Av', true], ['12th St & Market St', false], [null, false],
  ]);
});

test('stale after the app\'s 60 seconds behind the feed\'s own time; never dropped', () => {
  const m = model(vehicles(
    vehicle({ id: '1', label: '1', timestamp: T - 20 }),
    vehicle({ id: '2', label: '2', timestamp: T - STALE_AFTER_SECS }),
    vehicle({ id: '3', label: '3', timestamp: T - STALE_AFTER_SECS - 1 }),
    vehicle({ id: '4', label: '4', timestamp: T - 3600 }),
    vehicle({ id: '5', label: '5', timestamp: null }),
  ));
  const rows = m.routes[0].directions[0].rows;
  assert.equal(STALE_AFTER_SECS, 60);
  assert.deepEqual(rows.map((r) => [r.age.short, r.stale]), [
    ['20\u00a0s', false], ['1\u00a0min', false], ['1\u00a0min', true], ['60\u00a0min', true], ['?', true],
  ]);
});

test('"Updated" is the newest position shown, not the feed\'s header', () => {
  const m = model({ headerTimestamp: T + 40, vehicles: [vehicle({ timestamp: T - 5 }), vehicle({ id: '2', timestamp: T })], alerts: [] });
  assert.equal(m.newestReport, T);
});

test('heading words come from the route\'s directions; an unknown direction gets its own group', () => {
  const m = model(vehicles(
    vehicle({ id: '1', label: '1', directionId: 1 }),
    vehicle({ id: '3', label: '3', directionId: null }),
  ));
  assert.deepEqual(m.pins.map((p) => [p.heading, p.directionIndex]), [['Northbound', 1], [null, -1]]);
  assert.deepEqual(m.routes[0].directions.map((d) => d.name), ['Southbound', 'Northbound', 'Direction not reported']);
});

test('states: live; no vehicles on the route or a header-only feed; unavailable without a feed', () => {
  assert.equal(model(vehicles(vehicle())).state, STATES.live);
  assert.equal(model(vehicles(vehicle({ routeId: '47' }))).state, STATES.noVehicles);
  assert.equal(model(vehicles(vehicle({ lat: null, lon: null }))).state, STATES.noVehicles);
  // The mirror sends a header-only feed after the provider has been frozen for 5 minutes.
  assert.equal(model({ headerTimestamp: T, vehicles: [], alerts: [] }).state, STATES.noVehicles);
  assert.equal(model(null).state, STATES.unavailable);
  assert.equal(model({ headerTimestamp: null, vehicles: [vehicle()], alerts: [] }).state, STATES.unavailable);
});

test('tracked buses are found by route and vehicle, marked in their row, or reported missing', () => {
  const track = [{ route: '23', vehicle: '8612' }, { route: '23', vehicle: '9999' }];
  const m = model(vehicles(vehicle({ id: '8612', label: '8612' }), vehicle({ id: '8472', label: '8472' })), { track });
  assert.deepEqual(m.tracked.map((t) => [t.vehicle, t.row?.label ?? null]), [['8612', '8612'], ['9999', null]]);
  assert.deepEqual(m.pins.map((p) => [p.label, p.tracked]), [['8612', true], ['8472', false]]);
  assert.deepEqual(model(null, { track }).tracked.map((t) => t.row), [null, null]);
});

test('alerts: the page\'s routes, active now, verbatim, once each', () => {
  const alertFeed = {
    headerTimestamp: T,
    alerts: [
      alert({ id: 'a', routeIds: ['23', '47'], description: 'Until 23:59, via 8th St' }),
      alert({ id: 'b', description: 'Ended', activePeriods: [{ start: T - 100, end: T - 1 }] }),
      alert({ id: 'c', description: 'Future', activePeriods: [{ start: T + 1, end: null }] }),
      alert({ id: 'd', routeIds: ['17'], description: 'Other route' }),
      alert({ id: 'a', routeIds: ['23'], description: 'Until 23:59, via 8th St' }),
      alert({ id: 'e', description: null }),
    ],
  };
  assert.deepEqual(alertsFor(alertFeed, ['23']), [{ routes: ['23'], header: null, description: 'Until 23:59, via 8th St' }]);
});

test('alerts: a one- or two-word header is a category label and is left out', () => {
  const alertFeed = {
    headerTimestamp: T,
    alerts: [
      alert({ id: '1', header: 'Construction', description: 'SB via 8th' }),
      alert({ id: '2', header: 'Service Advisory', description: 'Stop moved' }),
      alert({ id: '3', header: 'Sunday Schedule in Effect', description: 'All routes' }),
      alert({ id: '4', header: 'Same text here', description: 'Same text here' }),
      alert({ id: '5', header: 'Construction', description: null }),
    ],
  };
  assert.deepEqual(alertsFor(alertFeed, ['23']).map((a) => a.header), [null, null, 'Sunday Schedule in Effect', null]);
});

test('alerts: detours, closures, and moved stops first, then the most recently started', () => {
  const alertFeed = {
    headerTimestamp: T,
    alerts: [
      alert({ id: 'old', description: 'old', activePeriods: [{ start: T - 900, end: null }] }),
      alert({ id: 'new', description: 'new', activePeriods: [{ start: T - 10, end: null }] }),
      alert({ id: 'none', description: 'no period' }),
      alert({ id: 'det', description: 'detour', effect: 'detour', activePeriods: [{ start: T - 5000, end: null }] }),
      alert({ id: 'moved', description: 'moved', effect: 'stop-moved', activePeriods: [{ start: T - 50, end: null }] }),
    ],
  };
  assert.deepEqual(alertsFor(alertFeed, ['23']).map((a) => a.description), ['moved', 'detour', 'new', 'old', 'no period']);
});

test('alerts still show when vehicle data is unavailable', () => {
  const alertFeed = { headerTimestamp: T, alerts: [alert({ description: 'Detour via 8th' })] };
  const m = model(null, { alertFeed });
  assert.equal(m.state, STATES.unavailable);
  assert.equal(m.alerts.length, 1);
});

test('several routes keep page order, and each lists only its own vehicles', () => {
  const m = model(vehicles(vehicle({ routeId: '47', id: '1', label: '1' }), vehicle({ routeId: '23', id: '2', label: '2' })), { routes: ['47', '23'] });
  assert.deepEqual(m.routes.map((r) => [r.routeId, r.directions[0].rows[0].label]), [['47', '1'], ['23', '2']]);
});
