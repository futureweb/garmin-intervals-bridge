# Virtual rides: the route into the Garmin recording

On the trainer the Garmin device and Zwift, MyWhoosh, Rouvy, RideCave … often record the same
session. The Garmin recording holds what your own sensors measured – the power meter, heart rate,
developer fields (pedaling dynamics, Connect IQ data fields), Performance Condition, Stamina; the
virtual one holds the ride through the virtual world – position, distance, speed, elevation.

With `BRIDGE_VIRTUAL_MERGE=true` (off by default) the bridge writes those four from the virtual ride
into the Garmin activity in Intervals:

| Written into the Garmin activity | Stays as the Garmin device recorded it |
| --- | --- |
| distance (from 0 at the Garmin recording's start), speed, elevation, position (the map) | power, heart rate, cadence, developer fields, Garmin's own streams and fields, the activity type and notes; laps and name unless you ask for the virtual ride's (below) |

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
  Garmin ride, and in every full run; a virtual ride that reached Intervals first does not count
  as a copy of the Garmin ride there, so the Garmin ride still goes in.
- **Reprocess file:** Intervals then rebuilds the streams from the Garmin file, the route is gone,
  and the next run writes it again – from the bridge's own copy of the virtual ride
  (`data/vmerge/`), so this works even after the virtual ride was deleted. To keep it undone:
  *Reprocess file*, then `merge-virtual <id> --forget`.

## Options

- **`BRIDGE_VIRTUAL_MERGE_TRAINER_POWER=true`** – the virtual ride's power too, as *Power2*
  (`secondary_power`), Intervals' second power stream – the same one a head unit recording two power
  meters fills: the trainer against your power meter, ride by ride, in the chart list as *Power2*. Your
  power meter stays the main power; Intervals' *Power Field* choice only lists the fields of the Garmin
  file, so Power2 cannot become the main power there. A Garmin ride with a Power2 of its own keeps it,
  and trainer power goes into the private custom stream *Trainer power* (`TrainerPower`) instead. Rides
  merged before the box was ticked get it only when you ask: *Settings* lists them with a button, or
  `merge-virtual … --trainer-power` (one activity, or `--from`/`--to`). The power comes from the copy
  of each virtual ride the bridge keeps – also of the ones deleted since; the route is not touched.
  The same button moves trainer power that the betas 0.13.0b2–b4 wrote into the custom stream
  *Trainer power* over to Power2 (one request per ride: Power2 written and the custom stream emptied,
  both or neither). The custom stream field itself stays in your Intervals account until you delete it.
- **`BRIDGE_VIRTUAL_MERGE_NAME=true`** – the Garmin activity takes the virtual ride's name instead of
  Garmin's ("Indoor Cycling"). With the first merge; a name you give it later stays.
- **`BRIDGE_VIRTUAL_MERGE_LAPS=true`** – the virtual ride's laps as the Garmin activity's intervals: a
  workout player marks every step with a lap. Shifted by the same clock offset as the route; a lap
  counts as work unless the player marked it as rest, warm-up or cool-down, or – with an FTP in
  Intervals – your power meter's average in it stays below your zone 3. Never over intervals you
  edited; from a ride that came through Garmin the bridge reads the laps from the original it keeps,
  else from the file Intervals keeps (one request).
- **`BRIDGE_VIRTUAL_MERGE_DELETE=true`** – delete the virtual ride once its route is in. Without
  it the session stays twice in Intervals, and Intervals counts its load twice. Deleted only when
  Intervals lists the route on the Garmin activity, never a ride with comments, and a planned
  workout the virtual ride was paired with is paired with the Garmin activity first. Its notes
  and RPE are not carried over, its name only with `BRIDGE_VIRTUAL_MERGE_NAME`. A delete that fails is tried again on the next run.
  Deleting applies to merges from the moment it is switched on – ticking the box never deletes
  what was merged before. Those virtual rides the *Settings* page lists, with a button that
  deletes them (the same checks); or `merge-virtual <id> --delete --apply`, and for a range
  `merge-virtual --from <date> --delete` (dry run first).

- **`BRIDGE_VIRTUAL_MERGE_GARMIN=true`** – the merged values on the Garmin Connect activity too
  ([below](#on-garmin-connect-too)).

On the web page: *Settings*, the boxes under *Virtual rides*. In the setup the bridge asks once you
have virtual rides in the last 90 days.

## On Garmin Connect too

The merge changes the activity in Intervals. Garmin Connect still shows what the head unit made of
the trainer – on a smart trainer often a distance and speed far off (the trainer's own speed model,
not the virtual world's), no elevation, no map. With `BRIDGE_VIRTUAL_MERGE_GARMIN=true` the bridge
corrects that activity on Garmin Connect as well, the way Garmin Connect's own *Edit* does:

| Corrected on Garmin Connect | Stays as the device recorded it |
| --- | --- |
| distance (Garmin then recalculates the average speed), maximum speed, elevation gain and loss, maximum and minimum elevation | the file, load, Training Effect, heart rate, power, cadence, calories, stamina, the start time, laps |

- **The one write on Garmin Connect.** Otherwise the bridge only reads there. Never a file, never a
  delete, never an upload – a map on Garmin Connect would need the activity deleted and uploaded
  again, and Garmin's load history, badges and partner syncs would not follow it.
- **Only a ride nobody edited.** Garmin marks an activity once it was edited; one you (or another
  tool) edited on Garmin Connect is left alone. And only the same ride: the Garmin activity must start
  within two minutes of the one in Intervals and last as long. Garmin refuses a negative minimum
  elevation (a virtual world below sea level): that value is left out, and an elevation that would
  end up below a minimum (or above a maximum) Garmin keeps from its own sensor is left out too.
- **The name.** Garmin passes every edit on to Intervals, and Intervals then takes Garmin's name. So
  where the two names differ, Garmin's takes the one in Intervals – the virtual ride's
  (`BRIDGE_VIRTUAL_MERGE_NAME`) or one you gave it there – and the edit renames nothing.
- **When:** once Intervals has recalculated the merged ride. The run that merged it waits for that, up
  to a minute; if it takes longer, the log says so and the next full run does it (or your next `sync`).
  The scheduled runs correct rides of the last 14 days; older ones by hand (below). Each ride once; a write that failed is tried in three runs, and one that broke off is
  finished from where it stopped, with Garmin's values from before kept.
- **Checked:** read back after the write. What Garmin showed before is kept; `merge-virtual <id>
  --garmin-undo --apply` puts it back – except a value Garmin had none of before (elevation, say),
  and Garmin's mark that the activity was edited stays.
- **Needs the Garmin sign-in** (direct, or hybrid): Garmin's Personal API only reads. With the key
  alone the bridge says so once in the log and writes nothing.
- *Reprocess file* in Intervals undoes the merge in Intervals only, not the correction on Garmin
  Connect.

Why not by hand: Garmin Connect's web page cuts the start time to the minute when you save a new
distance there, and rounds a few values; the bridge changes only the values above.

## Garmin rides deleted in favour of the virtual ride

Kept only the virtual ride so far and deleted the Garmin one in Intervals? With the merge switched
on, *Actions → The past → Indoor Garmin rides next to a virtual ride* brings them back for a date
range: each indoor Garmin ride that a virtual ride in Intervals covers, and that Intervals does not
have, goes in as your own upload (from the original the bridge keeps, else downloaded from Garmin),
and the virtual ride's route is merged into it – with the options ticked above. Nothing else is
uploaded. On the command line:

```
garmin-intervals-bridge backfill --scope activities --virtual-rides --from 2026-01-01           # dry run
garmin-intervals-bridge backfill --scope activities --virtual-rides --from 2026-01-01 --apply
```

## By hand

```
garmin-intervals-bridge merge-virtual <id or link of the Garmin activity>            # dry run: pair, offset, what would be written
garmin-intervals-bridge merge-virtual <id> --apply
garmin-intervals-bridge merge-virtual <id> --with <virtual ride> --offset 4 --apply  # no search, no alignment
garmin-intervals-bridge merge-virtual --from 2026-10-01 --apply                       # every pair since then
garmin-intervals-bridge merge-virtual <id> --forget                                   # leave it alone from now on
garmin-intervals-bridge merge-virtual --from 2026-10-01 --delete                      # the virtual rides of earlier merges: dry run
garmin-intervals-bridge merge-virtual <id> --garmin                                   # the correction on Garmin Connect: dry run
                                                                                      # (by hand also once more for one left alone)
garmin-intervals-bridge merge-virtual --from 2026-10-01 --garmin --apply              # ... for earlier merges, older ones too
garmin-intervals-bridge merge-virtual <id> --garmin-undo --apply                      # Garmin's values from before, back
```

The activity: its Intervals id or link, or its Garmin Connect link (the one in the activity's summary in
Intervals). `--trainer-power`, `--name`, `--laps` and `--delete` add the options for that run; `--delete` given here also deletes
the virtual ride of an activity merged while deleting was off. Works without `BRIDGE_VIRTUAL_MERGE`,
next to a running bridge, and needs no Garmin sign-in – except `--garmin` and `--garmin-undo`.

## What it costs

One request for the activity list per pass; a ride without a virtual partner costs nothing more.
For a pair: the two rides' streams, one write. The correction on Garmin Connect: the merged ride once
more from Intervals (in the run that merged it two to five times, until it is recalculated), and from
Garmin the activity, one write and the activity again to check it.
