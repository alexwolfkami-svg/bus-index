# Measuring the Bus

### How 249 million recorded bus positions became a rider-facing measure of how long New York's buses really make you wait — and how I checked it against the MTA's own numbers.

*An independent project · capture running since August 2026 · working draft · not affiliated with the MTA · inspired by subway.fyi*

---

## 1 · Premise: data that cannot be collected later

The MTA broadcasts where every bus is, in real time, and keeps almost none of it. The feed is
a present tense with no past: whatever isn't recorded in the moment is gone, and with it any
chance of ever asking how the system *behaved* rather than how it was *scheduled* to behave.

So this project started the way the subway archives that inspired it did — not with a question
but with a decision: record continuously, and let the questions arrive afterward. One principle
was fixed at the start and has held. **The recording is the source of truth.** Every
position report is saved as it arrives, before I calculate anything, so any table I derive later
can be thrown away and rebuilt.

I'll name the honest asymmetry up front, because it shapes everything downstream: this is a
single-person, single-machine capture, not a redundant production pipeline. That has a cost,
and §6 is about measuring it rather than hiding it.

## 2 · The dataset

A recorder reads the MTA Bus Time GTFS-Realtime feed of vehicle positions every 30 seconds,
whenever my laptop is awake, across both operating agencies (NYCT and MTA Bus), and saves it as
columnar Parquet. Until December 21, 2026 it also kept the raw trip-update and alert feeds, which
nothing on the site uses.

As of this draft the archive holds **249,047,088 position reports over 128 days**
(11 August – 21 December 2026) from **6,071 distinct buses.** Of those, 71 days are complete enough
to measure, starting October 8, when the timetable I have on disk begins. The site scores **345
routes** and maps **12,609 stops**; shuttles and school trips are left out because they have no
public timetable.
From the pings I reconstruct, for each route · direction · stop, the moments successive buses
actually served the stop, and the gaps between them — the **observed headways** that every
number on the site is built from.

The schedule side comes from the MTA's static GTFS: real stop names and coordinates, and the
timetable that was in force on each exact date, so "late" can mean
late *against what was promised*, not merely infrequent.

## 3 · Instruments before models

A 249-million-row archive is not understandable by anyone, its owner included. Following the
instrument-first discipline of the subway project that inspired this one, every derived quantity
gets a page a rider can check against their own experience, so each definition is exposed to
falsification-by-commuter before it is trusted:

- **Map** — every stop, coloured by the typical wait a rider faces there. The quantity the
  whole project exists to show, laid over the city.
- **Routes and Your Bus** — all 345 routes ranked, with the scheduled-versus-actual gap, a
  time-of-day profile, and the sample size behind each number.
- **Home** — the finding in plain language, for someone who will spend one minute.
- **Prediction** — the next seven days for each route (§7).
- **Live** — buses moving on the map in real time; the zero-derivation baseline. If this
  disagrees with the bus in front of you, the capture is wrong and nothing else matters.
- **Methods** — this, in the app: the formula, a worked example, and the validation below.

This is deliberately a smaller instrument set than subway.fyi's — there is no reachability
engine here. The scope is one question, measured well.

## 4 · The metric: excess wait, then typical wait

A rider who arrives without consulting a timetable waits, on average, not half the headway but

> **E[wait] = (H / 2) · (1 + CV²)**

where *H* is the mean headway and *CV* its coefficient of variation (Welding's renewal-process
result). The `(1 + CV²)` term is the whole point: bunching — buses arriving in clumps with long
gaps between — inflates the real wait well beyond half the nominal frequency, and this prices it
in rather than idealising it away.

I compute that wait for the *observed* service and for the *scheduled* service and subtract, to
get **excess wait** — the extra minutes beyond what the schedule promised. Crucially, both are
computed **within each time-of-day period** (AM peak, midday, PM peak, evening, night) and then
combined, weighted by how many buses are scheduled in each. Without that split, a
route that runs every 4 minutes at rush and every 25 at night shows a huge all-day CV that is
timetable structure, not irregularity. The per-period computation is what separates *unreliable*
from merely *infrequent* — the failure mode of every naïve "awfulness" score, including an
earlier version of my own.

## 5 · The check that matters: does it agree with the MTA?

A number I calculated alone is worth only as much as its agreement with an independent source.
The MTA publishes its own per-route reliability figure — *additional bus stop time*, the extra
time riders wait beyond schedule, customer-weighted — in its Bus Customer Journey-Focused
Metrics on data.ny.gov. I pulled it and compared it, route by route, against my own estimate
across the **341 routes** present in both.

They agree strongly: **Spearman +0.67, Pearson +0.71.**

