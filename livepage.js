// Wires a page's "Live now" section. The list starts at once. Every page opens with the map shown;
// Hide map lasts until the page is closed or reloaded. The map's code, style, fonts, and tiles
// load only when it's shown and near the screen. Show me and the vehicle numbers in the list use
// the map: both are offered only while it's shown.
import { mountLiveList } from './livelist.js';
import { mountShowMe } from './livelocate.js';
import { loadLiveSettings } from './livesettings.js';
import { mountShareButtons } from './share.js';

const MAP_MODULE_URL = '/livemap.js';
const SHOW = 'Show map';
const HIDE = 'Hide map';
// Start loading a little before the map scrolls into view.
const NEAR_SCREEN_MARGIN = '200px';
// A highlighted vehicle scrolls the map into view when less than this share of it is on screen.
const MAP_MIN_VISIBLE_SHARE = 0.5;

/**
 * @param {HTMLElement} section the "Live now" section
 * @param {object} data the page's route data: routes, directions, terminals, stopOrder,
 *   stopNames, lines, scheduleUrls, vehicleNoun, and on shared links track
 * @param {object} [overrides] options passed through to mountLiveList (tests and replayed feeds)
 * @returns {Promise<object>} the live list's controller, once /live-config.json is read
 */
export async function initLiveSection(section, data, overrides = {}) {
  // One settings file for every page; at most CONFIG_TIMEOUT_MS before the defaults are used.
  const settings = overrides.settings ?? await loadLiveSettings();
  const liveList = mountLiveList(section, {
    settings,
    routes: data.routes,
    directions: data.directions,
    terminals: data.terminals,
    stopOrder: data.stopOrder,
    stopNames: data.stopNames,
    scheduleUrls: data.scheduleUrls,
    track: data.track ?? [],
    vehicleNoun: data.vehicleNoun,
    ...overrides,
  });
  wireMap(section, data, liveList);
  // Whichever share buttons the page has: a route page's, or a shared link's (its routes and
  // buses are already checked against the route list).
  mountShareButtons(section, {
    routeId: data.routes.length === 1 ? data.routes[0] : null,
    goModel: { routes: data.routes, track: data.track ?? [], title: section.ownerDocument.title },
    liveList,
    vehicleNoun: data.vehicleNoun,
  });
  return liveList;
}

/** Reads the route data a route page embeds. */
export const embeddedData = (doc, id = 'live-data') => JSON.parse(doc.getElementById(id).textContent);

function wireMap(section, data, liveList) {
  const doc = section.ownerDocument;
  const view = doc.defaultView;
  const area = section.querySelector('.live-map-area');
  const container = section.querySelector('.live-map');
  const button = section.querySelector('.live-map-toggle');
  const locate = section.querySelector('.live-locate');
  const locateStatus = section.querySelector('.live-locate-status');
  if (!area || !container || !button) return;
  let mapPromise = null;
  let gone = false;
  let showMe = null;

  // Tiles or code that can't load: the map and its buttons go away without a message, and the
  // vehicle numbers become plain text.
  const remove = (error) => {
    if (error) console.error('Live map failed to load', error);
    gone = true;
    area.hidden = true;
    button.hidden = true;
    showMe?.setAvailable(false);
    liveList.setSelectable(false);
  };

  const load = () => {
    mapPromise ??= import(MAP_MODULE_URL)
      .then(({ mountLiveMap }) => mountLiveMap(container, {
        liveList, routes: data.routes, lines: data.lines, vehicleNoun: data.vehicleNoun, onFail: () => remove(null),
      }));
    return mapPromise.catch(remove);
  };

  const setShown = (shown) => {
    area.hidden = !shown;
    button.textContent = shown ? HIDE : SHOW;
    button.setAttribute('aria-expanded', String(shown));
    showMe?.setAvailable(shown && !gone);
  };

  // Resolves to the map, loading and showing it first if needed; undefined if it can't load.
  const shownMap = async () => {
    if (gone) return undefined;
    const map = await load();
    return gone ? undefined : map;
  };

  // Loads the map the first time it's near the screen while shown.
  const observer = new view.IntersectionObserver((entries) => {
    if (!entries.some((e) => e.isIntersecting)) return;
    observer.disconnect();
    load();
  }, { rootMargin: NEAR_SCREEN_MARGIN });

  button.addEventListener('click', async () => {
    const shown = area.hidden;
    setShown(shown);
    if (!shown || gone) return;
    const map = await load();
    map?.show();
  });

  if (locate && locateStatus) {
    showMe = mountShowMe({
      button: locate, status: locateStatus, getMap: shownMap, announce: liveList.announce, routes: data.routes,
    });
  }

  // A vehicle number pressed in the list: show the map if it's hidden, and bring it into view if
  // it's mostly off screen.
  liveList.onSelect(async (key) => {
    if (!key || gone) return;
    if (area.hidden) {
      setShown(true);
      (await shownMap())?.show();
    }
    const rect = area.getBoundingClientRect();
    const onScreen = Math.min(rect.bottom, view.innerHeight) - Math.max(rect.top, 0);
    if (onScreen < rect.height * MAP_MIN_VISIBLE_SHARE) {
      const reduce = view.matchMedia('(prefers-reduced-motion: reduce)').matches;
      area.scrollIntoView({ block: 'nearest', behavior: reduce ? 'auto' : 'smooth' });
    }
  });

  button.hidden = false;
  setShown(true);
  observer.observe(area);
}
