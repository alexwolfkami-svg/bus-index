// GET /api/alerts — active MTA bus service changes, proxied from MTA Bus Time.
// Key stays server-side (env MTA_BUS_API_KEY). Matches the frontend's loadAlerts().

import { decodeAlerts } from "../_gtfsrt.js";

const JSON_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "public, max-age=60",
  "access-control-allow-origin": "*",
};

export async function onRequestGet(context) {
  const key = context.env.MTA_BUS_API_KEY;
  if (!key) {
    return new Response(JSON.stringify({ count: 0, alerts: [] }), { headers: JSON_HEADERS });
  }
  try {
    const upstream = await fetch(
      "https://gtfsrt.prod.obanyc.com/alerts?key=" + encodeURIComponent(key),
      { cf: { cacheTtl: 45, cacheEverything: true } }
    );
    if (!upstream.ok) {
      return new Response(JSON.stringify({ count: 0, alerts: [] }), { headers: JSON_HEADERS });
    }
    const buf = new Uint8Array(await upstream.arrayBuffer());
    const alerts = decodeAlerts(buf);
    return new Response(JSON.stringify({ count: alerts.length, alerts }), { headers: JSON_HEADERS });
  } catch (e) {
    return new Response(JSON.stringify({ count: 0, alerts: [] }), { headers: JSON_HEADERS });
  }
}
