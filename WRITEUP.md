# Bus Index — how long do New York's buses *really* make you wait?

*An independent passion project. Not affiliated with the MTA.*

---

I spent four months recording every bus in New York City. Every 30 seconds, around the
clock, I pulled the position of every bus on every route from the MTA's live feed and saved
it. By the end I had **226 million GPS readings** over **120 days** — and I used them to
measure something the MTA doesn't publish in a way riders can see: **how long you actually
wait at the stop.**

The headline: the typical New Yorker waits about **13 minutes** for a bus — **roughly double**
what the timetable implies. That gap, not the schedule, is what riders actually feel.

## Why I built it

There's no public, rider-facing scoreboard for bus reliability. The subway has one
(subway.fyi); buses don't. The MTA measures its own performance from its own feeds and
reports its own numbers. I wanted to see whether someone on the outside — with no access to
MTA systems — could measure the same thing independently, from scratch, and hold it up next
to the official figures.

## How it works

For every route, direction, and stop, I found when consecutive buses actually served the
stop and measured the gap between them — the *headway*. A rider who shows up without checking
a schedule waits, on average, `(mean headway ÷ 2) × (1 + CV²)`, where CV captures how bunched
and irregular the buses are. Comparing that real wait to the scheduled wait gives the extra
time riders lose. Everything is computed per time-of-day period and volume-weighted, so a
route isn't judged "bad" just for being infrequent.

The whole measurement is reproducible — a single committed script re-derives it from the raw
data, and a second one re-runs the validation below.

## The finding that matters most: it checks out against the MTA

A number I calculated is only worth trusting if it agrees with an independent source. So I
pulled the MTA's **own published per-route wait data** (its Bus Customer Journey-Focused
Metrics, from data.ny.gov) and compared it, route by route, against mine across **341 routes**.

- They agree strongly: **+0.67** rank correlation.
- The agreement **survives the obvious objection.** "Typical wait is partly just how often a
  bus is scheduled, and schedules are free — so maybe you've only rediscovered the timetable."
  I tested that directly, re-running the comparison while controlling for each route's
  scheduled frequency. The agreement barely moves: **+0.50**. The GPS data carries real
  information about service *beyond* what the schedule already tells you.

**An honest caveat.** The MTA's published figures cover 2017–2019 (the most recent it has
released), while my data is from 2026 — so this is a cross-*year* check, not same-year. It's
meaningful because which routes run worst stays broadly stable from year to year; what I'm
really testing is whether my *ranking* of routes agrees with the MTA's. No same-year benchmark
has been published to check against.

## What I got wrong, and fixed

My first "reliability" metric added a penalty for bunching. When I ran the MTA validation, that
version **didn't hold up** — it ranked frequent-but-bunchy local routes as worst, while the
MTA's customer-weighted measure emphasized long-headway commuter routes (they disagreed, rank
correlation −0.20). Rather than bury that, I made the **validated** typical-wait figure the
headline and demoted the bunching metric to a clearly-labeled secondary "reliability" lens.
Finding the flaw myself, through an external check, is the part I'm most proud of.

## Limits I won't hide

- Pings are bus positions, not individual riders boarding.
- Coverage isn't perfect (my recorder sleeps when my computer does — ~42% of each day), and
  some low-traffic stops have thin samples, which I flag rather than smooth over.
- A correlation with the MTA is not the MTA's exact metric; it's independent agreement.
- 120 days is one autumn, not a full year — and I deliberately **don't** report a
  day-to-day trend over those months. I tried, and found my own recording coverage
  roughly doubled across the window, which fakes a universal "improvement"; measuring a
  real trend would need to correct for that first, so I report a stable average instead
  of a number I can't stand behind.

## Why it matters

It's a small, independent accountability layer: a rider — or a reporter, or a city council
staffer — can look up a route and see how long the wait really runs, measured outside the
agency and checked against the agency's own numbers. The method isn't specific to New York;
any city with a live bus feed could get the same treatment.

---

**By the numbers:** 226,041,567 pings · 120 days · 367 routes · 13,238 stops · 6,056 buses ·
validated vs the MTA at +0.67 (+0.50 controlling for frequency), 341 routes · typical wait
~13 min, about double the timetable.
