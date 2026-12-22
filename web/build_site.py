#!/usr/bin/env python3
"""Build the Bus Index site from the computed reports. Standard library only,
because Cloudflare Pages runs this file on its own servers.

  web/template.html              markup, styles and scripts
  web/index.html   (built)       the page, with route numbers and the outlook inlined
  web/map.json     (built)       stops and route lines, fetched only when needed

  python3 web/build_site.py --static               public site, no Live page
  python3 web/build_site.py --static --live-proxy  public site + Live (needs functions/api)
  python3 web/build_site.py                        local site + Live (needs busawful.webapp)
"""
from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent
# Cloudflare Web Analytics token (no cookies, no personal data). Empty = off.
CF_ANALYTICS_TOKEN = ""


def load(rel: str):
    p = ROOT / rel
    return json.loads(p.read_text()) if p.exists() else None


def js(x) -> str:
    return json.dumps(x, separators=(",", ":")).replace("</", "<\\/")


def main() -> None:
    static, proxy = "--static" in sys.argv, "--live-proxy" in sys.argv
    data = load("metric/out/route_index.json")
    shapes = load("metric/out/route_shapes.json") or {}
    val = load("metric/out/mta_validation.json")
    if val:
        val = {k: v for k, v in val.items() if not isinstance(v, list)}
    stops, detail = data.pop("stops_geo"), data.pop("stop_detail")
    data |= {"validation": val, "forecast": load("model/out/forecast.json")}
    (WEB / "map.json").write_text(json.dumps(
        {"stops": stops, "detail": detail, "shapes": {r: s["lines"] for r, s in shapes.items()}}, separators=(",", ":")))

    token = os.environ.get("BUSINDEX_CF_TOKEN", CF_ANALYTICS_TOKEN).strip()
    beacon = ('<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
              f"data-cf-beacon='{{\"token\": \"{token}\"}}'></script>") if static and token else ""
    photo = base64.b64encode((WEB / "assets" / "bus-hero.jpg").read_bytes()).decode()
    html = ((WEB / "template.html").read_text()
            .replace("<!--ANALYTICS-->", beacon)
            .replace("/*LIVE*/", "true" if proxy or not static else "false")
            .replace("/*BUSPHOTO*/", "data:image/jpeg;base64," + photo)
            .replace("/*DATA*/", js(data)))
    (WEB / "index.html").write_text(html)
    print(f"index.html {len(html)//1024} KB, map.json {(WEB/'map.json').stat().st_size//1024} KB, "
          f"live {'on' if proxy or not static else 'off'}")


if __name__ == "__main__":
    main()