That invites the obvious objection, which I think is the most important sentence on the page:
*typical wait is partly just how often a route is scheduled, and schedules are free from GTFS —
so maybe this only rediscovers the timetable.* I tested it directly, re-running the comparison
while **controlling for each route's scheduled wait** (a partial correlation). The agreement
drops but holds: **+0.43 (Pearson), +0.53 (Spearman).** For comparison, the schedule alone correlates
+0.64 with the MTA — so the GPS record adds real information about service *beyond* the timetable.
That residual agreement, not the headline +0.67, is the actual evidence that the measurement
reflects the street. On *extra* wait alone, which is the harder test, the agreement is weaker:
**Spearman +0.32, Pearson +0.22.**

**What the validation honestly is.** The MTA's published figures cover 2017–2019 — the most
recent release available — while my pings are from 2026. This is a cross-*year* check, not
same-year, and it is informative only because a route's *relative* reliability (which lines run
worst, which run best) is broadly stable from year to year. What I am testing is whether my
*ranking* of routes agrees with the MTA's. No same-year benchmark has been published to check
against, and I don't claim one.

## 6 · What I got wrong, on the record

Three mistakes did more to shape the project than any result that worked the first time.

**The first metric didn't validate.** My initial reliability number added an explicit bunching
penalty on top of excess wait. When I ran the comparison in §5, that version *disagreed* with the
MTA (rank correlation −0.20). Rather than defend a metric only I could justify, I made the
externally-checked **typical wait** the headline and dropped the bunching penalty.

**The headline was too high.** Until December 2026 I said real waits were about 13 minutes, roughly
double the timetable. That was wrong, for two reasons. I had stacked every version of the weekday
timetable on top of each other, which made buses look scheduled far more often than they are, and I
had counted some of my recorder's own naps as missing buses. Now each day is compared with the
timetable in force on that date, over the same hours, and only recording stretches of two hours or
more with nothing missing are used. The corrected numbers are about 11 minutes against 8, and the
extra-wait ranking now agrees with the MTA's instead of contradicting it.

**The trend I wanted to report is an artifact.** I tried to rank routes by how much their wait
changed over the first 120 days — the one question no MTA snapshot can answer. The result was absurd:
*every* route "improved," none got worse. The cause was in my own pipeline, not the streets. My
recording coverage nearly doubled across the window (early days averaged ~1.3M pings, late days
~2.4M — the recording machine slept less as time went on). Because a *missed* bus merges two
headways into one long gap, better coverage late in the window systematically *shortens* measured
waits. The "trend" was the recorder improving, not the buses. So I report a stable average and
**explicitly decline to publish a time trend** until coverage can be corrected for. The dead-end
script stays in the repository, labelled as what it is.

## 7 · Known limitations

- **Coverage is partial and uneven.** The recorder runs on one machine that sleeps. The 71 usable
  days average about 11 hours each and, as §6 shows, coverage varies enough over months to forbid
  trend claims.
- **Pings are buses, not riders.** A position report is a vehicle at a place, not a person
  boarding. Ridership-weighting (the step that would turn "wait" into "wait actually suffered")
  is not yet applied.
- **Thin samples are left out, not smoothed.** A stop needs at least 60 recorded gaps to appear on
  the map, and a route needs 300 to be scored.
- **The validation is cross-year** (§5), and a correlation with the MTA is agreement, not the
  MTA's exact metric.
- **The prediction is simple, and there are no causal claims.** The seven-day outlook is each date's
  own timetable plus the extra wait learned from past days. Tested on days it hadn't seen, it misses
  by about 1.4 minutes on average, against 2.7 for the timetable alone. It can't see a crash, a
  detour or a parade coming.
- **One city, one network, one capture.** Portability is a hypothesis, not a result.

## 8 · Reproducibility and provenance

The recorded positions and the MTA's timetables are enough to rebuild every derived table. The
metric (`metric/headways.py`, then `metric/compute_index.py`), the MTA validation (`metric/validate_mta.py`, which re-pulls
data.ny.gov and recomputes every correlation in §5, the partial correlation included), and the
site build are all in one version-controlled repository; the dead-end trend analysis is kept
too, as a documented negative result. The recorded data and the API key are excluded
from version control and are never needed to *serve* the site — only to recompute it. Every
number in this document corresponds to a page where it can be seen being computed.

---

*Measured from the MTA Bus Time GTFS-Realtime feed (NYCT + MTA Bus), August 2026–present, and
the MTA's published Bus Customer Journey-Focused Metrics on data.ny.gov. Inspired by subway.fyi;
an independent bus counterpart, built from scratch. Comments welcome.*
