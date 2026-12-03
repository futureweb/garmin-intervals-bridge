# Virtual rides: the route into the Garmin recording

On the trainer the Garmin device and Zwift, MyWhoosh, Rouvy, RideCave … often record the same
session. The Garmin recording holds what your own sensors measured – the power meter, heart rate,
developer fields (pedaling dynamics, Connect IQ data fields), Performance Condition, Stamina; the
virtual one holds the ride through the virtual world – position, distance, speed, elevation.

With `BRIDGE_VIRTUAL_MERGE=true` (off by default) the bridge writes those four from the virtual ride
into the Garmin activity in Intervals:

| Written into the Garmin activity | Stays as the Garmin device recorded it |
| --- | --- |
| distance (from 0 at the Garmin recording's start), speed, elevation, position (the map) | power, heart rate, cadence, developer fields, Garmin's own streams and fields, laps, the activity type, name and notes |

Intervals then recalculates distance, elevation gain and speed. The Garmin file itself is never
changed – nothing is merged into a new file – so Intervals' *Reprocess file* undoes it.

## When it happens

- **Which rides:** a ride recorded on a Garmin device **without a GPS track of its own**, and
  exactly **one** ride from another device **with a route** that covers at least 80 % of it.
  Outdoor rides are never touched; two virtual rides beside one Garmin ride are left alone (by
  hand: `--with`).
- **Where the virtual ride comes from:** directly from the platform (Zwift, MyWhoosh, Rouvy and
  RideCave can upload to Intervals themselves) or through Garmin Connect – then the bridge reads
  its original from Garmin, as it keeps every original anyway. Not through Strava: Intervals does
  not hand out what came in through Strava.
- **Lined up on the data, not the clocks:** a head unit kept indoors for weeks drifts by seconds.
  The bridge compares the two recordings' power, else cadence, else heart rate, over ±2 minutes and
  writes only when one offset fits clearly. A pair that does not line up is logged once and left
  alone; `merge-virtual <id> --offset <seconds>` does it by hand.
- **When:** within minutes, as soon as both rides are in Intervals – whichever arrives second
  completes the pair – and in every full run. In upload mode after the run that uploaded the
  Garmin ride, and in every full run.
- **Reprocess file:** Intervals then rebuilds the streams from the Garmin file, the route is gone,
  and the next run writes it again – from the bridge's own copy of the virtual ride
  (`data/vmerge/`), so this works even after the virtual ride was deleted. To keep it undone:
  *Reprocess file*, then `merge-virtual <id> --forget`.

## Two options

- **`BRIDGE_VIRTUAL_MERGE_TRAINER_POWER=true`** – the virtual ride's power too, as the stream
  *Trainer power* (`TrainerPower`), next to your power meter's: the trainer against the power
  meter, ride by ride. The bridge creates that private stream field once.
- **`BRIDGE_VIRTUAL_MERGE_DELETE=true`** – delete the virtual ride once its route is in. Without
  it the session stays twice in Intervals, and Intervals counts its load twice. Deleted only when
  Intervals lists the route on the Garmin activity, never a ride with comments, and a planned
  workout the virtual ride was paired with is paired with the Garmin activity first. Its name,
  notes and RPE are not carried over. A delete that fails is tried again on the next run.
  Deleting applies to merges from the moment it is switched on – ticking the box never deletes
  what was merged before. Those virtual rides the *Settings* page lists, with a button that
  deletes them (the same checks); or `merge-virtual <id> --delete --apply`, and for a range
  `merge-virtual --from <date> --delete` (dry run first).

On the web page: *Settings*, the three boxes under *Virtual rides*. In the setup the bridge asks
once you have virtual rides in the last 90 days.

## By hand

```
garmin-intervals-bridge merge-virtual <id or link of the Garmin activity>            # dry run: pair, offset, what would be written
garmin-intervals-bridge merge-virtual <id> --apply
garmin-intervals-bridge merge-virtual <id> --with <virtual ride> --offset 4 --apply  # no search, no alignment
garmin-intervals-bridge merge-virtual --from 2026-10-01 --apply                       # every pair since then
garmin-intervals-bridge merge-virtual <id> --forget                                   # leave it alone from now on
garmin-intervals-bridge merge-virtual --from 2026-10-01 --delete                      # the virtual rides of earlier merges: dry run
```

The activity: its Intervals id or link, or its Garmin Connect link (the one in the activity's summary in
Intervals). `--trainer-power` and `--delete` add the options for that run; `--delete` given here also deletes
the virtual ride of an activity merged while deleting was off. Works without `BRIDGE_VIRTUAL_MERGE`,
next to a running bridge, and needs no Garmin sign-in.

## What it costs

One request for the activity list per pass; a ride without a virtual partner costs nothing more.
For a pair: the two rides' streams, one write.
