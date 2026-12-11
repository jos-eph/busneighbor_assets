// Finds a route page from what a visitor types ("23", "rt t5", "36"), and explains a page that
// isn't there. The index is route-index.json: [{id, name, former: ["36"]}, …], written by
// build_route_pages.py. No dependencies.

const INDEX_URL = '/route-index.json';
const ROUTE_PATH = /^\/route\/([^/]+)\/?$/;
const ROUTE_LIKE = /^[A-Za-z0-9_-]{1,16}$/;
const ROUTE_WORD = /^(?:route|rte|rt)\.?(?:\s+|(?=\d))/i;

/** What a visitor typed, as a route id would be written: no "Route", "#", or spaces. */
export function normalizeQuery(query) {
  let text = String(query ?? '').trim().replace(/^#\s*/, '');
  text = text.replace(ROUTE_WORD, '').trim().replace(/^#\s*/, '');
  return text.toUpperCase();
}

function only(matches) {
  return matches.length === 1 ? matches[0] : null;
}

function byId(key, index) {
  return only(index.filter((r) => r.id.toUpperCase() === key));
}

function byFormer(key, index) {
  const hits = index.filter((r) => (r.former ?? []).some((f) => f.toUpperCase() === key));
  const hit = only(hits);
  return hit && { route: hit, former: hit.former.find((f) => f.toUpperCase() === key) };
}

/** The route a query names: a current id first, then a former number. {id} or null. */
export function findRoute(query, index) {
  const key = normalizeQuery(query);
  if (!key) return null;
  const route = byId(key, index) ?? byFormer(key, index)?.route;
  return route ? { id: route.id } : null;
}

/** Why a path has no page, and where to send the visitor instead. */
export function notFoundAdvice(pathname, index) {
  let segment;
  try {
    segment = decodeURIComponent(ROUTE_PATH.exec(pathname ?? '')?.[1] ?? '');
  } catch {
    return { kind: 'page' };
  }
  if (!segment || !ROUTE_LIKE.test(segment)) return { kind: 'page' };
  const key = segment.toUpperCase();
  const route = byId(key, index);
  if (route) return { kind: 'redirect', id: route.id };
  const renamed = byFormer(key, index);
  if (renamed) return { kind: 'renamed', id: renamed.route.id, former: renamed.former };
  return { kind: 'unknown-route', query: segment };
}

/** "No route 999. See all routes." in a status region, built from text, never HTML. */
export function showNoRoute(status, query, doc) {
  const link = doc.createElement('a');
  link.href = '/routes.html';
  link.textContent = 'See all routes.';
  status.replaceChildren(
    doc.createTextNode(query ? `No route ${query}. ` : 'Type a route, like 23 or T5. '), link);
}

async function resolveIndex(index) {
  return typeof index === 'function' ? index() : index;
}

/**
 * Sends the form to the route a visitor typed. index is the route list, or a function that
 * resolves to it (so the list is fetched only when someone searches). Without the list, the
 * form submits as plain HTML, to the routes list.
 */
export function mountFinder(form, index, doc) {
  const input = form.querySelector('input[name="route"]');
  const status = form.querySelector('[role="status"]');
  let routes = null;
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    try {
      routes ??= await resolveIndex(index);
    } catch {
      form.submit();
      return;
    }
    const query = input.value.trim();
    const found = findRoute(query, routes);
    if (found) {
      doc.defaultView.location.assign(`/route/${encodeURIComponent(found.id)}`);
    } else {
      showNoRoute(status, query, doc);
    }
  });
}

/** The route list, fetched once. */
export function routeIndexLoader(fetchImpl) {
  let pending = null;
  return () => {
    pending ??= fetchImpl(INDEX_URL).then((response) => {
      if (!response.ok) throw new Error(`route index: HTTP ${response.status}`);
      return response.json();
    });
    pending.catch(() => { pending = null; });
    return pending;
  };
}

/** Every finder on the page. */
export function initFinders(doc) {
  const load = routeIndexLoader(doc.defaultView.fetch.bind(doc.defaultView));
  for (const form of doc.querySelectorAll('form[data-route-finder]')) mountFinder(form, load, doc);
  return load;
}

function routeLink(doc, id, text) {
  const link = doc.createElement('a');
  link.href = `/route/${encodeURIComponent(id)}`;
  link.textContent = text;
  return link;
}

/** The 404 page: say what happened, and send case slips like /route/t5 on to the page. */
export async function initNotFound(doc) {
  const load = initFinders(doc);
  const heading = doc.querySelector('[data-not-found-heading]');
  const detail = doc.querySelector('[data-not-found-detail]');
  let index;
  try {
    index = await load();
  } catch {
    return;
  }
  const advice = notFoundAdvice(doc.defaultView.location.pathname, index);
  if (advice.kind === 'redirect') {
    heading.textContent = `Going to Route ${advice.id}`;
    detail.replaceChildren(routeLink(doc, advice.id, `Open Route ${advice.id}`));
    doc.defaultView.location.replace(`/route/${encodeURIComponent(advice.id)}`);
  } else if (advice.kind === 'renamed') {
    heading.textContent = `Route ${advice.former} is now Route ${advice.id}.`;
    detail.replaceChildren(routeLink(doc, advice.id, `See Route ${advice.id} live`));
  } else if (advice.kind === 'unknown-route') {
    heading.textContent = `There's no page for Route ${advice.query}.`;
  }
  return advice;
}
