# Bus Index — how long do New York's buses *really* make you wait?

*An independent passion project. Not affiliated with the MTA.*

---

I spent four months recording every bus in New York City. Every 30 seconds, whenever
my laptop was awake, I pulled the position of every bus on every route from the MTA's live feed and saved
it. By the end I had **249 million GPS readings** over **128 days** — and I used them to
measure something the MTA doesn't publish in a way riders can see: **how long you actually
wait at the stop.**

The headline: on a weekday, the typical wait is about **11 minutes**. The timetable works out to
about **8**. That gap, not the schedule, is what riders actually feel.

## Why I built it

The subway has subway.fyi, and I wanted something like it for buses. The MTA measures its own performance from its own feeds and
reports its own numbers. I wanted to see whether someone on the outside — with no access to
MTA systems — could measure the same thing independently, from scratch, and hold it up next
to the official figures.

## How it works

For every route, direction, and stop, I found when consecutive buses actually served the
stop and measured the gap between them — the *headway*. A rider who shows up without checking
a schedule waits, on average, `(mean headway ÷ 2) × (1 + CV²)`, where CV captures how bunched
and irregular the buses are. Comparing that real wait to the scheduled wait gives the extra
time riders lose. Both sides use the same dates and the same hours, and everything is computed
per time-of-day period, so a route isn't judged "bad" just for being infrequent.

The whole measurement is reproducible — two committed scripts re-derive it from the recorded
data, and a third one re-runs the validation below.

## The finding that matters most: it checks out against the MTA

A number I calculated is only worth trusting if it agrees with an independent source. So I
pulled the MTA's **own published per-route wait data** (its Bus Customer Journey-Focused
Metrics, from data.ny.gov) and compared it, route by route, against mine across **341 routes**.

- They agree strongly: **+0.67** rank correlation.
- The agreement **survives the obvious objection.** "Typical wait is partly just how often a
  bus is scheduled, and schedules are free — so maybe you've only rediscovered the timetable."
  I tested that directly, re-running the comparison while controlling for each route's
  scheduled wait. The agreement drops but holds: **+0.43**. The GPS data carries real
  information about service *beyond* what the schedule already tells you.
- On extra wait alone, a harder test, the agreement is weaker: **+0.32**.

**An honest caveat.** The MTA's published figures cover 2017–2019 (the most recent it has
released), while my data is from 2026 — so this is a cross-*year* check, not same-year. It's
meaningful because which routes run worst stays broadly stable from year to year; what I'm
really testing is whether my *ranking* of routes agrees with the MTA's. No same-year benchmark
has been published to check against.

## What I got wrong, and fixed

My first "reliability" metric added a penalty for bunching. When I ran the MTA validation, that
version **didn't hold up** (rank correlation −0.20), so I dropped it and made typical wait the
headline.

The bigger mistake was underneath. Until December 2026 I said real waits were about double the
timetable, and that was wrong. I had stacked several versions of the timetable on top of each
other, which made buses look scheduled far more often than they are, and I had counted some of my
recorder's own gaps as missing buses. The corrected gap is 11 minutes against 8, and my extra-wait
ranking now agrees with the MTA's instead of contradicting it.

## Limits I won't hide

- Pings are bus positions, not individual riders boarding.
- Coverage isn't perfect (my recorder sleeps when my computer does). I only use stretches of two
  hours or more with nothing missing: 71 of the 128 days, about 11 hours a day. Stops with too few
  buses recorded are left out.
- A correlation with the MTA is not the MTA's exact metric; it's independent agreement.
- 128 days is one autumn, not a full year — and I deliberately **don't** report a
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

**By the numbers** (December 21, 2026): 249,047,088 pings · 128 days recorded, 71 used · 345 routes ·
12,609 stops · 6,071 buses · checked against the MTA at +0.67 (+0.43 controlling for the timetable),
341 routes · typical weekday wait ~11 min, against ~8 on the timetable.
