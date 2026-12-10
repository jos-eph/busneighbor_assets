// A small, read-only GTFS-Realtime decoder for the fields the live list and map use.
// Protocol Buffers wire format: https://protobuf.dev/programming-guides/encoding/
// Field numbers: https://gtfs.org/documentation/realtime/proto/
// Every other field is skipped by its wire type, so new fields in the feed never break it.

const WIRE_VARINT = 0;
const WIRE_FIXED64 = 1;
const WIRE_LENGTH = 2;
const WIRE_FIXED32 = 5;

// FeedMessage
const FEED_HEADER = 1;
const FEED_ENTITY = 2;
// FeedHeader
const HEADER_TIMESTAMP = 3;
// FeedEntity
const ENTITY_ID = 1;
const ENTITY_VEHICLE = 4;
const ENTITY_ALERT = 5;
// VehiclePosition
const VEHICLE_TRIP = 1;
const VEHICLE_POSITION = 2;
const VEHICLE_CURRENT_STATUS = 4;
const VEHICLE_TIMESTAMP = 5;
const VEHICLE_STOP_ID = 7;
const VEHICLE_DESCRIPTOR = 8;
// TripDescriptor
const TRIP_ROUTE_ID = 5;
const TRIP_DIRECTION_ID = 6;
// Position
const POSITION_LATITUDE = 1;
const POSITION_LONGITUDE = 2;
// VehicleDescriptor
const DESCRIPTOR_ID = 1;
const DESCRIPTOR_LABEL = 2;
// Alert
const ALERT_ACTIVE_PERIOD = 1;
const ALERT_INFORMED_ENTITY = 5;
const ALERT_EFFECT = 7;
const ALERT_HEADER_TEXT = 10;
const ALERT_DESCRIPTION_TEXT = 11;
// TimeRange
const RANGE_START = 1;
const RANGE_END = 2;
// EntitySelector
const SELECTOR_ROUTE_ID = 2;
// TranslatedString and Translation
const TRANSLATED_TRANSLATION = 1;
const TRANSLATION_TEXT = 1;
const TRANSLATION_LANGUAGE = 2;

// VehicleStopStatus enum values, as the names the list uses.
export const STOP_STATUS = Object.freeze({ 0: 'incoming', 1: 'stopped', 2: 'in-transit' });

// Alert.Effect enum values the list orders by; any other value decodes as 'other'.
export const ALERT_EFFECT_NAMES = Object.freeze({ 1: 'no-service', 4: 'detour', 9: 'stop-moved' });

const PREFERRED_LANGUAGE = 'en';
const MAX_VARINT_BYTES = 10;

const utf8 = new TextDecoder('utf-8', { fatal: false });

export class FeedDecodeError extends Error {
  constructor(message) {
    super(message);
    this.name = 'FeedDecodeError';
  }
}

// A cursor over one message's bytes. `end` bounds every read, so a truncated or corrupt buffer
// throws instead of reading past the message or looping.
class Reader {
  constructor(bytes, start, end) {
    this.bytes = bytes;
    this.pos = start;
    this.end = end;
    this.view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  }

  more() {
    return this.pos < this.end;
  }

  varint() {
    let result = 0;
    let scale = 1;
    for (let i = 0; i < MAX_VARINT_BYTES; i++) {
      if (this.pos >= this.end) throw new FeedDecodeError('Truncated varint');
      const byte = this.bytes[this.pos++];
      result += (byte & 0x7f) * scale;
      if (byte < 0x80) return result;
      scale *= 128;
    }
    throw new FeedDecodeError('Varint longer than 10 bytes');
  }

  length() {
    const n = this.varint();
    if (n > this.end - this.pos) throw new FeedDecodeError('Length runs past the end of the message');
    return n;
  }

  // A sub-reader over one length-delimited field; this reader moves past it.
  message() {
    const n = this.length();
    const sub = new Reader(this.bytes, this.pos, this.pos + n);
    this.pos += n;
    return sub;
  }

