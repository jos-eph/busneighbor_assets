// A tiny, test-only protobuf encoder for building GTFS-Realtime feeds in tests.
const enc = new TextEncoder();

export function varint(n) {
  const out = [];
  let v = n;
  while (v >= 0x80) {
    out.push((v % 128) | 0x80);
    v = Math.floor(v / 128);
  }
  out.push(v);
  return out;
}

const key = (field, wire) => varint(field * 8 + wire);
export const vint = (field, n) => [...key(field, 0), ...varint(n)];
export const bytes = (field, payload) => [...key(field, 2), ...varint(payload.length), ...payload];
export const str = (field, s) => bytes(field, [...enc.encode(s)]);
export const msg = (field, ...parts) => bytes(field, parts.flat());
export function f32(field, x) {
  const b = new Uint8Array(4);
  new DataView(b.buffer).setFloat32(0, x, true);
  return [...key(field, 5), ...b];
}
export function f64(field, x) {
  const b = new Uint8Array(8);
  new DataView(b.buffer).setFloat64(0, x, true);
  return [...key(field, 1), ...b];
}

export const header = (timestamp) => msg(1, str(1, '2.0'), vint(3, timestamp));

export function vehicleEntity({ id, label, routeId, directionId, lat, lon, stopId, status, timestamp }) {
  const vehicle = [];
  const trip = [];
  if (routeId !== undefined) trip.push(str(5, routeId));
  if (directionId !== undefined) trip.push(vint(6, directionId));
  if (trip.length) vehicle.push(msg(1, ...trip));
  if (lat !== undefined) vehicle.push(msg(2, f32(1, lat), f32(2, lon)));
  if (status !== undefined) vehicle.push(vint(4, status));
  if (timestamp !== undefined) vehicle.push(vint(5, timestamp));
  if (stopId !== undefined) vehicle.push(str(7, stopId));
  vehicle.push(msg(8, str(1, id), ...(label === undefined ? [] : [str(2, label)])));
  return msg(2, str(1, `e-${id}`), msg(4, ...vehicle));
}

const translated = (field, ...pairs) => msg(field, ...pairs.map(([text, lang]) => msg(1, str(1, text), ...(lang ? [str(2, lang)] : []))));

export function alertEntity({ id, routeIds, header: h, description, periods = [], effect }) {
  const alert = [
    ...periods.map(([start, end]) => msg(1, ...(start === undefined ? [] : [vint(1, start)]), ...(end === undefined ? [] : [vint(2, end)]))),
    ...routeIds.map((r) => msg(5, str(1, 'SEPTA'), str(2, r))),
  ];
  if (effect !== undefined) alert.push(vint(7, effect));
  if (h) alert.push(translated(10, ...h));
  if (description) alert.push(translated(11, ...description));
  return msg(2, str(1, id), msg(5, ...alert));
}

export const feed = (...parts) => new Uint8Array(parts.flat());
