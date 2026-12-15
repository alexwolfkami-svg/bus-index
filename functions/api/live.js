// GET /api/live — current NYC bus positions, proxied from MTA Bus Time.
// The MTA key lives ONLY in the Cloudflare env var MTA_BUS_API_KEY; it is never
// sent to the browser. Matches the shape the frontend's refreshLive() expects.

import { decodeVehiclePositions } from "../_gtfsrt.js";

const JSON_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "public, max-age=15",
  "access-control-allow-origin": "*",
};

export async function onRequestGet(context) {
  const key = context.env.MTA_BUS_API_KEY;
  if (!key) {
    return new Response(JSON.stringify({ error: "MTA_BUS_API_KEY not configured on the host" }),
      { status: 503, headers: JSON_HEADERS });
  }
  try {
    const upstream = await fetch(
      "https://gtfsrt.prod.obanyc.com/vehiclePositions?key=" + encodeURIComponent(key),
      { cf: { cacheTtl: 10, cacheEverything: true } }
    );
    if (!upstream.ok) {
      return new Response(JSON.stringify({ error: "upstream " + upstream.status }),
        { status: 502, headers: JSON_HEADERS });
    }
    const buf = new Uint8Array(await upstream.arrayBuffer());
    const buses = decodeVehiclePositions(buf);
    return new Response(JSON.stringify({ buses, count: buses.length, updated: Date.now() }),
      { headers: JSON_HEADERS });
  } catch (e) {
    return new Response(JSON.stringify({ error: "proxy failed", detail: String(e) }),
      { status: 502, headers: JSON_HEADERS });
  }
}