  string() {
    const n = this.length();
    const text = utf8.decode(this.bytes.subarray(this.pos, this.pos + n));
    this.pos += n;
    return text;
  }

  float32() {
    if (this.end - this.pos < 4) throw new FeedDecodeError('Truncated float');
    const value = this.view.getFloat32(this.pos, true);
    this.pos += 4;
    return value;
  }

  skip(wireType) {
    switch (wireType) {
      case WIRE_VARINT:
        this.varint();
        return;
      case WIRE_FIXED64:
        this.advance(8);
        return;
      case WIRE_LENGTH:
        this.advance(this.length());
        return;
      case WIRE_FIXED32:
        this.advance(4);
        return;
      default:
        throw new FeedDecodeError(`Unsupported wire type ${wireType}`);
    }
  }

  advance(n) {
    if (n > this.end - this.pos) throw new FeedDecodeError('Field runs past the end of the message');
    this.pos += n;
  }
}

// Calls onField(fieldNumber, wireType, reader) for each field; a field the callback doesn't
// consume (it returns false) is skipped.
function eachField(reader, onField) {
  while (reader.more()) {
    const key = reader.varint();
    const field = Math.floor(key / 8);
    const wireType = key & 7;
    if (field === 0) throw new FeedDecodeError('Field number 0');
    if (onField(field, wireType, reader) === false) reader.skip(wireType);
  }
}

function decodeHeader(reader) {
  let timestamp = null;
  eachField(reader, (field, wire, r) => {
    if (field === HEADER_TIMESTAMP && wire === WIRE_VARINT) timestamp = r.varint();
    else return false;
  });
  return timestamp;
}

function decodeTrip(reader, vehicle) {
  eachField(reader, (field, wire, r) => {
    if (field === TRIP_ROUTE_ID && wire === WIRE_LENGTH) vehicle.routeId = r.string();
    else if (field === TRIP_DIRECTION_ID && wire === WIRE_VARINT) vehicle.directionId = r.varint();
    else return false;
  });
}

function decodePosition(reader, vehicle) {
  eachField(reader, (field, wire, r) => {
    if (field === POSITION_LATITUDE && wire === WIRE_FIXED32) vehicle.lat = r.float32();
    else if (field === POSITION_LONGITUDE && wire === WIRE_FIXED32) vehicle.lon = r.float32();
    else return false;
  });
}

function decodeDescriptor(reader, vehicle) {
  eachField(reader, (field, wire, r) => {
    if (field === DESCRIPTOR_ID && wire === WIRE_LENGTH) vehicle.id = r.string();
    else if (field === DESCRIPTOR_LABEL && wire === WIRE_LENGTH) vehicle.label = r.string();
    else return false;
  });
}

function decodeVehicle(reader) {
  const vehicle = {
    id: null, label: null, routeId: null, directionId: null,
    lat: null, lon: null, stopId: null, status: null, timestamp: null,
  };
  eachField(reader, (field, wire, r) => {
    if (field === VEHICLE_TRIP && wire === WIRE_LENGTH) decodeTrip(r.message(), vehicle);
    else if (field === VEHICLE_POSITION && wire === WIRE_LENGTH) decodePosition(r.message(), vehicle);
    else if (field === VEHICLE_DESCRIPTOR && wire === WIRE_LENGTH) decodeDescriptor(r.message(), vehicle);
    else if (field === VEHICLE_STOP_ID && wire === WIRE_LENGTH) vehicle.stopId = r.string();
    else if (field === VEHICLE_CURRENT_STATUS && wire === WIRE_VARINT) vehicle.status = STOP_STATUS[r.varint()] ?? null;
    else if (field === VEHICLE_TIMESTAMP && wire === WIRE_VARINT) vehicle.timestamp = r.varint();
    else return false;
  });
  return vehicle;
}

