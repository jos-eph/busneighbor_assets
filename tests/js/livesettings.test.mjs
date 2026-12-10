import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseLiveSettings, loadLiveSettings, DEFAULTS, DEFAULT_SETTINGS } from '../../livesettings.js';

test('the defaults: the app\'s 20 s refresh and 10 s Refresh limit, a 2-minute idle pause', () => {
  assert.deepEqual(DEFAULTS, {
    refreshSeconds: 20, idlePauseSeconds: 120, refreshButton: true, refreshButtonMinSeconds: 10, alertsRefreshMinutes: 10,
  });
  assert.deepEqual({ ...DEFAULT_SETTINGS, failedRefreshMs: [...DEFAULT_SETTINGS.failedRefreshMs] }, {
    refreshMs: 20_000, failedRefreshMs: [20_000, 40_000, 60_000], idlePauseMs: 120_000,
    refreshButton: true, refreshButtonMinMs: 10_000, alertsMaxAgeMs: 600_000,
  });
});

// The file is the switch that gets changed, so only its form is checked, not its values.
test('the shipped live-config.json has no problems', () => {
  const file = JSON.parse(readFileSync(new URL('../../live-config.json', import.meta.url)));
  assert.deepEqual(parseLiveSettings(file).problems, []);
});

test('values are read, and out-of-range numbers move to the nearest limit', () => {
  const { settings, problems } = parseLiveSettings({ refreshSeconds: 60, idlePauseSeconds: 5, refreshButton: false, refreshButtonMinSeconds: 0 });
  assert.equal(settings.refreshMs, 60_000);
  assert.deepEqual([...settings.failedRefreshMs], [60_000, 120_000, 180_000]);
  assert.equal(settings.idlePauseMs, 30_000);
  assert.equal(settings.refreshButton, false);
  assert.equal(settings.refreshButtonMinMs, 0);
  assert.deepEqual(problems, ['"idlePauseSeconds" 5 is outside 30–3600; using 30.']);
  assert.equal(parseLiveSettings({ refreshSeconds: 1 }).settings.refreshMs, 10_000);
});

test('wrong types, unknown keys, and non-objects fall back to the defaults with a reason', () => {
  const { settings, problems } = parseLiveSettings({ refreshSeconds: '30', refreshButton: 'no', refreshSecs: 30, _note: 'ok' });
  assert.equal(settings.refreshMs, 20_000);
  assert.equal(settings.refreshButton, true);
  assert.deepEqual(problems, [
    'Unknown key "refreshSecs" ignored.',
    '"refreshSeconds" must be a number; using 20.',
    '"refreshButton" must be true or false; using true.',
  ]);
  assert.deepEqual(parseLiveSettings(null).settings, DEFAULT_SETTINGS);
  assert.deepEqual(parseLiveSettings([1]).settings, DEFAULT_SETTINGS);
});

test('loadLiveSettings: a failed or slow fetch gives the defaults', async () => {
  const quiet = console.warn;
  console.warn = () => {};
  try {
    assert.equal((await loadLiveSettings({ fetchJson: async () => ({ refreshSeconds: 30 }) })).refreshMs, 30_000);
    assert.equal(await loadLiveSettings({ fetchJson: async () => { throw new Error('HTTP 404'); } }), DEFAULT_SETTINGS);
    assert.equal(await loadLiveSettings({ fetchJson: () => new Promise(() => {}), timeoutMs: 10 }), DEFAULT_SETTINGS);
  } finally {
    console.warn = quiet;
  }
});
