// Dependency-free GTFS-realtime decoder for Cloudflare Pages Functions.
// Underscore-prefixed, so Pages treats it as a shared module, not a route.
// Only the fields Bus Index needs are decoded; everything else is skipped.
// The protobuf field numbers below are fixed by the GTFS-realtime spec.

function reader(buf) {
  function readMessage(start, end) {
    const out = {};
    let p = start;
    function varint() { let shift = 0, res = 0, b; do { b = buf[p++]; res += (b & 0x7f) * 2 ** shift; shift += 7; } while (b & 0x80); return res; }
    while (p < end) {
      const key = varint();
      const field = key >>> 3, wt = key & 7;
      let val;
      if (wt === 0) val = varint();
      else if (wt === 2) { const l = varint(); val = { s: p, e: p + l }; p += l; }
      else if (wt === 5) { val = (buf[p] | (buf[p + 1] << 8) | (buf[p + 2] << 16) | (buf[p + 3] << 24)); p += 4; }
      else if (wt === 1) { p += 8; val = null; }
      else throw new Error("bad wiretype " + wt);
      (out[field] = out[field] || []).push(val);
    }
    return out;
  }
  const _dec = new TextDecoder();
  const f32 = (bits) => { const b = new ArrayBuffer(4); const d = new DataView(b); d.setInt32(0, bits, true); return d.getFloat32(0, true); };
  const str = (r) => _dec.decode(buf.subarray(r.s, r.e));
  return { readMessage, f32, str };
}

export function decodeVehiclePositions(buf) {
  const { readMessage, f32, str } = reader(buf);
  const top = readMessage(0, buf.length);
  const entities = top[2] || [];                       // FeedMessage.entity = 2
  const buses = [];
  for (const er of entities) {
    const ent = readMessage(er.s, er.e);
    const vr = ent[4]; if (!vr) continue;              // FeedEntity.vehicle = 4
    const vp = readMessage(vr[0].s, vr[0].e);
    const posR = vp[2]; if (!posR) continue;           // VehiclePosition.position = 2
    const pos = readMessage(posR[0].s, posR[0].e);
    const lat = pos[1] ? f32(pos[1][0]) : null;        // Position.latitude = 1
    const lon = pos[2] ? f32(pos[2][0]) : null;        // Position.longitude = 2
    if (lat == null || lon == null) continue;
    const bearing = pos[3] ? f32(pos[3][0]) : null;    // Position.bearing = 3
    const tripR = vp[1]; const trip = tripR ? readMessage(tripR[0].s, tripR[0].e) : null;
    const trip_id = trip && trip[1] ? str(trip[1][0]) : null;   // TripDescriptor.trip_id = 1
    const route_id = trip && trip[5] ? str(trip[5][0]) : null;  // TripDescriptor.route_id = 5
    const vehR = vp[8]; const veh = vehR ? readMessage(vehR[0].s, vehR[0].e) : null; // VehicleDescriptor = 8
    const id = veh && veh[1] ? str(veh[1][0]) : null;           // VehicleDescriptor.id = 1
    const dir = trip && trip[6] ? trip[6][0] : null;            // TripDescriptor.direction_id = 6
    const ts = vp[5] ? vp[5][0] : null;                         // VehiclePosition.timestamp = 5
    const stop_id = vp[7] ? str(vp[7][0]) : null;               // VehiclePosition.stop_id = 7 (next stop)
    buses.push({ id, route: route_id, lat, lon, bearing: bearing != null ? Math.round(bearing) : null,
      trip: trip_id, dir, stop_id, ts });
  }
  return buses;
}

function unescapeHtml(s) {
  return s
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(parseInt(d, 10)))
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"').replace(/&apos;|&#39;/g, "'").replace(/&nbsp;/g, " ");
}

function firstTranslation(buf, tr) {
  // TranslatedString.translation = 1 (repeated); Translation.text = 1
  const { readMessage, str } = reader(buf);
  const ts = readMessage(tr.s, tr.e);
  const t = ts[1]; if (!t) return null;
  const tt = readMessage(t[0].s, t[0].e);
  return tt[1] ? unescapeHtml(str(tt[1][0])) : null;
}

export function decodeAlerts(buf) {
  const { readMessage, str } = reader(buf);
  const top = readMessage(0, buf.length);
  const entities = top[2] || [];
  const alerts = [];
  for (const er of entities) {
    const ent = readMessage(er.s, er.e);
    const ar = ent[5]; if (!ar) continue;              // FeedEntity.alert = 5
    const al = readMessage(ar[0].s, ar[0].e);
    const header = al[10] ? firstTranslation(buf, al[10][0]) : null;  // Alert.header_text = 10
    if (!header) continue;
    const routes = [];
    for (const ie of (al[5] || [])) {                  // Alert.informed_entity = 5 (repeated)
      const sel = readMessage(ie.s, ie.e);
      if (sel[2]) routes.push(str(sel[2][0]));         // EntitySelector.route_id = 2
    }
    alerts.push({ header, routes: [...new Set(routes)] });
  }
  return alerts;
}
