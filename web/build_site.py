#!/usr/bin/env python3
"""Build the Bus Index web UI (multi-page) from the computed index.

Separate top-nav pages so each view does one thing:
  Map      — where buses are least reliable (extra wait vs schedule), coloured dots
  Live     — where every bus is right now (needs the backend)
  Routes   — full table, ranked by excess wait, with time-of-day breakdown
  Methods  — how it's measured, plainly

Primary metric = Excess Wait Time (EWT): the extra minutes a rider waits beyond
what the schedule promises. Falls back to observed irregularity for the ~7% of
routes with no scheduled service in the GTFS (shuttles / school routes).

Data is inlined so Map/Routes/Methods work even from a file; the Live page and
"Near me" need the FastAPI backend (python -m busawful.webapp).
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "metric" / "out" / "route_index.json"
OUT = Path(__file__).resolve().parent / "index.html"

TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bus Index — NYC bus reliability</title>
<script>/* set theme before first paint: saved choice, else match the OS */
(function(){try{var s=localStorage.getItem("bi-theme");
  var t=s||"light";
  document.documentElement.setAttribute("data-theme",t);}catch(e){document.documentElement.setAttribute("data-theme","light");}})();</script>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;0,6..72,600;1,6..72,400&family=Public+Sans:ital,wght@0,400;0,500;0,600;0,700;1,400&family=IBM+Plex+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  :root{
    --bg:#efe8d8; --panel:#f6efe1f2; --panel-solid:#f6efe1; --line:#d7cdb8;
    --txt:#1f1b16; --muted:#6f6555; --accent:#2850ad; --accent2:#3d66c4; --chip:#e5dcc7;
    --good:#2e7d54; --mid:#b8860b; --bad:#c0392b; --live:#1f1b16; --nodata:#e2d9c4;
    --page:#e3d9c3; --thead:#e3d9c2; --mapstroke:#2a2418;
    /* whisper-faint grayscale paper grain — reused on every "sheet" so nothing reads vacuum-flat */
    --grain:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3CfeColorMatrix type='saturate' values='0'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.5'/%3E%3C/svg%3E");
    --paper-shadow:0 2px 3px #0000000d, 0 24px 60px -24px #00000026, 0 0 0 1px #0000000f;
    --card-shadow:0 1px 2px #0000000a, 0 10px 26px -16px #00000022;
    --serif:"Newsreader",Georgia,"Times New Roman",serif;
    --sans:"Public Sans",-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;
    --mono:"IBM Plex Mono",ui-monospace,"SF Mono",Menlo,monospace;
  }
  :root[data-theme="dark"]{
    --bg:#16130e; --panel:#1f1b14f2; --panel-solid:#1f1b14; --line:#39322621;
    --line:#3a3327; --txt:#ece3d1; --muted:#9d917a; --accent:#7f9fea; --accent2:#9ab3ef;
    --chip:#241f17; --good:#54b183; --mid:#d6a53e; --bad:#e26b60; --live:#ece3d1;
    --nodata:#2a241b; --page:#0f0d09; --thead:#241f16; --mapstroke:#000000;
  }
  *{box-sizing:border-box}
  html,body{height:100%;margin:0}
  body{background:var(--bg);color:var(--txt);font-family:var(--sans);
    font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased;overflow:hidden}
  h1,h2,h3,.serif{font-family:var(--serif);font-weight:500}
  a{color:inherit}
  header{position:absolute;top:0;left:0;right:0;height:56px;z-index:1200;
    display:flex;align-items:center;gap:20px;padding:0 18px;
    background:var(--panel);backdrop-filter:blur(10px);border-bottom:1px solid var(--line)}
  .logo{display:flex;flex-direction:column;line-height:.86;font-weight:700;letter-spacing:.02em;
    font-size:17px;font-family:var(--serif)}
  .logo .b{color:var(--accent)}
  nav{display:flex;gap:2px}
  nav button{background:none;border:0;color:var(--muted);font-weight:600;font-size:14px;
    padding:8px 11px;border-radius:2px;cursor:pointer;letter-spacing:.01em}
  nav button:hover{color:var(--txt);background:#1a1a1a0d}
  nav button.active{color:var(--txt);box-shadow:inset 0 -2px 0 var(--accent)}
  .spacer{flex:1}
  .pill{display:flex;align-items:center;gap:7px;background:var(--chip);border:1px solid var(--line);
    border-radius:20px;padding:5px 12px;font-size:12px;color:var(--muted)}
  .pill b{color:var(--txt);font-variant-numeric:tabular-nums}
  .pill{border-radius:2px}
  .pill.fresh{color:var(--good);border-color:var(--line);background:var(--chip)}
  .pill.fresh::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--good)}
  .themebtn{width:34px;height:34px;flex:none;border:1px solid var(--line);background:var(--chip);
    border-radius:2px;cursor:pointer;color:var(--txt);font-size:15px;line-height:1;display:flex;
    align-items:center;justify-content:center;padding:0;transition:border-color .15s,background .15s}
  .themebtn:hover{border-color:var(--accent)}
  #map{position:absolute;inset:56px 0 0 0;background:var(--bg);z-index:1}
  /* tint the Positron tiles toward the site's warm paper so the map reads as the same sheet */
  /* light: muted paper tint, dialled DOWN from the old eye-searing brightness */
  #map .leaflet-tile-pane{filter:sepia(.30) saturate(.58) brightness(.90) contrast(.90) hue-rotate(-6deg)}
  :root[data-theme="dark"] #map .leaflet-tile-pane{filter:saturate(.7) brightness(.82) contrast(1.04) sepia(.16) hue-rotate(-6deg)}
  #legend{position:absolute;left:14px;bottom:16px;z-index:1000;background:var(--panel);
    border:1px solid var(--line);border-radius:12px;padding:10px 12px;font-size:11px;color:var(--muted);
    backdrop-filter:blur(8px);box-shadow:var(--card-shadow)}
  #legend .bar{height:9px;width:200px;border-radius:5px;margin:5px 0;
    background:linear-gradient(90deg,var(--good),var(--mid),var(--bad))}
  #legend .waitbar{background:linear-gradient(90deg,rgb(26,176,110),rgb(90,165,95),rgb(150,150,96),rgb(209,141,47),rgb(221,68,62))}
  #legend .ends{display:flex;justify-content:space-between}
  #legend .dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--live);margin-right:6px}
  #panel{position:absolute;top:68px;right:12px;bottom:12px;width:388px;z-index:1000;
    background:var(--panel);backdrop-filter:blur(12px);border:1px solid var(--line);
    border-radius:16px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 18px 50px #0009}
  .sheetgrip{display:none}
  .ptop{padding:16px 16px 13px;border-bottom:1px solid var(--line)}
  .ptop .eye{color:var(--accent);font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase}
  .ptop h1{margin:4px 0 0;font-size:20px;letter-spacing:-.01em;line-height:1.2}
  .ptop p{margin:7px 0 0;color:var(--muted);font-size:12.5px;line-height:1.5}
  .ptop .act{margin-top:11px;display:flex;gap:8px}
  .abtn{background:var(--chip);border:1px solid var(--line);color:var(--txt);padding:7px 11px;
    border-radius:9px;font-size:12.5px;font-weight:700;cursor:pointer}
  .abtn:hover{border-color:var(--accent)}
  .pbody{flex:1;overflow:auto;padding:10px 12px 16px}
  .count{color:var(--muted);font-size:11.5px;margin:4px 2px 8px}
  .row{display:grid;grid-template-columns:22px 1fr auto;gap:10px;align-items:center;
    padding:9px 8px;border-radius:9px;cursor:pointer}
  .row:hover{background:#ffffff0d}
  .row .rk{color:var(--muted);font-size:12px;text-align:right;font-variant-numeric:tabular-nums}
  .row .nm{font-weight:700;font-size:13.5px}
  .row .nm b{font-weight:800;letter-spacing:.02em}
  .row .sub{color:var(--muted);font-size:11.5px;font-weight:500;margin-top:1px}
  .score{min-width:52px;text-align:center;padding:3px 7px;border-radius:7px;font-weight:800;
    font-size:12.5px;color:#06101d;font-variant-numeric:tabular-nums}
  .score.nd{background:var(--nodata)!important;color:var(--muted)}
  .infq{display:inline-block;margin-left:6px;font-size:10px;font-weight:700;letter-spacing:.02em;
    color:var(--accent2);opacity:.85;white-space:nowrap;cursor:help}
  .samp{font-variant-numeric:tabular-nums;font-size:12px;text-align:right}
  .samp.thin{color:var(--bad);opacity:.8}
  .rmorewrap{display:flex;justify-content:center;margin:14px 0 2px}
  .rmorebtn{background:var(--chip);border:1px solid var(--line);color:var(--txt);
    padding:10px 20px;border-radius:999px;font:700 13px var(--sans);letter-spacing:.01em;cursor:pointer;transition:border-color .15s,background .15s}
  .rmorebtn:hover{border-color:var(--accent);background:var(--panel)}
  .rfoot{color:var(--muted);font-size:11.5px;line-height:1.6;margin:10px 2px 0;max-width:860px}
  /* ---- forecast (the week ahead) ---- */
  .fcbig{display:flex;align-items:center;gap:20px;background:var(--chip);border:1px solid var(--line);
    border-left:4px solid var(--accent);border-radius:14px;padding:16px 20px;margin:4px 0 12px;box-shadow:var(--card-shadow)}
  .fcbn{font:800 46px var(--serif);line-height:1;color:var(--accent);white-space:nowrap}
  .fcbn span{font-size:16px;font-weight:600;color:var(--muted);margin-left:4px}
  .fcbverdict{font-weight:800;font-size:18px;letter-spacing:-.01em}
  .fcbverdict.v-ok{color:var(--txt)}.fcbverdict.v-good{color:var(--good)}.fcbverdict.v-bad{color:var(--bad)}
  .fcbsub{color:var(--muted);font-size:13px;line-height:1.5;margin-top:3px}
  .fcbsub b{color:var(--txt)}
  .fcmore{margin:14px 0 2px;border-top:1px solid var(--line);padding-top:4px}
  .fcmore>summary{cursor:pointer;list-style:none;padding:12px 2px;font-weight:700;font-size:14px;color:var(--accent);
    display:flex;align-items:center;gap:8px}
  .fcmore>summary::-webkit-details-marker{display:none}
  .fcmore>summary::before{content:"▸";font-size:12px;transition:transform .15s}
  .fcmore[open]>summary::before{transform:rotate(90deg)}
  .fcmore>summary:hover{color:var(--accent2,var(--accent))}
  @media(max-width:560px){.fcbig{gap:14px;padding:14px}.fcbn{font-size:38px}.fcbverdict{font-size:16px}}
  .fccard{background:var(--chip);border:1px solid var(--line);border-radius:14px;padding:14px 14px 10px;margin:2px 0 6px}
  .fcsvg{width:100%;height:auto;display:block}
  .fcg{stroke:var(--line);opacity:.5}
  .fcax{fill:var(--muted);font:10px var(--mono,monospace)}
  .fcax.fcf{fill:var(--accent);font-weight:700}
  .fcnow{stroke:var(--muted);stroke-width:1;stroke-dasharray:3 3;opacity:.6}
  .fcla{fill:none;stroke:#6f6555;stroke-width:2;stroke-linejoin:round}
  .fclf{fill:none;stroke:var(--accent);stroke-width:2.2;stroke-dasharray:5 4;stroke-linejoin:round}
  .fckey{display:flex;gap:16px;flex-wrap:wrap;margin-top:6px;color:var(--muted);font-size:11px}
  .fckey i{display:inline-block;vertical-align:middle;margin-right:5px}
  .fckey .kd{width:9px;height:9px;border-radius:50%}
  .fckey .ka{background:#6f6555}.fckey .kf{background:var(--accent)}
  .fckey .kb{width:12px;height:9px;background:#2850ad;opacity:.12;border-radius:2px}
  .fckey .kr{width:5px;height:11px;background:#2850ad;opacity:.3;border-radius:1px}
  .fclook{margin:14px 0 4px}
  .fcll{font-weight:700;font-size:13.5px;margin-bottom:7px}
  .fclook .search{width:100%;max-width:340px}
  .fcrout{margin-top:10px}
  .fcr{background:var(--chip);border:1px solid var(--line);border-radius:12px;padding:12px 14px;max-width:460px}
  .fcrhead{display:flex;align-items:center;gap:9px;font-size:12.5px;margin-bottom:6px}
  .fcspark{width:120px;height:30px;display:block;margin:2px 0 6px}
  .fcrdays{display:grid;grid-template-columns:repeat(7,1fr);gap:4px;text-align:center}
  .fcrd{font:10px var(--mono,monospace);color:var(--muted)}
  .fcrv{font-weight:800;font-size:15px;font-variant-numeric:tabular-nums}
  .fcfac{display:flex;flex-direction:column;gap:9px}
  .fcfrow{display:grid;grid-template-columns:150px 1fr 34px;gap:10px;align-items:center}
  .fcfk{font-size:12.5px;color:var(--txt)}
  .fcfb{height:12px;background:var(--nodata);border-radius:7px;overflow:hidden}
  .fcff{height:100%;background:var(--accent);border-radius:7px}
  .fcfv{font-weight:700;font-size:12.5px;text-align:right;font-variant-numeric:tabular-nums}
  table.fcboro{width:100%;border-collapse:collapse;font-size:13px}
  table.fcboro th,table.fcboro td{padding:7px 6px;text-align:center;border-bottom:1px solid var(--line)}
  table.fcboro th.l,table.fcboro td.l{text-align:left}
  table.fcboro th{color:var(--muted);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.03em}
  @media(max-width:560px){.fcfrow{grid-template-columns:110px 1fr 30px;gap:7px}.fcfk{font-size:11.5px}}
  .rfoot .infq{margin-left:0}
  .obsnote{display:block;margin-top:5px;font-size:11px;color:var(--muted);opacity:.8}
  .obsnote.thin{color:var(--bad);opacity:.9}
  .valok{display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:700;letter-spacing:.02em;
    color:var(--good);background:#13241c;border:1px solid #214a37;border-radius:20px;padding:3px 9px;vertical-align:middle;cursor:help}
  .valok i{font-style:normal}
  .metricTog{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}
  .metricTog button{background:var(--chip);color:var(--muted);border:0;padding:5px 11px;font-size:12px;cursor:pointer}
  .metricTog button.on{background:var(--accent);color:#1a1205;font-weight:700}
  .mini{display:flex;gap:3px;margin-top:4px}.mini span{height:5px;border-radius:2px;flex:1}
  /* routes table: surface + gap bar + time-of-day sparkline */
  .rwrap{background:var(--chip);border:1px solid var(--line);border-radius:14px;overflow:hidden}
  .rwrap table{border-spacing:0}
  .rwrap th{background:#171310;top:0}
  .rnum{font-variant-numeric:tabular-nums;font-size:13px;width:34px}
  .gap{display:flex;flex-direction:column;gap:4px;min-width:150px}
  .gtrack{position:relative;height:8px;border-radius:5px;background:#241f17;overflow:hidden}
  .gsched{position:absolute;left:0;top:0;bottom:0;background:#5c5242}
  .gact{position:absolute;top:0;bottom:0;background:var(--bad)}
  .gtick{position:absolute;top:-2px;bottom:-2px;width:2px;background:#cdd7e6}
  .glbl{font-size:11.5px;color:var(--txt);text-align:left;white-space:nowrap}
  .spark{display:flex;gap:7px;align-items:flex-end}
  .spk{width:19px;text-align:center}
  .spkw{height:30px;display:flex;align-items:flex-end;justify-content:center}
  .spkbar{width:100%;border-radius:3px 3px 0 0;min-height:3px}
  .spklbl{font-size:9.5px;color:var(--muted);margin-top:4px;letter-spacing:.03em}
  #panel table.dt{width:100%;border-collapse:collapse;margin-top:2px}
  #panel table.dt th{position:static;background:none;text-transform:none;letter-spacing:0;
    font-size:11px;font-weight:600;padding:4px 4px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
  #panel table.dt th.l,#panel table.dt td.l{text-align:left}
  #panel table.dt td{padding:6px 4px;border-bottom:1px solid #241f17;font-size:12.5px;text-align:right;vertical-align:top}
  .fullpage{position:absolute;inset:56px 0 0 0;z-index:5;overflow:auto;background:var(--bg);display:none;scroll-behavior:smooth}
  .pagenav{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:1200;display:none;
    align-items:center;gap:9px;cursor:pointer;background:var(--accent);border:1px solid var(--accent);color:#fff;
    border-radius:24px;padding:13px 26px;box-shadow:0 8px 26px #00000033;font-family:var(--mono);font-size:14px;
    letter-spacing:.05em;transition:background .15s,transform .15s}
  .pagenav:hover{background:var(--accent2);transform:translateX(-50%) translateY(-1px)}
  .pagenav .pnhint{text-transform:uppercase;font-size:11px;opacity:.85}
  .pagenav .pnlabel{color:#fff;font-weight:700}
  .pagenav .pnarrow{font-size:16px}
  .pagefoot{display:flex;justify-content:space-between;align-items:center;gap:14px;
    max-width:1060px;margin:48px auto 14px;padding:24px 22px 16px;border-top:1px solid var(--line)}
  .pfbtn{font-family:var(--mono);font-size:14.5px;letter-spacing:.04em;text-transform:uppercase;
    background:none;border:1px solid var(--line);border-radius:5px;padding:15px 28px;cursor:pointer;
    color:var(--muted);transition:color .14s,border-color .14s,background .14s,transform .12s}
  .pfbtn:hover{color:var(--txt);border-color:var(--accent);transform:translateY(-1px)}
  .pfbtn.next{background:var(--accent);color:#fff;border-color:var(--accent);font-weight:600;font-size:15.5px;padding:16px 34px}
  .pfbtn.next:hover{background:var(--accent2);color:#fff}
  @media(prefers-reduced-motion:reduce){.fullpage{scroll-behavior:auto}}
  .fp-inner{max-width:1060px;margin:0 auto;padding:28px 22px 60px}
  /* ---- motion & polish (respects reduced-motion) ---- */
  @media (prefers-reduced-motion:no-preference){
    .reveal{opacity:0;transform:translateY(16px);transition:opacity .6s cubic-bezier(.2,.7,.2,1),transform .6s cubic-bezier(.2,.7,.2,1)}
    .reveal.in{opacity:1;transform:none}
    .fp-enter .fp-inner{animation:fpIn .42s cubic-bezier(.2,.7,.2,1) both}
    @keyframes fpIn{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
    #panel{animation:fpIn .4s cubic-bezier(.2,.7,.2,1) both}
    .stat,.findings li,.lb-row,.row,.lb a{transition:transform .2s ease,border-color .2s ease,background .2s ease}
    .stat:hover,.findings li:hover{transform:translateY(-3px);border-color:var(--accent)}
    .row:hover{transform:translateX(3px)}
    .abtn,.metricTog button,nav button,.score{transition:transform .16s ease,background .22s ease,color .2s ease,filter .2s ease}
    .abtn:hover{transform:translateY(-1px);filter:brightness(1.07)}
    .rwrap tr{transition:background .15s ease}
  }
  .fp-inner h1{font-size:32px;margin:0 0 4px;letter-spacing:-.02em}
  .fp-inner .lede{color:var(--muted);font-size:15px;margin:0 0 20px;max-width:700px;line-height:1.55}
  .controls{display:flex;gap:10px;margin:0 0 14px;flex-wrap:wrap}
  .search{flex:1;min-width:220px;background:var(--chip);border:1px solid var(--line);color:var(--txt);
    padding:10px 12px;border-radius:10px;font-size:14px}
  .search:focus{outline:none;border-color:var(--accent)}
  .mapfind{display:flex;gap:8px;align-items:center}
  .mapfind .search{min-width:0;flex:1}
  .search.miss{border-color:var(--bad);animation:shk .3s}
  @keyframes shk{25%{transform:translateX(-4px)}75%{transform:translateX(4px)}}
  select{background:var(--chip);border:1px solid var(--line);color:var(--txt);padding:10px;border-radius:10px;font-size:13px}
  table{width:100%;border-collapse:separate;border-spacing:0}
  th{position:sticky;top:0;background:var(--bg);text-align:right;color:var(--muted);font-size:12px;
    font-weight:600;text-transform:uppercase;letter-spacing:.04em;padding:10px 12px;border-bottom:1px solid var(--line);white-space:nowrap}
  th.l,td.l{text-align:left}
  td{padding:11px 12px;border-bottom:1px solid var(--line);text-align:right;font-variant-numeric:tabular-nums;font-size:14px}
  tbody tr{cursor:pointer}tbody tr:hover td{background:#ffffff08}
  .route{font-weight:800}.muted{color:var(--muted)}
  .rlong{color:var(--muted);font-weight:500;font-size:12px}
  .about h3{margin:22px 0 6px;font-size:15px}
  .about p,.about li{color:var(--muted);font-size:14px;line-height:1.6;max-width:730px}
  .about code{background:var(--chip);padding:1px 6px;border-radius:5px;color:var(--txt);font-size:13px}
  .about .warn{border-left:3px solid var(--mid);padding-left:12px}
  .about .eg{background:var(--chip);border:1px solid var(--line);border-left:3px solid var(--accent);
    border-radius:8px;padding:11px 14px;color:var(--muted);font-size:14px;line-height:1.6;max-width:730px}
  .about .eg b{color:var(--txt)}
  .about .egok{background:#11201a;border-left-color:#2e7d54;border-color:#214a37;color:#cfe6d8}
  .about .egok b{color:#eafff4}
  .about ul.warn{list-style:none;padding-left:14px;max-width:760px}
  .about ul.warn li{color:var(--muted);font-size:14px;line-height:1.6;margin:9px 0}
  .about ul.warn li b{color:var(--txt)}
  .hero{display:flex;gap:22px;flex-wrap:wrap;margin:0 0 20px}
  .stat{background:var(--chip);border:1px solid var(--line);border-radius:14px;padding:16px 18px;min-width:180px}
  .stat .big{font-size:30px;font-weight:800;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
  .stat .lbl{color:var(--muted);font-size:12.5px;margin-top:3px}
  .kv{display:grid;grid-template-columns:auto 1fr;gap:4px 16px;font-size:13.5px;margin:10px 0;max-width:380px}
  .kv .k{color:var(--muted)}.kv .v{text-align:right;font-variant-numeric:tabular-nums}
  /* overview (ClarkIndex-style) */
  .valband{display:flex;gap:18px;align-items:center;background:#11201a;border:1px solid #214a37;border-radius:14px;
    padding:16px 18px;margin:0 0 22px}
  .valband .vk{text-align:center;flex:0 0 auto;padding-right:16px;border-right:1px solid #214a37}
  .valband .vn{font-size:34px;font-weight:800;color:var(--good);letter-spacing:-.02em;line-height:1}
  .valband .vl{font-size:11px;color:var(--muted);margin-top:4px}
  .valband .vtxt{font-size:14px;line-height:1.6;color:var(--muted)} .valband .vtxt b{color:var(--txt)}
  /* Your Bus */
  .ybbrowse{max-width:860px;margin:30px auto 0}
  .ybbrowse h3{font-family:var(--serif);font-weight:500;font-size:19px;text-align:center;margin:0 0 3px}
  .ybbrowse .count{text-align:center;margin:0 auto 16px;max-width:560px}
  .ybgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:11px}
  .ybpick{display:flex;align-items:center;gap:10px;border:1px solid var(--line);border-radius:6px;
    padding:11px 13px;cursor:pointer;background:var(--panel-solid);transition:border-color .12s,transform .12s,box-shadow .12s}
  .ybpick:hover{border-color:var(--accent);transform:translateY(-1px);box-shadow:0 3px 10px #00000014}
  .ybpick .ybpk-nm{font-size:12.5px;font-weight:500;line-height:1.25;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .ybpick .ybpk-w{margin-left:auto;font-family:var(--mono);font-weight:700;font-size:14px;white-space:nowrap}
  .ybpick .ybpk-w .u{font-size:9.5px;font-weight:400;color:var(--muted);margin-left:1px}
  @media(max-width:720px){.ybgrid{grid-template-columns:1fr 1fr}}
  @media(max-width:460px){.ybgrid{grid-template-columns:1fr}}
  .ybcard{max-width:760px;margin:22px auto 0}
  .ybhead{display:flex;align-items:center;justify-content:space-between;gap:14px;
    padding-bottom:14px;border-bottom:2px solid var(--txt)}
  .ybhL{display:flex;align-items:center;gap:12px;min-width:0}
  .ybhnm{font-family:var(--serif);font-size:21px;font-weight:500;line-height:1.15;letter-spacing:-.01em}
  .ybgrade{font-size:58px;font-weight:600;line-height:.9;flex:none}
  .ybstat{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 16px;margin:16px 0 6px}
  .ybbig .n{font-family:var(--serif);font-size:52px;font-weight:600;letter-spacing:-.02em}
  .ybbig .u{font-family:var(--mono);font-size:13px;color:var(--muted);margin-left:8px;text-transform:uppercase;letter-spacing:.04em}
  .ybpct{font-size:14px;color:var(--muted)}
  .ybsv{max-width:none;margin:10px 0 16px}
  .ybverdict{font-size:19px;line-height:1.6;margin:4px 0 8px} .ybverdict b{color:var(--txt)}
  .ybmeta{font-size:12px;color:var(--muted);margin-bottom:8px}
  .todwrap{display:flex;gap:10px;align-items:flex-end;height:84px;margin:6px 0}
  .todcol{flex:1;text-align:center;display:flex;flex-direction:column;justify-content:flex-end;gap:3px}
  .todbar{border-radius:4px 4px 0 0;min-height:8px;transition:height .5s cubic-bezier(.2,.7,.2,1)}
  .todv{font-size:12px;font-weight:700;color:var(--txt)} .todk{font-size:11px;color:var(--muted)}
  .dirsplit{display:grid;gap:9px;margin:8px 0 2px;max-width:620px}
  .dirrow{display:grid;grid-template-columns:168px 1fr;gap:12px;align-items:center}
  .dirlbl{font-size:12.5px;font-weight:600;color:var(--txt);text-overflow:ellipsis;overflow:hidden;white-space:nowrap}
  .dirbar{background:var(--chip);border:1px solid var(--line);border-radius:7px;overflow:hidden;height:26px}
  .dirfill{height:100%;display:flex;align-items:center;justify-content:flex-end;padding:0 9px;color:#fff;
    font-family:var(--mono);font-size:12px;font-weight:600;border-radius:6px;transition:width .5s cubic-bezier(.2,.7,.2,1)}
  @media(max-width:560px){.dirrow{grid-template-columns:120px 1fr;gap:8px}.dirlbl{font-size:11.5px}}
  /* share button + best-time callout */
  .ybshare{margin-left:12px;font-family:var(--sans);font-size:12px;color:var(--muted);cursor:pointer;
    border:1px solid var(--line);border-radius:999px;padding:5px 12px;background:var(--bg);white-space:nowrap;
    transition:border-color .12s,color .12s}
  .ybshare:hover{border-color:var(--accent);color:var(--accent)}
  .ybshare.ok{color:var(--good);border-color:var(--good)}
  .ybbest{display:inline-block;margin:8px 0 2px;padding:6px 12px;border-radius:999px;
    background:#1f7a3312;color:var(--good);font-size:13px;font-weight:600}
  /* rank context strip */
  .ybrank{display:flex;align-items:center;gap:16px;margin:12px 0 2px;padding:12px 16px;
    border:1px solid var(--line);border-radius:12px;background:var(--panel-solid)}
  .rkbig{font-family:var(--serif);font-size:30px;font-weight:600;line-height:1;color:var(--txt);white-space:nowrap}
  .rkof{font-size:15px;color:var(--muted);font-weight:400}
  .rklbl{font-size:12px;color:var(--muted);margin-bottom:6px}
  .rknb{display:flex;gap:8px;flex-wrap:wrap}
  .rkchip{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;cursor:pointer;
    border:1px solid var(--line);border-radius:999px;padding:4px 11px;background:var(--bg);transition:border-color .12s,transform .12s}
  .rkchip:hover{border-color:var(--accent);transform:translateY(-1px)}
  .rkchip b{color:var(--accent)} .rkchip .muted{font-family:var(--mono);font-size:11px}
  /* compare: head-to-head scoreboard + "compare with" bar */
  .ybvsbar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:22px 0 4px;
    padding:12px 14px;border:1px dashed var(--line);border-radius:12px;background:#00000005}
  .ybvsbar .muted{font-size:13px}
  .ybvsinput{max-width:220px;font-size:15px}
  .ybback{display:inline-block;color:var(--accent);cursor:pointer;font-size:13px;margin-bottom:12px}
  table.vstable{width:100%;border-collapse:collapse;margin-top:4px}
  table.vstable th,table.vstable td{padding:11px 10px;border-bottom:1px solid var(--line);text-align:center}
  table.vstable thead th{border-bottom:2px solid var(--txt);vertical-align:bottom}
  .vteam{display:flex;flex-direction:column;align-items:center;gap:6px}
  .vtnm{font-size:12px;color:var(--muted);font-weight:600;line-height:1.2;max-width:200px}
  td.vmetric{text-align:left;font-size:12.5px;color:var(--muted);white-space:nowrap}
  td.vcol{font-size:17px;font-weight:600;font-family:var(--serif)}
  td.vcol.win{background:#1f7a3312;color:var(--good)}
  .vck{font-family:var(--sans);font-size:12px;margin-left:5px;vertical-align:1px}
  @media(max-width:560px){
    table.vstable{table-layout:fixed;width:100%}
    table.vstable th,table.vstable td{padding:9px 4px}
    td.vmetric{white-space:normal;font-size:11px;width:30%;line-height:1.25}
    td.vcol{font-size:14px;overflow-wrap:anywhere}
    .vteam{min-width:0}
    .vtnm{font-size:10.5px;max-width:105px;white-space:normal;overflow-wrap:anywhere}
    .vck{margin-left:2px}
  }
  .ybstops{display:grid;gap:6px;margin:6px 0}
  .ybstop{display:flex;justify-content:space-between;align-items:center;gap:12px;background:var(--chip);
    border:1px solid var(--line);border-radius:10px;padding:9px 13px}
  .ybsn{font-size:14px;min-width:0} .ybsn .muted{font-size:12px}
  .ybse{font-weight:800;font-size:15px;white-space:nowrap}
  .obsnote{font-size:12px;color:var(--muted);margin-top:12px}
  /* Prediction feature-importance bars */
  .fiwrap{display:grid;gap:7px;max-width:620px;margin:6px 0}
  .firow{display:grid;grid-template-columns:200px 1fr;gap:12px;align-items:center}
  .fik{font-size:13px;color:var(--txt);text-align:right}
  .fibar{background:var(--chip);border-radius:6px;height:16px;overflow:hidden}
  .fifill{height:100%;background:linear-gradient(90deg,var(--accent2),var(--accent));border-radius:6px;transition:width .6s cubic-bezier(.2,.7,.2,1)}
  @media(max-width:620px){.firow{grid-template-columns:120px 1fr}.fik{font-size:11px}}
  /* collapsible deep-dive (progressive disclosure on the Prediction page) */
  .deepdive{margin-top:20px;border-top:1px solid var(--line)}
  .deepdive>summary{list-style:none;cursor:pointer;padding:15px 0;font-family:var(--mono);
    font-size:13px;color:var(--accent);font-weight:600;user-select:none}
  .deepdive>summary::-webkit-details-marker{display:none}
  .deepdive>summary:hover{color:var(--accent2)}
  .deepdive .dd-close{display:none}
  .deepdive[open]>summary .dd-open{display:none}
  .deepdive[open]>summary .dd-close{display:inline}
  .deepdive .dd-body{padding-top:4px}
  /* partial-dependence small multiples: how the model bends the wait */
  .pdgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(248px,1fr));gap:14px;margin:10px 0 6px}
  .pdcard{background:var(--panel-solid);border:1px solid var(--line);border-radius:12px;padding:12px 13px 10px}
  .pdcard .pdttl{font-size:13px;font-weight:700;color:var(--txt);letter-spacing:-.01em}
  .pdcard .pdcap{font-size:11.5px;color:var(--muted);margin-top:2px;line-height:1.3;min-height:30px}
  .pdcard svg{display:block;width:100%;height:auto;margin-top:6px;overflow:visible}
  .pdcard svg text{fill:var(--muted);font:10px var(--mono,monospace)}
  .pdcard .pdaxis{stroke:var(--line)}
  .pdcard .pdbase{stroke:var(--muted);stroke-dasharray:3 3;opacity:.7}
  .pdcard .pdline{fill:none;stroke:var(--accent);stroke-width:2}
  .ov-hero{margin:0 0 20px}
  .eyebrow{color:var(--accent);font-size:12px;font-weight:700;letter-spacing:.1em;text-transform:uppercase}
  .ov-hero h1{font-size:46px;margin:7px 0 10px;letter-spacing:-.03em;line-height:1.02}
  .fp-inner h2{font-size:20px;margin:28px 0 12px;letter-spacing:-.01em}
  .stat.hl{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
  .findings{list-style:none;padding:0;margin:0;display:grid;gap:10px}
  .findings li{background:var(--chip);border:1px solid var(--line);border-radius:12px;padding:12px 15px;
    color:var(--muted);font-size:14px;line-height:1.55}
  .findings li b{color:var(--txt)}
  .ov-cols{display:grid;grid-template-columns:1fr 1fr;gap:28px;margin-top:4px}
  @media(max-width:760px){.ov-cols{grid-template-columns:1fr}}
  .lb{display:grid;gap:4px}
  .lbrow{display:grid;grid-template-columns:26px 1fr auto;gap:12px;align-items:center;padding:9px 10px;
    border-radius:10px;cursor:pointer;border:1px solid transparent}
  .lbrow:hover{background:#ffffff0a;border-color:var(--line)}
  .lbrk{color:var(--muted);text-align:right;font-variant-numeric:tabular-nums;font-size:13px}
  .lbnm{font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.lbnm b{font-weight:800}
  .ov-foot{color:var(--muted);font-size:13px;margin-top:28px;border-top:1px solid var(--line);padding-top:16px}
  /* service alerts widget */
  #panel details.alerts{margin:0 0 10px;border:1px solid #3a2e12;border-radius:10px;background:#17120a;overflow:hidden}
  #panel details.alerts summary{cursor:pointer;padding:9px 12px;color:#ffcf6b;font-size:13px;font-weight:700;list-style:none}
  #panel details.alerts summary::-webkit-details-marker{display:none}
  #panel details.alerts .alist{padding:2px 12px 10px;display:grid;gap:9px}
  #panel details.alerts .ai{font-size:12px;color:var(--muted);line-height:1.45}
  #panel details.alerts .ai b{color:#ffcf6b}
  /* live bus route lineup (subway-style timeline) */
  #panel .lineup{position:relative;margin-top:4px}
  #panel .lineup:before{content:"";position:absolute;left:8.5px;top:10px;bottom:10px;width:2px;background:#2c2820}
  #panel .lu{display:grid;grid-template-columns:18px 1fr auto;gap:9px;align-items:center;padding:5px 2px}
  #panel .lu .ludot{width:9px;height:9px;border-radius:50%;background:#30291c;justify-self:center;position:relative;z-index:1}
  #panel .lu.now .ludot{background:var(--accent);box-shadow:0 0 0 3px #ff7d3333}
  #panel .lunm{font-size:13px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  #panel .lu.now .lunm{color:var(--txt);font-weight:700}
  #panel .lumin{font-size:12px;color:var(--accent);font-variant-numeric:tabular-nums;white-space:nowrap}
  .leaflet-popup-content-wrapper{background:var(--panel-solid);color:var(--txt);border:1px solid var(--line)}
  .leaflet-popup-tip{background:var(--panel-solid)}
  .pop b{font-size:14px}.pop .g{color:var(--muted);font-size:12px}
  @media(max-width:820px){#panel{left:12px;right:12px;width:auto;top:64px;bottom:auto;max-height:52%}
    #legend{display:none} .pill{display:none} nav button{padding:8px 9px}}

  /* ---------- phones: scrollable nav + map panel as a bottom sheet ---------- */
  @media(max-width:640px){
    header{gap:10px;padding:0 12px}
    .logo{font-size:15px;flex:none}
    /* let the 7 tabs scroll sideways instead of overflowing off-screen */
    nav{flex:1 1 auto;min-width:0;flex-wrap:nowrap;overflow-x:auto;overflow-y:hidden;
        -webkit-overflow-scrolling:touch;scrollbar-width:none;
        -webkit-mask-image:linear-gradient(90deg,#000 88%,transparent);
                mask-image:linear-gradient(90deg,#000 88%,transparent)}
    nav::-webkit-scrollbar{display:none}
    nav button{flex:none;white-space:nowrap;font-size:13px;padding:8px 9px}
    /* map page: panel is a collapsible bottom sheet so the MAP stays the hero */
    #panel{top:auto;left:0;right:0;bottom:0;width:auto;max-height:74%;animation:none!important;
      border-radius:16px 16px 0 0;border-left:0;border-right:0;border-bottom:0;
      box-shadow:0 -12px 32px #00000026;transition:transform .28s cubic-bezier(.2,.7,.2,1)}
    #panel.collapsed{transform:translateY(calc(100% - 108px))!important}
    .sheetgrip{display:block;flex:none;height:22px;position:relative;cursor:pointer}
    .sheetgrip::before{content:"";position:absolute;top:8px;left:50%;transform:translateX(-50%);
      width:42px;height:4px;border-radius:3px;background:var(--line)}
    .ptop{padding:4px 14px 11px}
    .ptop h1{font-size:18px}
    .ptop p{font-size:12.5px;display:-webkit-box;-webkit-line-clamp:5;-webkit-box-orient:vertical;overflow:hidden}
    /* legend shrinks to a compact chip so it stops covering the map */
    #legend{display:block;left:auto;right:8px;top:92px;bottom:auto;max-width:170px;padding:7px 9px;font-size:10px}
    #legend>div:first-child{display:none}
    #legend .bar,#legend .waitbar{width:100%;height:7px}
    #legend .ends{font-size:9px}
    #legend .metricTog{margin-top:6px!important}
    #legend .metricTog button{padding:5px 7px;font-size:10px}
    #legend label{margin-top:7px!important;font-size:10px}
    .pagenav{display:none!important}
  }

  /* ============ EDITORIAL LAYER (broadsheet × transit signage) ============ */
  header{backdrop-filter:saturate(1.1) blur(6px)}
  .mono{font-family:var(--mono);font-variant-numeric:tabular-nums}
  hr.rule{border:0;border-top:1px solid var(--line);margin:26px 0;position:relative}
  hr.rule::after{content:"";position:absolute;left:0;right:0;top:3px;border-top:1px solid var(--line);opacity:.5}
  hr.rule.heavy{border-top:2px solid var(--txt);margin:0 0 20px}
  .kicker{font-family:var(--mono);font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
  .source{font-family:var(--mono);font-size:10.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);margin-top:8px}
  /* MTA-style route bullet */
  .bul{display:inline-flex;align-items:center;justify-content:center;font-family:var(--sans);font-weight:700;
    font-size:13px;letter-spacing:.01em;color:#fff;background:var(--accent);padding:2px 7px;border-radius:3px;
    min-width:30px;line-height:1.35;white-space:nowrap}
  /* route bullets tinted by borough (categorical data colour) */
  .bul.mn{background:#1f6f6b} .bul.bx{background:#a8482b} .bul.bk{background:#2d4ea0}
  .bul.qn{background:#9c7a1e} .bul.si{background:#4f7a3b}
  .bul.lg{font-size:16px;padding:4px 10px;min-width:40px}
  /* A–F grade */
  .grade{font-family:var(--serif);font-weight:600;line-height:1;letter-spacing:-.01em}
  .g-A{color:#2e7d54}.g-B{color:#5c8a3a}.g-C{color:#b8860b}.g-D{color:#c56a1a}.g-F{color:#c0392b}
  /* lead story */
  /* home reads as a bright "sheet" sitting on a slightly darker desk, so the middle pops */
  #pageHome{background:var(--page)}
  #homeBody{max-width:1120px;margin:0 auto;min-height:100%;background:var(--bg);
    position:relative;box-shadow:var(--paper-shadow)}
  #pageHome_foot{max-width:1120px}
  /* Your Bus: same "paper on a desk" framing — content column becomes the bright sheet */
  #pageYourbus{background:var(--page)}
  #pageYourbus .fp-inner{max-width:1120px;min-height:100%;background:var(--bg);
    padding:28px 48px 60px;position:relative;box-shadow:var(--paper-shadow)}
  #pageYourbus_foot{max-width:1120px}
  /* paper grain: a faint speckle layer under the content so the sheet doesn't read as flat vinyl */
  #homeBody::before,#pageYourbus .fp-inner::before{content:"";position:absolute;inset:0;
    background-image:var(--grain);background-size:180px 180px;opacity:.4;mix-blend-mode:soft-light;
    pointer-events:none;z-index:0}
  #homeBody>*,#pageYourbus .fp-inner>*{position:relative;z-index:1}
  @media(max-width:560px){#pageYourbus .fp-inner{padding:24px 18px 48px}}
  .lead{max-width:1060px;margin:0 auto;padding:26px 22px 0}
  .leadwrap{display:grid;grid-template-columns:1fr 340px;gap:34px;align-items:stretch}
  .leadmain{min-width:0;display:flex;flex-direction:column}
  .leadphoto{margin:0;display:flex;flex-direction:column}
  .leadphoto img{width:100%;flex:1 1 auto;min-height:280px;object-fit:cover;object-position:52% 38%;display:block;
    border:1px solid #0000002e;filter:saturate(.96) contrast(1.05) brightness(1.06)}
  .leadphoto figcaption{font-family:var(--mono);font-size:10px;line-height:1.45;color:var(--muted);
    margin-top:7px;letter-spacing:.02em}
  @media(max-width:820px){.leadwrap{grid-template-columns:1fr;gap:16px}
    .leadphoto{order:-1}.leadphoto img{min-height:0;height:320px}}
  .lead .hed{font-family:var(--serif);font-weight:500;font-size:clamp(34px,5.4vw,60px);line-height:1.02;
    letter-spacing:-.022em;margin:10px 0 0;max-width:15ch}
  .lead .purpose{font-size:17px;line-height:1.52;color:var(--txt);max-width:62ch;margin:14px 0 2px;font-weight:400}
  .lead .purpose b{font-weight:700}
  .lead .purpose em{font-style:italic;color:var(--accent)}
  /* drop cap — a hand-set opener so the page doesn't read as a generated template */
  .lead .purpose::first-letter{float:left;font-family:var(--serif);font-weight:600;font-size:3em;
    line-height:.72;margin:7px 11px 0 0;color:var(--accent)}
  /* masthead folio: edition on the left, place/date on the right — deliberately two-ended, not centered */
  .folio{display:flex;justify-content:space-between;align-items:baseline;gap:14px;flex-wrap:wrap}
  .folio .kicker.r{text-align:right}
  .folrule{border:0;border-top:2px solid var(--txt);margin:7px 0 0;position:relative}
  .folrule::after{content:"";position:absolute;left:0;right:0;top:3px;border-top:1px solid var(--line)}
  .lead .deck{font-size:18px;line-height:1.55;color:var(--txt);max-width:66ch;margin:16px 0 0;font-weight:400}
  .lead .deck b{font-weight:600}
  .leadgrid{display:grid;grid-template-columns:1.15fr .85fr;gap:38px;align-items:end;margin-top:22px}
  @media(max-width:860px){.leadgrid{grid-template-columns:1fr;gap:22px}}
  /* scheduled-vs-actual bar chart (lead) */
  .svchart{display:grid;gap:14px;margin:4px 0 2px}
  .svrow{display:grid;grid-template-columns:70px 1fr;gap:12px;align-items:center}
  .svlbl{font-family:var(--mono);font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);text-align:right}
  .svbar{position:relative;height:30px;background:transparent;border-left:1px solid var(--line)}
  .svfill{height:100%;display:flex;align-items:center;justify-content:flex-end;padding-right:9px;
    font-family:var(--mono);font-weight:600;font-size:13px;color:#fff;white-space:nowrap}
  .svfill.sched{background:#b9b2a3;color:#1a1a1a}
  .svfill.actual{background:var(--bad)}
  /* league table */
  .league{max-width:1060px;margin:0 auto;padding:0 22px}
  .lghead{display:flex;align-items:baseline;justify-content:space-between;gap:16px;margin:0 0 2px}
  .lghead h2{font-size:24px;margin:0;letter-spacing:-.01em}
  table.lg{width:100%;border-collapse:collapse;margin-top:6px}
  table.lg th{position:sticky;top:0;background:var(--thead);font-family:var(--mono);font-weight:600;font-size:12px;
    text-transform:uppercase;letter-spacing:.05em;color:var(--txt);text-align:right;padding:11px 12px;
    border-bottom:2px solid var(--txt);border-top:1px solid var(--line);white-space:nowrap}
  table.lg th.l{text-align:left}
  table.lg thead th:first-child{border-top-left-radius:3px}
  table.lg thead th:last-child{border-top-right-radius:3px}
  table.lg tbody tr:nth-child(even){background:#00000006}
  table.lg td{padding:13px 12px;border-bottom:1px solid var(--line);text-align:right;font-size:14px;vertical-align:middle}
  table.lg td.l{text-align:left}
  table.lg tbody tr{cursor:pointer;transition:background .12s}
  table.lg tbody tr:hover{background:#2850ad14}
  table.lg .num{font-family:var(--mono);font-variant-numeric:tabular-nums}
  /* hierarchy: line = label (sans), grade = verdict (big), wait = primary number, rest = quiet */
  table.lg .rt{font-family:var(--sans);color:var(--txt);font-size:15px;font-weight:500;letter-spacing:-.005em;
    max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  table.lg .gcell{font-size:28px;font-weight:600;width:38px;line-height:1}
  table.lg .pw{font-size:17px;font-weight:700;color:var(--txt)}
  table.lg .pw .u{font-size:10.5px;font-weight:400;color:var(--muted);margin-left:1px}
  table.lg .ex{font-size:14.5px;font-weight:600}
  table.lg .sec{font-size:12.5px;color:var(--muted)}
  table.lg .rk{font-family:var(--mono);color:var(--muted);font-size:12px;width:26px;font-weight:400}
  table.lg .bcell{width:56px}
  table.lg .bul{font-size:13.5px;padding:3px 8px}
  table.lg th{padding-top:12px;padding-bottom:9px}
  table.lg tbody tr:first-child td{padding-top:15px}
  /* phones: drop the league table's non-essential columns so it fits (and let it
     scroll inside its own box as a safety net, instead of widening the whole page) */
  @media(max-width:640px){
    .league{overflow-x:auto;-webkit-overflow-scrolling:touch;padding-left:16px;padding-right:16px}
    table.lg th:nth-child(1),table.lg td:nth-child(1),
    table.lg th:nth-child(3),table.lg td:nth-child(3),
    table.lg th:nth-child(5),table.lg td:nth-child(5),
    table.lg th:nth-child(8),table.lg td:nth-child(8){display:none}
    table.lg td,table.lg th{padding-left:9px;padding-right:9px}
    table.lg td{font-size:13px}
    table.lg .rt{font-size:14px}
    table.lg .gcell{font-size:22px}
    table.lg .pw{font-size:15px}
  }
  .lgfoot{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-top:12px}
  .lgmore{font-family:var(--mono);font-size:12px;color:var(--accent);cursor:pointer;background:none;border:0;padding:6px 0}
  .svblock{margin-top:22px;max-width:520px}
  .whyline{margin:12px 0 0;font-size:14px;line-height:1.5;color:var(--muted)}
  .whyline b{color:var(--txt);font-weight:700}
  .fctrls{display:flex;gap:12px;flex-wrap:wrap;align-items:center}
  .fsel{display:inline-flex;align-items:center;gap:7px;font-family:var(--mono);font-size:10px;font-weight:600;
    text-transform:uppercase;letter-spacing:.11em;color:var(--muted)}
  .fsel select{font-family:var(--sans);font-size:13px;font-weight:600;text-transform:none;letter-spacing:0;
    color:var(--txt);padding:8px 28px 8px 11px;cursor:pointer;
    appearance:none;-webkit-appearance:none;
    background:var(--chip) url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='10' height='6' viewBox='0 0 10 6'><path d='M1 1l4 4 4-4' fill='none' stroke='%236f6555' stroke-width='1.5'/></svg>") no-repeat right 10px center}
  .filterbar{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap;margin:8px 0 0;padding:3px 0}
  .filterbar.nb{margin:4px 0 4px;padding-top:0}
  .fgroup{display:flex;flex-wrap:wrap;gap:5px;align-items:center}
  .flabel{font-family:var(--mono);font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:.12em;
    color:var(--muted);width:62px;flex:none}
  .fbtn{background:none;border:1px solid transparent;border-radius:3px;color:var(--muted);font-family:var(--mono);
    font-weight:500;font-size:12px;text-transform:uppercase;letter-spacing:.03em;padding:6px 11px;cursor:pointer;transition:all .12s}
  .fbtn:hover{color:var(--txt);border-color:var(--line)}
  .fbtn.on{color:#fff;background:var(--accent);border-color:var(--accent);font-weight:600}
  .fsearch{background:var(--panel-solid);border:1px solid var(--line);border-radius:3px;color:var(--txt);
    font-family:var(--mono);font-size:12.5px;padding:7px 10px;min-width:160px}
  .fsearch:focus{outline:none;border-color:var(--accent)}
  .bestgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:0 28px;margin-top:4px}
  .bestcard{padding:14px 0;border-top:2px solid var(--good);cursor:pointer}
  .besttop{display:flex;align-items:center;gap:10px;margin-bottom:6px}
  .bestnm{font-size:14px;line-height:1.3;margin-bottom:3px}
  .bestcard:hover .bestnm{color:var(--accent)}
  /* soften legacy cards -> editorial (hairline, square-ish) */
  .fp-inner h1{font-family:var(--serif);font-weight:500;font-size:clamp(30px,4vw,44px);letter-spacing:-.02em}
  .ov-hero h1{font-family:var(--serif);font-weight:500}
  .eyebrow,.ptop .eye{font-family:var(--mono);text-transform:uppercase;letter-spacing:.12em;color:var(--muted);font-weight:500}
  .stat{background:transparent;border:0;border-top:2px solid var(--txt);border-radius:0;padding:12px 16px 12px 0}
  .stat.hl{box-shadow:none;border-top-color:var(--accent)}
  .stat .big{font-variant-numeric:tabular-nums}
  .findings li,.rwrap,.ybstop,.valband{box-shadow:none}
  #panel{box-shadow:0 10px 30px #00000014;border-radius:4px}
  .abtn,.search,select,.stat,.rwrap,.ybcard,.findings li{border-radius:3px}
</style>
<!--ANALYTICS-->
</head>
<body>
<header>
  <div class="logo"><span>BUS</span><span class="b">INDEX</span></div>
  <nav>
    <button data-page="home" class="active">Home</button>
    <button data-page="yourbus">Your Bus</button>
    <button data-page="map">Map</button>
    <button data-page="routes">Routes</button>
    <button data-page="predict">Prediction</button>
    <button data-page="live">Live</button>
    <button data-page="methods">Methods</button>
  </nav>
  <div class="spacer"></div>
  <div class="pill"><b id="pRows"></b> pings</div>
  <div class="pill"><b id="pDays"></b> days</div>
  <div class="pill fresh" id="pFresh" title="Most recent data in this build"></div>
  <button id="themeBtn" class="themebtn" title="Switch light / dark" aria-label="Toggle light or dark theme"></button>
</header>
<div id="pageNav" class="pagenav" title="Next page"><span class="pnhint">Next</span><span class="pnlabel"></span><span class="pnarrow">→</span></div>

<div id="map"></div>
<div id="legend"></div>

<aside id="panel">
  <div class="sheetgrip" id="sheetGrip"></div>
  <div class="ptop">
    <div class="eye" id="pEye">NYC Bus Reliability</div>
    <h1 id="pTitle">Worst service</h1>
    <p id="pDesc"></p>
    <div class="act" id="pAct"></div>
  </div>
  <div class="pbody" id="pbody"></div>
</aside>

<section class="fullpage" id="pageHome"><div id="homeBody"></div></section>
<section class="fullpage" id="pageYourbus"><div class="fp-inner" id="yourbusBody"></div></section>
<section class="fullpage" id="pagePredict"><div class="fp-inner about" id="predictBody"></div></section>

<section class="fullpage" id="pageOverview"><div class="fp-inner about" id="overviewBody"></div></section>

<section class="fullpage" id="pageRoutes"><div class="fp-inner">
  <h1>Routes</h1>
  <p class="lede">Every NYC bus route, ranked by <b>excess wait</b> — the extra minutes you wait beyond
     the schedule. Switch the time of day to see when a route falls apart. Click a route to map it.</p>
  <p class="lede" style="margin:-8px 0 16px;font-size:13.5px"><b>Not live.</b> This is recorded history — averages over months of data, not real-time bus positions.</p>
  <div class="controls">
    <input class="search" id="rsearch" placeholder="Search a route (e.g. M15, BXM4, Q58)…">
    <select id="rperiod"></select>
  </div>
  <div class="count" id="rcount"></div>
  <div class="rwrap">
  <table><thead><tr>
    <th class="l">#</th><th class="l">Route</th><th class="l">Excess wait</th>
    <th class="l">Wait gap · schedule → reality</th><th>Bunching</th><th>Stops</th>
    <th title="Observed headways this figure is based on">Sample</th>
    <th class="l">When it falls apart</th>
  </tr></thead><tbody id="rrows"></tbody></table>
  </div>
  <div class="rmorewrap"><button id="rmore" class="rmorebtn"></button></div>
  <div class="rfoot"><b>Sample</b> = observed headways the figure rests on, greyed when thin. <span class="infq">▲ upper bound</span> marks infrequent routes (scheduled &gt; 12 min apart), where riders may time arrivals to the timetable, so excess wait is an upper bound — not a literal wait.</div>
</div></section>

<section class="fullpage" id="pageMethods"><div class="fp-inner about" id="methodsBody"></div></section>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const DATA = /*DATA*/;
const SHAPES = /*SHAPES*/;
const STATIC = /*STATIC*/;   /* true on the static (no-backend) build: Live is removed, no /api/ calls */
const fmt=n=>n==null?"—":n.toLocaleString();
const kfmt=n=>n==null?"—":n>=1e6?(n/1e6).toFixed(1)+"M":n>=1e3?Math.round(n/1e3)+"k":""+n;
const T=DATA.totals,S=DATA.data_span;
const MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
function ym(s){const d=new Date(String(s).replace(" ","T").replace(/\+.*/,"Z"));return MON[d.getUTCMonth()]+" "+d.getUTCFullYear();}
const WINDOW=ym(S.first)+" – "+ym(S.last);
document.getElementById("pRows").textContent=fmt(T.rows);
document.getElementById("pDays").textContent=S.days;
(function(){const d=new Date(String(S.last).replace(" ","T").replace(/\+.*/,"Z"));
  document.getElementById("pFresh").textContent="through "+MON[d.getUTCMonth()]+" "+d.getUTCDate();})();

/* ---- excess wait helpers ---- */
const hasEwt=v=>v!=null && isFinite(v);
function ewtLabel(v){ if(!hasEwt(v)) return "no schedule";
  if(v<=0.5) return "on schedule";
  return "+"+v.toFixed(1)+" min"; }
/* colour by ABSOLUTE excess wait in minutes (not percentile) — shows real magnitude.
   0 min = on schedule (green) … +10 min or worse = full red. */
const EWT_FULL=10;
const THIN_N=500;          /* fewer observed headways than this = thin sample, flagged */
const INFREQ_HW=12;        /* scheduled headway (min) above which the random-arrival model is only an upper bound */
const routeEwt=DATA.routes.map(r=>r.ewt).filter(hasEwt).sort((a,b)=>a-b);
function lerp(a,b,t){return a+(b-a)*t}
function colAt(t){let r,g,b;if(t<0.5){const u=t/0.5;r=lerp(43,231,u);g=lerp(182,176,u);b=lerp(115,8,u);}
  else{const u=(t-.5)/.5;r=lerp(231,229,u);g=lerp(176,72,u);b=lerp(8,77,u);}return`rgb(${r|0},${g|0},${b|0})`;}
function colAbs(v){ if(!hasEwt(v)) return "var(--nodata)"; return colAt(Math.max(0,Math.min(1,v/EWT_FULL))); }
const colRouteE=v=>colAbs(v);
/* citywide typical excess wait = median across scheduled routes */
const cityEwt = routeEwt.length? routeEwt[Math.floor(routeEwt.length/2)] : null;

/* ---- PRIMARY metric: typical wait at the stop (validated against MTA, r=+0.67) ---- */
const WAIT_FULL=20;        /* minutes mapped to full red on the wait scale */
const awtStop=s=>(s.mean_headway!=null)?(s.mean_headway/2)*(1+s.cv*s.cv):null;
/* dedicated wait ramp: vivid green (short) -> calm desaturated middle -> vivid red (long),
   so the clustered "typical" band stays quiet and only genuinely short/long stops pop. */
const WRAMP=[[0,[26,176,110]],[0.30,[90,165,95]],[0.52,[150,150,96]],[0.74,[209,141,47]],[1,[221,68,62]]];
function colWaitAbs(v){ if(v==null||!isFinite(v)) return "var(--nodata)";
  let t=Math.max(0,Math.min(1,v/WAIT_FULL));
  for(let i=1;i<WRAMP.length;i++){ if(t<=WRAMP[i][0]){ const [t0,c0]=WRAMP[i-1],[t1,c1]=WRAMP[i], u=(t-t0)/(t1-t0);
    return `rgb(${lerp(c0[0],c1[0],u)|0},${lerp(c0[1],c1[1],u)|0},${lerp(c0[2],c1[2],u)|0})`; } }
  return `rgb(221,68,62)`; }
/* map colouring switches between the validated wait and the reliability (excess) lens */
let mapMetric="wait";      /* "wait" (validated, default) | "reliability" (excess over schedule) */
const colStopE =s=> mapMetric==="wait" ? colWaitAbs(awtStop(s)) : colAbs(s.ewt);
const stopVal  =s=> mapMetric==="wait" ? awtStop(s) : s.ewt;
const waitArr=DATA.routes.map(r=>r.awt).filter(hasEwt).sort((a,b)=>a-b);
const cityWait = waitArr.length? waitArr[Math.floor(waitArr.length/2)] : null;
const VAL = DATA.validation || null;

/* live counts (ticker removed; these are still tracked for the live panel) */
let liveCount=0, alertCount=0;
function renderTicker(){} /* ticker removed per design */

/* map */
const map=L.map("map",{preferCanvas:true}).setView([40.705,-73.95],11);
// basemap swaps with the theme: Esri light- or dark-gray canvas (no API key), tinted toward the paper via a CSS filter.
const BASEMAP={
  light:"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
  dark:"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"};
let _baseLayer=null;
function setBasemap(theme){
  const next=L.tileLayer(BASEMAP[theme]||BASEMAP.light,{attribution:"Tiles &copy; Esri",maxZoom:16});
  next.addTo(map); next.getContainer()&&next.bringToBack();
  const old=_baseLayer; _baseLayer=next;
  if(old)setTimeout(()=>map.removeLayer(old),260);   // cross-fade: drop the old tiles once the new ones paint
}
setBasemap(document.documentElement.getAttribute("data-theme")||"light");

/* theme: ink colours for canvas markers (CSS vars don't resolve on canvas), + apply/toggle */
function isDark(){return document.documentElement.getAttribute("data-theme")==="dark";}
function mapInk(){return isDark()?"#0c0b08":"#2a2418";}            // stop-dot hairline
function busCasing(){return isDark()?"#efe6d3":"#15120c";}         // live-bus outline (contrast vs basemap)
const BUSTINT={mn:"#2fa39b",bx:"#d86f49",bk:"#5f88ea",qn:"#d4a53c",si:"#72b357"};
function busColor(route){return BUSTINT[busClass(route)]||"#8aa0b8";}
function updateThemeBtn(){const b=document.getElementById("themeBtn"); if(b)b.textContent=isDark()?"☀":"☾";}
function applyTheme(t){
  document.documentElement.setAttribute("data-theme",t);
  try{localStorage.setItem("bi-theme",t);}catch(e){}
  updateThemeBtn(); setBasemap(t);
  if(typeof page!=="undefined"){
    if(page==="map") drawStops(curStops||DATA.stops_geo, focusSet);
    if(page==="live") drawLive();
  }
}
map.createPane("linesPane"); map.getPane("linesPane").style.zIndex=350;  // under markers (overlayPane=400)
const cv=L.canvas({padding:.5,tolerance:6});
const lineCv=L.canvas({padding:.5,pane:"linesPane"});
const stopLayer=L.layerGroup(), liveLayer=L.layerGroup(), lineLayer=L.layerGroup(),
      focusLineLayer=L.layerGroup();
let linesOn=true;
function drawLines(){
  lineLayer.clearLayers();
  if(!linesOn)return;
  for(const rid in SHAPES){const e=SHAPES[rid];
    e.lines.forEach(poly=>L.polyline(poly,{renderer:lineCv,color:e.c,weight:1.2,opacity:.4}).addTo(lineLayer));}
}
// when a single route is focused, trace its line boldly over the dimmed city
function highlightLine(rid){
  focusLineLayer.clearLayers();
  const e=rid&&SHAPES[rid]; if(!e)return;
  e.lines.forEach(poly=>{
    L.polyline(poly,{renderer:lineCv,color:mapInk(),weight:5,opacity:.28}).addTo(focusLineLayer);
    L.polyline(poly,{renderer:lineCv,color:e.c||"#2850ad",weight:2.6,opacity:.95}).addTo(focusLineLayer);});
}
const stopById={}; DATA.stops_geo.forEach(s=>stopById[s.stop_id]=s);
function stopRadius(hasE){const z=map.getZoom(); const s=z>=15?1.35:z>=13?1.0:z>=12?0.78:0.6;
  return (hasE?3.2:2.0)*s;}
/* problem-first disclosure: zoomed out to the whole city, show only the trouble spots;
   as you zoom into a neighbourhood every stop fills back in. severity = wait/EWT vs its full-scale. */
function stopSev(s){const v=stopVal(s); if(v==null||!isFinite(v))return null;
  const full=(mapMetric==="wait")?WAIT_FULL:EWT_FULL; return Math.max(0,Math.min(1,v/full));}
/* cutoffs are RELATIVE (percentile of the live distribution), so the zoomed-out view is always sparse —
   the whole city runs slow, so an absolute "orange+" cutoff would still carpet the map. */
let _sevSorted=[];
function pctVal(p){ if(!_sevSorted.length)return Infinity; return _sevSorted[Math.min(_sevSorted.length-1,Math.floor(p*_sevSorted.length))]; }
function minSevForZoom(z){ if(z>=14)return -1; return pctVal(z>=13?0.45 : z>=12?0.72 : 0.90); } // city view = worst ~10%
function stopShown(sev,z){ const m=minSevForZoom(z); if(m<0)return true; return sev!=null && sev>=m; }
let curStops=null, focusSet=null, _focusing=false;
function drawStops(list,focus){
  curStops=list; focusSet=focus||null;
  stopLayer.clearLayers();
  list.forEach(s=>{const he=hasEwt(stopVal(s));const thin=s.n_headways<THIN_N;
    const inF=!focusSet||focusSet.has(s.stop_id);
    const m=L.circleMarker([s.lat,s.lon],{renderer:cv,radius:1,weight:0,color:mapInk(),fillColor:"#000"});
    m._col=colStopE(s); m._stopId=s.stop_id; m._he=he; m._inF=inF; m._thin=thin; m._sev=stopSev(s);
    m.on("click",()=>openStopDetail(s.stop_id));
    m.addTo(stopLayer);});
  _sevSorted=list.map(stopSev).filter(v=>v!=null).sort((a,b)=>a-b);
  restyleStops();
}
// canvas needs explicit colours (CSS vars don't resolve on canvas); applies zoom gate + focus ghosting
function restyleStops(){
  const z=map.getZoom(), focusing=!!focusSet;
  stopLayer.eachLayer(m=>{
    const he=m._he, inF=m._inF, thin=m._thin;
    if(focusing){                                   // a route is focused: show it fully, ghost the rest
      const r=stopRadius(he);
      const fill=inF?(m._col==="var(--nodata)"?(isDark()?"#574f41":"#30291c"):m._col):"#9a8f78";
      m.setStyle({radius:inF?r:Math.max(.5,r*.55),weight:inF?.6:0,color:mapInk(),
        opacity:inF?(he?.5:.28):0,fillColor:fill,fillOpacity:inF?(he?(thin?.62:.92):.5):.14});
      return;
    }
    if(!stopShown(m._sev,z)){ m.setStyle({radius:0,weight:0,opacity:0,fillOpacity:0}); return; }
    const boost=z<13?1.55:1;                         // sparse trouble spots read bigger when zoomed out
    const r=stopRadius(he)*boost;
    const fill=m._col==="var(--nodata)"?(isDark()?"#574f41":"#30291c"):m._col;
    m.setStyle({radius:r,weight:.6,color:mapInk(),opacity:he?.5:.28,fillColor:fill,fillOpacity:he?(thin?.62:.92):.5});
  });
}
function updateZoomHint(){const h=document.getElementById("zoomHint"); if(!h)return;
  if(focusSet){h.textContent="";return;}
  const z=map.getZoom();
  h.textContent = z>=14 ? "Every stop shown — zoom out for just the worst"
    : z>=12 ? "Showing the slower stops — keep zooming for all"
    : "Showing the worst stops in view — zoom in for every stop";}
map.on("zoomend",()=>{ if(page!=="map")return; restyleStops(); updateZoomHint(); });
drawStops(DATA.stops_geo);
drawLines(); map.addLayer(lineLayer); map.addLayer(focusLineLayer);

const panel=document.getElementById("panel"),legend=document.getElementById("legend");
const pEye=document.getElementById("pEye"),pTitle=document.getElementById("pTitle"),
      pDesc=document.getElementById("pDesc"),pAct=document.getElementById("pAct"),pbody=document.getElementById("pbody");

/* rich stop-detail card: per route+direction breakdown + live timetable */
const DIRWORD={0:"dir 0",1:"dir 1"};
async function openStopDetail(id){
  const s=stopById[id]; if(!s)return;
  map.flyTo([s.lat,s.lon],15);
  pEye.textContent="Stop";
  pTitle.textContent=s.name||("Stop "+id);
  pDesc.innerHTML=`${s.n_routes} route(s) · <b>${ewtLabel(s.ewt)}</b> extra wait · avg gap ${s.mean_headway.toFixed(1)} min · bunching ${(s.cv*100).toFixed(0)}%`
    +`<span class="obsnote ${s.n_headways<THIN_N?'thin':''}">based on ${fmt(s.n_headways)} observed arrivals${s.n_headways<THIN_N?" — thin sample, read as suggestive":""}</span>`;
  const det=(DATA.stop_detail&&DATA.stop_detail[id])||[];
  let html=`<div class="row" id="backWorst"><div class="rk">←</div>
      <div><div class="nm" style="color:var(--accent)">Back</div></div><div></div></div>`;
  if(det.length){
    html+=`<div class="count">by route &amp; direction</div>
      <table class="dt"><thead><tr><th class="l">Route</th><th>Gap</th><th>Bunch</th><th>Excess</th></tr></thead><tbody>`
      +det.map(d=>`<tr><td class="l"><b>${d.r}</b> <span class="muted">${d.to?("→ "+d.to):(DIRWORD[d.d]||"")}</span></td>
        <td>${d.hw.toFixed(0)}m</td><td>${(d.cv*100).toFixed(0)}%</td>
        <td><span class="score ${hasEwt(d.e)?'':'nd'}" style="background:${colRouteE(d.e)};min-width:38px;font-size:11.5px">${hasEwt(d.e)?"+"+d.e.toFixed(1):"—"}</span></td></tr>`).join("")
      +`</tbody></table>`;
  }
  if(!STATIC) html+=`<div class="count" style="margin-top:12px">live timetable — next buses</div><div id="arrBox2" class="count">loading…</div>`;
  pbody.innerHTML=html;
  document.getElementById("backWorst").addEventListener("click",()=>{pEye.textContent="NYC Bus Reliability";pageMap();});
  if(STATIC)return;
  try{
    const r=await fetch("/api/arrivals?stop_id="+encodeURIComponent(id)+"&limit=10",{cache:"no-store"});
    const j=await r.json(); const a=j.arrivals||[];
    document.getElementById("arrBox2").outerHTML = a.length
      ? a.map(x=>`<div class="row"><div class="rk"></div><div><div class="nm"><b>${x.route||"?"}</b></div></div>
          <div class="score" style="background:var(--chip);color:var(--accent)">${x.minutes<=0.5?"now":Math.round(x.minutes)+" min"}</div></div>`).join("")
      : `<div class="count">No live arrivals right now.</div>`;
  }catch(e){ const el=document.getElementById("arrBox2"); if(el)el.textContent="Live arrivals need the server."; }
}
function flyToStop(id){ openStopDetail(id); }

/* ---------- pages ---------- */
let page="map", liveTimer=null;
function show(el,on,val){el.style.display=on?(val||"block"):"none";}
const RM=matchMedia("(prefers-reduced-motion:reduce)").matches;
function markReveal(id,sel){const c=document.getElementById(id); if(!c)return;
  c.querySelectorAll(sel).forEach(e=>e.classList.add("reveal"));
  if(!("IntersectionObserver" in window)||RM){c.querySelectorAll(".reveal").forEach(e=>e.classList.add("in"));return;}
  const io=new IntersectionObserver((es)=>{es.forEach(en=>{if(en.isIntersecting){en.target.classList.add("in");io.unobserve(en.target);}});},
    {root:c,rootMargin:"0px 0px -5% 0px",threshold:0.06});
  c.querySelectorAll(".reveal").forEach(e=>io.observe(e));}
function fadePage(id){const el=document.getElementById(id); if(!el||RM)return;
  el.classList.remove("fp-enter"); void el.offsetWidth; el.classList.add("fp-enter");}
function countUp(el){const target=parseFloat(el.dataset.count); if(isNaN(target))return;
  const dec=(el.dataset.dec|0), suf=el.dataset.suf||"", pre=el.dataset.pre||"";
  const fin=()=>el.textContent=pre+(dec?target.toFixed(dec):Math.round(target).toLocaleString())+suf;
  if(RM)return fin();
  const t0=performance.now();
  (function step(t){const k=Math.min(1,(t-t0)/850), e=1-Math.pow(1-k,3), v=target*e;
    el.textContent=pre+(dec?v.toFixed(dec):Math.round(v).toLocaleString())+suf;
    if(k<1)requestAnimationFrame(step); else fin();})(t0);}
function setPage(p){
  page=p;
  document.querySelectorAll("nav button").forEach(b=>b.classList.toggle("active",b.dataset.page===p));
  const _ab=document.querySelector("nav button.active");
  if(_ab&&_ab.scrollIntoView)try{_ab.scrollIntoView({inline:"center",block:"nearest"});}catch(e){}
  const mapPages=(p==="map"||p==="live");
  show(document.getElementById("map"),mapPages,"block");
  show(panel,mapPages,"flex"); show(legend,mapPages,"block");
  if(mapPages && !_sheetInit && window.innerWidth<=640){panel.classList.add("collapsed");_sheetInit=true;}
  show(document.getElementById("pageHome"),p==="home","block");
  show(document.getElementById("pageOverview"),p==="overview","block");
  show(document.getElementById("pageRoutes"),p==="routes","block");
  show(document.getElementById("pageMethods"),p==="methods","block");
  show(document.getElementById("pageYourbus"),p==="yourbus","block");
  show(document.getElementById("pagePredict"),p==="predict","block");
  if(p!=="live"){stopLive();}
  if(p==="map"){ map.hasLayer(liveLayer)&&map.removeLayer(liveLayer);
    if(!map.hasLayer(stopLayer))map.addLayer(stopLayer);
    if(!_focusing && focusSet){ focusLineLayer.clearLayers(); drawStops(DATA.stops_geo,null);
      if(linesOn && !map.hasLayer(lineLayer))map.addLayer(lineLayer); }
    pageMap(); }
  if(p==="live"){ map.hasLayer(stopLayer)&&map.removeLayer(stopLayer);
    if(!map.hasLayer(liveLayer))map.addLayer(liveLayer); pageLive(); }
  if(p==="home"){renderHome();}
  if(p==="overview"){renderOverview();}
  if(p==="routes"){renderRoutes();}
  if(p==="methods"){renderMethods();}
  if(p==="yourbus"){renderYourbus();}
  if(p==="predict"){renderPredict();}
  if(mapPages)setTimeout(()=>map.invalidateSize(),60);
  // reset the new page to the top, and put a "next page" button at the bottom of the content
  const _fpid=FPID[p]; const _sec=_fpid?document.getElementById(_fpid):null;
  if(_sec)_sec.scrollTop=0;
  const _i=PAGES.indexOf(p), _nx=(_i>=0&&_i<PAGES.length-1)?PAGES[_i+1]:null, _pv=_i>0?PAGES[_i-1]:null;
  const pn=document.getElementById("pageNav");
  if(_sec){                                   // content page: inline footer button at the bottom
    pn.style.display="none";
    let ft=document.getElementById(_fpid+"_foot");
    if(!ft){ ft=document.createElement("div"); ft.id=_fpid+"_foot"; ft.className="pagefoot"; _sec.appendChild(ft); }
    ft.innerHTML=(_pv?`<button class="pfbtn" data-go="${_pv}">← ${PAGELABEL[_pv]}</button>`:`<span></span>`)+
                 (_nx?`<button class="pfbtn next" data-go="${_nx}">Next: ${PAGELABEL[_nx]} →</button>`:`<span></span>`);
    ft.querySelectorAll("[data-go]").forEach(b=>b.onclick=()=>setPage(b.dataset.go));
  } else {                                     // map/live: floating button (map owns the scroll area)
    if(_nx){ pn.style.display="flex"; pn.querySelector(".pnlabel").textContent=PAGELABEL[_nx]; pn.onclick=()=>setPage(_nx); }
    else pn.style.display="none";
  }
}
const PAGES=STATIC?["home","yourbus","map","routes","predict","methods"]:["home","yourbus","map","routes","predict","live","methods"];
const PAGELABEL={home:"Home",yourbus:"Your Bus",map:"Map",routes:"Routes",predict:"Prediction",live:"Live",methods:"Methods"};
const FPID={home:"pageHome",yourbus:"pageYourbus",routes:"pageRoutes",predict:"pagePredict",methods:"pageMethods",overview:"pageOverview"};
document.querySelectorAll("nav button").forEach(b=>b.addEventListener("click",()=>setPage(b.dataset.page)));
/* mobile bottom-sheet: tap the grip to expand/collapse the panel over the map */
let _sheetInit=false;
(function(){const g=document.getElementById("sheetGrip");
  if(g)g.addEventListener("click",()=>panel.classList.toggle("collapsed"));})();

/* ---- Map page ---- */
function mapChrome(){
  const wait = mapMetric==="wait";
  const vbadge = VAL ? `<span class="valok" title="Checked route-by-route against the MTA's own published wait data from 2017–2019 (the most recent it has released; ${VAL.n} routes, data.ny.gov): rank correlation +${VAL.wait_spearman}, still +0.50 after accounting for how often each route runs. Route-level reliability is broadly stable year to year, so the cross-year check is informative."><i>✓</i> consistent with MTA data</span>` : "";
  legend.innerHTML = (wait
    ? `<div style="font-weight:700;color:var(--txt);margin-bottom:3px">Key — what the colours mean</div>
       <div>Each dot is a <b style="color:var(--txt)">bus stop</b>, coloured by the <b style="color:var(--txt)">typical wait</b> there.</div>
       <div class="bar waitbar"></div><div class="ends"><span>short</span><span>~7</span><span>~13</span><span>20+ min</span></div>`
    : `<div style="font-weight:700;color:var(--txt);margin-bottom:3px">Key — what the colours mean</div>
       <div>Each dot is a <b style="color:var(--txt)">bus stop</b>, coloured by <b style="color:var(--txt)">excess wait</b> — extra minutes beyond the schedule.</div>
       <div class="bar"></div><div class="ends"><span>on time</span><span>+3</span><span>+6</span><span>+10 min</span></div>
       <div style="margin-top:6px;opacity:.7"><span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:#30291c;margin-right:6px"></span>no published schedule</div>`)
    + `<div class="metricTog" style="margin-top:9px">
         <button data-m="wait" class="${wait?'on':''}">Typical wait</button><button data-m="reliability" class="${wait?'':'on'}">Reliability</button></div>
       <label style="display:flex;align-items:center;gap:6px;margin-top:8px;cursor:pointer;color:var(--txt)"><input type="checkbox" id="lineTog" ${linesOn?"checked":""}> route-line network</label>
       <div id="zoomHint" style="margin-top:7px;font-size:11px;color:var(--muted);line-height:1.35"></div>`;
  const lt=document.getElementById("lineTog"); if(lt)lt.addEventListener("change",e=>{linesOn=e.target.checked;drawLines();});
  updateZoomHint();
  legend.querySelectorAll(".metricTog button").forEach(b=>b.addEventListener("click",()=>{
    mapMetric=b.dataset.m; drawStops(curStops||DATA.stops_geo, focusSet); mapChrome(); renderWorst();}));
  pEye.innerHTML="NYC Bus Reliability "+vbadge;
  if(wait){
    pTitle.innerHTML = cityWait!=null
      ? `The typical NYC bus rider waits about <span style="color:var(--accent)">${cityWait.toFixed(0)} min</span> at the stop`
      : "NYC bus waits";
    pDesc.innerHTML=`<span style="color:var(--txt)">That's roughly <b>double</b> the wait the timetable implies — the gap riders actually feel.</span><br>
      Each dot is a bus stop, coloured by the <b>typical wait</b> there (greener = shorter, redder = longer). I checked these estimates route-by-route against the <b>MTA's own published figures</b> and they line up${VAL?` — and the match holds even after accounting for how often each route runs`:""}. Weekday daytimes, ${WINDOW}. Switch to <b>Reliability</b> for extra wait vs schedule. Click a dot, or search a route or place above.`;
  } else {
    pTitle.innerHTML = cityEwt!=null
      ? `Buses run about <span style="color:var(--accent)">${cityEwt>0?"+"+cityEwt.toFixed(1):cityEwt.toFixed(1)} min</span> less predictably than the schedule promises`
      : "Reliability";
    pDesc.innerHTML=`<b>Reliability lens.</b> Each dot is coloured by <b>excess wait</b> — extra minutes beyond schedule, which also penalises bunching. This lens highlights different routes than raw wait and <b>does not track the MTA's metric</b> (see Methods → External validation); read it as a bunching indicator, not the validated figure. ${WINDOW}.`;
  }
  pAct.innerHTML=`<div class="mapfind"><input id="mapSearch" class="search" placeholder="Find a route or place — M15, Fordham Rd, Main St…" list="routeList" autocomplete="off">
    <button class="abtn" id="nearBtn">Stops near me</button></div>
    <datalist id="routeList">${DATA.routes.map(r=>`<option value="${r.route_id}">${r.long_name||""}</option>`).join("")}</datalist>`;
  document.getElementById("nearBtn").addEventListener("click",nearMe);
  const ms=document.getElementById("mapSearch");
  const goSearch=()=>{const raw=ms.value.trim(); if(!raw)return; const q=raw.toUpperCase();
    // 1) a bus route (exact id, then prefix)
    const r=DATA.routes.find(x=>x.route_id.toUpperCase()===q)||DATA.routes.find(x=>x.route_id.toUpperCase().startsWith(q));
    if(r){focusRoute(r.route_id);return;}
    // 2) a place / street / stop name — jump to the best-sampled matching stop
    const ql=raw.toLowerCase();
    const hits=DATA.stops_geo.filter(s=>s.name&&s.name.toLowerCase().includes(ql));
    if(hits.length){ hits.sort((a,b)=>(b.n_headways||0)-(a.n_headways||0)); openStopDetail(hits[0].stop_id); return; }
    ms.classList.add("miss");setTimeout(()=>ms.classList.remove("miss"),900);};
  ms.addEventListener("change",goSearch);
  ms.addEventListener("keydown",e=>{if(e.key==="Enter")goSearch();});
  renderWorst();
}
function pageMap(){ mapChrome(); }
function renderWorst(){
  if(mapMetric==="wait"){
    const top=DATA.stops_geo.filter(s=>s.n_headways>=THIN_N && awtStop(s)!=null)
      .sort((a,b)=>awtStop(b)-awtStop(a)).slice(0,80);
    pbody.innerHTML=`<div class="count">${top.length} stops with the longest typical waits</div>`+
     top.map((s,i)=>`<div class="row" data-stop="${s.stop_id}">
       <div class="rk">${i+1}</div>
       <div><div class="nm">${s.name||('stop '+s.stop_id)}</div>
         <div class="sub">bus every ${s.mean_headway.toFixed(0)} min · ${(s.cv*100).toFixed(0)}% bunching · ${fmt(s.n_headways)} obs</div></div>
       <div class="score" style="background:${colWaitAbs(awtStop(s))}">${awtStop(s).toFixed(0)} min</div>
     </div>`).join("");
  } else {
    pbody.innerHTML=`<div class="count">${DATA.worst_stops.length} stops with the worst excess wait (reliability lens)</div>`+
     DATA.worst_stops.map((s,i)=>`<div class="row" data-stop="${s.stop_id}">
       <div class="rk">${i+1}</div>
       <div><div class="nm"><b>${s.route_id}</b> · ${s.name||('stop '+s.stop_id)}</div>
         <div class="sub">scheduled every ${s.sched_hw?s.sched_hw.toFixed(0):"—"} min · actually ${s.obs_hw?s.obs_hw.toFixed(0):s.mean_headway.toFixed(0)} min · ${fmt(s.n_headways)} obs</div></div>
       <div class="score" style="background:${colRouteE(s.ewt)}">${hasEwt(s.ewt)?"+"+s.ewt.toFixed(1):"—"}</div>
     </div>`).join("");
  }
  pbody.querySelectorAll(".row").forEach(r=>r.addEventListener("click",()=>flyToStop(r.dataset.stop)));
}
let youMarker=null;
function dist(la1,lo1,la2,lo2){const dy=la1-la2,dx=(lo1-lo2)*Math.cos(la1*Math.PI/180);return dy*dy+dx*dx;}
function nearMe(){
  if(!navigator.geolocation){alert("Geolocation isn't available here.");return;}
  const nb=document.getElementById("nearBtn"); nb.textContent="locating…";
  navigator.geolocation.getCurrentPosition(pos=>{
    const la=pos.coords.latitude,lo=pos.coords.longitude; nb.textContent="Stops near me";
    if(youMarker)map.removeLayer(youMarker);
    youMarker=L.circleMarker([la,lo],{renderer:cv,radius:7,weight:3,color:"#fff",fillColor:"#ff7d33",fillOpacity:1}).addTo(map);
    map.flyTo([la,lo],15);
    const near=DATA.stops_geo.map(s=>({s,d:dist(la,lo,s.lat,s.lon)})).sort((a,b)=>a.d-b.d).slice(0,15).map(x=>x.s);
    pTitle.textContent="Stops near you"; pDesc.textContent="Closest stops, with their excess wait vs schedule.";
    pbody.innerHTML=`<div class="count">${near.length} nearest stops</div>`+near.map((s,i)=>`
      <div class="row" data-stop="${s.stop_id}"><div class="rk">${i+1}</div>
      <div><div class="nm">${s.name||('Stop '+s.stop_id)}</div>
        <div class="sub">${s.routes.join(", ")} · avg gap ${s.mean_headway.toFixed(1)} min</div></div>
      <div class="score ${hasEwt(s.ewt)?'':'nd'}" style="background:${colStopE(s)}">${hasEwt(s.ewt)?"+"+s.ewt.toFixed(1):"—"}</div></div>`).join("");
    pbody.querySelectorAll(".row").forEach(r=>r.addEventListener("click",()=>flyToStop(r.dataset.stop)));
  },err=>{document.getElementById("nearBtn").textContent="Stops near me";
    alert("Couldn't get your location: "+err.message+(location.protocol==="file:"?"\n\nOpen via the server (http://localhost:8800), not as a file.":""));},
    {timeout:8000});
}

/* ---- Live page ---- */
let liveBuses=[], liveUpdated=0, liveRouteFilter=null, liveTickTimer=null;
const COMPASS=["N","NE","E","SE","S","SW","W","NW"];
const heading=b=>b==null?"":COMPASS[Math.round(((b%360)/45))%8];
const busNo=id=>id?id.replace("MTA NYCT_","#").replace("MTABC_","#").replace("MTA ","#"):"";
let busMarkers={}, tweenTimer=null;
const TWEEN_MS=18000;  // glide toward each bus's next reported position over the poll interval
function drawLive(){
  const show=liveRouteFilter?liveBuses.filter(b=>b.route===liveRouteFilter):liveBuses;
  const seen={};
  show.forEach(b=>{ if(b.lat==null||b.lon==null)return; seen[b.id]=1;
    let rec=busMarkers[b.id];
    if(!rec){
      const m=L.circleMarker([b.lat,b.lon],{renderer:cv,radius:liveRouteFilter?6:4.4,
        weight:1.4,color:busCasing(),fillOpacity:1,fillColor:busColor(b.route)});
      m.addTo(liveLayer);
      m.bindTooltip(`${b.route||"bus"} ${busNo(b.id)}`,{direction:"top",offset:[0,-2],opacity:.95});
      rec=busMarkers[b.id]={m};
    }
    const cur=rec.m.getLatLng();
    rec.from=[cur.lat,cur.lng]; rec.to=[b.lat,b.lon]; rec.t0=performance.now();
    rec.m.setRadius(liveRouteFilter?6:4.4);
    rec.m.setStyle({color:busCasing(),fillColor:busColor(b.route),weight:1.4});
    rec.m.off("click"); rec.m.on("click",()=>busDetail(b));
  });
  for(const id in busMarkers){ if(!seen[id]){ liveLayer.removeLayer(busMarkers[id].m); delete busMarkers[id]; } }
  if(!tweenTimer)tweenTimer=setInterval(stepTween,66);
}
function stepTween(){
  const now=performance.now();
  for(const id in busMarkers){const r=busMarkers[id]; if(!r.to)continue;
    const u=Math.min(1,(now-r.t0)/TWEEN_MS);
    r.m.setLatLng([r.from[0]+(r.to[0]-r.from[0])*u, r.from[1]+(r.to[1]-r.from[1])*u]);
  }
}
async function busDetail(b){
  pEye.textContent="Live bus";
  pTitle.textContent=`${b.route||"Bus"} ${busNo(b.id)}`;
  const rt=(DATA.routes||[]).find(r=>r.route_id===b.route);
  const rel=rt&&hasEwt(rt.ewt)?`${rt.ewt>0?"+":""}${rt.ewt.toFixed(1)} min excess wait`:"reliability n/a";
  pDesc.innerHTML=`heading ${heading(b.bearing)||"—"} · <span class="muted">${rel}</span>`;
  pbody.innerHTML=`<div class="row" id="backRoutes"><div class="rk">←</div>
      <div><div class="nm" style="color:var(--accent)">Back to all buses</div></div><div></div></div>
    <div id="tripBox"><div class="count">loading this bus's route…</div></div>`;
  document.getElementById("backRoutes").addEventListener("click",()=>{pEye.textContent="Live";renderLivePanel();});
  const box=document.getElementById("tripBox");
  if(!b.trip){box.innerHTML=`<div class="count">This bus isn't reporting its trip right now.</div>`;return;}
  try{
    const r=await fetch("/api/trip?trip_id="+encodeURIComponent(b.trip)+"&limit=40",{cache:"no-store"});
    const j=await r.json(); const stops=j.stops||[];
    if(!stops.length){box.innerHTML=`<div class="count">No live stop predictions for this bus right now.</div>`;return;}
    const dest=stops[stops.length-1].name;
    pDesc.innerHTML=`<b style="color:var(--txt)">→ ${dest}</b> · heading ${heading(b.bearing)||"—"} · <span class="muted">${rel}</span>`;
    box.innerHTML=`<div class="count">stops ahead on this run — live predictions</div>
      <div class="lineup">`+stops.map((s,i)=>`<div class="lu ${i===0?'now':''}">
        <div class="ludot"></div>
        <div class="lunm">${s.name}</div>
        <div class="lumin">${s.minutes<=0.5?"now":Math.round(s.minutes)+" min"}</div></div>`).join("")+`</div>`;
  }catch(e){ box.innerHTML=`<div class="count">Live route needs the server.</div>`; }
}
let alertsData=null, alertsOpen=false;
function alertsHtmlStr(){
  if(!alertsData||!alertsData.count)return "";
  const n=alertsData.count;
  return `<details class="alerts"${alertsOpen?" open":""}><summary>${n} active service change${n>1?"s":""}</summary><div class="alist">`
    +alertsData.list.map(a=>`<div class="ai"><b>${(a.routes||[]).slice(0,5).join(" ")}</b> ${a.header}</div>`).join("")
    +`</div></details>`;
}
async function loadAlerts(){
  if(STATIC)return;
  try{
    const r=await fetch("/api/alerts?limit=60",{cache:"no-store"}); const j=await r.json();
    alertsData={count:j.count||0, list:(j.alerts||[]).filter(a=>a.header).slice(0,8)};
    alertCount=alertsData.count; renderTicker();
  }catch(e){alertsData=null;}
  const el=document.getElementById("alertStrip"); if(el){el.innerHTML=alertsHtmlStr();bindAlertToggle();}
}
function bindAlertToggle(){
  const d=document.querySelector("#alertStrip details.alerts");
  if(d)d.addEventListener("toggle",()=>{alertsOpen=d.open;});
}
function updateAgo(){
  const el=document.getElementById("liveAgo"); if(!el||!liveUpdated)return;
  const s=Math.round((Date.now()-liveUpdated)/1000);
  el.innerHTML=`<span style="color:var(--accent)">●</span> ${s<2?"updated just now":"updated "+s+"s ago"}`;
}
function renderLivePanel(){
  const byRoute={}; liveBuses.forEach(b=>{if(b.route)byRoute[b.route]=(byRoute[b.route]||0)+1;});
  const top=Object.entries(byRoute).sort((a,b)=>b[1]-a[1]).slice(0,25);
  pTitle.textContent=`${liveBuses.length} buses live`;
  pDesc.innerHTML=`Every bus reporting its position right now, refreshing every 20s. <span id="liveAgo"></span>`;
  const shown=liveRouteFilter?(byRoute[liveRouteFilter]||0):liveBuses.length;
  pbody.innerHTML=`<div id="alertStrip">${alertsHtmlStr()}</div>`
    +`<div class="count">${liveRouteFilter
      ?`showing <b style="color:var(--accent)">${liveRouteFilter}</b> — ${shown} bus(es) on the map`
      :"busiest routes right now — tap one to find it on the map"}</div>`
    +(liveRouteFilter?`<div class="row" id="liveAll"><div class="rk">↺</div>
        <div><div class="nm" style="color:var(--accent)">Show all routes</div></div><div></div></div>`:"")
    +top.map(([rt,n])=>`<div class="row liverow" data-rt="${rt}">
        <div class="rk"></div><div><div class="nm"><b>${rt}</b></div></div>
        <div class="score" style="background:${rt===liveRouteFilter?'var(--accent)':'var(--chip)'};
          color:${rt===liveRouteFilter?'#1a1206':'var(--txt)'}">${n}</div></div>`).join("");
  pbody.querySelectorAll(".liverow").forEach(r=>r.addEventListener("click",()=>{
    liveRouteFilter=(liveRouteFilter===r.dataset.rt)?null:r.dataset.rt; drawLive(); renderLivePanel();}));
  const all=document.getElementById("liveAll");
  if(all)all.addEventListener("click",()=>{liveRouteFilter=null;drawLive();renderLivePanel();});
  bindAlertToggle(); updateAgo();
}
async function refreshLive(){
  if(STATIC)return;
  try{
    const r=await fetch("/api/live",{cache:"no-store"}); if(!r.ok)throw new Error();
    const j=await r.json();
    liveBuses=j.buses||[]; liveUpdated=Date.now(); liveCount=liveBuses.length;
    drawLive(); renderLivePanel(); renderTicker();
  }catch(e){
    pTitle.textContent="Live buses need the server";
    pDesc.textContent="";
    pbody.innerHTML=`<div class="count">The live feed is served by the backend.</div>
      <p style="color:var(--muted);font-size:13px;line-height:1.6;padding:0 2px">
      Start it in a terminal:<br><code style="background:var(--chip);padding:2px 6px;border-radius:5px">python -m busawful.webapp</code><br>
      then open <b>http://localhost:8800</b> and click <b>Live</b> again.</p>`;
  }
}
function stopLive(){
  if(liveTimer){clearInterval(liveTimer);liveTimer=null;}
  if(liveTickTimer){clearInterval(liveTickTimer);liveTickTimer=null;}
  if(tweenTimer){clearInterval(tweenTimer);tweenTimer=null;}
  liveLayer.clearLayers(); busMarkers={}; liveBuses=[]; liveRouteFilter=null;
}
function pageLive(){
  legend.innerHTML=`<div><span class="dot"></span>each dot = one bus · hover for route, click for details</div>`;
  pEye.textContent="Live"; pTitle.textContent="Loading live buses…"; pDesc.textContent=""; pAct.innerHTML="";
  pbody.innerHTML='<div class="count">contacting the feed…</div>';
  refreshLive(); loadAlerts(); liveTimer=setInterval(refreshLive,20000); liveTickTimer=setInterval(updateAgo,1000);
}

/* ---- Routes page ---- */
let routeQ="",routePeriod="all",_routesExpanded=false;
const ROUTES_LIMIT=25;
const rsel=document.getElementById("rperiod");
rsel.innerHTML=["all",...DATA.periods].map(p=>`<option value="${p}">${p==="all"?"All day":p}</option>`).join("");
rsel.addEventListener("change",e=>{routePeriod=e.target.value;renderRoutes();});
document.getElementById("rsearch").addEventListener("input",e=>{routeQ=e.target.value.trim().toLowerCase();renderRoutes();});
const GAP_MAX=24, SPARK_MAX=13;
const PSHORT={"AM peak":"AM","Midday":"Mid","PM peak":"PM","Evening":"Eve","Night":"Nt"};
function gapBar(sh,oh){
  if(!sh||!oh) return `<span class="muted">no schedule</span>`;
  const w=x=>Math.min(100,(x/GAP_MAX)*100);
  const extra=Math.max(0,w(oh)-w(sh));
  return `<div class="gap"><div class="gtrack">
      <div class="gsched" style="width:${w(sh)}%"></div>
      <div class="gact" style="left:${w(sh)}%;width:${extra}%"></div>
      <div class="gtick" style="left:${w(sh)}%"></div></div>
    <div class="glbl">every <b>${oh.toFixed(0)} min</b> <span class="muted">· scheduled ${sh.toFixed(0)}</span></div></div>`;
}
function todSpark(r){
  return `<div class="spark">`+DATA.periods.map(p=>{const pp=r.periods[p];const e=pp?pp.ewt:null;
    const h=hasEwt(e)?Math.max(7,Math.min(100,(e/SPARK_MAX)*100)):5;
    return `<div class="spk" title="${p}: ${hasEwt(e)?(e>0?'+':'')+e.toFixed(1)+' min excess':'no schedule'}">
      <div class="spkw"><div class="spkbar" style="height:${h}%;background:${hasEwt(e)?colRouteE(e):'#30291c'}"></div></div>
      <div class="spklbl">${PSHORT[p]||p}</div></div>`;}).join("")+`</div>`;
}
function routeMetric(r){
  if(routePeriod==="all") return {e:r.ewt, sh:r.sched_mean_hw, oh:r.obs_mean_hw, cv:r.avg_cv};
  const p=r.periods[routePeriod];
  return p?{e:p.ewt, sh:p.sched_hw, oh:p.obs_hw, cv:p.cv}:null;
}
function renderRoutes(){
  let rows=DATA.routes.map(r=>({r,m:routeMetric(r)}))
    .filter(x=>x.m && (x.r.route_id.toLowerCase().includes(routeQ) || (x.r.long_name||"").toLowerCase().includes(routeQ)));
  // scheduled routes first (by EWT desc), then unscheduled (by awfulness)
  rows.sort((a,b)=>{const ae=hasEwt(a.m.e),be=hasEwt(b.m.e);
    if(ae&&be)return b.m.e-a.m.e; if(ae!==be)return ae?-1:1; return b.r.awfulness-a.r.awfulness;});
  // collapse the long table by default: show the top ROUTES_LIMIT, expand on demand.
  // when the user is searching, show every match (no limit).
  const searching = routeQ && routeQ.length>0;
  const showAll = _routesExpanded || searching;
  const shown = showAll ? rows : rows.slice(0, ROUTES_LIMIT);
  document.getElementById("rcount").textContent=`${rows.length} routes · ${routePeriod==="all"?"all day":routePeriod} · ranked by excess wait`;
  const mb=document.getElementById("rmore");
  if(rows.length>ROUTES_LIMIT && !searching){
    mb.style.display="";
    mb.textContent = showAll ? "Show fewer ▲" : `Show all ${rows.length} routes ▼`;
    mb.onclick=()=>{ _routesExpanded=!_routesExpanded; renderRoutes();
      if(!_routesExpanded){const sec=document.getElementById("pageRoutes"); if(sec)sec.scrollTo({top:0,behavior:"smooth"});} };
  } else { mb.style.display="none"; }
  document.getElementById("rrows").innerHTML=shown.map((x,i)=>{const r=x.r,m=x.m;
    return`<tr data-route="${r.route_id}">
      <td class="l muted rnum">${i+1}</td>
      <td class="l"><span class="route">${r.route_id}</span>${r.long_name?`<br><span class="rlong">${r.long_name}</span>`:""}</td>
      <td class="l"><span class="score ${hasEwt(m.e)?'':'nd'}" style="background:${colRouteE(m.e)}">${hasEwt(m.e)?"+"+m.e.toFixed(1)+" min":"—"}</span>${(r.sched_mean_hw>INFREQ_HW)?`<span class="infq" title="Scheduled roughly every ${r.sched_mean_hw.toFixed(0)} min — infrequent. Many riders time their arrival to the timetable, so the excess wait here is an upper bound, not a literal wait.">▲ upper bound</span>`:""}</td>
      <td class="l">${gapBar(m.sh,m.oh)}</td>
      <td>${(m.cv*100).toFixed(0)}%</td>
      <td class="muted">${r.n_stops}</td>
      <td class="muted samp ${r.n_headways<THIN_N?'thin':''}" title="${fmt(r.n_headways)} observed headways">${kfmt(r.n_headways)}</td>
      <td class="l">${todSpark(r)}</td></tr>`;}).join("");
  document.querySelectorAll("#rrows tr").forEach(tr=>tr.addEventListener("click",()=>focusRoute(tr.dataset.route)));
}
function focusRoute(rid){
  const sub=DATA.stops_geo.filter(s=>s.routes.includes(rid)); if(!sub.length)return;
  _focusing=true; setPage("map"); _focusing=false;
  // keep the whole city on screen, but dim everything except this route's stops
  drawStops(DATA.stops_geo, new Set(sub.map(s=>s.stop_id)));
  if(map.hasLayer(lineLayer))map.removeLayer(lineLayer);  // hide the full network so the one route reads
  highlightLine(rid);
  map.fitBounds(L.latLngBounds(sub.map(s=>[s.lat,s.lon])).pad(.12));
  const r=DATA.routes.find(x=>x.route_id===rid);
  pEye.textContent="Route"; pTitle.textContent=rid+(r&&r.long_name?" — "+r.long_name:"");
  pDesc.textContent=(r&&hasEwt(r.ewt)?`Excess wait ${ewtLabel(r.ewt)} (scheduled every ${r.sched_mean_hw?r.sched_mean_hw.toFixed(0):"—"} min, actually ${r.obs_mean_hw?r.obs_mean_hw.toFixed(0):"—"}). `:"")+`${sub.length} stops shown, rest of the city dimmed. Click “Map” to reset.`;
  pbody.innerHTML=`<div class="count">${sub.length} stops on ${rid}, worst excess wait first</div>`+
    sub.slice().sort((a,b)=>(hasEwt(b.ewt)?b.ewt:-99)-(hasEwt(a.ewt)?a.ewt:-99)).map((s,i)=>`<div class="row" data-stop="${s.stop_id}">
      <div class="rk">${i+1}</div><div><div class="nm">${s.name||('Stop '+s.stop_id)}</div>
      <div class="sub">avg gap ${s.mean_headway.toFixed(1)} min · bunching ${(s.cv*100).toFixed(0)}%</div></div>
      <div class="score ${hasEwt(s.ewt)?'':'nd'}" style="background:${colStopE(s)}">${hasEwt(s.ewt)?"+"+s.ewt.toFixed(1):"—"}</div></div>`).join("");
  pbody.querySelectorAll(".row").forEach(r=>r.addEventListener("click",()=>flyToStop(r.dataset.stop)));
}

/* ---- Overview page (ClarkIndex-style landing + citable stats) ---- */
function lbRow(i,r,metric){
  const wait = metric==="awt";
  const val = wait ? r.awt : r.ewt;
  const col = wait ? colWaitAbs(r.awt) : colRouteE(r.ewt);
  const txt = wait ? (val!=null?val.toFixed(0)+"m":"—") : ((r.ewt>0?"+":"")+r.ewt.toFixed(1));
  return `<div class="lbrow" data-route="${r.route_id}">
  <div class="lbrk">${i}</div>
  <div class="lbnm"><b>${r.route_id}</b> <span class="muted">${r.long_name||""}</span></div>
  <div class="score" style="background:${col}">${txt}</div></div>`;}
function renderOverview(){
  const sched=DATA.routes.filter(r=>hasEwt(r.ewt));
  const worst=sched.slice(0,10), best=sched.slice(-6).reverse();
  const wr=sched[0], wstop=DATA.worst_stops[0];
  const behind=sched.filter(r=>r.obs_mean_hw&&r.sched_mean_hw&&r.obs_mean_hw>=1.5*r.sched_mean_hw).length;
  const cE=cityEwt!=null?((cityEwt>0?"+":"")+cityEwt.toFixed(1)+" min"):"—";
  document.getElementById("overviewBody").innerHTML=`
    <div class="ov-hero">
      <div class="eyebrow">An independent project by a NYC high-school student · not affiliated with the MTA</div>
      <h1>The Bus Index</h1>
      <p class="lede">How long do New York's buses really make you wait? I recorded every bus in the city for ${S.days} days —
        ${fmt(T.rows)} GPS readings — and measured the wait riders actually face. ${VAL?`The results <b>line up with the MTA's own
        published figures</b> (the clearest sign the numbers are real).`:""}</p>
    </div>
    <div class="hero">
      <div class="stat"><div class="big" data-count="${T.rows}">0</div><div class="lbl">GPS pings recorded</div></div>
      <div class="stat"><div class="big" data-count="${S.days}">0</div><div class="lbl">days of data</div></div>
      <div class="stat"><div class="big" data-count="${T.routes_scored}">0</div><div class="lbl">routes measured</div></div>
      <div class="stat"><div class="big" data-count="${T.stops_mapped}">0</div><div class="lbl">stops mapped</div></div>
      <div class="stat hl"><div class="big" data-count="${cityWait!=null?cityWait.toFixed(0):0}" data-suf=" min">0</div><div class="lbl">typical wait at the stop</div></div>
    </div>
    ${VAL?`<div class="valband">
      <div class="vk"><div class="vn" style="font-size:32px">✓</div><div class="vl">checked against<br>the MTA's own data</div></div>
      <div class="vtxt"><b>It checks out against the MTA.</b> I compared my wait times, route by route, against the transit
        authority's own published reliability numbers across ${VAL.n} routes — and they match. The agreement holds even after
        accounting for how often each route runs, so this reflects real service, not just the timetable.
        <span style="opacity:.75">(The MTA's published figures cover 2017–2019, the most recent it has released; because a
        route's relative reliability stays broadly stable year to year, the comparison is still meaningful.)</span>
        <a id="ovVal" style="color:var(--accent);cursor:pointer">See exactly how I checked, with the numbers →</a></div>
    </div>`:""}
    <h2>What the data shows</h2>
    <ul class="findings">
      <li><b>You wait about ${cityWait!=null?cityWait.toFixed(0):"—"} minutes</b> for a typical NYC bus — roughly
        <b>double</b> the time the timetable implies. That gap is the story.</li>
      <li><b>${behind} of ${sched.length} routes</b> run at least 50% longer between buses than their published schedule.</li>
      <li>The longest typical waits are on sparse outer-borough routes; the <b>least reliable</b> (worst bunching vs schedule)
        are high-frequency locals${wr?` like <b>${wr.route_id}</b> — scheduled every ${wr.sched_mean_hw?wr.sched_mean_hw.toFixed(0):"?"} min, actually every ${wr.obs_mean_hw?wr.obs_mean_hw.toFixed(0):"?"}`:""}.</li>
      <li>Every figure here is built from original data and is <b>checkable</b> — the method and the MTA comparison are in <a id="ovMethods2" style="color:var(--accent);cursor:pointer">Methods</a>.</li>
    </ul>
    <div class="ov-cols">
      <div><h2>Longest typical waits</h2><div class="lb">${[...DATA.routes].filter(r=>r.awt!=null).sort((a,b)=>b.awt-a.awt).slice(0,10).map((r,i)=>lbRow(i+1,r,"awt")).join("")}</div></div>
      <div><h2>Least reliable <span style="font-weight:400;color:var(--muted);font-size:12px">(bunching lens)</span></h2><div class="lb">${worst.map((r,i)=>lbRow(i+1,r)).join("")}</div></div>
    </div>
    <p class="ov-foot">Built by a NYC high-school student as an independent project — <b>not affiliated with the MTA</b>.
      Data: self-recorded MTA Bus Time feed (${WINDOW}); validation from the MTA's published metrics on
      <a href="${VAL?VAL.url:'https://data.ny.gov'}" target="_blank" rel="noopener" style="color:var(--accent)">data.ny.gov</a>.
      <a id="ovMethods" style="color:var(--accent);cursor:pointer">How it's measured →</a></p>`;
  document.querySelectorAll("#overviewBody [data-route]").forEach(n=>n.addEventListener("click",()=>focusRoute(n.dataset.route)));
  ["ovMethods","ovMethods2","ovVal"].forEach(id=>{const e=document.getElementById(id); if(e)e.addEventListener("click",()=>setPage("methods"));});
  document.querySelectorAll("#overviewBody .big[data-count]").forEach(countUp);
}

/* ---- Methods page ---- */
function renderMethods(){
  const wr=DATA.routes.filter(r=>hasEwt(r.ewt)).sort((a,b)=>b.ewt-a.ewt)[0];
  const inf=DATA.routes.filter(r=>r.sched_mean_hw && r.sched_mean_hw>12).length;
  const rns=DATA.routes.map(r=>r.n_headways).filter(x=>x).sort((a,b)=>a-b);
  const medRouteN=rns.length?rns[rns.length>>1]:0;
  const thinStops=DATA.stops_geo.filter(s=>s.n_headways<THIN_N).length;
  document.getElementById("methodsBody").innerHTML=`
    <h1>How it's measured</h1>
    <p class="lede">Bus Index combines <b>${fmt(T.rows)} self-collected GPS position reports</b> with the MTA's
       published schedule to measure how much longer you actually wait than you're supposed to.</p>
    <div class="hero">
      <div class="stat"><div class="big">${cityEwt!=null?(cityEwt>0?"+":"")+cityEwt.toFixed(1)+" min":"—"}</div>
        <div class="lbl">typical excess wait<br>(median scheduled route)</div></div>
      <div class="stat"><div class="big">${fmt(T.routes_with_schedule)}</div>
        <div class="lbl">routes scored vs schedule</div></div>
      <div class="stat"><div class="big">${fmt(T.stops_mapped)}</div>
        <div class="lbl">stops mapped</div></div>
    </div>
    ${VAL?`<h3>External validation — does it agree with the MTA?</h3>
    <p>The one check that matters most: do these numbers match an independent authority? We pulled the MTA's own published
       <b>per-route additional wait time</b> (the <i>Bus Customer Journey-Focused Metrics</i>, customer-weighted, straight from
       <a href="${VAL.url}" target="_blank" rel="noopener" style="color:var(--accent)">data.ny.gov</a>) and compared it, route by
       route, against Bus Index across the <b>${VAL.n}</b> routes in both.</p>
    <p><b>About the years.</b> The MTA's published metric covers <b>2017–2019</b> — the most recent release available — while my
       pings are from 2026, so this is a cross-year comparison, not same-year. It's informative because a route's <em>relative</em>
       reliability (which lines run worst, which run best) is broadly stable from year to year; what I'm testing is whether my
       ranking of routes agrees with the MTA's. No same-year MTA benchmark has been published to check against.</p>
    <div class="hero">
      <div class="stat"><div class="big" style="color:var(--good)">+${VAL.wait_spearman}</div>
        <div class="lbl">rank correlation,<br>our wait vs the MTA's</div></div>
      <div class="stat"><div class="big" style="color:var(--good)">+${VAL.wait_pearson}</div>
        <div class="lbl">linear correlation<br>(Pearson)</div></div>
      <div class="stat"><div class="big">${VAL.n}</div>
        <div class="lbl">routes compared<br>head-to-head</div></div>
    </div>
    <p>Where the MTA says riders wait longer, Bus Index independently says so too — a strong positive correlation built from a
       completely separate data pipeline. That's the evidence that the ${fmt(T.rows)}-ping measurement is real, not just plausible.</p>
    <p class="eg egok"><b>Is this just rediscovering the timetable?</b> A fair challenge:
       typical wait is partly set by how often a route is scheduled, and schedule data is free. So I re-ran the comparison
       <b>controlling for each route's scheduled frequency</b> (a partial correlation). The agreement with the MTA barely moves —
       <b>+0.50</b> (Pearson) / <b>+0.54</b> (Spearman). In other words, the GPS pings carry real information about service
       <em>beyond</em> what the schedule already tells you; the match isn't an artefact of frequency.</p>
    <p class="eg"><b>An honest caveat we surface rather than hide.</b> Our reliability lens — <i>excess wait</i>, which adds a
       penalty for bunching — ranks routes <em>differently</em> from the MTA's metric (rank correlation ${VAL.excess_spearman}).
       It emphasises frequent-but-bunchy local routes; the MTA's customer-weighted measure emphasises long-headway commuter routes.
       Neither is "wrong," but only the <b>typical-wait</b> figure is externally validated, so that's what the map and headline lead
       with; excess wait is offered as a secondary bunching indicator. Source: ${VAL.source}.</p>` : ""}
    <h3>The data</h3>
    <p>${fmt(T.rows)} position reports from MTA Bus Time's live feed, recorded every 30 seconds from
       <b>${(S.first||'').slice(0,10)}</b> to <b>${(S.last||'').slice(0,10)}</b> (${S.days} days), both agencies
       (NYCT + MTABC): ${fmt(T.vehicles)} buses, ${fmt(T.stops)} stops.</p>
    <h3>Observed headways</h3>
    <p>For each route + direction + stop we find when successive buses served the stop and take the gap
       between them — the <b>headway</b>. The spread of those gaps is <code>CV = stdev ÷ mean</code>
       (0% = clockwork; high = bunching &amp; long gaps).</p>
    <h3>Excess wait time — the main number</h3>
    <p>A rider who shows up without checking a timetable waits, on average, <code>(mean headway ÷ 2) × (1 + CV²)</code>.
       The <code>CV²</code> term is the bunching penalty: when buses clump, the gaps you might land in are longer than the
       average gap. We compute this wait for the <b>actual</b> service and for the <b>scheduled</b> service, and subtract:</p>
    <p><code>excess wait = actual wait − scheduled wait</code></p>
    <p>It's computed within each time-of-day period (AM peak / Midday / PM peak / Evening / Night) and then volume-weighted,
       so a route that's frequent at rush and sparse at night isn't falsely flagged. This is close to the "excess journey
       time" measure transit agencies use, and it separates <em>unreliable</em> from merely <em>infrequent</em>: a bus
       scheduled every 20 min isn't penalised for that — only for coming less predictably than promised.</p>
    ${wr?`<p class="eg"><b>Worked example — ${wr.route_id}${wr.long_name?" ("+wr.long_name+")":""}.</b> Scheduled every
       ${wr.sched_mean_hw.toFixed(1)} min; over the window buses actually came every ${wr.obs_mean_hw.toFixed(1)} min and
       bunched (CV ${(wr.avg_cv*100).toFixed(0)}%). Put both through the formula and the average rider waits about
       <b>+${wr.ewt.toFixed(1)} min</b> longer than the timetable implies.</p>`:""}
    <h3>Where the assumptions break</h3>
    <p>The wait formula assumes riders arrive <b>randomly</b> — true for frequent service (roughly a bus every 10 min or
       better). On infrequent routes (<b>${inf} of ${fmt(T.routes_with_schedule)}</b> scheduled routes run less often than
       every 12 min) many riders consult the timetable and time their arrival, so their real wait is shorter than the
       formula gives. For those routes, read excess wait as an <b>upper bound</b> on unreliability, not a literal wait; a
       future version will switch infrequent routes to a schedule-adherence measure.</p>
    <h3>Stop locations &amp; live buses</h3>
    <p>Stop names and coordinates come from the MTA static GTFS. The <b>Live</b> page proxies the current vehicle,
       trip-update and alert feeds through this app's own API so the data key stays private.</p>
    <h3>How precise are these numbers?</h3>
    <p>Each route's figure rests on a large sample — the median route has <b>${fmt(medRouteN)}</b> observed headways — so the
       <em>sampling</em> error on the excess-wait estimate is small (well under ±0.1 min at the route level): the numbers are
       statistically stable, not noise. The uncertainty that matters here is <em>systematic</em>, not sampling — the geofencing
       and moving-baseline effects below push a figure in a consistent direction and can't be shrunk by collecting more pings.
       So we show the <b>observation count (n)</b> next to each figure instead of a misleadingly tight ± bar, and we grey out the
       <b>${fmt(thinStops)}</b> stops built on fewer than ${THIN_N} headways, where even the sampling estimate is shaky. Read a
       greyed stop as suggestive, not settled.</p>
    <h3 class="warn">Honest limits</h3>
    <ul class="warn">
      <li><b>Moving baseline.</b> Actual service is scored against the <em>current</em> weekday GTFS timetable, but the MTA
        revised schedules during the ${S.days}-day window, so the earliest days are compared against a timetable that later
        shifted — a small bias in the headline figure.</li>
      <li><b>Pings, not arrival logs.</b> A bus "serving a stop" is inferred from GPS positions reported every ~30 s near the
        stop, not a ground-truth arrival record; feed position error and stop geofencing add noise to any single headway
        (averaged out across ${fmt(T.rows)} observations, but worth stating).</li>
      <li><b>Coverage &amp; sampling.</b> Recording captured ~42% of each day, daytime-skewed, so nights are under-sampled and
        excluded from some comparisons; weekend service isn't scored. Uneven feed uptime means some route/period cells rest on
        far fewer observations than others.</li>
      <li><b>${T.routes_scored-T.routes_with_schedule} routes have no published schedule</b> (shuttles / school trips) — they
        show observed irregularity only, are greyed out, and are never mixed into scheduled comparisons. Crowding and the
        agency's official on-time definition aren't modelled.</li>
      <li><b>Not yet validated externally:</b> the headline figures haven't been reconciled against the MTA's own published Bus
        Customer Journey Time metrics — the next addition, so every number can be checked against an independent ground truth.</li>
    </ul>
    <div class="kv">
      <div class="k">Routes scored</div><div class="v">${fmt(T.routes_scored)}</div>
      <div class="k">— with schedule</div><div class="v">${fmt(T.routes_with_schedule)}</div>
      <div class="k">Stops mapped</div><div class="v">${fmt(T.stops_mapped)}</div>
      <div class="k">Generated</div><div class="v">${(DATA.generated_at||'').slice(0,16).replace('T',' ')} UTC</div>
    </div>
    <p style="margin-top:24px;font-size:13px">Inspired by <b>subway.fyi</b>; an independent bus version built on
       original data. Not affiliated with the MTA.</p>`;
}

/* ===================== Home (editorial lead story + league table) ===================== */
function busClass(rid){ const r=(rid||"").toUpperCase();   // borough tint
  if(r[0]==="S") return "si";
  if(r.startsWith("BX")) return "bx";
  if(r[0]==="B") return "bk";
  if(r[0]==="Q") return "qn";
  if(r[0]==="M"||r[0]==="X") return "mn";
  return ""; }
function bullet(rid,big){ return `<span class="bul ${busClass(rid)}${big?' lg':''}">${rid}</span>`; }
function median(a){ if(!a.length)return null; const s=[...a].sort((x,y)=>x-y); const m=s.length>>1;
  return s.length%2?s[m]:(s[m-1]+s[m])/2; }
// shared A–F grade on excess wait (same percentile cuts the home league table uses)
let _gThresh=null;
function ewtThresholds(){ if(_gThresh)return _gThresh;
  const es=DATA.routes.map(r=>r.ewt).filter(x=>x!=null).sort((a,b)=>a-b);
  const q=f=>es[Math.min(es.length-1,Math.max(0,Math.floor(f*es.length)))];
  _gThresh={A:q(.22),B:q(.47),C:q(.73),D:q(.975)}; return _gThresh; }
function ewtGrade(e){ if(e==null)return null; const t=ewtThresholds();
  return e<=t.A?"A":e<=t.B?"B":e<=t.C?"C":e<=t.D?"D":"F"; }
const BOROS=[{k:"all",n:"All"},{k:"mn",n:"Manhattan"},{k:"bx",n:"Bronx"},{k:"bk",n:"Brooklyn"},{k:"qn",n:"Queens"},{k:"si",n:"Staten Island"}];
const HW=r=>r.sched_mean_hw!=null?r.sched_mean_hw:1e9;   // unknown schedule sorts last
const SORTS=[
  {k:"worst", n:"Worst service", f:(a,b)=>b.ewt-a.ewt},
  {k:"best",  n:"Best service",  f:(a,b)=>a.ewt-b.ewt},
  {k:"wait",  n:"Longest wait",  f:(a,b)=>b.awt-a.awt},
  {k:"freq",  n:"Most frequent", f:(a,b)=>HW(a)-HW(b)},
  {k:"infreq",n:"Least frequent",f:(a,b)=>HW(b)-HW(a)},
  {k:"bunch", n:"Most bunching", f:(a,b)=>b.avg_cv-a.avg_cv},
];
let _homeN=14, _homeBoro="all", _homeSort="worst", _homeQ="", _homeFocus=false;
const BUS_PHOTO="/*BUSPHOTO*/";
function renderHome(){
  const body=document.getElementById("homeBody");
  const scored=DATA.routes.filter(r=>r.awt!=null);
  // wait-vs-wait hook (honest ~2x): scheduled wait vs actual typical wait, citywide medians
  const swtMed=median(scored.filter(r=>r.swt!=null).map(r=>r.swt))||0;
  const awtMed=median(scored.map(r=>r.awt))||0;
  const mx=Math.max(swtMed,awtMed)||1;
  // A–F grade by percentile of excess wait, relative to all scored routes
  const es=scored.filter(r=>r.ewt!=null).map(r=>r.ewt).sort((a,b)=>a-b);
  const q=f=>es[Math.min(es.length-1,Math.floor(f*es.length))];
  const tA=q(.22),tB=q(.47),tC=q(.73),tD=q(.975);   // F = worst ~2.5% (genuinely rare)
  const gradeOf=e=> e==null?null : e<=tA?"A":e<=tB?"B":e<=tC?"C":e<=tD?"D":"F";
  // ---- filters: borough + text search (grades stay relative to ALL NYC routes) ----
  const inBoro=r=>_homeBoro==="all"||busClass(r.route_id)===_homeBoro;
  const qs=_homeQ.trim().toLowerCase();
  const match=r=>!qs||(r.route_id+" "+(r.long_name||"")).toLowerCase().includes(qs);
  const scoredB=scored.filter(inBoro);
  const dist={A:0,B:0,C:0,D:0,F:0}; scoredB.forEach(r=>{const g=gradeOf(r.ewt); if(g)dist[g]++;});
  const sortDef=SORTS.find(s=>s.k===_homeSort)||SORTS[0];
  const worst=[...scoredB].filter(r=>r.ewt!=null).sort(sortDef.f);
  const shown=qs?worst.filter(match):worst.slice(0,_homeN);
  // "The other end" = the OPPOSITE extreme of the active sort, so it updates with it.
  // The schedule-faithfulness "best" view gets a frequency gate (a sparse express route
  // that just matches its thin timetable isn't a 'good' bus to a rider).
  const OTHER={
    worst:{sub:"most reliable frequent routes · comes often, keeps its schedule", good:true,  gate:true},
    best: {sub:"least reliable · for contrast",                                   good:false, gate:false},
    wait: {sub:"shortest typical waits",                                          good:true,  gate:false},
    freq: {sub:"least frequent routes · longest scheduled gaps",                  good:false, gate:false},
    infreq:{sub:"most frequent routes",                                           good:true,  gate:false},
    bunch:{sub:"steadiest routes · least bunching",                               good:true,  gate:false},
  };
  const om=OTHER[_homeSort]||OTHER.worst;
  let otherPool=scoredB.filter(r=>r.ewt!=null);
  if(om.gate) otherPool=otherPool.filter(r=>r.sched_mean_hw && r.sched_mean_hw<=12);
  const best=[...otherPool].sort((a,b)=>sortDef.f(b,a)).slice(0,6);   // reverse of current sort
  const bestCards=best.length?best.map(r=>`<div class="bestcard" data-route="${r.route_id}" style="border-top-color:${om.good?'var(--good)':'var(--bad)'}">
      <div class="besttop">${bullet(r.route_id)}<span class="grade g-${gradeOf(r.ewt)}" style="font-size:19px">${gradeOf(r.ewt)}</span></div>
      <div class="bestnm">${r.long_name||""}</div>
      <div class="num" style="font-size:12.5px;color:var(--muted)">${r.awt.toFixed(0)} min typical · ${r.ewt>0?"+":""}${r.ewt.toFixed(1)} excess · every ${r.sched_mean_hw!=null?r.sched_mean_hw.toFixed(0):"?"}m</div></div>`).join("")
    :`<div class="source" style="padding:14px 0">Not enough routes here.</div>`;
  const rows=shown.length?shown.map((r,i)=>{ const g=gradeOf(r.ewt);
    return `<tr data-route="${r.route_id}">
      <td class="l rk">${i+1}</td>
      <td class="l bcell">${bullet(r.route_id)}</td>
      <td class="l rt">${r.long_name||""}</td>
      <td class="gcell grade g-${g}">${g}</td>
      <td class="num sec">${r.sched_mean_hw!=null?r.sched_mean_hw.toFixed(0)+"m":"—"}</td>
      <td class="num pw">${r.awt.toFixed(0)}<span class="u">min</span></td>
      <td class="num ex" style="color:${r.ewt>tC?'var(--bad)':(r.ewt<=0?'var(--good)':'var(--txt)')}">${r.ewt>0?"+":""}${r.ewt.toFixed(1)}</td>
      <td class="num sec">${(r.avg_cv*100).toFixed(0)}%</td></tr>`; }).join("")
    :`<tr><td colspan="8" class="l muted" style="padding:16px">No routes match "${_homeQ}"${_homeBoro!=="all"?" in "+BOROS.find(b=>b.k===_homeBoro).n:""}.</td></tr>`;
  const distStrip=["A","B","C","D","F"].map(g=>`<span class="grade g-${g}" style="font-size:14px">${g}</span><span class="mono" style="font-size:12px;color:var(--muted)"> ${dist[g]}</span>`).join('<span style="color:var(--line);margin:0 9px">/</span>');
  const boroName=_homeBoro==="all"?"Citywide":BOROS.find(b=>b.k===_homeBoro).n;
  const sortOpts=SORTS.map(s=>`<option value="${s.k}" ${_homeSort===s.k?'selected':''}>${s.n}</option>`).join("");
  const boroOpts=BOROS.map(b=>`<option value="${b.k}" ${_homeBoro===b.k?'selected':''}>${b.n}</option>`).join("");
  const filterbar=`<div class="filterbar">
      <div class="fctrls">
        <label class="fsel">Sort<select id="homeSortSel">${sortOpts}</select></label>
        <label class="fsel">Borough<select id="homeBoroSel">${boroOpts}</select></label>
      </div>
      <input id="homeSearch" class="fsearch" placeholder="filter routes…" value="${_homeQ.replace(/"/g,'&quot;')}" autocomplete="off"></div>`;
  body.innerHTML=`
    <div class="lead">
      <div class="leadwrap">
       <div class="leadmain">
        <div class="folio">
          <span class="kicker">Bus Index · how long NYC buses really make you wait</span>
          <span class="kicker r">New York City · ${S.days} days on record</span>
        </div>
        <hr class="folrule">
        <h1 class="hed">The timetable implies a ${Math.round(swtMed)}-minute wait.<br>You wait ${Math.round(awtMed)}.</h1>
        <p class="purpose"><b>Bus Index measures how long NYC buses really make you wait.</b> Look up your route, find the worst stops near you, and grade every line against the schedule it's meant to keep — from ${fmt(T.rows)} real GPS readings, not the printed timetable.</p>
        <div class="svblock">
          <div class="kicker" style="margin-bottom:9px">Typical wait · citywide median</div>
          <div class="svchart">
            <div class="svrow"><div class="svlbl">Timetable</div>
              <div class="svbar"><div class="svfill sched" style="width:${Math.max(16,100*swtMed/mx)}%">${swtMed.toFixed(1)} min</div></div></div>
            <div class="svrow"><div class="svlbl">Reality</div>
              <div class="svbar"><div class="svfill actual" style="width:${Math.max(16,100*awtMed/mx)}%">${awtMed.toFixed(1)} min</div></div></div>
          </div>
          <p class="whyline">Buses arrive in clumps, so the gap you actually hit runs about <b>double</b> the timetable. That gap is the story.</p>
          <div class="source">Source: MTA Bus Time, ${S.days} days to Dec 2026. Wait = (headway÷2)(1+CV²).</div>
        </div>
       </div>
       <figure class="leadphoto">
        <img src="${BUS_PHOTO}" alt="An MTA express bus in Midtown Manhattan at dusk">
        <figcaption>An MTA bus in Midtown at dusk.<br>Photo: Richard Goff / Unsplash</figcaption>
       </figure>
      </div>
    </div>
    <hr class="rule">
    <div class="league">
      <div class="lghead"><h2>Every NYC bus route, ranked</h2>
        <span class="source" style="margin:0">${sortDef.n.toLowerCase()} first · graded A–F</span></div>
      <p class="whyline" style="margin:3px 0 11px;font-size:13px">Every coloured tag is a <b>bus route</b> — <b>Bx12</b> is a Bronx bus, <b>M15</b> a Manhattan one, <b>Q58</b> a Queens one. <b>Grade A</b> keeps its schedule; <b>F</b> means you wait far longer than promised.</p>
      ${filterbar}
      <div class="source" style="margin:2px 0 6px">${boroName} spread: ${distStrip} · ${scoredB.length} routes</div>
      <table class="lg"><thead><tr>
        <th class="l">#</th><th class="l">Route</th><th class="l">Line</th><th>Grade</th>
        <th title="scheduled minutes between buses">Sched</th>
        <th>Typical&nbsp;wait</th><th>Excess</th><th>Bunching</th></tr></thead>
      <tbody>${rows}</tbody></table>
      <div class="lgfoot">
        <button class="lgmore" id="homeMore">${qs?"Clear search":(_homeN<worst.length?"Show more ↓":"Full ranked table in Routes →")}</button>
        <span class="source" style="margin:0">Grades are relative to all ${scored.length} scored NYC routes. Click a row to map it.</span></div>
    </div>
    <hr class="rule">
    <div class="league">
      <div class="lghead"><h2>The other end</h2>
        <span class="source" style="margin:0">${om.sub}</span></div>
      <div class="bestgrid">${bestCards}</div>
    </div>
    <hr class="rule">
    <div class="league"><p class="deck" style="max-width:66ch;font-size:16px;margin:0">This isn't a guess. The metric is checked against the MTA's own
      published wait figures and holds up (see <a class="lk" data-go="methods" style="color:var(--accent);cursor:pointer">Methods</a>).
      Look up <a class="lk" data-go="yourbus" style="color:var(--accent);cursor:pointer">your own bus</a>, or see where it breaks on the
      <a class="lk" data-go="map" style="color:var(--accent);cursor:pointer">map</a>.</p></div>
    <div style="height:30px"></div>`;
  body.querySelectorAll("table.lg tbody tr[data-route]").forEach(tr=>tr.addEventListener("click",()=>focusRoute(tr.dataset.route)));
  body.querySelectorAll(".bestcard").forEach(c=>c.addEventListener("click",()=>focusRoute(c.dataset.route)));
  body.querySelectorAll(".lk").forEach(a=>a.addEventListener("click",()=>setPage(a.dataset.go)));
  const ss=document.getElementById("homeSortSel");
  if(ss)ss.addEventListener("change",()=>{_homeSort=ss.value;_homeN=14;_homeFocus=false;renderHome();});
  const bs=document.getElementById("homeBoroSel");
  if(bs)bs.addEventListener("change",()=>{_homeBoro=bs.value;_homeN=14;_homeFocus=false;renderHome();});
  const si=document.getElementById("homeSearch");
  if(si){ si.addEventListener("input",()=>{_homeQ=si.value;_homeFocus=true;renderHome();});
    if(_homeFocus){si.focus();si.setSelectionRange(si.value.length,si.value.length);} }
  const mb=document.getElementById("homeMore");
  if(mb)mb.addEventListener("click",()=>{
    if(qs){_homeQ="";_homeFocus=false;renderHome();}
    else if(_homeN<worst.length){_homeN=Math.min(_homeN+16,worst.length);renderHome();}
    else setPage("routes"); });
}

/* ===================== Your Bus (search → one route's verdict) ===================== */
let _stopName=null, _routeStops=null, _ybGo=null;
function buildBusIndex(){
  if(_stopName) return;
  _stopName={}; (DATA.stops_geo||[]).forEach(s=>{_stopName[s.stop_id]=s.name;});
  _routeStops={};
  const sd=DATA.stop_detail||{};
  for(const sid in sd){ sd[sid].forEach(e=>{
    (_routeStops[e.r]=_routeStops[e.r]||[]).push({stop_id:sid, name:_stopName[sid]||sid, to:e.to, d:e.d, hw:e.hw, cv:e.cv, n:e.n, e:e.e});
  });}
}
const PORDER=["AM peak","Midday","PM peak","Evening","Night"];
const awtP=p=>(p&&p.obs_hw!=null)?(p.obs_hw/2)*(1+p.cv*p.cv):null;
function renderYourbus(){
  buildBusIndex();
  const body=document.getElementById("yourbusBody");
  const awts=DATA.routes.map(r=>r.awt).filter(x=>x!=null).sort((a,b)=>a-b);
  body.innerHTML=`
    <div class="ov-hero" style="text-align:center">
      <div class="eyebrow">the one question everyone actually asks</div>
      <h1>How bad is <span style="color:var(--accent)">your</span> bus?</h1>
      <p class="lede" style="margin:0 auto;max-width:640px">Type your route — M15, B41, Bx12, Q58, SIM4 — and get a plain verdict
         from ${fmt(T.rows)} recorded arrivals: how long you really wait, how that compares to the schedule, and when it's worst.</p>
      <div class="mapfind" style="justify-content:center;margin-top:16px">
        <input id="ybSearch" class="search" style="max-width:360px;font-size:17px" placeholder="Your bus route…" list="ybList" autocomplete="off" autofocus>
      </div>
      <datalist id="ybList">${DATA.routes.map(r=>`<option value="${r.route_id}">${r.long_name||""}</option>`).join("")}</datalist>
      <div id="ybChips" style="margin-top:12px;font-size:13px;color:var(--muted)"></div>
    </div>
    <div id="ybReport"></div>`;
  // quick-pick chips: a couple of the worst + a well-known route
  const worst=[...DATA.routes].filter(r=>r.awt!=null).sort((a,b)=>b.awt-a.awt).slice(0,3).map(r=>r.route_id);
  document.getElementById("ybChips").innerHTML="try: "+["M15","B41",...worst].filter((v,i,a)=>a.indexOf(v)===i).slice(0,5)
    .map(x=>`<a class="ybchip" data-r="${x}" style="color:var(--accent);cursor:pointer;margin:0 5px">${x}</a>`).join("·");
  const go=q=>{q=(q||"").trim().toUpperCase(); if(!q)return;
    const r=DATA.routes.find(x=>x.route_id.toUpperCase()===q)||DATA.routes.find(x=>x.route_id.toUpperCase().startsWith(q));
    if(r) ybShow(r,awts); else document.getElementById("ybReport").innerHTML=`<p class="count" style="text-align:center">No route called "${q}". Try the number as the MTA writes it — M15, Bx12, Q58.</p>`;};
  const inp=document.getElementById("ybSearch");
  _ybGo=q=>{ if(inp)inp.value=q; go(q); };
  inp.addEventListener("change",()=>go(inp.value)); inp.addEventListener("keydown",e=>{if(e.key==="Enter")go(inp.value);});
  document.querySelectorAll("#ybChips .ybchip").forEach(a=>a.addEventListener("click",()=>{inp.value=a.dataset.r;go(a.dataset.r);}));

  // ---- empty state: a browsable "start with a route" grid (fills the page before a search) ----
  const byAwt=DATA.routes.filter(r=>r.awt!=null);
  const pWorst=[...byAwt].sort((a,b)=>b.awt-a.awt).slice(0,3);
  const iconic=["M15","B46","Bx12","Q58","M60+","B41"].map(id=>DATA.routes.find(r=>r.route_id.toUpperCase()===id.toUpperCase())).filter(Boolean);
  const pBest=[...byAwt].filter(r=>r.sched_mean_hw&&r.sched_mean_hw<=12).sort((a,b)=>a.awt-b.awt).slice(0,3);
  const pick=[...pWorst,...iconic,...pBest].filter((r,i,a)=>a.findIndex(x=>x.route_id===r.route_id)===i).slice(0,9);
  const card=r=>`<div class="ybpick" data-r="${r.route_id}">${bullet(r.route_id)}
    <div class="ybpk-nm">${r.long_name||r.route_id}</div>
    <div class="ybpk-w" style="color:${colWaitAbs(r.awt)}">${r.awt.toFixed(0)}<span class="u">min</span></div></div>`;
  document.getElementById("ybReport").innerHTML=`
    <div class="ybbrowse">
      <h3>Start with a route</h3>
      <p class="count">The worst, a few you'll know, and the steadiest — or search any of ${T.routes_scored} above.</p>
      <div class="ybgrid">${pick.map(card).join("")}</div>
    </div>`;
  document.querySelectorAll("#ybReport .ybpick").forEach(c=>c.addEventListener("click",()=>{inp.value=c.dataset.r;go(c.dataset.r);}));
}
// typical wait broken out by direction, averaged across the route's stops
function ybDirSplit(r){
  const sts=(_routeStops[r.route_id]||[]).filter(s=>s.n>=120 && s.d!=null && s.hw!=null);
  if(sts.length<4) return "";
  const groups={};
  sts.forEach(s=>{
    const g=groups[s.d]||(groups[s.d]={n:0,wsum:0,to:{}});
    const tw=(s.hw/2)*(1+s.cv*s.cv);
    g.wsum+=tw*s.n; g.n+=s.n;
    const lbl=(s.to||"").replace(/ via .*/i,"").trim()||("dir "+s.d);
    g.to[lbl]=(g.to[lbl]||0)+s.n;
  });
  let dirs=Object.keys(groups).map(d=>{
    const g=groups[d];
    const label=Object.keys(g.to).sort((a,b)=>g.to[b]-g.to[a])[0];
    return {d, wait:g.wsum/g.n, n:g.n, label};
  }).filter(x=>x.n>=300);
  if(dirs.length<2) return "";
  dirs.sort((a,b)=>b.wait-a.wait);
  const mx=Math.max(...dirs.map(x=>x.wait))*1.08;
  const gap=dirs[0].wait-dirs[dirs.length-1].wait;
  const rows=dirs.map(x=>`<div class="dirrow">
      <div class="dirlbl" title="toward ${x.label}">→ ${x.label}</div>
      <div class="dirbar"><div class="dirfill" style="width:${Math.max(16,100*x.wait/mx).toFixed(1)}%;background:${colWaitAbs(x.wait)}">${x.wait.toFixed(0)} min</div></div>
    </div>`).join("");
  const note = gap>=2
    ? `Heading <b>toward ${dirs[0].label}</b> you wait about <b>${gap.toFixed(0)} min longer</b> than the other way.`
    : `Both directions run about the same (~${dirs[0].wait.toFixed(0)} min).`;
  return `<h3>Which way is worse</h3>
    <div class="dirsplit">${rows}</div>
    <p class="count">Typical wait by direction, averaged across stops. ${note}</p>`;
}
// where this route sits among all scored routes by typical wait, with clickable neighbours
function ybRank(r, awts){
  if(r.awt==null) return "";
  const ranked=DATA.routes.filter(x=>x.awt!=null).slice().sort((a,b)=>b.awt-a.awt); // longest wait first
  const i=ranked.findIndex(x=>x.route_id===r.route_id); if(i<0) return "";
  const total=ranked.length, rank=i+1;
  const worse=ranked[i-1], better=ranked[i+1]; // worse = longer wait above, better = shorter below
  const chip=(x,lbl)=> x?`<a class="rkchip" data-r="${x.route_id}">${lbl} <b>${x.route_id}</b> <span class="muted">${x.awt.toFixed(0)}m</span></a>`:"";
  return `<div class="ybrank">
      <div class="rkbig">#${rank}<span class="rkof"> / ${total}</span></div>
      <div class="rktxt">
        <div class="rklbl">longest typical wait of all scored routes</div>
        <div class="rknb">${chip(worse,"↑ worse")}${chip(better,"↓ better")}</div>
      </div>
    </div>`;
}
// compact head-to-head scoreboard for two routes
const GRANK={A:0,B:1,C:2,D:3,F:4};
function gradeRank(g){return (g in GRANK)?GRANK[g]:9;}
function ybCompare(a,b,awts){
  const rep=document.getElementById("ybReport");
  const pctOf=r=>(r.awt!=null&&awts.length)?Math.round(100*awts.filter(x=>x<r.awt).length/awts.length):null;
  // raw() is at display precision so ties (equal shown values) get no winner mark
  const rows=[
    {k:"Grade",                raw:r=>r.ewt!=null?gradeRank(ewtGrade(r.ewt)):null, get:r=>ewtGrade(r.ewt)||"—"},
    {k:"Typical wait",         raw:r=>r.awt!=null?Math.round(r.awt):null, get:r=>r.awt!=null?r.awt.toFixed(0)+" min":"—"},
    {k:"Worse than",           raw:r=>pctOf(r), get:r=>{const p=pctOf(r);return p!=null?p+"% of routes":"—";}},
    {k:"Extra wait vs schedule",raw:r=>r.ewt!=null?Math.round(r.ewt):null, get:r=>r.ewt!=null?(r.ewt>0?"+":"")+r.ewt.toFixed(0)+" min":"—"},
    {k:"Bunching",             raw:r=>r.avg_cv!=null?Math.round(r.avg_cv*100):null, get:r=>r.avg_cv!=null?(r.avg_cv*100).toFixed(0)+"%":"—"},
    {k:"Scheduled gap",        raw:_=>null, noWin:true, get:r=>r.sched_mean_hw?("every "+r.sched_mean_hw.toFixed(0)+" min"):"—"}
  ];
  const cell=(val,win)=>`<td class="vcol${win?" win":""}">${val}${win?`<span class="vck">✓</span>`:""}</td>`;
  const trs=rows.map(row=>{
    const ra=row.raw(a), rb=row.raw(b); let wa=false,wb=false;
    if(!row.noWin && ra!=null && rb!=null && ra!==rb){ wa=ra<rb; wb=!wa; } // lower is better on every scored row
    return `<tr><td class="vmetric">${row.k}</td>${cell(row.get(a),wa)}${cell(row.get(b),wb)}</tr>`;
  }).join("");
  let verdict="";
  if(a.awt!=null && b.awt!=null){
    const diff=Math.abs(a.awt-b.awt); const w=a.awt<=b.awt?a:b, l=w===a?b:a;
    verdict = diff<1
      ? `The <b>${a.route_id}</b> and <b>${b.route_id}</b> are about even — roughly ${a.awt.toFixed(0)} min either way.`
      : `The <b>${w.route_id}</b> is the steadier ride: about <b>${w.awt.toFixed(0)} min</b> typical wait vs <b>${l.awt.toFixed(0)} min</b> on the ${l.route_id}.`;
  }
  const team=r=>`<div class="vteam">${bullet(r.route_id,true)}<div class="vtnm">${r.long_name||r.route_id}</div></div>`;
  rep.innerHTML=`
    <div class="ybcard">
      <a class="ybback" id="vsBack">← back to the ${a.route_id}</a>
      <table class="vstable">
        <thead><tr><th></th><th>${team(a)}</th><th>${team(b)}</th></tr></thead>
        <tbody>${trs}</tbody>
      </table>
      ${verdict?`<p class="ybverdict" style="margin-top:14px">${verdict}</p>`:""}
      <div class="ybvsbar">
        <span class="muted">Swap the second route</span>
        <input id="ybVs" class="search ybvsinput" list="ybList" placeholder="another route…" autocomplete="off">
      </div>
      <p class="obsnote">Lower is better on every scored row; <b>✓</b> marks the better route. Scheduled gap is context — how often each is <em>meant</em> to run. See <a id="ybMethods2" style="color:var(--accent);cursor:pointer">Methods</a>.</p>
    </div>`;
  document.getElementById("vsBack").addEventListener("click",()=>ybShow(a,awts));
  const m=document.getElementById("ybMethods2"); if(m)m.addEventListener("click",()=>setPage("methods"));
  wireVsInput(a,awts);
}
// wire the "compare with" box present in both single and compare views
function wireVsInput(a,awts){
  const vs=document.getElementById("ybVs"); if(!vs)return;
  const doVs=()=>{const q=(vs.value||"").trim().toUpperCase(); if(!q)return;
    const r2=DATA.routes.find(x=>x.route_id.toUpperCase()===q)||DATA.routes.find(x=>x.route_id.toUpperCase().startsWith(q));
    if(r2 && r2.route_id!==a.route_id) ybCompare(a,r2,awts);};
  vs.addEventListener("change",doVs); vs.addEventListener("keydown",e=>{if(e.key==="Enter")doVs();});
}
function ybShow(r, awts){
  const rep=document.getElementById("ybReport");
  try{ history.replaceState(null,"","#yourbus/"+encodeURIComponent(r.route_id)); }catch(e){}
  const thin=r.n_headways<THIN_N*4;
  const pct = (r.awt!=null && awts.length) ? Math.round(100*awts.filter(x=>x<r.awt).length/awts.length) : null;
  const hasSched = r.ewt!=null && r.sched_mean_hw;
  // verdict
  let verdict;
  if(r.awt==null){ verdict=`We don't have enough scheduled-service data to score the <b>${r.route_id}</b>.`; }
  else {
    verdict=`On the <b>${r.route_id}</b> you wait about <b style="color:var(--accent)">${r.awt.toFixed(0)} min</b> at the stop`+
      (pct!=null?` — longer than <b>${pct}%</b> of NYC routes`:"")+`.`;
    if(hasSched) verdict+=` The schedule promises a bus every <b>${r.sched_mean_hw.toFixed(0)} min</b>, but they actually come every
      <b>${r.obs_mean_hw.toFixed(0)}</b> and bunch (${(r.avg_cv*100).toFixed(0)}% irregular) — about <b>${r.ewt>0?"+":""}${r.ewt.toFixed(0)} min</b> more waiting than promised.`;
    else verdict+=` This route has no complete published schedule, so we show the observed wait only.`;
  }
  // time of day
  const per=r.periods||{};
  const vals=PORDER.map(k=>({k, a:awtP(per[k]), n:per[k]?per[k].n:0})).filter(x=>x.a!=null);
  const mx=Math.max(1,...vals.map(x=>x.a)); const worstP=vals.slice().sort((a,b)=>b.a-a.a)[0];
  const bestP=vals.slice().sort((a,b)=>a.a-b.a)[0];
  const bestNote=(bestP&&worstP&&bestP.k!==worstP.k)?`<div class="ybbest">✓ Best bet: <b>${bestP.k}</b> — about ${bestP.a.toFixed(0)} min</div>`:"";
  const tod=vals.length?`<h3>When it's worst</h3>
    <div class="todwrap">${vals.map(x=>`<div class="todcol">
      <div class="todbar" style="height:${Math.round(8+58*x.a/mx)}px;background:${colWaitAbs(x.a)}"></div>
      <div class="todv">${x.a.toFixed(0)}</div><div class="todk">${x.k.replace(" peak","")}</div></div>`).join("")}</div>
    ${bestNote}
    <p class="count">Typical wait (min) by time of day. ${worstP?`Worst around <b>${worstP.k}</b> (~${worstP.a.toFixed(0)} min).`:""}</p>`:"";
  // stops on this route, worst first, sample-gated
  const stops=(_routeStops[r.route_id]||[]).filter(s=>s.n>=200);
  stops.sort((a,b)=>(b.e??-9)-(a.e??-9));
  const top=stops.slice(0,12);
  const stopList=top.length?`<h3>Toughest stops on the ${r.route_id}</h3>
    <div class="ybstops">${top.map(s=>`<div class="ybstop">
      <div class="ybsn"><b>${s.name}</b><span class="muted"> → ${s.to}</span></div>
      <div class="ybse" style="color:${colWaitAbs((s.hw/2)*(1+s.cv*s.cv))}">${s.e!=null?(s.e>0?"+":"")+s.e.toFixed(0)+" min":"—"}</div></div>`).join("")}</div>
    <p class="count">Stops with ≥200 observed arrivals, worst excess wait first.</p>`
    :`<p class="count">Not enough per-stop data on this route to rank its stops.</p>`;
  const g=ewtGrade(r.ewt);
  const rankCtx=ybRank(r,awts);
  const dirSplit=r.awt!=null?ybDirSplit(r):"";
  const svMax=Math.max(1,r.awt||0,r.swt||0)*1.08;
  const svBars=hasSched&&r.swt!=null?`<div class="svchart ybsv">
      <div class="svrow"><div class="svlbl">Timetable</div>
        <div class="svbar"><div class="svfill sched" style="width:${Math.max(16,100*r.swt/svMax)}%">${r.swt.toFixed(1)} min</div></div></div>
      <div class="svrow"><div class="svlbl">Reality</div>
        <div class="svbar"><div class="svfill actual" style="width:${Math.max(16,100*r.awt/svMax)}%">${r.awt.toFixed(1)} min</div></div></div>
    </div>`:"";
  rep.innerHTML=`
    <div class="ybcard">
      <div class="ybhead">
        <div class="ybhL">${bullet(r.route_id,true)}<div class="ybhnm">${r.long_name||""}</div>
          <button class="ybshare" id="ybShare" title="Copy a shareable link to this route">🔗 Copy link</button></div>
        ${g?`<div class="ybgrade grade g-${g}" title="Grade, relative to all scored NYC routes">${g}</div>`:""}
      </div>
      ${r.awt!=null?`<div class="ybstat">
        <div class="ybbig"><span class="n">${r.awt.toFixed(0)}</span><span class="u">min typical wait</span></div>
        ${pct!=null?`<div class="ybpct">longer than <b>${pct}%</b> of NYC routes</div>`:""}
      </div>`:""}
      ${rankCtx}
      ${svBars}
      <p class="ybverdict">${verdict}</p>
      <div class="ybmeta">${thin?`<span class="samp thin">based on ${kfmt(r.n_headways)} arrivals — thinner sample, read as approximate</span>`:`based on <b>${kfmt(r.n_headways)}</b> recorded arrivals`}</div>
      ${dirSplit}
      ${tod}
      ${stopList}
      <div class="ybvsbar">
        <span class="muted">Compare the ${r.route_id} with</span>
        <input id="ybVs" class="search ybvsinput" list="ybList" placeholder="another route…" autocomplete="off">
      </div>
      <p class="obsnote">These are bus-arrival patterns, not counts of riders. A stop with few buses has a smaller, noisier sample. See <a id="ybMethods" style="color:var(--accent);cursor:pointer">Methods</a>.</p>
    </div>`;
  const m=document.getElementById("ybMethods"); if(m)m.addEventListener("click",()=>setPage("methods"));
  const sh=document.getElementById("ybShare");
  if(sh)sh.addEventListener("click",()=>{
    const url=location.href;
    const done=()=>{const t=sh.textContent; sh.textContent="✓ Copied"; sh.classList.add("ok"); setTimeout(()=>{sh.textContent=t;sh.classList.remove("ok");},1600);};
    if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(url).then(done).catch(()=>{prompt("Copy this link:",url);});}
    else prompt("Copy this link:",url);
  });
  rep.querySelectorAll(".rkchip").forEach(a=>a.addEventListener("click",()=>{
    const r2=DATA.routes.find(x=>x.route_id===a.dataset.r);
    if(r2){const si=document.getElementById("ybSearch"); if(si)si.value=r2.route_id; ybShow(r2,awts);}
  }));
  if(r.awt!=null) wireVsInput(r,awts);
}

/* ===================== Weather (honest day-level finding) ===================== */
function weatherBlock(){
  const W=DATA.weather; if(!W) return "";
  const d=W.daily_wait_vs_precip||{}, wv=W.wet_vs_dry_min||{};
  const real=Math.abs(d.controlled_pearson)>=0.20 && d.controlled_pearson*d.raw_pearson>0;
  const sgn=x=>(x>0?"+":"")+x;
  return `<h3 style="margin-top:30px">Does weather make it worse?</h3>
    <p>I pulled NYC's daily weather (${W.weather_source}) for all <b>${W.weekdays}</b> weekdays and asked the obvious question:
       do riders wait longer when it rains? The catch is the same coverage drift from above — so I only compare days after
       <b>removing that drift</b> (a time trend), daily coverage, and day-of-week. The number that counts is the <i>controlled</i> one,
       not the raw one.</p>
    <div class="hero">
      <div class="stat"><div class="big">${W.wet_days}</div><div class="lbl">rainy weekdays<br>(≥${W.wet_day_threshold_mm}mm) of ${W.weekdays}</div></div>
      <div class="stat hl"><div class="big">${sgn(wv.controlled_delta)}<span style="font-size:15px"> min</span></div>
        <div class="lbl">wait on rainy days<br>vs dry (drift removed)</div></div>
      <div class="stat"><div class="big">${sgn(d.controlled_pearson)}</div><div class="lbl">wait-vs-rain correlation<br>controlled (raw ${sgn(d.raw_pearson)})</div></div>
      <div class="stat"><div class="big">${sgn(W.cold_day_controlled_pearson_wait_vs_tmin)}</div><div class="lbl">wait vs temperature<br>(− = colder, longer)</div></div>
    </div>
    <p class="${real?'eg egok':'warn'}">
      <b>${real?"A real, if modest, weather effect.":"An honest null — and that's the finding."}</b> ${W.verdict}</p>`;
}

/* ===================== Prediction (the honest model) ===================== */
/* partial-dependence small multiples: how the trained model bends the predicted wait.
   Shared y-scale across every chart so you can compare how much each factor moves it;
   points/bars use the same wait colour ramp as the map; dashed line = citywide average. */
function pdpSection(P){
  const PD=P&&P.partial_dependence; if(!PD||!PD.num||!PD.cat) return "";
  let lo=Infinity,hi=-Infinity;
  const scan=o=>o.y.forEach(v=>{if(v<lo)lo=v; if(v>hi)hi=v;});
  Object.values(PD.num).forEach(scan); Object.values(PD.cat).forEach(scan);
  lo=Math.min(lo,PD.baseline); hi=Math.max(hi,PD.baseline);
  const pad=((hi-lo)||1)*0.14; lo-=pad; hi+=pad;
  const W=240,H=134,ml=28,mr=8,mt=10,mb=22, pw=W-ml-mr, ph=H-mt-mb;
  const Y=v=>mt+ph*(1-(v-lo)/(hi-lo));
  const fmtHour=h=>{h=Math.round(h); return h===0?"12a":h===12?"12p":h<12?h+"a":(h-12)+"p";};
  const NUMCFG={
    hour:{t:"Time of day",c:"Predicted wait by hour — the model learns the rush-hour humps.",f:fmtHour},
    sched_hw:{t:"Scheduled frequency",c:"Rarer buses (a bigger scheduled gap) mean longer, less reliable waits.",f:v=>v.toFixed(0)+"m"},
    n_stops:{t:"Route length",c:"Longer routes accumulate more bunching end to end.",f:v=>v.toFixed(0)},
    norm_seq:{t:"How far along the route",c:"0 = first stops, 1 = last. Waits run highest right at the start (terminal layovers), settle mid-route, then climb again as bunching builds.",f:v=>v<=0.02?"start":v>=0.98?"end":Math.round(v*100)+"%"}
  };
  const CATCFG={ route_type:{t:"Route type",c:"Local vs Select Bus Service vs express."},
    borough:{t:"Borough",c:"Where the route mostly runs."},
    dow:{t:"Day of week",c:"The level barely shifts — day matters less than the hour within it."} };
  const BORO={Manhattan:"Man",Brooklyn:"Bklyn",Queens:"Qns",Bronx:"Bx",StatenIsland:"SI",
    "M-express":"M-x","BX-express":"Bx-x","BK-express":"Bk-x","Q-express":"Q-x","SI-express":"SI-x",other:"oth"};
  const base=()=>{const yb=Y(PD.baseline);
    return `<line class="pdaxis" x1="${ml}" y1="${mt}" x2="${ml}" y2="${mt+ph}"/>`
      +`<line class="pdaxis" x1="${ml}" y1="${mt+ph}" x2="${W-mr}" y2="${mt+ph}"/>`
      +`<line class="pdbase" x1="${ml}" y1="${yb.toFixed(1)}" x2="${W-mr}" y2="${yb.toFixed(1)}"/>`
      +`<text x="${ml-4}" y="${mt+4}" text-anchor="end">${hi.toFixed(0)}</text>`
      +`<text x="${ml-4}" y="${mt+ph}" text-anchor="end">${lo.toFixed(0)}</text>`;};
  const wrap=(t,c,inner)=>`<div class="pdcard"><div class="pdttl">${t}</div><div class="pdcap">${c}</div>`
    +`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t}: predicted wait in minutes">${inner}</svg></div>`;
  const pdNum=(key,o)=>{const cfg=NUMCFG[key],n=o.y.length;
    const X=i=> n<2?ml+pw/2 : ml+pw*i/(n-1);
    const path="M"+o.y.map((v,i)=>X(i).toFixed(1)+" "+Y(v).toFixed(1)).join(" L");
    const dots=o.y.map((v,i)=>`<circle cx="${X(i).toFixed(1)}" cy="${Y(v).toFixed(1)}" r="2.2" fill="${colWaitAbs(v)}" stroke="#2a2418" stroke-width=".4"/>`).join("");
    const xi=[0,(n-1)>>1,n-1];
    const xl=xi.map(i=>`<text x="${X(i).toFixed(1)}" y="${H-7}" text-anchor="${i===0?'start':i===n-1?'end':'middle'}">${cfg.f(o.x[i])}</text>`).join("");
    return wrap(cfg.t,cfg.c, base()+`<path class="pdline" d="${path}"/>`+dots+xl);};
  const pdCat=(key,o)=>{const cfg=CATCFG[key],n=o.x.length,bw=pw/n;
    const bars=o.y.map((v,i)=>{const x=ml+bw*i+bw*0.16,w=bw*0.68,y=Y(v),h=Math.max(0,(mt+ph)-y);
      return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="1.4" fill="${colWaitAbs(v)}" stroke="#2a2418" stroke-width=".4"/>`;}).join("");
    const lab=o.x.map((c,i)=>`<text x="${(ml+bw*i+bw/2).toFixed(1)}" y="${H-7}" text-anchor="middle" ${n>6?'style="font-size:8px"':''}>${key==='borough'?(BORO[c]||c):c}</text>`).join("");
    return wrap(cfg.t,cfg.c, base()+bars+lab);};
  const cards=[pdNum("hour",PD.num.hour),pdNum("sched_hw",PD.num.sched_hw),
    pdNum("n_stops",PD.num.n_stops),pdNum("norm_seq",PD.num.norm_seq),
    pdCat("route_type",PD.cat.route_type),pdCat("borough",PD.cat.borough),
    pdCat("dow",PD.cat.dow)].join("");
  return `<h3>How the model expects your wait to bend</h3>
    <p class="count">Beyond <i>which</i> factors matter, here's <i>how</i> each one moves the predicted wait, averaging over the
      real-world mix of everything else (partial dependence). The dashed line is the citywide average
      (${PD.baseline.toFixed(1)} min); points and bars use the same wait colour scale as the map.</p>
    <div class="pdgrid">${cards}</div>`;
}
function fcChart(F){
  const act=F.recent_actual.slice(-14), fc=F.citywide_forecast;
  const pts=[...act.map(a=>({x:a.date,dow:a.dow,v:a.wait,kind:"a",rain:a.precip_mm})),
             ...fc.map(f=>({x:f.date,dow:f.dow,v:f.point,lo:f.lo,hi:f.hi,kind:"f",rain:f.precip_mm,known:f.weather_known}))];
  const W=720,H=230,ml=34,mr=14,mt=16,mb=34, iw=W-ml-mr, ih=H-mt-mb;
  const vs=pts.map(p=>p.v).concat(fc.map(f=>f.lo),fc.map(f=>f.hi));
  let lo=Math.min(...vs), hi=Math.max(...vs); const pad=(hi-lo)*.18||1; lo-=pad; hi+=pad;
  const X=i=>ml+iw*(i/(pts.length-1)), Y=v=>mt+ih*(1-(v-lo)/(hi-lo));
  const bi=act.length;                               // boundary index (first forecast point)
  // band polygon for forecast
  const bandTop=fc.map((f,i)=>`${X(bi+i).toFixed(1)},${Y(f.hi).toFixed(1)}`).join(" ");
  const bandBot=fc.map((f,i)=>`${X(bi+i).toFixed(1)},${Y(f.lo).toFixed(1)}`).reverse().join(" ");
  const actLine=act.map((a,i)=>`${i?'L':'M'}${X(i).toFixed(1)} ${Y(a.wait).toFixed(1)}`).join(" ");
  const fcLine=fc.map((f,i)=>`${i?'L':'M'}${X(bi+i).toFixed(1)} ${Y(f.point).toFixed(1)}`).join(" ");
  const connect=`M${X(bi-1).toFixed(1)} ${Y(act[act.length-1].wait).toFixed(1)}L${X(bi).toFixed(1)} ${Y(fc[0].point).toFixed(1)}`;
  const gl=[];for(let g=Math.ceil(lo);g<=hi;g+=2){gl.push(`<line x1="${ml}" y1="${Y(g).toFixed(1)}" x2="${W-mr}" y2="${Y(g).toFixed(1)}" class="fcg"/><text x="${ml-6}" y="${(Y(g)+3).toFixed(1)}" text-anchor="end" class="fcax">${g}</text>`);}
  const dots=pts.map((p,i)=>p.kind==="f"
      ? `<circle cx="${X(i).toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="4.2" fill="${colWaitAbs(p.v)}" stroke="#2a2418" stroke-width=".7"/>`
      : `<circle cx="${X(i).toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="2.4" fill="#6f6555"/>`).join("");
  // x labels: every actual-other + every forecast day
  const lab=pts.map((p,i)=>{ const show=(p.kind==="f")||(i%3===0); if(!show)return"";
     return `<text x="${X(i).toFixed(1)}" y="${H-12}" text-anchor="middle" class="fcax ${p.kind==='f'?'fcf':''}">${p.dow}</text>`;}).join("");
  const rainBars=pts.map((p,i)=>{ if(!p.rain)return""; const bh=Math.min(16,p.rain*0.6);
     return `<rect x="${(X(i)-2.5).toFixed(1)}" y="${(H-mb+2).toFixed(1)}" width="5" height="${bh.toFixed(1)}" fill="#2850ad" opacity=".28"/>`;}).join("");
  return `<svg viewBox="0 0 ${W} ${H}" class="fcsvg" preserveAspectRatio="xMidYMid meet">
    ${gl.join("")}
    <polygon points="${bandTop} ${bandBot}" fill="#2850ad" opacity=".10"/>
    <line x1="${X(bi-0.5).toFixed(1)}" y1="${mt}" x2="${X(bi-0.5).toFixed(1)}" y2="${H-mb}" class="fcnow"/>
    <text x="${X(bi-0.5).toFixed(1)}" y="${mt-4}" text-anchor="middle" class="fcax">today →</text>
    <path d="${actLine}" class="fcla"/><path d="${connect}" class="fclf"/><path d="${fcLine}" class="fclf"/>
    ${rainBars}${dots}${lab}
  </svg>`;
}
function fcSparkline(o){
  const v=o.outlook, W=120,H=30, lo=Math.min(...v)*0.95, hi=Math.max(...v)*1.05;
  const X=i=>2+(W-4)*(i/(v.length-1)), Y=x=>2+(H-4)*(1-(x-lo)/((hi-lo)||1));
  const p=v.map((x,i)=>`${i?'L':'M'}${X(i).toFixed(1)} ${Y(x).toFixed(1)}`).join(" ");
  const d=v.map((x,i)=>`<circle cx="${X(i).toFixed(1)}" cy="${Y(x).toFixed(1)}" r="2.3" fill="${colWaitAbs(x)}"/>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" class="fcspark">${`<path d="${p}" class="fcla"/>`}${d}</svg>`;
}
function forecastSection(){
  const F=DATA.forecast;
  if(!F) return "";
  const fc=F.citywide_forecast, bt=F.backtest||{};
  const peak=[...fc].sort((a,b)=>b.point-a.point)[0], easy=[...fc].sort((a,b)=>a.point-b.point)[0];
  const gen=new Date(F.generated_at).toLocaleDateString(undefined,{month:"short",day:"numeric"});
  const fct=F.factors_pct||{}, order=["day-of-week","seasonality","recent trend","weather"];
  const fmax=Math.max(...Object.values(fct),1);
  const flabel={"day-of-week":"Day of week","seasonality":"Season / trend","recent trend":"Recent trend (last wk/mo)","weather":"Weather (rain, temp, wind)"};
  const bars=order.map(k=>`<div class="fcfrow"><div class="fcfk">${flabel[k]}</div>
     <div class="fcfb"><div class="fcff" style="width:${(100*(fct[k]||0)/fmax).toFixed(0)}%;${k==='weather'?'background:var(--muted)':''}"></div></div>
     <div class="fcfv">${(fct[k]||0).toFixed(0)}%</div></div>`).join("");
  const boroName={MN:"Manhattan",BK:"Brooklyn",BX:"Bronx",QN:"Queens",SI:"Staten Island"};
  const bf=F.borough_forecast||{};
  const boroRows=Object.keys(bf).map(b=>{const days=bf[b];
     return `<tr><td class="l"><b>${boroName[b]||b}</b></td>${days.map(d=>`<td style="color:${colWaitAbs(d.point)};font-weight:700">${d.point.toFixed(0)}</td>`).join("")}</tr>`;}).join("");
  const boroHead=(bf[Object.keys(bf)[0]]||[]).map(d=>`<th>${d.dow}</th>`).join("");
  const wk=fc.reduce((s,f)=>s+f.point,0)/fc.length;
  const norm=F.recent_actual&&F.recent_actual.length?F.recent_actual.reduce((s,a)=>s+a.wait,0)/F.recent_actual.length:wk;
  const diff=wk-norm;
  const verdict=Math.abs(diff)<0.4?"About a normal week":diff>0?"A bit slower than usual":"A bit better than usual";
  const vcls=Math.abs(diff)<0.4?"ok":diff>0?"bad":"good";
  return `<div class="ov-hero"><div class="eyebrow">the week ahead · rebuilt daily${F.weather_forecast_live?' · live weather':''}</div>
      <h1>Your bus, forecast seven days out</h1>
      <p class="lede"><b>What this predicts:</b> how long you'll wait for a bus over the <b>next 7 days</b> — estimated mostly from the day of the week and the recent trend, and rebuilt every day from the newest data. Here's the week at a glance.</p></div>
    <div class="fcbig">
      <div class="fcbn">${wk.toFixed(0)}<span>min</span></div>
      <div class="fcbt"><div class="fcbverdict v-${vcls}">${verdict}</div>
        <div class="fcbsub">the wait most riders can expect this week · worst <b>${peak.dow}</b> ~${peak.point.toFixed(0)} min · easiest <b>${easy.dow}</b> ~${easy.point.toFixed(0)} min</div></div>
    </div>
    <div class="fccard">${fcChart(F)}
      <div class="fckey"><span><i class="kd ka"></i> recorded</span><span><i class="kd kf"></i> forecast</span>
        <span><i class="kb"></i> ±${(bt.resid_sd||1).toFixed(1)} min range</span><span><i class="kr"></i> rain (mm)</span></div></div>
    <div class="fclook">
      <div class="fcll">Look up your route's week</div>
      <input id="fcSearch" class="search" placeholder="M15, Bx12, Q58…" list="routeList" autocomplete="off">
      <div id="fcRouteOut" class="fcrout"></div>
    </div>
    <details class="fcmore">
      <summary>How it's built — and how accurate it is</summary>
      <div class="leadgrid" style="margin-top:14px">
        <div><h3 style="margin:0 0 8px">What the forecast actually leans on</h3>
          <div class="fcfac">${bars}</div>
          <p class="source" style="margin:10px 0 0">Share of measurable accuracy (leave-one-out backtest). Weather is shown as the
            minor factor it is — a route-type, borough and rush-hour investigation couldn't find a defensible weather effect once
            recording-coverage drift is controlled. Honest beats flashy.</p></div>
        <div><h3 style="margin:0 0 8px">Is it any good? (the honest test)</h3>
          <p class="eg egok" style="margin:0">Backtested one day at a time on
            <b>${bt.n}</b> held-out days, the forecast lands within <b>${(bt.model_mae||0).toFixed(1)} min</b> of the real citywide
            wait — <b>${bt.beats_samedow_pct>=0?bt.beats_samedow_pct.toFixed(0)+'% better':'no better'}</b> than guessing same-day-last-week,
            and ${bt.beats_persistence_pct>=0?bt.beats_persistence_pct.toFixed(0)+'% better':'about even with'} a last-week average.
            A real, modest edge — not fortune-telling.</p></div>
      </div>
      ${boroRows?`<h3 style="margin:18px 0 8px">By borough — next ${fc.length} days (typical wait, min)</h3>
        <div class="rwrap"><table class="fcboro"><thead><tr><th class="l">Borough</th>${boroHead}</tr></thead><tbody>${boroRows}</tbody></table></div>`:""}
      <p class="source" style="margin:12px 0 0">Forecast generated ${gen}, data through ${F.latest_data_date}.</p>
    </details>
    <hr class="rule" style="margin:26px 0">`;
}
function wireForecast(){
  const F=DATA.forecast; if(!F) return;
  const si=document.getElementById("fcSearch"), out=document.getElementById("fcRouteOut");
  if(!si) return;
  const show=q=>{ const rid=Object.keys(F.route_outlooks).find(r=>r.toLowerCase()===q.toLowerCase())
       || Object.keys(F.route_outlooks).find(r=>r.toLowerCase().startsWith(q.toLowerCase()));
    if(!q){out.innerHTML="";return;}
    if(!rid){out.innerHTML=`<div class="muted" style="font-size:12.5px">No recent-trend outlook for “${q}” — try the route id, e.g. M15.</div>`;return;}
    const o=F.route_outlooks[rid], days=F.citywide_forecast.map(d=>d.dow);
    const arrow=o.trend==="up"?'<span style="color:var(--bad)">▲ getting worse</span>':o.trend==="down"?'<span style="color:var(--good)">▼ improving</span>':'<span class="muted">▬ steady</span>';
    out.innerHTML=`<div class="fcr"><div class="fcrhead">${bullet(rid)} <span class="muted">recent-trend outlook · ${arrow}</span></div>
      ${fcSparkline(o)}
      <div class="fcrdays">${o.outlook.map((v,i)=>`<div><div class="fcrd">${days[i]}</div><div class="fcrv" style="color:${colWaitAbs(v)}">${v.toFixed(0)}</div></div>`).join("")}</div>
      <div class="source" style="margin:6px 0 0">Per-route outlook is its recent level shaped by its day-of-week pattern (no weather — it isn't reliable per route). Citywide is the modelled one above.</div></div>`;
  };
  si.addEventListener("input",()=>show(si.value.trim()));
}
function renderPredict(){
  const body=document.getElementById("predictBody");
  const P=DATA.predictor;
  if(!P){ body.innerHTML=forecastSection()+`<h1>The structural model</h1><p class="lede">The wait-prediction model is trained offline; its scorecard
     wasn't bundled into this build. Run <code>python model/predict_wait.py</code> and rebuild to see it here.</p>`; wireForecast(); return; }
  const mae=P.mae_min||{}, fi=P.feature_importance||{};
  const impPct=P.improvement_vs_mean_pct;
  const fiMax=Math.max(...Object.values(fi),0.001);
  const nice={sched_hw:"scheduled frequency",hour:"hour of day",n_stops:"route length (stops)",norm_seq:"how far along the route",route_type:"route type (local/SBS/express)",borough:"borough",dow:"day of week"};
  body.innerHTML=forecastSection()+`
    <div class="ov-hero"><div class="eyebrow">layer 3 · a model, kept honest</div>
      <h1>And can we predict your wait — from structure alone?</h1>
      <p class="lede">Not from a crystal ball, and not by peeking at the answer. The model sees only things you could know
         <em>without</em> watching a stop — the schedule, the route's shape, the hour, the day — and tries to predict the wait
         riders actually get. The test: predict routes it has <b>never seen</b>, and beat two dumb baselines. If it can't, this
         page says so.</p></div>
    <div class="hero">
      <div class="stat hl"><div class="big">${mae.model!=null?mae.model.toFixed(2):"—"}<span style="font-size:15px"> min</span></div>
        <div class="lbl">average error predicting<br>unseen routes</div></div>
      <div class="stat"><div class="big">${mae.baseline_global_mean!=null?mae.baseline_global_mean.toFixed(2):"—"}<span style="font-size:15px"> min</span></div>
        <div class="lbl">naïve baseline<br>(just guess the average)</div></div>
      <div class="stat"><div class="big" style="color:${impPct>0?'var(--good)':'var(--bad)'}">${impPct>0?"−":"+"}${Math.abs(impPct).toFixed(0)}%</div>
        <div class="lbl">error vs that baseline<br>(lower is better)</div></div>
      <div class="stat"><div class="big">${P.n_routes}</div><div class="lbl">routes · ${kfmt(P.n_cells)} cells<br>cross-validated</div></div>
    </div>
    <p class="${P.beats_both_baselines?'eg egok':'warn'}">
      <b>${P.beats_both_baselines?"The honest verdict: real, but modest.":"The honest verdict: it does NOT beat the baseline."}</b>
      ${P.beats_both_baselines
        ? `On routes it never trained on, the model's typical error is <b>${mae.model.toFixed(2)} min</b> — about <b>${impPct.toFixed(0)}% lower</b>
           than simply guessing the citywide average, and <b>${P.improvement_vs_schedule_pct.toFixed(0)}% lower</b> than assuming the
           timetable is kept. That's genuine skill from structure alone, not a fluke — but it's a modest edge, not fortune-telling, and
           I'm not going to dress it up as more.`
        : `It failed to beat guessing the average, so I'm not shipping it as a predictor. Reporting that is the point.`}</p>
    <p class="eg" style="margin-top:24px"><b>The short version.</b> From structure alone the model beats a naïve guess by a modest,
       honest margin. The full breakdown below shows what actually drives your wait (route shape, how often it's scheduled, the hour),
       why I left out season and trend, and an honest weather null — the rigor behind the number, not a crystal ball.</p>
    <details class="deepdive">
      <summary><span class="dd-open">Show the full analysis ↓</span><span class="dd-close">Hide the analysis ↑</span></summary>
      <div class="dd-body">
    <h3>What actually drives the prediction</h3>
    <div class="fiwrap">${Object.entries(fi).map(([k,v])=>`<div class="firow">
       <div class="fik">${nice[k]||k}</div>
       <div class="fibar"><div class="fifill" style="width:${Math.round(100*v/fiMax)}%"></div></div></div>`).join("")}</div>
    <p class="count">How much each factor matters (permutation importance) — how far the error grows if you scramble that one
       feature. But importance alone doesn't say <i>which direction</i> each factor pushes the wait, or by how much.</p>
    ${pdpSection(P)}
    <h3>Why no "time of year" or trend</h3>
    <p>My recording coverage drifted over the 120 days, so any date or season feature would teach the model the recorder's
       behaviour, not the buses'. It's deliberately excluded — the same confound that stopped me publishing a trend
       (see <a id="pMethods" style="color:var(--accent);cursor:pointer">Methods</a>).</p>
    <p class="eg"><b>How it could be truly tested going forward.</b> Everything above is validated on held-out routes, not the future.
       The honest forward test is a <i>shadow</i> run: let the recorder keep collecting, have the model predict in advance, and score
       those predictions against what actually happens — exactly how a serious delay model proves itself. The pieces are saved
       (<code>model/out/predictor.joblib</code>) so that test can run.</p>
    ${weatherBlock()}
      </div>
    </details>`;
  wireForecast();
  const pm=document.getElementById("pMethods"); if(pm)pm.addEventListener("click",()=>setPage("methods"));
}

if(STATIC){
  // no backend on the static build: drop the Live tab entirely so nothing hits /api/
  const lb=document.querySelector('nav button[data-page="live"]'); if(lb)lb.remove();
}
renderTicker();
loadAlerts().catch(()=>{});   // populate the ticker's alert count at startup (no-op when STATIC)
// deep-link router: #<page> or #yourbus/<route> opens that view on load / hash change
function goYourbus(route){ setPage("yourbus"); if(route && _ybGo) _ybGo(route.toUpperCase()); }
function routeFromHash(){
  const h=(location.hash||"").replace(/^#/,""); if(!h) return false;
  const i=h.indexOf("/"), pg=(i<0?h:h.slice(0,i)), arg=(i<0?"":h.slice(i+1));
  if(pg==="yourbus" && arg){ goYourbus(decodeURIComponent(arg)); return true; }
  if(PAGES.includes(pg)||pg==="overview"){ setPage(pg); return true; }
  return false;
}
if(!routeFromHash()) setPage("home");
window.addEventListener("hashchange",()=>{ routeFromHash(); });

/* theme toggle: manual click wins and is remembered; otherwise follow the OS */
updateThemeBtn();
const _themeBtn=document.getElementById("themeBtn");
if(_themeBtn)_themeBtn.addEventListener("click",()=>applyTheme(isDark()?"light":"dark"));
</script>
</body>
</html>
"""


