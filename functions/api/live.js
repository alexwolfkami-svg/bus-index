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
  // Tolerate a value pasted with spaces, quotes or the "MTA_BUS_API_KEY=" prefix.
  const key = (context.env.MTA_BUS_API_KEY || "").trim()
    .replace(/^MTA_BUS_API_KEY\s*=\s*/, "").replace(/^["']|["']$/g, "").trim();
  if (!key) {
    return new Response(JSON.stringify({ error: "MTA_BUS_API_KEY not configured on the host" }),
      { status: 503, headers: JSON_HEADERS });
  }
  try {
    const upstream = await fetch(
      "https://gtfsrt.prod.obanyc.com/vehiclePositions?key=" + encodeURIComponent(key),
      { cf: { cacheEverything: true, cacheTtlByStatus: { "200-299": 10, "300-599": 0 } } }
    );
    if (!upstream.ok) {
      // Say why without revealing anything about the key beyond its shape.
      return new Response(JSON.stringify({
        error: "upstream " + upstream.status,
        keyLooksRight: /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(key),
        keyLength: key.length, keyHasSpaces: /\s/.test(key),
        from: upstream.headers.get("x-cache") || upstream.headers.get("server") || "",
      }), { status: 502, headers: { ...JSON_HEADERS, "cache-control": "no-store" } });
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