// The English translation if there is one, else the first; null when empty.
function decodeTranslatedString(reader) {
  let first = null;
  let preferred = null;
  eachField(reader, (field, wire, r) => {
    if (field !== TRANSLATED_TRANSLATION || wire !== WIRE_LENGTH) return false;
    let text = null;
    let language = null;
    eachField(r.message(), (f, w, t) => {
      if (f === TRANSLATION_TEXT && w === WIRE_LENGTH) text = t.string();
      else if (f === TRANSLATION_LANGUAGE && w === WIRE_LENGTH) language = t.string();
      else return false;
    });
    if (text === null) return;
    first ??= text;
    if (preferred === null && language?.toLowerCase().startsWith(PREFERRED_LANGUAGE)) preferred = text;
  });
  return preferred ?? first;
}

function decodeRange(reader) {
  const range = { start: null, end: null };
  eachField(reader, (field, wire, r) => {
    if (field === RANGE_START && wire === WIRE_VARINT) range.start = r.varint();
    else if (field === RANGE_END && wire === WIRE_VARINT) range.end = r.varint();
    else return false;
  });
  return range;
}

function decodeAlert(reader, id) {
  const alert = { id, routeIds: [], header: null, description: null, activePeriods: [], effect: null };
  eachField(reader, (field, wire, r) => {
    if (field === ALERT_EFFECT && wire === WIRE_VARINT) {
      alert.effect = ALERT_EFFECT_NAMES[r.varint()] ?? 'other';
      return;
    }
    if (wire !== WIRE_LENGTH) return false;
    if (field === ALERT_ACTIVE_PERIOD) alert.activePeriods.push(decodeRange(r.message()));
    else if (field === ALERT_INFORMED_ENTITY) {
      eachField(r.message(), (f, w, s) => {
        if (f !== SELECTOR_ROUTE_ID || w !== WIRE_LENGTH) return false;
        const routeId = s.string();
        if (!alert.routeIds.includes(routeId)) alert.routeIds.push(routeId);
      });
    } else if (field === ALERT_HEADER_TEXT) alert.header = decodeTranslatedString(r.message());
    else if (field === ALERT_DESCRIPTION_TEXT) alert.description = decodeTranslatedString(r.message());
    else return false;
  });
  return alert;
}

function decodeEntity(reader, out) {
  let id = null;
  let vehicle = null;
  let alert = null;
  eachField(reader, (field, wire, r) => {
    if (field === ENTITY_ID && wire === WIRE_LENGTH) id = r.string();
    else if (field === ENTITY_VEHICLE && wire === WIRE_LENGTH) vehicle = decodeVehicle(r.message());
    else if (field === ENTITY_ALERT && wire === WIRE_LENGTH) alert = r.message();
    else return false;
  });
  // The alert is decoded last so it can carry the entity id, which may come after it.
  if (vehicle) {
    vehicle.id ??= id;
    out.vehicles.push(vehicle);
  }
  if (alert) out.alerts.push(decodeAlert(alert, id));
}

/**
 * Decodes one GTFS-Realtime FeedMessage.
 * @param {Uint8Array} bytes the response body
 * @returns {{headerTimestamp: number|null, vehicles: object[], alerts: object[]}}
 * @throws {FeedDecodeError} when the bytes aren't a well-formed message
 */
export function decodeFeed(bytes) {
  if (!(bytes instanceof Uint8Array)) throw new TypeError('decodeFeed needs a Uint8Array');
  const out = { headerTimestamp: null, vehicles: [], alerts: [] };
  eachField(new Reader(bytes, 0, bytes.length), (field, wire, r) => {
    if (field === FEED_HEADER && wire === WIRE_LENGTH) out.headerTimestamp = decodeHeader(r.message());
    else if (field === FEED_ENTITY && wire === WIRE_LENGTH) decodeEntity(r.message(), out);
    else return false;
  });
  return out;
}
