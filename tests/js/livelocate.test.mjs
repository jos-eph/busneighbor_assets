import { test } from 'node:test';
import assert from 'node:assert/strict';
import { locateErrorText, locateResultText, LOCATE_TIMEOUT_MS } from '../../livelocate.js';

test('locateErrorText: denied says how to allow it; insecure pages say why', () => {
  assert.match(locateErrorText(1), /^Location is off for this page\. To use Show me, allow location/);
  assert.equal(locateErrorText(2), 'Couldn\'t find your location.');
  assert.equal(locateErrorText(3), 'Couldn\'t find your location in time. Try again.');
  assert.equal(locateErrorText(null, { secure: false }), 'Show me works only on a secure (https) page.');
  assert.equal(LOCATE_TIMEOUT_MS, 30_000);
});

test('locateResultText: on the map, or how far from the route', () => {
  assert.equal(locateResultText({ shown: true, distanceM: 0 }, ['23']), 'You\'re on the map.');
  assert.equal(locateResultText({ shown: false, distanceM: 8_047 }, ['23']), 'You\'re 5 miles from Route 23, too far to show on the map.');
  assert.equal(locateResultText({ shown: false, distanceM: 30_000 }, ['23', '47']), 'You\'re 19 miles from these routes, too far to show on the map.');
});