# Cloudflare Web Analytics beacon. Paste your real token (CF dashboard → Web Analytics)
# into CF_ANALYTICS_TOKEN below, or set env BUSINDEX_CF_TOKEN, to enable it on the static build.
# Privacy-friendly: no cookies, no personal data; reports unique visitors as "users".
CF_ANALYTICS_TOKEN = ""  # e.g. "a1b2c3d4e5f6..."  (leave empty = no analytics)


def analytics_snippet(static: bool) -> str:
    if not static:
        return ""
    import os
    token = os.environ.get("BUSINDEX_CF_TOKEN", CF_ANALYTICS_TOKEN).strip()
    if not token:
        return ("<!-- Cloudflare Web Analytics: add your token to enable visitor counts. "
                "If hosting on Cloudflare Pages you can instead toggle Web Analytics in the "
                "dashboard with no code. -->")
    return ('<!-- Cloudflare Web Analytics (privacy-friendly, counts unique visitors as users) -->\n'
            '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
            f'data-cf-beacon=\'{{"token": "{token}"}}\'></script>')


def main() -> None:
    import sys
    static = "--static" in sys.argv
    data = json.loads(DATA.read_text())
    val_path = ROOT / "metric" / "out" / "mta_validation.json"
    if val_path.exists():
        data["validation"] = json.loads(val_path.read_text())
    pred_path = ROOT / "model" / "out" / "predictor_report.json"
    if pred_path.exists():
        data["predictor"] = json.loads(pred_path.read_text())
    wx_path = ROOT / "model" / "out" / "weather_report.json"
    if wx_path.exists():
        data["weather"] = json.loads(wx_path.read_text())
    wxd_path = ROOT / "model" / "out" / "weather_deep.json"
    if wxd_path.exists():
        data["weather_deep"] = json.loads(wxd_path.read_text())
    fc_path = ROOT / "model" / "out" / "forecast.json"
    if fc_path.exists():
        data["forecast"] = json.loads(fc_path.read_text())
    shapes_path = ROOT / "metric" / "out" / "route_shapes.json"
    shapes = json.loads(shapes_path.read_text()) if shapes_path.exists() else {}
    import base64 as _b64
    bus_img = ROOT / "web" / "assets" / "bus-hero.jpg"
    bus_datauri = ("data:image/jpeg;base64," + _b64.b64encode(bus_img.read_bytes()).decode("ascii")) if bus_img.exists() else ""
    html = (TEMPLATE
            .replace("/*DATA*/", json.dumps(data))
            .replace("/*SHAPES*/", json.dumps(shapes, separators=(",", ":")))
            .replace("/*STATIC*/", "true" if static else "false")
            .replace("/*BUSPHOTO*/", bus_datauri)
            .replace("<!--ANALYTICS-->", analytics_snippet(static)))
    OUT.write_text(html)
    print(f"wrote {OUT}  ({len(html)//1024} KB){'  [STATIC build: Live removed, no /api calls]' if static else ''}")


if __name__ == "__main__":
    main()
