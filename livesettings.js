// The live list's refresh settings, read from one file (/live-config.json) by every route page
// and shared link when it opens, so one edit changes them all. The file can only make pages
// refresh within LIMITS: a typo or a missing file falls back to DEFAULTS, never to something that
// would flood the mirror. parseLiveSettings is pure (tested in Node).

export const LIVE_CONFIG_URL = '/live-config.json';
// A config that hasn't arrived by then is skipped: the page starts with the defaults.
export const CONFIG_TIMEOUT_MS = 2_000;

// The file's keys and their defaults. refreshSeconds is the app's refreshLocationSecs;
// refreshButtonMinSeconds its manualRefreshThrottle; alertsRefreshMinutes its
// refreshAlertsMinutes (busneighbor_oss config_constants.dart). idlePauseSeconds is the
// website's own: the app has no idle pause.
export const DEFAULTS = Object.freeze({
  refreshSeconds: 20,
  idlePauseSeconds: 120,
  refreshButton: true,
  refreshButtonMinSeconds: 10,
  alertsRefreshMinutes: 10,
});

// The range each number is held to. Out-of-range values are moved to the nearest end.
export const LIMITS = Object.freeze({
  refreshSeconds: [10, 600],
  idlePauseSeconds: [30, 3600],
  refreshButtonMinSeconds: [0, 600],
  alertsRefreshMinutes: [1, 60],
});

// The app's failedPollIntervals: after 1, 2, and 3 or more failed fetches in a row, wait this many
// refresh intervals.
export const FAILED_REFRESH_MULTIPLES = Object.freeze([1, 2, 3]);

const MS_PER_SECOND = 1_000;
const MS_PER_MINUTE = 60_000;

/**
 * Reads a parsed /live-config.json into the settings mountLiveList uses. Keys starting with "_"
 * are notes and ignored.
 * @param {unknown} raw
 * @returns {{settings: {refreshMs: number, failedRefreshMs: number[], idlePauseMs: number,
 *   refreshButton: boolean, refreshButtonMinMs: number, alertsMaxAgeMs: number}, problems: string[]}}
 */
export function parseLiveSettings(raw) {
  const problems = [];
  const source = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  if (source !== raw) problems.push('The file isn\'t a JSON object; using the defaults.');
  for (const key of Object.keys(source)) {
    if (!key.startsWith('_') && !Object.hasOwn(DEFAULTS, key)) problems.push(`Unknown key "${key}" ignored.`);
  }
  const values = {};
  for (const [key, fallback] of Object.entries(DEFAULTS)) {
    const value = source[key];
    if (value === undefined) {
      values[key] = fallback;
    } else if (typeof fallback === 'boolean') {
      if (typeof value === 'boolean') values[key] = value;
      else {
        problems.push(`"${key}" must be true or false; using ${fallback}.`);
        values[key] = fallback;
      }
    } else if (typeof value !== 'number' || !Number.isFinite(value)) {
      problems.push(`"${key}" must be a number; using ${fallback}.`);
      values[key] = fallback;
    } else {
      const [low, high] = LIMITS[key];
      values[key] = Math.min(high, Math.max(low, value));
      if (values[key] !== value) problems.push(`"${key}" ${value} is outside ${low}–${high}; using ${values[key]}.`);
    }
  }
  const refreshMs = values.refreshSeconds * MS_PER_SECOND;
  return {
    settings: Object.freeze({
      refreshMs,
      failedRefreshMs: Object.freeze(FAILED_REFRESH_MULTIPLES.map((m) => m * refreshMs)),
      idlePauseMs: values.idlePauseSeconds * MS_PER_SECOND,
      refreshButton: values.refreshButton,
      refreshButtonMinMs: values.refreshButtonMinSeconds * MS_PER_SECOND,
      alertsMaxAgeMs: values.alertsRefreshMinutes * MS_PER_MINUTE,
    }),
    problems,
  };
}

export const DEFAULT_SETTINGS = parseLiveSettings(DEFAULTS).settings;

/**
 * Fetches and reads /live-config.json. Never throws: anything wrong gives the defaults, with the
 * reason in the console for whoever edited the file.
 * @param {{fetchJson?: (url: string) => Promise<unknown>, timeoutMs?: number}} [options]
 */
export async function loadLiveSettings({ fetchJson = defaultFetchJson, timeoutMs = CONFIG_TIMEOUT_MS } = {}) {
  let timer;
  try {
    const raw = await Promise.race([
      fetchJson(LIVE_CONFIG_URL),
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('timed out')), timeoutMs); }),
    ]);
    const { settings, problems } = parseLiveSettings(raw);
    for (const problem of problems) console.warn(`${LIVE_CONFIG_URL}: ${problem}`);
    return settings;
  } catch (error) {
    console.warn(`${LIVE_CONFIG_URL}: ${error.message}; using the defaults.`);
    return DEFAULT_SETTINGS;
  } finally {
    clearTimeout(timer);
  }
}

// Revalidated on every page load (a 304 when unchanged), so an edit reaches new page loads as soon
// as the site's own cache lets it.
async function defaultFetchJson(url) {
  const response = await fetch(url, { cache: 'no-cache', credentials: 'omit' });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}
