# Changelog

## 0.14.10 — 2027-01-01

A backfill that was interrupted completes what it missed, and a merged virtual ride is corrected on Garmin Connect in
the same run.

### Changed

- **A merged virtual ride is corrected on Garmin Connect in the same run** (`BRIDGE_VIRTUAL_MERGE_GARMIN`; reported by
  Michael.0000 in the forum). Intervals recalculates the ride after the merge, so until now the correction came with the
  next full run – with one `sync` a day from a timer of your own, a day later, and the log did not say so. Now the run
  that merged the ride waits up to a minute for Intervals and then corrects Garmin Connect. If Intervals takes longer,
  or the Garmin sign-in is not there, the log says why it waits for the next full run.
- **A wellness backfill started again gets to work at once**: days already done no longer cost the pause between days
  (2 seconds each, 12 minutes for a year).

### Fixed

- **A backfill that was interrupted in the middle of a day completes that day**, for example when the laptop went to
  sleep. If only one or two of a wellness day's requests failed, the day counted as done, and the same backfill started
  again skipped it; only `--force-wellness` read it once more. Now it reads what is missing, and only that, and the log
  names the days at the end. The same after an outage of the Garmin sign-in (source `hybrid`) and for `backup --from`.

## 0.14.9 — 2026-12-31

VO₂max with the Personal API key alone, and a background bridge that works on activities or wellness only.

### Added

- **VO₂max with the Personal API key alone** (thanks NotSoTurboTippy in the forum, who found the endpoint): running
  and cycling, the same values as through the Garmin sign-in. One more Garmin request per read; Garmin has a value
  only on days with a new estimate. The past: `backfill --scope wellness --from DATE --endpoints max_metrics
  --force-wellness --apply`.
- **`run --scope activities`** (or `wellness`; for autostart and containers `BRIDGE_SCOPE`): the background bridge
  works on one part only, as `sync --scope` could already (thanks NotSoTurboTippy in the forum).

### Changed

- The README says that a swap replaces every copy that is not the original byte for byte, and that Intervals' training
  load can differ slightly afterwards (seen by NotSoTurboTippy: 1–2 points on 4 of 15 activities).

### Fixed

- **No more "wellness fields stopped arriving" for VO₂max after two rest days**: Garmin has a value only on days with a
  new estimate, so the daily check leaves it out.

## 0.14.8 — 2026-12-29

Last night's values when you want them: *Check now* and `--force-wellness` bring the night with the training advice,
and a sync that has to wait says until when.

### Added

- ***Check now* asks for the night as well**: if last night's values are not in yet, the button on the web page (and
  the HTTP trigger) asks Garmin for them at once instead of at the next fixed time. Until now it only looked for new
  activities. Without the official Garmin connection in Intervals the next time could be hours away: Garmin had no
  sleep at 8:30, the watch synced at 10:40, and the night came at 14:30. A Training Readiness that is still missing
  is asked for again too, and a training advice that waits for a value is tried again. Asking by hand does not
  postpone the scheduled reads. It costs one Garmin request, and about ten more when the night is there.
- **The log says when Garmin is asked again** (thanks Michael.0000 in the forum): "Garmin has no sleep for … yet; asking
  again from 10:00". A `sync` started in a terminal that does not ask because an earlier one found nothing says so
  too; until now it ended without a word. For a timer the time is in the result it prints (`night`).

### Fixed

- **`sync --force-wellness` writes the training advice** (thanks Michael.0000 in the forum): `TrainingAdvice` and
  `HRVTrendAdvice` stayed empty, because the forced read did not count as the morning read. Now it does, and the
  scheduled runs do not read the same night again.
- **A forced sync no longer delays the next two mornings**: without the official Garmin connection, the next normal
  sync took the sleep the bridge itself had just written for one that came through that connection, and then waited
  for it until 12:00 on the two following days instead of asking from 6:30. A `backfill` of today had the same effect.
- **Garmin Connect and Personal API together: a forced sync while the Garmin sign-in was down made the bridge read the
  night again every ten minutes** once the sign-in was back, for the rest of the day. It is read once now.
- **ImReady4 on a day whose HRV or resting HR is exactly the 30-day mean**: the advice was written, but the run logged
  it as failed.

## 0.14.7 — 2026-12-24

Garmin's sleep need and recommended bedtime as wellness fields, with two charts; an update fills new fields for the
last two weeks by itself; all sleep charts are in Intervals' chart library now.

### Added

- **Sleep need and recommended bedtime**: what Garmin's sleep coach recommended for the night, as wellness fields
  `GarminSleepNeedMinutes` and `GarminRecommendedBedtimeStart` / `GarminRecommendedBedtimeEnd` (hours from midnight
  like the bedtime: 23:50 is −0.17). This is separate from the optimal sleep window of 0.14.6, which needs Garmin's
  sleep alignment. Not every watch delivers all of it: an Epix Pro Gen 2, for one, has the sleep need, but neither a
  recommended bedtime nor an optimal window. From Garmin Connect and from the Personal API key alike;
  `garmin-intervals-bridge backfill --scope wellness --from-archive --from <date> --apply` fills the past from the
  archive without asking Garmin.
- **Two charts**: *Sleep vs. need* (deep, light and REM sleep stacked, the need as a line) and *Bedtime vs.
  recommended* (the bedtime and Garmin's window for it). Both are in Intervals' chart library: Fitness page → a tab →
  *custom charts* → search for **Garmin Bridge**. Or `garmin-intervals-bridge setup-charts --apply`, or the web page's
  *Actions → Show the chart plan → Create these charts*, makes them once the fields exist; without a recommended
  bedtime only the first.
- **New fields for the last 14 days after an update**: until now a new field started with the next night, and its
  chart was empty until then unless you ran a backfill. The bridge now notes which fields it knows and, once after
  an update that brings new ones, fills them for today and the 14 days before from its archive: only the new fields,
  only where Intervals has nothing, no locked day, no Garmin request, and one Intervals write per day that lacks
  something. The update to 0.14.7 brings the bedtime, wake time and optimal window of 0.14.6 along the same
  way. Days before that still come with `garmin-intervals-bridge backfill --scope wellness --from-archive
  --from <date> --apply`.

### Changed

- **Sleep timing charts in the library**: *Garmin Bridge: Sleep timing* and *Garmin Bridge: Sleep timing vs. optimal*
  are published in Intervals' chart library like the other charts. `setup-charts --apply` and the web page's chart
  action now make them as copies of the library charts; copies made with 0.14.6 stay as they are.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once. Or pull the new image, or update the Home
Assistant app once Home Assistant offers it. Within minutes of the restart the log says "New wellness fields of this
version filled from the archive for … days", if the archive has values for them.

## 0.14.6 — 2026-12-22

Bedtime, wake time and Garmin's optimal sleep window as wellness fields, with two charts; a scheduled sync waits for
the minute's watch instead of skipping.

### Added

- **Sleep timing** (GitHub #28, thanks amcb02): the night's bedtime, wake time and midpoint as wellness fields
  `GarminBedtime`, `GarminWakeTime` and `GarminSleepMidpoint`, in hours from midnight as Garmin counts its sleep
  window (23:30 is −0.5, 01:15 is 1.25), so that a bedtime around midnight stays one line in a chart. On watches with
  Garmin's sleep alignment also the optimal window it suggests (`GarminOptimalSleepStart`, `…End`, `…Midpoint`) and
  how far the night's midpoint was from the optimal one (`GarminSleepTimingOffsetMinutes`, + later, − earlier;
  Garmin calls a night aligned within ±60 minutes). From Garmin Connect and from the Personal API key alike;
  `backfill --scope wellness --from-archive --from <date> --apply` fills the past from the archive without asking
  Garmin.
- **Two charts**: *Sleep timing* (bedtime, midpoint and wake time against the optimal window, on one axis) and
  *Sleep timing vs. optimal* (the offset per night and its 7-day average). They are not in Intervals' chart library
  yet: `setup-charts --apply`, or the web page's *Actions → Show the chart plan → Create these charts*, makes them.

### Fixed

- **A scheduled sync no longer skips a part the minute's watch is working on** (GitHub #27, thanks anishgoyal1108):
  with the systemd timers, a full sync that started in the second the watch held activities and wellness skipped
  both until its next run – a whole day with a daily sync. It now waits up to two minutes for them; a backfill that
  holds a part for hours is still skipped after the wait, without a failure. `sync --lock-wait SECONDS` sets the
  wait (0: skip at once, as before). The background bridge (`run`, autostart, the image, Home Assistant) was never
  affected: it does both in one process.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app once Home Assistant offers it (the app
follows when the image is out). The new fields are created on first use, like the others.

## 0.14.5 — 2026-12-22

Gear within a minute of a new activity; setup asks about the virtual-ride merge only when there are virtual rides.

### Changed

- **Gear within a minute**: once `gear --apply` has set your choices, the one-minute look for new activities
  puts Garmin's gear on a new activity right away, not only in the next full run. Until then an auto-assign rule
  of Intervals could leave another bike on it for a few minutes: an indoor ride arrives as a `Ride`, so a rule
  "Ride → road bike" put the road bike on the indoor session. Garmin's summary and gear of the activity are read
  for it, two requests the full run then does not make again; with no gear chosen in Garmin yet, the full run
  asks as before.

### Fixed

- **Setup's virtual-ride question**: it counted every ride with a GPS track whose device in Intervals is not
  called "Garmin ...", so outdoor rides from another bike computer (a Hammerhead Karoo, say) showed up as Zwift
  or MyWhoosh rides (thanks Howie). It now counts only virtual rides and rides from a known training platform (Zwift, MyWhoosh, Rouvy,
  TrainerRoad, FulGaz ...), and without any it does not ask. The merge itself is unchanged.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app once Home Assistant offers it (the app
follows when the image is out).

## 0.14.4 — 2026-12-21

Clearer questions in `setup`.

### Changed

- **Setup texts**: four questions said too little for someone setting up the bridge for the first time (thanks
  Howie). The *Personal API key* question now says that most people answer N and sign in with their Garmin
  account next. The swap question explains what Garmin's own sync leaves out and is now *Swap Garmin's filtered
  file for the original from your watch?* (the setting has the same name on the web page, in Home Assistant and
  on Unraid). The virtual-ride question says it only matters if your Garmin recorded the Zwift or MyWhoosh
  session too. The trial run says its lines are only a preview that needs no answer.
- **Mac and Windows guides**: step 3 names the Personal API key question, step 4 the swap and the virtual-ride
  merge, step 6 the preview lines; and pressing Enter takes the suggested answer.

No change to what the bridge does; your settings stay as they are.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app once Home Assistant offers it (the app
follows when the image is out).

## 0.14.3 — 2026-12-20

Last night's sleep file is in the archive the same morning, not a day later.

### Added

- **Today's wellness files in the morning**: Garmin files a night under the day you wake up, so the watch's sleep
  file (`SLEEP_DATA.fit`, with the sleep scores) is part of today's original wellness files. The bridge only kept
  the files of finished days, so last night's sleep file came a day late. Now, right after the morning read, it
  downloads today's files as far as the watch has synced – one more Garmin request a day. If the sleep file is not
  in them yet, it asks again after one and two hours, then leaves it to the final read. The files are kept until
  the day is over (`"partial": true` in `wellness-files/<day>.json`); the final read replaces them with the
  complete ones. If Garmin has none by then, the morning's stay (thanks GwenBZH).

Not with the Personal API, which has no wellness files; in hybrid mode only while the direct sign-in works. Backup
mode keeps finished days, as before. There is no setting.

### Changed

- **Health Snapshot check**: when a Health Snapshot replaces the night's HRV in Intervals during the day, the
  bridge downloads today's files to put the night's values back. It used to throw them away; it now keeps them as
  today's files so far, and a retry for the sleep file due in the same run uses the same download.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app once Home Assistant offers it (the app
follows when the image is out).

## 0.14.2 — 2026-12-18

An activity deleted on Garmin Connect is no longer asked for every week.

### Fixed

- **A deleted activity**: when the bridge can't fetch an activity, it tries again later – after 10 minutes, an
  hour, 6 hours, a day, then once a week – because most errors go away on their own. An activity deleted on
  Garmin Connect after it failed once never comes back, but the bridge didn't tell the two apart: it kept asking
  once a week, and `health` named it every day as *failing repeatedly* (`Personal API HTTP 404`). Now, when
  Garmin answers 404 for the activity's file and for the activity itself, the bridge logs it once and doesn't ask
  again (thanks Bernd_Vantyghem). One already failing is due again right after the update and goes the same way.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app once Home Assistant offers it (the app
follows when the image is out).

## 0.14.1 — 2026-12-17

The update hint can skip a release and links what is new; in a container it waits until the image is out.

### Added

- **Skip a release**: the hint on the web page has a *Skip this version* button, and
  `garmin-intervals-bridge update --skip` does the same – no more hints about that version in the log and on the
  page; the next version is told again. *Settings* on the web page, or `update --unskip`, undoes it.
- **`garmin-intervals-bridge update`** asks pypi.org at once – also with `BRIDGE_UPDATE_CHECK=false`, which is
  about the daily check – and says what is new and the update command for exactly this install. It installs
  nothing.
- **What's new**: the hint links the release notes of the new version.
- **A withdrawn version is told**: should pypi.org ever withdraw a release (yanked, for a serious bug), a bridge
  running it says so, with the reason and the way out – to the release that replaces it, or back to the one
  before – also when that release was skipped.

### Changed

- **In a container the hint waits for the image**: a release is on pypi.org a while before its container image
  (0.14.0: an hour later), so a container pulling at once still got the old version. A container now hears of a
  release once its image is out; for that it also asks hub.docker.com whether the image exists (no personal
  data), and while it waits, every hour instead of once a day. The hint names the steps for Compose, Unraid and
  Synology.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app once Home Assistant offers it (the app
follows when the image is out).

## 0.14.0 — 2026-12-16

A merged virtual ride is corrected on Garmin Connect too: distance, speed and elevation there are the virtual
ride's, no longer what the head unit made of the trainer.

### Added

- **The merged ride's values on Garmin Connect** (`BRIDGE_VIRTUAL_MERGE_GARMIN=true`, off by default; *Settings*:
  "… and correct distance, speed and elevation on Garmin Connect too"). After a virtual merge Intervals has the
  virtual ride's distance, speed and elevation, but Garmin Connect still shows what the head unit made of the
  trainer – on a smart trainer often a distance and speed far off, and no elevation. The bridge now corrects
  that activity on Garmin Connect as well, the way Garmin Connect's own *Edit* does: distance (Garmin then
  recalculates the average speed), maximum speed, elevation gain and loss, maximum and minimum elevation. One
  request per ride, read back afterwards. Load, Training Effect, heart rate, power, calories, stamina, the start
  time and the file stay the device's; no map (that would need the activity deleted and uploaded again – the
  bridge never deletes or uploads anything on Garmin Connect).
  - Only a ride nobody edited: Garmin marks an activity once it was edited, and one edited by hand is left alone.
    Only the same ride: the Garmin activity must start within two minutes of the one in Intervals and last as long.
  - Garmin passes every edit on to Intervals, and Intervals then takes Garmin's name. Where the two names
    differ, Garmin's therefore takes the one in Intervals, so the edit renames nothing there.
  - Rides of the last 14 days, once Intervals has recalculated the merged ride (never in the run that merged it;
    usually the next full run); older ones with `merge-virtual <id> --garmin --apply` or
    `merge-virtual --from <date> --garmin --apply`. A write that broke off is finished in the next run, with
    Garmin's values from before kept.
  - `merge-virtual <id> --garmin-undo --apply` puts Garmin's values from before back.
  - Needs the Garmin sign-in (direct or hybrid): the Personal API only reads. With the key alone the log says
    so once and nothing is written.
  - Tested on Garmin Connect with an Edge 1040 and MyWhoosh: a 30-minute ride the Edge had recorded from the
    trainer as 22.0 km (44 km/h at 123 W) shows 11.9 km on Garmin Connect after the next run. Garmin refuses a
    negative minimum elevation (a virtual world below sea level): that value is left out.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app. The correction stays off until you
switch it on: *Settings → Virtual rides* on the web page, or `BRIDGE_VIRTUAL_MERGE_GARMIN=true`; it needs the
virtual merge itself switched on. Testers of 0.14.0b1: the same command brings you back onto the releases from
PyPI; settings and corrections stay as they are.

## 0.13.2 — 2026-12-14

A merged virtual ride no longer takes its planned workout with it when it is deleted.

### Fixed

- **The planned workout lost its pairing when the virtual ride was deleted**: Intervals often pairs the planned
  workout with the virtual ride, because Zwift or MyWhoosh uploads it first. Before deleting the virtual ride
  (`BRIDGE_VIRTUAL_MERGE_DELETE=true`), the bridge is meant to pair the workout with the Garmin activity – but it
  read the virtual ride from the activity list without the pairing, so nothing was moved and the workout stood
  alone on the calendar again. The pairing now moves over before the delete. Rides merged before the update keep
  the unpaired workout: pair it with the Garmin activity once in Intervals.

### Changed

- **A Garmin request that timed out is one line in the log** (thanks kilka): the Garmin library logged every
  failed request with its whole traceback – some 25 lines for one read timeout – ahead of the bridge's own line
  about it. A timeout, a broken or refused connection, a name that doesn't resolve or a 5xx from Garmin is now
  one warning with the reason and the host, e.g. `Network error during API call path=…: no answer from
  connectapi.garmin.com within 15 s (read timeout)`. The bridge reads again on its own, as before. `--verbose`
  still logs the whole traceback, and every other error keeps its traceback anyway.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app.

## 0.13.1 — 2026-12-08

A ride that came into Intervals through Strava no longer stops the uploads around it.

### Fixed

- **Rides imported from Strava stopped every upload of the period** (thanks Maryka_Sennema): Intervals hands
  out an activity that came in through Strava without its start time (Strava's terms), and the bridge, unable
  to rule out a copy, stopped before each upload – not only the one beside that ride, every Garmin activity
  of the period failed with `ValueError`. *The past → Indoor Garmin rides next to a virtual ride* failed for
  every ride as soon as one Strava import lay in the chosen period; upload mode did the same while one lay in
  its window. Now the Strava ride's local start is compared with the Garmin activity's: within three minutes
  it is a copy and nothing is uploaded, as with every other copy; otherwise it is no reason to stop.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app. Activities that failed this way are
due again after the update: run *The past* again for the same period.

## 0.13.0 — 2026-12-08

Zwift, MyWhoosh, Rouvy … and the Garmin recording of the same trainer session become one activity: the route
into the Garmin ride, if you like also the name, the laps and the trainer power – and the virtual ride deleted
afterwards.

### Added

- **Virtual rides into the Garmin recording** (`BRIDGE_VIRTUAL_MERGE=true`, off by default; asked for by
  Maryka_Sennema, shaped with MedTechCD in the forum): when the Garmin device and Zwift, MyWhoosh, Rouvy …
  recorded the same trainer session, the bridge writes the virtual ride's distance, speed, elevation and
  position into the Garmin activity. Power, heart rate, developer fields, Performance Condition and Stamina stay
  the Garmin recording's, and the Garmin file stays as it is – *Reprocess file* undoes it, and the next run
  writes it again from the bridge's own copy unless you `merge-virtual <id> --forget`. The two recordings are
  lined up on power, cadence or heart rate, not on the clocks: a head unit indoors for weeks drifts by seconds.
  Optionally the trainer's power as *Power2*, Intervals' second power stream, next to the power meter's
  (`BRIDGE_VIRTUAL_MERGE_TRAINER_POWER`; thanks MedTechCD for pointing to Power2 instead of a custom stream –
  rides where a beta wrote the custom stream *Trainer power* move over with the button in *Settings*), and
  the virtual ride deleted afterwards, so Intervals does not count the session's load twice
  (`BRIDGE_VIRTUAL_MERGE_DELETE`; never one with comments, a paired workout moves to the Garmin activity first). Deleting applies to merges from the moment it is switched on; virtual rides merged
  before stay until you ask: *Settings* lists them with a button (thanks MedTechCD for the first test), or
  `merge-virtual … --delete`. Trainer power the same way: rides merged before that box was ticked get it from
  the button or `merge-virtual … --trainer-power`, out of the bridge's copy of each virtual ride – also of
  the ones deleted since (thanks Maryka_Sennema). On the web page under *Settings*; by hand and for the past:
  `merge-virtual`. Details: [docs/VIRTUAL_MERGE.md](docs/VIRTUAL_MERGE.md).
- **The virtual ride's name and laps** (both off by default): `BRIDGE_VIRTUAL_MERGE_NAME` gives the Garmin
  activity the virtual ride's name instead of Garmin's "Indoor Cycling" (asked for by Maryka_Sennema);
  `BRIDGE_VIRTUAL_MERGE_LAPS` makes the virtual ride's laps – a workout player marks every step – the Garmin
  activity's intervals, shifted by the same clock offset, never over intervals you edited (asked for by
  MedTechCD).
- **Garmin rides deleted in favour of the virtual ride come back** (thanks Maryka_Sennema): *Actions → The past
  → Indoor Garmin rides next to a virtual ride*, or `backfill --scope activities --virtual-rides --from …`,
  uploads each indoor Garmin ride a virtual ride in Intervals covers and Intervals does not have, and merges
  the virtual ride into it. Nothing else is uploaded.

### Fixed

- **Upload mode and the merge**: a virtual ride that reached Intervals before the Garmin ride counted as a
  copy of it, so the Garmin ride was never uploaded and nothing was merged. With the merge switched on, a
  virtual ride beside an indoor Garmin ride no longer stops its upload; everything else that starts within
  three minutes still does.
- **`merge-virtual` takes the Garmin Connect link** (thanks MedTechCD): the activity summary in Intervals links
  to Garmin Connect, and that link was refused. The bridge now finds the Intervals activity that came from it;
  the other commands say it is the Garmin link and ask for the Intervals one.
- **Autostart switched off in Task Scheduler** (Windows): the status page said "Starts when you log in: yes"
  for a task switched off there, and offered to restart it. It now says it is switched off, in every Windows
  language, and that `autostart` switches it on again.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app. The merge stays off until you switch
it on: *Settings → Virtual rides* on the web page, or `BRIDGE_VIRTUAL_MERGE=true`. Testers of the 0.13.0 betas:
the same command brings you back onto the releases from PyPI; settings and merges stay as they are.

## 0.12.23 — 2026-12-01

Endurance scores above 10,000 arrive again, and so do Body Battery totals above 100 and step counts above 100,000.

### Fixed

- **Garmin Endurance Score above 10,000** (thanks rbolsius, #25, #26): the bridge took a score above 10,000
  for a wrong value and left it out, so the field stopped arriving once a score passed it (the health check
  named it). Garmin's gauge ends near 10,000 for many people, but the score goes on above it. The limit is
  now 20,000.
- **Body Battery charged and drained above 100**: they are the day's totals, not a level – a nap charges
  again what the afternoon drains again – and a day above 100 was left empty. Now up to 200.
- **Steps above 100,000** (a 100-mile race, a 24-hour run): now up to 300,000.

Days left empty come from the archive, without a Garmin request: `backfill --scope wellness --from …
--from-archive --apply`, or *Actions → The past → Wellness from the archive*.

### Changed

- **garminconnect 0.3.21 or newer** (the Garmin library): its mobile sign-in works again – since April Garmin
  had answered it with HTTP 429, and every sign-in took a slower way – and a network or server error while
  signing in no longer counts as a rejected session. The update brings it along.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app. Nothing to configure.

## 0.12.22 — 2026-11-28

Blood pressure from Garmin into Intervals.

### Added

- **Blood pressure** (thanks Bernd_Vantyghem): readings typed into Garmin Connect, or measured with an
  Index BPM, go into Intervals' `systolic` and `diastolic` with the day's final read – the official sync
  does not bring them. With several readings on a day the first one counts (usually the morning's);
  `BRIDGE_BLOOD_PRESSURE=average` takes the day's average, `off` leaves blood pressure out. Where the
  bridge has read a day's blood pressure after the day ended since 0.12.0 (the scheduled runs do), it
  comes from the archive without a Garmin request (`backfill --scope wellness --from … --from-archive
  --apply`, or *Actions → The past → Wellness from the archive*); an archive saved by 0.11 or older
  counts with `--trust-old-archive` (if you know it was read after the days; days before 24 October
  2026); other days need `--endpoints blood_pressure --force-wellness` (one Garmin request per day).
  Reading it from Garmin needs the sign-in (the Personal API has no blood pressure).

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version). Or pull the new image, or update the Home Assistant app. Nothing to configure: blood pressure
comes with the next final read of a day; for the past see the entry above.

## 0.12.21 — 2026-11-27

The web page says why the background bridge does not stay up – and when it runs other code than the bridge.

### Fixed

- **A background bridge that does not stay up says why** (thanks Lukasz_Pludowski): on a Mac, the
  autostart now keeps the bridge's errors in `autostart-errors.log` next to the settings file (errors
  only, the regular log stays `BRIDGE_LOG_FILE`; shortened past 1 MB). When the page says "Not running"
  although autostart is set up, it shows the exit code and the last error. Run `autostart` once after
  updating so the agent writes it.
- **No traceback when the browser leaves early**: a page closed before the bridge answered (for example
  during a Garmin sign-in) printed a long "Broken pipe" traceback into the window; now it is ignored.
- **The web page says when it runs other code than the background bridge** (thanks Lukasz_Pludowski): a
  page from another install (a second venv, another Python with the bridge in it) or one started before an
  update says so, with the exact command to start it the way the bridge runs; until then its buttons are
  locked. When an update is out, the page names the bridge's own Python and settings file, so the update
  reaches the copy that runs. A bridge that was not restarted after an update is named too.
- **`autostart` says when it moves the bridge to another install**: run from another Python or with another
  settings file than before, it names the old and the new one; `autostart --status` shows what it starts.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, then `autostart` once (it restarts the background bridge with
the new version; on a Mac it also sets up the error file). Or pull the new image, or update the Home Assistant
app. Nothing to configure.

## 0.12.20 — 2026-11-25

A Garmin sign-in in another window is picked up at once.

### Fixed

- **A Garmin sign-in in another window is picked up at once** (thanks Lukasz_Pludowski): the background
  bridge that waits for a sign-in now notices a new session within seconds - signed in on the web page
  in its own window (`ui`), with `login` or with `setup` - instead of after its 15-minute pause.
- **The web page sees a bridge that has not finished a check yet**: while the background bridge works
  through its first check after a long pause, or waits for the Garmin sign-in, the page says "Running ·
  first check in progress" or "Waiting for the Garmin sign-in" instead of "Not running · last check never".

### Changed

- **Refused sign-in ways are one quiet line**: the Garmin library tries one sign-in way after the other
  and warned about each refused one ("mobile+cffi returned 429 ... rate limited or blocked by Garmin"),
  even when the next way worked. When the sign-in works, one line now names the refused ways; when it
  fails, all the warnings show as before.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, pull the new image, or update the Home Assistant app. Nothing
to configure.

## 0.12.19 — 2026-11-25

New gear whose name only adds to an existing pair's is new gear.

### Fixed

- **New gear whose name only adds to an existing one's is new gear** (thanks DarKen): Garmin's "SC Elite V5
  Green" was paired with Intervals' "SC Elite V5", because a name whose words are all in another's counted
  as the same gear (so that "Grail CF SLX 8 Di2" finds "Canyon Grail CF SLX 8 Di2"). The new pair was not
  created, and its runs went to the old pair. Now the same name comes first, and gear named exactly after
  one Garmin gear is not handed to another by the looser match; two Garmin gear that fit the same Intervals
  gear only loosely are listed as ambiguous instead of both taking it. A pair saved that way before is
  decided again. Runs already written to the old pair stay as they are (Intervals' gear is kept when both
  sides differ): change those in Intervals by hand.

### Changed

- **The log tells a replaced wellness value from a new field** (thanks JEFFREY_OHARA, whose log showed the
  day's final read as "new fields"): "Wellness <day> new fields:" now names only what Intervals had empty;
  a value the day's final read replaces (recovery time, acute load, fitness age ...) gets its own line with
  the old and the new value, e.g. `Wellness 2026-11-19: replaced GarminAcuteLoad 507 → 640`.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, pull the new image, or update the Home Assistant app. Nothing
to configure.

## 0.12.18 — 2026-11-17

A finished day no longer waits for an endpoint that fails the same way every day.

### Changed

- **A postponed final read of a day says when it comes again** (thanks Michael.0000, whose log only said
  "reading again later"): when Garmin does not answer an endpoint while a finished day is read, the log
  now names the time of the next read and which of the three reads it was, for example `reading again
  from 11:31 (read 1 of 3, the last writes what Garmin has)`. The day still comes by itself; nothing in
  the behaviour changed. The same for wellness files that could not be mirrored and for a day Garmin
  sent nothing for. The line also says how the endpoint failed, for example `nutrition (HTTPError 503)`,
  in the backup mode too.

### Fixed

- **An endpoint that fails every day no longer makes every day three hours late** (thanks Michael.0000,
  whose food log Garmin answered with an HTTP 500 each day): if an endpoint gets the same HTTP error at
  a day's final read as when the day before was finished, the day is written straight away, and the log
  says `failed as on <the day before>; not waiting for it`. A single hiccup, a connection or token
  outage and a different error still get their three reads.
- **An answer from Garmin that cannot be read is no reason to wait**: no JSON or an unexpected shape
  comes the same way with every read, so the day is written without that endpoint and the log names it.
- **A postponed read due within five minutes of a run happens in that run**: the waits (an hour, two
  hours) are multiples of the 30-minute run, so the due time landed at a run's start, and a few seconds
  decided whether the read came with that run or half an hour later. Three hours of retries could take
  almost four (thanks Michael.0000, who counted).

## 0.12.17 — 2026-11-12

The Training Effect label for devices that write none into their file.

### Added

- **The Training Effect label from Garmin's summary** (thanks JEFFREY_OHARA, who asked for it right
  after 0.12.16): for a device that writes no Training Effect into its file, an Edge 510 say, the
  label (Recovery, Base, Tempo, Threshold, VO2 Max, Anaerobic, Sprint) now comes from Garmin's summary
  like the effects and the load. It fills a field that reads session field 188 without a conversion;
  Garmin's names map one to one onto the numbers the devices write there (checked against 350 files
  that carry both). A select field takes only one of its own options, `UNKNOWN` fills nothing, and
  the file's own label always comes first. A device that writes the effect but no label (a Forerunner
  620) is left alone: Garmin has no label for those activities either.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, pull the new image, or update the Home Assistant
app. Activities of the last days are looked at again by themselves. Older ones: `enrich <id or
link> --apply` (on the web page: Actions → One activity again).

## 0.12.16 — 2026-11-12

Training Effect and load for devices that write none into their file.

### Added

- **Training Effect and training load from Garmin's summary** (thanks JEFFREY_OHARA, whose Edge 510
  ride showed them in Garmin Connect but not in Intervals): some devices write neither into their
  file, and Garmin Connect computes them afterwards. For a field that reads
  `total_training_effect`, `total_anaerobic_training_effect` or `training_load_peak` without a
  conversion, the bridge now takes them from Garmin's own summary of the activity, in the same units
  (checked against 378 activities whose files carry them). Only when the original lacks them, only
  values above 0, and under the same rules as a value from the file: an empty field, a 0 Intervals
  stored while Garmin's copy lacks the field, or a value the bridge wrote itself is filled; any other
  value stays. In enrich mode the summary counts as final in the next activity scan of a scheduled
  run at least twelve hours after the start; an activity that has left the scan window by then is
  done by its mark, a few per run. `enrich <id or link>` asks Garmin for the summary at once, unless
  the archived one is final and has every value.

### Fixed

- A test of the polling interval used a fixed date and failed once that date was more than 30 days
  old (the store keeps runs for 30 days).

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, pull the new image, or update the Home Assistant
app. Activities of the last days are looked at again by themselves. Older ones: `enrich <id or
link>` shows what it would write, `--apply` writes it (on the web page: *Actions → One activity
again*).

## 0.12.15 — 2026-11-05

Resting HR and weight on days where Intervals only shows a value carried over from another day.

### Fixed

- **Resting HR and weight were left out on days without a value of their own** (thanks
  Jeroen_Doesburg, who tracked it down): Intervals fills such a day with a value carried over from
  another day and flags it (`tempRestingHR`, `tempWeight`) – shown in the calendar and the charts,
  empty in the day's wellness dialog. The bridge took that value for the day's own and never wrote
  Garmin's. A carried value now counts as empty; a value of the day's own, typed in or synced, is
  still never touched. On the running day the night's resting HR now goes in as intended, and the
  check whether the watch synced after midnight no longer reacts to a carried value. A backfill
  over consecutive days fills each of them, although Intervals carries every value it is given on
  to the next days without one (before, only the first day of such a run got its resting HR).

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, pull the new image, or update the Home Assistant
app. For the past: `backfill --scope wellness --from DATE --from-archive` shows what Garmin's
values in the bridge's archive would fill, without a single Garmin request; `--apply` writes them.
Days the bridge never read: the same without `--from-archive` (it asks Garmin, day by day).

## 0.12.14 — 2026-11-04

The original also goes into your own uploads of the same recording – a Strava archive, say.

### Added

- **Swap into your own uploads** (thanks Jeroen_Doesburg): `swap <id or link>` and
  `backfill --scope activities --from DATE --swap` put Garmin's original into an upload of your own
  (`source: UPLOAD`), in place: the same activity keeps its id, name, description, tags, gear and
  RPE; nothing is deleted. The bridge pairs it by start and duration, one to one only, and replaces
  only the same recording: the FIT Intervals holds must name the same device and creation time. A
  GPX or TCX, which cannot tell, only with `swap` by hand after the dry run. The automatic swap
  leaves your uploads alone.

### Upgrading

`pip install --upgrade garmin-intervals-bridge`, pull the new image, or update the Home Assistant
app. Nothing to change. For an archive of your own: `backfill --scope activities --from DATE --swap`
shows what it would do, `--apply` does it.

## 0.12.13 — 2026-11-01

The stress levels chart shows the whole day, as Garmin Connect does.

### Added

- **`GarminStressActivityMinutes` and `GarminStressUnmeasuredMinutes`:** the time in activities and
  the time Garmin could not measure stress (too much movement), next to the four levels. The six add
  up to the time the device was worn, so a day with a long hike no longer looks like a short day.
- **The *Stress levels* chart** stacks them in grey on top of rest, low, medium and high. A chart the
  bridge made gets them with the next `setup-charts --apply` (or the web page's *Charts*).

### Upgrading

The fields come with the next finished day. For the past, from the archive and without a Garmin
request: `backfill --scope wellness --from 2026-01-01 --from-archive --apply`, or on the web page
*Actions → The past → Wellness from the archive*; then `setup-charts --apply` adds the grey parts
to your chart.

## 0.12.12 — 2026-11-01

The *Stress levels* chart is in Intervals' chart library.

### Changed

- **`setup-charts` makes *Garmin Bridge: Stress levels* a copy of the library chart,** like the
  other twenty. You can also add it yourself: Fitness page → a tab → *custom charts* → search for
  **Garmin Bridge**.

## 0.12.11 — 2026-11-01

Stress the way Garmin Connect shows it: the time in each level, and the maximum.

### Added

- **Five stress fields** (thanks Helmut001): `GarminStressRestMinutes`, `GarminStressLowMinutes`,
  `GarminStressMediumMinutes`, `GarminStressHighMinutes` – the day's minutes in rest, low, medium
  and high stress – and `GarminStressMax`, next to the average the bridge already wrote. Finished
  days only, like the average; a day without stress data gets none of them.
- **Chart *Garmin Bridge: Stress levels*:** the four levels stacked per day as in Garmin Connect,
  the day's maximum as a line on its own axis. Created with `setup-charts --apply` or the web
  page's *Charts*; it is not in the chart library yet.

### Upgrading

The fields come with the next finished day. For the past, from the archive and without a Garmin
request: `backfill --scope wellness --from 2026-01-01 --from-archive --apply`, or on the web page
*Actions → The past → Wellness from the archive*.

## 0.12.10 — 2026-11-01

`BRIDGE_NOTIFY_URL` also reports new wellness data, to several addresses.

### Added

- **A `wellness` event** (thanks kilka): after a run that wrote wellness values – the night's sleep,
  HRV, Body Battery … – the bridge posts `{"event": "wellness", "days": ["2026-11-01"]}`, so a tool
  of yours can start when there is something new instead of polling Intervals. New activities post
  `{"event": "activities", "new": 2}` as before. Each with `source` and `version`, no values, no key.
- **Several addresses** in `BRIDGE_NOTIFY_URL`, comma-separated; each gets every event.

## 0.12.9 — 2026-11-01

The bridge can tell a tool next to it about new activities.

### Added

- **`BRIDGE_NOTIFY_URL`** (Home Assistant: *Notify URL*): after a run that saw new activities in
  Intervals – from any source – or uploaded or enriched some, the bridge sends one small POST
  there: a count, no activity data, no key. Made for
  [intervals-summits](https://github.com/futureweb/intervals-summits), which then finds the summits
  of a new activity right away and stops asking Intervals every 15 minutes itself
  (`http://127.0.0.1:8766/sync`; in Home Assistant the hostname is on the Intervals Summits app's
  *Info* tab). A tool that is down never holds the bridge up.

## 0.12.8 — 2026-10-31

An activity uploaded to Garmin Connect as GPX or TCX is skipped, no longer retried for good.

### Fixed

- **A GPX or TCX upload in Garmin Connect is skipped, not retried.** Its original is no FIT – a
  GPS unit, BaseCamp or another app uploaded it – so a backfill over older years booked every
  such activity as failed (*Expected exactly one FIT in archive, found 0*) and retried it for
  good, up to three per run. Now the file goes into the archive next to the originals, the
  activity is skipped and Garmin is not asked again; there is nothing in it to add. Activities
  already booked as failed end their retries with the next one.

## 0.12.7 — 2026-10-31

Enrichment finds the activities of Intervals' first Garmin import.

### Fixed

- **Backfill and scheduled runs find the activities of Intervals' first Garmin import**
  (thanks Bernd_Vantyghem). That import names Garmin's file (`<user>_<file id>.fit`), not the
  activity, so a backfill logged *has no Intervals counterpart yet* for every one of them.
  Like `enrich` by hand, they now also take the one copy of the official sync whose start
  (±2 min) and duration (±5 %) agree – never when two agree, never a copy that names another
  Garmin activity. Originals already downloaded are not fetched again.

## 0.12.6 — 2026-10-31

The intake backfill finds the activities of Intervals' first Garmin import too, and pauses
between activities.

### Fixed

- **`backfill --intake` finds the activities of Intervals' first Garmin import.** That import
  names Garmin's file (`<user>_<file id>.fit`), not the activity, so these activities stayed
  unmatched. The backfill now also takes the one copy of the official sync whose start and
  duration agree, as the enrichment does – never when two agree.
- **`backfill --intake` pauses between activities** (`--pause`, default 2 s): a few hundred in
  a row drew an HTTP 429 from Intervals.

## 0.12.5 — 2026-10-31

Food and drink entered on the device reach Intervals right after the activity, and every
activity gets its sweat loss, fluid balance and sweat rate.

### Added

- **Sweat loss, fluid balance and sweat rate per activity**: three more activity fields the
  bridge creates – `GarminSweatLoss` (Garmin's estimate, ml), `GarminFluidBalance` (drunk minus
  sweated, ml) and `GarminSweatRate` (ml per hour of timer time). A field of your own that reads
  the sweat loss from the file (session field 178) is kept and gets no twin.
  `backfill --scope activities --from DATE --intake --apply` fills the past from the archive,
  no Garmin request.

### Changed

- **Food and drink entered on the device are written at once.** An Edge asks for them right
  after the ride, and they are in the original file (session fields 177 and 179): the bridge
  writes them as soon as it has the original, not half a day later. What you log later in the
  app still comes with the summary read twelve hours after the start, into the fields still
  empty.

## 0.12.4 — 2026-10-31

A day with 0 steps no longer fails in Intervals; every alert names the bridge's version.

### Changed

- **Every alert names the bridge's version** (thanks anderfo): in the e-mail's signature and on
  the last line of a push message, so an alert tells which version sent it – also when the
  computer the bridge runs on is out of reach.
- **`--from-archive` names the days whose archive has no training status**, the source of the
  load fields. A backfill reads it only with `--endpoints all`; the log line gives the backfill
  that adds it for those days, one Garmin request per day. After *Wellness from the archive* on
  the web page, the line is in its Log.

### Fixed

- **A day with 0 steps is written** (thanks JEFFREY_OHARA). Garmin reports 0 steps for a day
  without a device, and Intervals refuses a 0 (HTTP 422), so none of that day's wellness was
  written. A 0 is no measurement: the bridge leaves it out.

## 0.12.3 — 2026-10-30

Garmin's chronic load and load ratio; the energy balance follows the intake in Intervals; a file
that fails the FIT check every time no longer raises an alert every day.

### Added

- **Garmin's chronic load, the load ratio and the optimal range of the acute load** (thanks
  JEFFREY_OHARA): four wellness fields next to `GarminAcuteLoad` – `GarminChronicLoad`,
  `GarminLoadRatio` (acute:chronic) and `GarminAcuteLoadOptimalLow` / `…High`, the range Garmin
  draws from the chronic load. They come from Garmin's training status of a finished day (the
  primary device's), read with the day's final read – no extra Garmin request. The archive has
  them for every day read in full, so `backfill --scope wellness --from-archive` fills in the past
  without asking Garmin. A device without Training Readiness now gets `GarminAcuteLoad` from the
  training status as well.
- **Wellness from the archive on the web page:** *Actions → The past → Wellness from the archive*
  does what `backfill --from-archive` does – fields a new version added, for days read before,
  without a Garmin request. For Home Assistant, which has no terminal.

### Changed

- **The energy balance follows the intake in Intervals.** `GarminKcalBalance` was written only
  from Garmin's nutrition at a day's final read, so an intake typed into Intervals later, or
  from another app, never reached the weekly and monthly balance charts. Once a day, after
  yesterday's final read, the scheduled run reads the last 7 finished days (one Intervals
  request, none to Garmin) and writes the balance where it is missing or differs – not on locked
  days, not without intake or burn. `kcal-balance` and the web page's *Actions → The past →
  Energy balance* do it for older days.
- **After an update, failed activities are tried again right away** instead of waiting out
  their pause – up to a week: those of the last days at the next run, older ones a few per run
  (in enrich mode). A fix in the new version reaches them that much sooner.

### Fixed

- **An activity whose FIT file fails its check every time no longer raises an alert every day**
  (thanks anderfo). A refused file is checked again after 10 minutes and after an hour; when the
  very same file comes a third time and fails again, it isn't a broken download but the file as
  Garmin keeps it. The bridge then gives the activity up instead of asking for it every week, and
  the daily health check names it once ("activities given up") instead of "failing repeatedly"
  every day. An empty answer or an error page never counts. `status` lists such activities under
  `given_up_activities`; an update of the bridge, or `enrich` of that one activity, tries again.

## 0.12.2 — 2026-10-26

Originals of older devices such as the Edge 510 go through.

### Fixed

- **Originals of older devices such as the Edge 510** were refused as `InvalidFIT`: their FIT
  header leaves its own checksum at 0, which the FIT protocol allows ("not computed"), but
  Garmin's Python SDK counts as a failed check. The bridge now accepts it; a header checksum
  other than 0 and the checksum over the whole file are still checked. Such activities go
  through with the next run or backfill (thanks JEFFREY_OHARA).
- A refused file's log line names the reason – "InvalidFIT (FIT CRC check failed)" – instead
  of the type alone.

## 0.12.1 — 2026-10-25

Without the official wellness import, today's resting HR in the morning; sleep quality; the
training advice of earlier days from the web page; and which data comes from where.

### Added

- **Sleep quality:** Intervals' `sleepQuality` (1–4) from Garmin's sleep score rating –
  Excellent 1, Good 2, Fair 3, Poor 4, as the official import maps it (thanks Michael.0000).
- **The training advice of earlier days from the web page** (thanks Lagarto): *Actions → The
  past* now also offers *Training advice: HRV trend* and *ImReady4*. It shows what it would do
  first – for the trend with the comparison to ImReady4, as `hrvtrend --compare` does – and then
  fills in the empty days in the background. Mainly for Home Assistant, which has no terminal.
- **With a Personal API key alone,** `personal-check`, `setup` and the web page say which data
  stay empty, and that the Garmin Connect sign-in as well gets them.
- **Which data comes from where:** a table in the README (sign-in, key, both), and a column *Key
  alone* in [docs/FIELD_MAPPING.md](docs/FIELD_MAPPING.md).

### Changed

- **Today's resting HR comes in the morning** (thanks Michael.0000): the bridge used to write
  it only at the day's final read, because Garmin revises it until the day ends – with the
  official wellness import off, ImReady4 waited all day. Now the morning writes the night's
  resting HR into an empty field, and the final read replaces it with the day's – only while
  Intervals still holds what the bridge wrote. A value from the official import or one you
  typed in stays.
- **Hybrid reads a finished day right after the watch's first sync after midnight,** as the
  sign-in alone does: it asks the sign-in for the time of the last sync, which the Personal
  API does not report. Before, the final read waited for the night's sleep or 20:00 next day.
- The README names Garmin's Personal API next to the sign-in, and its legal note says which of
  the two is the official interface.

### Security

- The local caches identify a Personal API key by a PBKDF2 fingerprint instead of a plain hash
  (CodeQL); the setting for its expiry date is no longer named like a secret. The cached token and
  the account pairing are renewed once after the update.

## 0.12.0 — 2026-10-24

Garmin's official Personal API as a second way in, and *Check now* from a phone.

### Added

- **Garmin's Personal API:** besides the sign-in with your Garmin password, the bridge can use a
  Personal API key that you create yourself in Garmin Connect – an official interface, no
  password, no MFA. `GARMIN_SOURCE=auto`, the new default, uses what you have: only the sign-in →
  as before; only a key → Personal; both → hybrid. Hybrid takes activities, the original files and
  the daily summary, HRV, Body Battery and nutrition from the Personal API and everything else
  from the sign-in; when the sign-in expires, the Personal part keeps going, and when the key
  needs replacing, the sign-in serves the shared data. The Personal API alone has no activity
  extras, gear, the watch's wellness files, Training Readiness or other training metrics:
  [docs/PERSONAL_API.md](docs/PERSONAL_API.md) says what comes from where. Keys expire after 30
  days to a year: with `GARMIN_PERSONAL_API_KEY_EXPIRES` the bridge reminds you 14 and 3 days
  before (e-mail/push and an Intervals note), and in any case on the last day. `personal-check`
  tests a key; `setup`, the web page's settings and the Home Assistant options (`garmin_source`,
  `garmin_personal_api_key`, `garmin_personal_api_key_expires`) take the key.
- **Check now from a phone** (thanks spmcewen in the forum): with `BRIDGE_UI_TRIGGER_TOKEN` set,
  `POST /trigger/poll-now` with the header `Authorization: Bearer <token>` does what the web
  page's *Check now* button does – for example from an Apple Shortcuts automation when you get
  home. It needs the web page reachable in your network (the systemd `ui` unit, Docker, a NAS);
  not with Home Assistant. See [docs/WEB_PAGE.md](docs/WEB_PAGE.md).

### Changed

- The health check's daily summary ("last 24 h: …") is logged as INFO, not as a WARNING.
- `setup` asks whether to use a Personal API key (Enter skips it). Saving the web page's settings
  also writes the Garmin source (`auto` unless you choose another).
- Archived days record which source supplied each part and whether the day's read was the final
  one; `status`, `health` and `snapshot-account` show the Garmin source and what waits for the
  sign-in.

### Fixed

- The web page shows **sign-in needed** whenever the bridge waits for a new Garmin sign-in, also
  with the Intervals notes switched off.

## 0.11.7 — 2026-10-23

The past from the web page (no terminal needed, e.g. in Home Assistant); a short Intervals outage is no
alarm any more; the web page for the systemd setup.

### Added

- **The past from the web page:** *Actions → The past* fills in activities or wellness for a date
  range – Garmin's values into the empty fields, or with swap the original file into Garmin's copy
  – as a `backfill` in the background, next to the running bridge. You see what it will do
  first; the Log shows how far it got. In Home Assistant, which has no terminal, this was not
  possible before (thanks Sveen in the forum for the nudge).
- **The web page for the systemd setup:** `deploy/systemd/garmin-intervals-bridge-ui.service`
  serves it to your network with `BRIDGE_UI_PASSWORD` (no random key that nobody sees), hardened
  like the other units; `deploy/README.md` says how. The read-only settings and the log page
  now say where things are under systemd (the env file, the journal) instead of "the
  container" (thanks Hans_Bakker in the forum).

### Changed

- The container image workflow uses `docker/build-push-action` v7 (Dependabot).

### Fixed

- **`setup`, pasting the API key:** the hint no longer guesses the window. It says Ctrl+V, which
  works in Windows Terminal; when the classic console hands Ctrl+V over as a control character,
  "nothing arrived" names the other ways – a right-click (on a trackpad a two-finger tap) or
  Ctrl+Shift+V. Linux terminals get Ctrl+Shift+V (thanks Barry_Turner in the forum, whose window
  got the classic console's advice).
- **A short Intervals outage during a full run** (a few 503s, a timeout) ended the scheduled
  `sync` with an error – under systemd a failed unit and an alert mail – although the next run
  half an hour later went through. It is now a warning, as it already was for the watch; a sync
  that keeps failing is still reported by the health check. Any other error fails as before.

## 0.11.6 — 2026-10-19

Custom fields from FIT messages like `user_profile` – the running threshold pace – are restored too.

### Fixed

- **Custom fields from a FIT message the profile knows, by its number** – `3.37`, say:
  `user_profile`'s field 37, the running threshold pace. Garmin keeps it out of the copy it sends
  Intervals since about 12 October; the bridge looked for message `3` and found nothing, because
  the FIT library names the messages it knows (`user_profile`). It now finds them by number and
  restores such fields like the others – Garmin's own messages (`140.x`) worked already
  (thanks GwenBZH in the forum). Activities completed before get one more look: in the scan
  window by themselves, the past with a `backfill --scope activities`; only missing values are
  added, nothing is overwritten.

## 0.11.5 — 2026-10-18

Swap in place leaves unedited intervals unedited; a backfill runs next to the background bridge.

### Fixed

- **Swap in place marked the intervals as edited.** The bridge always asked Intervals to keep
  the activity's intervals, and Intervals then flags them as edited – on a fresh import that
  nobody had touched. Now it keeps them only when they were edited; otherwise Intervals finds
  them anew in the complete file. Edited intervals stay as before. (Activities swapped with
  0.11.3 or 0.11.4 keep the flag.)

### Changed

- **A backfill next to the running bridge:** the background bridge (`run`: Windows, the Mac,
  Docker, Home Assistant) held activities and wellness for as long as it ran, so a backfill had
  to wait until it was stopped. It now takes them per cycle, like the systemd timers: whatever
  a backfill works on, it leaves alone – and says so once – and goes on with it when the
  backfill is done. Only one background bridge runs at a time, as before. A backfill that
  starts while a regular run is busy with its part waits up to five minutes instead of
  stopping (thanks Jeroen_Doesburg in the forum).

## 0.11.4 — 2026-10-17

A computer that is only on now and then catches up; Windows, the web page and setup say
better what is going on.

### Added

- **Catching up after a pause:** a computer switched on only once or twice a week, a server
  down for days, a Garmin sign-in that waited – the first runs now read back to where the
  bridge's last run left off, up to 14 days, so the activities and wellness days in between
  are completed too (before, only the last 3–4 days were). A run cut short by a Garmin limit
  or a shutdown is carried on by the next one.

### Fixed

- **Windows, a window opened "as administrator":** folders the bridge created from it belonged
  to the Administrators group, with the bridge's owner-only rights – closed to the background
  bridge, which runs without admin rights (*PermissionError* when archiving or writing the
  intake), and a task registered from it only such a window could replace (`schtasks` ended
  with "exit status 1"). The bridge now refuses to run in such a window and says why;
  `autostart --remove` and `--status` still work there, to clear up. On purpose:
  `BRIDGE_ALLOW_ADMIN=true`. With UAC off, where every window runs alike, nothing changes.
  The Windows guide says how to repair a folder and task from before (thanks Okocha in the
  forum).
- **The web page after an update:** a page opened with `ui` before the update is a process of
  its own and kept showing the old version – while the background bridge, restarted by
  `autostart`, already ran the new one. The page now notices that a newer version is installed
  and says how to open it anew; the status shows the version of the bridge's last run when it
  differs; the update hint names the commands for this computer (pip, `autostart`, the page);
  and a second `ui` whose port is still taken by the old page says so instead of
  "Address already in use" (on Windows two pages could even share the port). Thanks
  Lukasz_Pludowski.
- **ImReady4 and HRV-trend advice without a Garmin watch at night:** the advice waited for the
  night the bridge reads from Garmin – which never comes when Garmin only records the rides (an
  Edge) and HRV and resting HR reach Intervals from elsewhere (another watch, Kubios). Now it
  waits for Garmin's night only when Garmin delivered one in the last week; otherwise it takes
  today's values from Intervals as soon as they are there. Run by hand it always worked
  (thanks MedTechCD in the forum).
- **`setup` on Windows, pasting the API key:** in Windows Terminal (Windows 11's default) the
  hint says Ctrl+V; in the classic console a right-click, on a trackpad a two-finger tap
  (thanks Andy_Drake in the forum).
- **A Garmin sign-in that fails** says what it was about. Only wrong credentials get "check e-mail
  and password"; when Garmin did not let the sign-in through ("all login strategies
  exhausted"), `setup` and the web page say so, with the library's reason, and that the
  password is not the problem. Before, both read like a typing error.
- **A scheduler command that fails** (`schtasks`, `launchctl`, `systemctl`) shows what the tool
  said – "Access is denied", say – not only its exit status; for `schtasks /Create` with how to
  clear up a task an administrator window set up. A restart from the web page that fails is
  in the log now.

### Changed

- **Python 3.14 and 3.15:** the tests run on them too (Linux; 3.15 also on the Mac), and the
  package says so.
- The release workflows use the current Docker and artifact actions (Dependabot).
- **Home Assistant app:** the web page's *Log* said "No log file". The app now keeps the
  bridge's rotated log file (5 MB, three old ones kept) as `bridge.log` in its data folder, so
  the page shows the log with date and time. The app's own *Log* tab is unchanged (thanks
  @pove).
- **Web page, Garmin sign-in:** while Garmin answers (often 20–30 seconds) the page says so –
  "Signing in to Garmin Connect…", with the seconds so far – and updates by itself (a meta
  refresh, still no script). Wrong password, the MFA code sent, signed in: each answer shows as
  a clear note. The Garmin page also says whether the bridge is signed in already (thanks
  @pove).
- **Web page:** labels above full-width fields, checkboxes whose text wraps beside them, the
  settings in separated groups, a tidier status table, the open page marked in the menu, and a
  dark mode that follows the system's (thanks @pove).

## 0.11.3 — 2026-10-15

Swap mode puts the original into Garmin's copy itself – the same activity, nothing deleted.

### Added

- **Swap in place** (`BRIDGE_SWAP_METHOD=replace`, the new default): swap mode puts the
  original into Garmin's copy itself, with Intervals' new *replace file*
  (`POST /activity/{id}/file`, thanks David). The activity keeps its id and link, its name,
  description, comments, edited intervals, RPE, gear and tags; nothing is deleted, and
  Intervals computes every field and stream from the complete file. Intervals still lists it
  as Garmin's import. Thanks Lukasz_Pludowski for the question about edited intervals.
- `backfill --scope activities --from DATE --swap` does it for the past (in place, so no
  time limit), `swap <activity> --method replace|upload` for one activity by hand.

### Changed

- **Swap mode replaces by default.** The previous way – upload the original as a new
  activity of your own and delete Garmin's copy – stays as `BRIDGE_SWAP_METHOD=upload` (a
  choice on the web page's settings and in the Home Assistant app).
- **Charts:** a chart the bridge puts on the Fitness page (*Actions → Charts*, `setup-charts`)
  is now a copy of the same chart in Intervals' chart library, as Intervals' own *Copy* makes
  it (`from_id`): the library shows how many use it. Each copy stays your own; a later change
  to the library chart does not reach it.
- The charts' description links the forum thread instead of GitHub – where Intervals users
  find what the bridge is, its guides and answers.
- `setup` and the web page say what "log in" means for the background bridge: it starts by
  itself whenever you log in to this computer (thanks Lukasz_Pludowski in the forum).

### Fixed

- A Gmail app password works as Google shows it, in groups with spaces ("abcd efgh ijkl
  mnop"), and without them. Before, it was refused with the spaces.
- The Gmail hint links Google's app-password page directly: the Security menu shows it only
  once you have one (thanks Lukasz_Pludowski).

## 0.11.2 — 2026-10-14

The Home Assistant app starts again.

### Fixed

- **Home Assistant app stuck in "Starting":** 0.11.1 put the container healthcheck into the
  image, and the app turned it off with `HEALTHCHECK NONE`. Home Assistant's Supervisor holds
  an app whose image has any healthcheck entry in "Starting" until a health result comes – with
  `NONE`, never. The bridge ran fine, but the app could not be stopped or restarted from Home
  Assistant. The image carries no healthcheck now; `compose.yaml`, the Unraid template and the
  Synology guide set it (`status --check` every 5 minutes, as before). With a plain `docker run`:
  `--health-cmd "garmin-intervals-bridge status --check" --health-interval 5m`. Thanks DarKen.

## 0.11.1 — 2026-10-14

The web page works in Firefox, a short outage is no alarm – and a container that says
whether the bridge works.

### Added

- **The container checks itself** every 5 minutes (`status --check`, no request to
  anyone; from 0.11.2 set by the compose file and the templates, not the image): Docker, Portainer, Unraid and Synology show it *unhealthy* when no run came for
  twice the expected time (about an hour; backup mode: twice `BRIDGE_BACKUP_HOURS`). A break
  Intervals asked for, and a Garmin sign-in it waits for, count as healthy – a restart would
  not help there, and the alerts tell you. The Home Assistant app leaves it out (Home
  Assistant watches its apps itself). Thanks @FrancescoCastaldi for the idea.
- The whole test suite runs on Windows and macOS too (thanks @FrancescoCastaldi).
- The package says its type hints count (PEP 561 `py.typed`; thanks @FrancescoCastaldi).

### Fixed

- **The web page in Firefox:** every button and form answered "foreign form". The page
  asked browsers to send no referrer, and with that Firefox (as the web's Fetch standard
  says) sends a form's origin as `null`, which the check took for a foreign site. The page
  now keeps the referrer on its own pages, and a `null` origin counts as "no information";
  the session's token and cookie still have to fit. Thanks Samantha_Lane and No_Cheetah in the forum.
- **Windows:** the web page's "Starts at login" check read the scheduler's answer as UTF-8.
  On a German Windows it comes in the console's code page ("ä" is byte 0x84), which ended in
  a `UnicodeDecodeError` in the console. It is read in that code page now, and an odd byte
  never stops anything. Thanks No_Cheetah.
- **`setup` on Windows:** in the classic PowerShell window Ctrl+V does not paste into the
  hidden API-key prompt but types the control character ^V, so Intervals refused the "key".
  Control characters, line breaks and quotes a paste brings along are dropped now; the prompt
  says to paste with a right-click, and when too little arrived, it says so. Thanks Okocha in
  the forum.
- **A server briefly away:**
  - A failed look for new activities counts for the pace. During an outage the bridge
    tries again at the planned pace (at night every 30 minutes), not every minute.
  - Under systemd, `watch` treats a connection failure, a timeout or a 5xx as a warning,
    without a failed unit or an alert mail; a watch that keeps failing is still reported
    (health: "watch not running" after 3 hours).
  - The log says which server and why, e.g. `intervals.icu: too many 503 error responses`,
    instead of only `RetryError`.

Thanks @FrancescoCastaldi for each of these:

- A setting left empty (`BRIDGE_ACTIVITY_LOOKBACK_DAYS=`) means its default. Before, it
  stopped the bridge.
- A push message's title is one line: a line break in it made the push fail. The ntfy
  address and token may carry stray spaces.
- A FIT file may not declare more than 32 MB.

## 0.11.0 — 2026-10-13

Fewer requests for Intervals.icu, a button to look now – and a second review of the whole
code, every finding fixed.

Upgrading needs no change. systemd users: the `watch` command now decides itself when a look
is due, so the shipped watch timer starts it every minute again (copy it to take that over).
To keep looking every minute: `BRIDGE_POLL_SECONDS=60`.

### Added

- **A slower pace instead of none in quiet hours:** `BRIDGE_POLL_QUIET_SECONDS` – outside
  `BRIDGE_POLL_HOURS` the bridge looks this often instead of not at all (unset: not at all,
  as before). For an hour after a new activity it looks at the full pace again: a second
  session or the cool-down may follow.
- **Adaptive polling (beta):** `BRIDGE_POLL_MODE=adaptive` learns from the archive when your
  activities usually end – per weekday and hour, the last twelve weeks, recent weeks counting
  most – and looks at the full pace only then, every few minutes around those hours, every
  30 minutes at unusual times. It never looks faster than `BRIDGE_POLL_SECONDS` and never
  outside `BRIDGE_POLL_HOURS`; with fewer than 15 activities in the archive it keeps the full
  pace. Its aim: as few requests for Intervals.icu as possible without making you wait.
  Feedback welcome.
- **Check now** on the web page: looks at once, and at the full pace for the hour after.
- The web page shows when the bridge looks and why; its settings page sets the pace, the
  hours, the quiet pace and the adaptive mode. Home Assistant app and Unraid template: the
  new options.

### Changed

- `watch` (the systemd timer's command) keeps to `BRIDGE_POLL_SECONDS` like `run` does,
  5 minutes by default; a `watch` that is not due ends at once, without a request.
- Each FIT file's CRC is checked once instead of three times: about 40 % less CPU per new
  activity, nothing skipped (noticeable on a Raspberry Pi; thanks @Michael.0000).

### Fixed

A second review of the whole code (an independent AI review, each finding checked against
the code and reproduced) found ways a rare failure could cost data. None is known to have
happened; all are closed:

- **Swap mode:**
  - Garmin's copy is deleted only once the athlete's values (RPE, notes, typed fields …)
    read back from the original. Before, a failed transfer still deleted the copy.
  - The comments are asked again right before every delete, and a delete tried again later
    happens only while Intervals still lists both the copy and the original. Before, a retry
    could delete a copy that had got a comment, or one whose original had been deleted by hand.
  - An upload whose answer got lost is never sent again; an original uploaded before is
    taken up instead of uploaded twice.
  - Automatic swaps leave copies alone whose intervals count as edited (`swap <id> --apply`
    still does it, with a note).
  - A typed 0 goes over. Fields Intervals computes from the file keep the original's value
    instead of the copy's filtered one.
  - One swap at a time: the watch, the full runs and `swap` by hand share a lock.
  - A workout not paired again is tried again.
- **Wellness:**
  - A read in which one Garmin endpoint failed keeps what the archive had for it. Before,
    it replaced the archive.
  - A day with such a passing failure is final only after three reads.
  - A write to Intervals that failed is tried again, the evening's corrections included.
    Before, a day written in the morning was never written again.
  - A Health Snapshot check that failed is done again.
- **Backup mode:**
  - The day's original files are asked again after an error, and once more when Garmin said
    "none" before a late watch sync.
  - A read with failed endpoints counts only once they came.
- An empty FIT download is refused (before, it counted as the original and the activity as
  done for good), and the size limit holds for plain FIT downloads too.
- **Kinder when something is wrong:**
  - A full run that keeps failing (Intervals down, say) waits 5, 10, 20 … minutes before
    the next try. Before, it started again every minute, and no poll came in between.
  - When Intervals answers 429, the whole run pauses for as long as it asks, a date in
    `Retry-After` included. Before, the 429 was sometimes booked against a single activity
    or day, and the Intervals client retried after at most 30 seconds.
  - There is no health probe during such a pause.
  - An upload Intervals refused (4xx) is no longer left "pending" for good.
- **Looking for new activities:**
  - Upload mode counts the full run's look at Garmin and makes the hour after an upload
    fast. Since this release's new polling, it had looked half as often again as before.
  - `run` wakes when a look is due, so a 90-second pace means 90 seconds (it meant 120).
  - *Check now* right after a look waits half a minute, so pressing it again and again
    does not hammer Intervals. The status page shows the pace `run` actually uses, and
    says when *Check now* looks only once (outside `BRIDGE_POLL_HOURS`).
  - The pace is measured from the start of each look, not its end.
  - Health no longer reports "watch not running" while `BRIDGE_POLL_HOURS` are closed. A
    slow quiet pace stretches the limit. The status page counts the 30-minute full runs as
    alive.
- An activity whose retry falls after it left the 4-day scan window is retried by its id.
  Before, it stayed failed for good and made the scan run every 30 minutes instead of every
  2 hours.
- Garmin's short activity list falls back to the full one when its 100th activity is on the
  first day asked for, so that day's earlier ones are not missed.
- `health` in backup mode, and `backfill --wellness-files` / `--archive-only`, no longer
  ask for an Intervals key.
- Tests can no longer reach the internet. A few of them had been sending dummy requests
  to intervals.icu unnoticed.
- **The web page:**
  - A request gets 20 seconds. At most 16 are served at once, and further connections are
    closed. A negative or broken length is refused before anything is read.
  - Password guesses take turns, so guessing in parallel is no faster than one at a time.
  - Behind an HTTPS reverse proxy (`X-Forwarded-Proto: https`) the session cookie is
    `Secure`.
- **Settings:**
  - A value with a line break is refused, so a form field can no longer add a setting of
    its own. Values that start and end with a quote, or with a space, are saved quoted and
    read back unchanged.
  - Two saves at once (a double click) take turns and use a fresh temporary file each, so
    no setting is lost.
  - A setting the bridge could not start with (an SMTP port of 65536, say) is not kept, and
    the page says why. Before, it locked out the web page and stopped the bridge from
    starting.
  - `BRIDGE_POLL_HOURS` is read strictly: `6:99` or `24-0` are errors, `22-24` works.
- Log files stay readable by their owner only after a rotation too, in a private folder.
- **Enriching:**
  - A stream script counts only when it does nothing but copy one record field (scaled by
    constants or not). Before, a script with a condition, a value changed before it is
    written, or a second field was read as the plain form, and the stream got wrong values.
  - Where the filtered copy lacks a field's source, only Intervals' `0` placeholder, or the
    value the bridge itself wrote, is replaced. A value typed in by hand stays. Before, any
    value was replaced, again whenever the field definitions changed.
  - A long-running `run` reads the athlete's field definitions again for every full run, so
    a newly added field or stream no longer waits for a restart.
  - The activity whose external id names the Garmin activity wins, wherever it is in the
    list. A look-alike counts only when start and duration agree and it is the only one;
    two recordings of the same session, watch and Edge, are no match.
  - `gap` keeps Intervals' copy for later enrichment only when it is exactly that
    recording's.
  - Streams are not written when nothing can check their alignment and the original starts
    at another second than Intervals' copy.
- The web page asks pypi.org for a new version once a day, as documented (it was every six
  hours while the page was open). The morning wellness check's ten-minute spacing is
  measured on the bridge's own clock.
- Home Assistant app: taking over a copied data folder keeps the app's own form settings,
  whatever the folder brought along. The empty database of an earlier start is set aside
  (`bridge.db.before-takeover`) instead of deleted.

### Documentation

- PRIVACY.md says what an alert carries: push messages carry a headline, e-mails the details
  too. It says what the bridge deletes (swap mode only), and no longer describes webhooks,
  which are not built. README and the Windows/Mac guides no longer promise "no deletions"
  without naming swap mode.
- The field mapping guide explains which existing values are replaced, which stream scripts
  count, and the limit of the Health Snapshot correction: a second HRV or resting-HR source
  whose value equals a snapshot's is put back to the night's too.

## 0.10.3 — 2026-10-13

The Home Assistant app's first real install, fixed.

### Fixed

- Home Assistant app: the web page in the sidebar showed "refused to connect" – it forbade
  every frame, Home Assistant's own included. Behind ingress Home Assistant may frame it now
  (same origin only); everywhere else framing stays forbidden. Thanks @DarKen.
- Home Assistant app: a data folder copied to `share/garmin-bridge` after the app's first
  start was never taken over (that start had left an empty database). It is taken over now
  as long as the app has no Garmin session and no archive of its own – once, never over them.

## 0.10.2 — 2026-10-13

Kinder to Intervals.icu: a poll every 5 minutes, and a break when it asks for one.

Upgrading needs no change. To keep polling every minute: `BRIDGE_POLL_SECONDS=60` (please
only if you really need it). systemd users: the shipped watch timer now runs every 5 minutes;
copy it again to take that over.

### Changed

- **A poll every 5 minutes by default** instead of every minute (`run`, autostart,
  containers, the Home Assistant app, the shipped systemd timer) – Intervals.icu asked
  self-hosted tools not to poll every minute. New activities arrive within minutes.
- **A break when Intervals asks for one:** an HTTP 429 pauses the polls and full runs for its
  `Retry-After`, at least 15 minutes; the systemd timers skip their runs meanwhile.
- The container image's default command is `run` (the bridge keeps running, a dry run until
  the command says `--apply`) instead of a one-time dry `sync`. Every template set `run`
  already.

### Documentation

- A current [roadmap](docs/ROADMAP.md); the rules contributions keep are in CONTRIBUTING.md
  (the planning notes of the first day, `docs/PLAN.md`, are retired to the git history).
- The README lists every command, `run`, `reset-pending` and `snapshot-account` included.

## 0.10.1 — 2026-10-13

The bridge as a Home Assistant app.

### Added

- **Home Assistant app** (thanks @DarKen): add this repository to Home Assistant's app store;
  settings in a form (mode, swap, advice, alerts, poll hours …), the web page with the Garmin
  sign-in in the sidebar through ingress – only Home Assistant's proxy is let in, its users
  are signed in already, every link lives under the ingress path. A data folder copied to
  `share/garmin-bridge` is taken over on the first start. `docs/HOME_ASSISTANT.md`.
- The settings of an app's form (`/data/options.json`) cover mode, swap, poll hours and
  interval and the backup interval too.

## 0.10.0 — 2026-10-13

Backup mode – your Garmin data in your own folder, no Intervals needed – a fuller wellness
backfill, and a request counter that no longer scares anyone.

### Added

- **Backup mode** (`BRIDGE_MODE=backup`, `run --mode backup`, a choice in `setup`): your
  Garmin data in your own folder, no Intervals needed – every activity's original file
  with Garmin's summary and extras, each day's wellness (all endpoints and the watch's own
  wellness files) once it is final and again three days later, the account weekly; a run
  every 12 hours (`BRIDGE_BACKUP_HOURS`). `backup --from DATE` fills in the past, next to
  a running bridge. `docs/BACKUP.md`.

### Changed

- A wellness backfill also reads endurance & hill score and race predictions by default
  (15 instead of 12 requests per day; `--endpoints essential` for the old set). Thanks
  @Jetty. For days backfilled before: `--endpoints endurance_score,hill_score,race_predictions
  --force-wellness`.
- Swap mode's wording says plainly that the deleted copy is the one in Intervals – nothing
  on Garmin Connect is ever touched (thanks @DarKen).

### Fixed

- The daily summary ("last 24 h … Garmin requests", web page and health log) counted far
  too many Garmin requests for `run`: every minute's poll recorded the whole request count of
  the last full run again (it shares that Garmin session) – 50 real requests showed up as
  2000. Only the count was wrong, not the requests. Thanks @Jeroen_Doesburg.

## 0.9.1 — 2026-10-12

Poll less, or only in certain hours.

### Added

- `BRIDGE_POLL_SECONDS` and `BRIDGE_POLL_HOURS` (thanks @Michael.0000): poll less often,
  or only in certain hours (`10-18`, `6-9,16-22`, `22-6`). Outside them `run` skips its
  polls and `watch` does nothing; the half-hourly full runs go on, so activities and last
  night's wellness still arrive.

## 0.9.0 — 2026-10-12

Swap mode: Garmin's filtered copy out, the original in – so Intervals holds the complete
file and "Reprocess file" keeps everything. Off until you switch it on.

### Added

- **Swap mode** (`BRIDGE_SWAP=true`, off by default): the official import stays on as
  the trigger; within a minute the bridge uploads the device's original, carries name,
  description, paired workout, type, RPE, feel, tags, gear and flags over, and deletes
  Garmin's filtered copy. Intervals then holds the complete file – *Reprocess file*
  keeps everything, and it is your own upload, not Garmin-sourced data. Guarded: only
  Garmin's import, within `BRIDGE_SWAP_HOURS` (48), never with comments or hand-edited
  intervals, upload first and delete last, a failed delete is tried again.
  `swap <id or link> [--apply]` for one activity by hand. Values of custom fields
  without a script (the logged intake, what you typed) go over too. `setup` asks, the
  web page has a switch.

### Changed

- `enrich <id> --apply` (and the web page's *One activity again*) also puts the logged
  intake back (`GarminFluidIntake`, `GarminCaloriesConsumed`, from the archived summary):
  Intervals' *Reprocess file* empties every field the file does not fill – in both modes.

## 0.8.1 — 2026-10-12

One activity again, the easy way – thanks @DarKen.

### Changed

- `enrich` needs only the Intervals activity: `enrich <id or link> --apply` (id
  `i12345678` or the activity's link). It compares with what Intervals holds now (also
  when the bridge had finished with it), rewrites its own streams, and works next to a
  running bridge
  (`run`, a container) instead of stopping at "Another bridge instance is running".
  The use: Intervals' *Reprocess file* re-reads its own filtered copy and drops what
  the bridge added; a new custom field or stream for an older activity.
- The web page's *Actions* do the same ("One activity again"), showing first what the
  activity gets.
- Upload mode puts the Garmin gear on the uploaded originals too (it did only in enrich
  mode).

### Documentation

- *Reprocess file* and how to undo its effect (README, guides); Synology on older DSM
  with the Docker package instead of Container Manager; switching an installation from
  enrich to upload mode, step by step (`deploy/README.md`).

## 0.8.0 — 2026-10-12

Set up by answering questions, run in the background without a window, sign in to
Garmin in your browser – also on a NAS – and get an e-mail or a push message when the
bridge needs you.

Upgrading needs no change: systemd units and containers keep working as before.
Windows and Mac users who followed the earlier guides can run `setup` once in their
bridge folder; it takes over settings, Garmin session and data and replaces the
hand-made logon task / launch file. Container users: the image now serves an optional
web page (`BRIDGE_UI_PORT`, `BRIDGE_UI_PASSWORD`).

### Added

- `setup`: interactive setup – Intervals API key (checked, never shown), time zone,
  Garmin sign-in with MFA, gear, ImReady4 (only when its field exists), the trend
  advice, charts, a trial run that writes nothing, then the start in the background.
  Saves after every step; run it again to change anything.
- `autostart [--status | --remove | --dry-run]`: runs `run --apply` at every login –
  a Task Scheduler task for your own account on Windows (`pythonw.exe`, no window, no
  admin rights, no 72-hour limit, also on battery), a LaunchAgent on the Mac, a
  systemd user service on Linux.
- Settings from `~/GarminBridge/.env` (what `setup` writes) when there is no `.env`
  in the working folder: commands work from any terminal. Global `--env-file PATH`.
  Relative paths in a settings file count from its folder.
- `BRIDGE_LOG_FILE`: a log file, 5 MB × 3; also catches a broken setting.
- Update hint: once a day the health run asks pypi.org for the newest version and
  logs how to update (`BRIDGE_UPDATE_CHECK=false` turns it off).
- When Garmin's session ends, a bridge running with `--apply` puts one note in the
  Intervals calendar ("Garmin bridge: Garmin login needed"), once per episode, never
  deleted by the bridge (`BRIDGE_INTERVALS_NOTES=false` turns it off).
- Alerts by e-mail (through your own mailbox, servers of the common providers built in)
  and/or push message (ntfy): when Garmin wants a new sign-in (once per episode) and
  when the daily health check finds something that needs a person (at most once a day).
  `setup` and the web page set them up with a test message; `notify-test`.
- `ui` and `BRIDGE_UI_PORT`: the bridge's web page – status in plain words, Garmin
  sign-in with MFA (a waiting bridge goes on within a minute), settings, gear and chart
  plans with a confirm button, today's training advice, the log. Local with a random
  key in the link; on the network only with `BRIDGE_UI_PASSWORD`. Standard library only.
- Settings from a Home Assistant add-on's `/data/options.json` (`BRIDGE_OPTIONS_FILE`)
  when there is no settings file.
- Unraid container template (`deploy/unraid/`, `docs/UNRAID.md`).
- A data folder the container cannot write to is reported in words, with the fix.

### Changed

- `compose.yaml` keeps the bridge running (`run`, a dry run until you make it
  `run --apply`; restarts with the machine). Cron users schedule `compose run` as before.
- Synology: a project file to paste instead of clicking a container together, Garmin
  sign-in on the web page instead of the container terminal (`docs/SYNOLOGY.md`);
  Windows and Mac guides are three steps now.
- The log file is readable by its owner only.

## 0.7.1 — 2026-10-12

New shoes in Garmin Connect reach Intervals by themselves.

If you set up gear with `gear --create --apply` before this version, run it once more
(`gear --create --include-retired --apply`): that is what lets the scheduled runs create
new gear from now on.

### Changed

- `gear --create --apply` is remembered: from then on the scheduled runs also
  create gear that appears in Garmin Connect later (a new pair of shoes) and
  put it on its activities; `gear --apply --no-create` stops that. A later
  `gear --apply` without `--create` keeps it.

### Documentation

- ImReady4's advice without a Garmin watch: `imready4` needs Intervals only,
  scheduled once a morning (`docs/IMREADY4.md`).

## 0.7.0 — 2026-10-12

Strava-first activities enriched at once, a calmer second training advice to compare
with ImReady4's, and guides for Synology and a Windows that blocks unknown programs.

Upgrading needs no change to the configuration; the trend advice stays off until
`BRIDGE_HRVTREND_ENABLED=true`. Windows users: start the bridge with
`py -m garmin_intervals_bridge …` (also in `run-bridge.cmd`).

### Added

- **Experimental HRV trend advice** (off by default, `BRIDGE_HRVTREND_ENABLED`):
  a second advice in a field of its own, `HRVTrendAdvice` (Rest / LIT /
  Planned), from the 7-day ln(rMSSD) mean against a 60-day normal range (±0.5
  SD), the night's average heart rate and a two-bad-nights rule – the way the
  HRV-guided training studies judged the trend (Plews, Kiviniemi, Vesterinen,
  Javaloyes, Nuuttila). `HRVTrendCV` holds the week's coefficient of
  variation. The bridge creates both fields; `TrainingAdvice` is never
  touched. `hrvtrend` previews, compares with ImReady4 (`--compare`) and fills
  the past (`--apply`). See `docs/HRV_TREND.md`.

### Changed

- ImReady4 and the trend advice share their write and once-a-morning rules
  (`advice.py`); ImReady4's behaviour is unchanged.
- An activity the watch first saw as Strava's copy and that Intervals then
  replaced with Garmin's is enriched within the minute, no longer only by the
  next full scan (up to two hours later).
- The `gear` plan names retired Garmin gear that `--create` leaves out, and
  how to add it (`--include-retired`).

### Documentation

- A step-by-step guide for Synology NAS (Container Manager), after @DarKen's
  write-up: the container, the Garmin login in its terminal while it runs, gear,
  the one-off history backfill, updating (`docs/SYNOLOGY.md`).
- The Windows guide starts the bridge with `py -m garmin_intervals_bridge`
  everywhere, `run-bridge.cmd` included: Windows' Smart App Control blocks the
  unsigned `garmin-intervals-bridge.exe` launcher pip creates (issue #5);
  Python itself is signed.

### Fixed

- Intervals' rate limit (HTTP 429) no longer ends a wellness write: the same
  values are sent again after the wait Intervals asks for, and filling a range
  of days (`imready4` / `hrvtrend --apply`) pauses briefly between writes.

## 0.6.0 — 2026-10-12

ImReady4's training advice, written for you each morning – no more MATLAB Mobile step.

Upgrading changes nothing until you switch it on: `BRIDGE_IMREADY4_ENABLED=true` (systemd env file,
`-e` for a container, `.env` on Windows and the Mac), with the `TrainingAdvice` wellness field ImReady4
uses. `garmin-intervals-bridge imready4` shows today's advice first; `imready4 --from DATE --compare`
compares it with the values the field already holds.

### Added

- **ImReady4 training advice, without the morning MATLAB step** (optional, off
  by default): with `BRIDGE_IMREADY4_ENABLED=true` the bridge calculates
  ImReady4's advice (Rest / LIT / Planned / HIT) once last night's HRV and
  resting HR are in Intervals and writes it into the existing
  `TrainingAdvice` field – an independent implementation of the script's
  scoring (4.43): 20·ln(rMSSD) and resting HR as z-scores against the last 30
  days with the population SD, ImReady4's zones. Intervals requests only;
  only an empty field is written, never a locked day, nothing without the
  night's values or 14 measured days; read back and done once a day.
  `imready4` previews a day, compares a range with the values already there
  and fills days without advice (`--apply`, `--overwrite`). Agrees with the
  script's reference results on 30 of 30 days and with 1,196 of 1,225 days on
  the reference account. See `docs/IMREADY4.md`.

## 0.5.2 — 2026-10-12

Gear picked in the app after the run, and the version in the log.

### Changed

- `run` names its version in the first log line (`garmin-intervals-bridge
  <version> running …`), so a container's log shows which image is running.
- Gear picked in the Garmin Connect app after the run reaches Intervals: the
  activity's gear is read once more half a day later, together with the
  logged fluid and food (one Garmin request per activity), and the gear sync
  takes it from there. Gear chosen on the watch arrived already.

## 0.5.1 — 2026-10-12

Windows works again, and the day boundary is your own.

### Fixed

- Windows: every command stopped at once with `ZoneInfoNotFoundError: No time
  zone found with key Europe/Vienna` – Windows has no time zone database Python
  can read. The bridge now brings one (`tzdata`).

### Changed

- Without `BRIDGE_TIMEZONE` the day boundary is this computer's own time zone
  (via `tzlocal`), no longer Europe/Vienna for everyone. **Containers** have no
  time zone of their own: set `BRIDGE_TIMEZONE` there (e.g. `Europe/London`),
  otherwise the bridge uses UTC – it says so at the start of `run` and in the
  daily health digest.

## 0.5.0 — 2026-10-11

Your Garmin gear on the Intervals activities.

Upgrading needs no change to the configuration. `gear` is a separate command:
run it once without `--apply` to see the plan, then with `--apply` (and
`--create` if your gear exists only in Garmin Connect); from then on the
scheduled runs keep the last week in line.

### Added

- **Gear:** `gear` puts Garmin's gear (bikes, shoes, skis …) on the Intervals
  activities, from the local archive – no Garmin request, nothing removed,
  nothing written to Garmin. Gaps are filled; where both sides differ,
  `--prefer intervals` (default) keeps Intervals' assignment (its auto-assign
  rules or your corrections), `--prefer evidence` takes Garmin's only with
  proof (the gear not bought yet or retired on that day, or the bike's own
  sensors – Di2, power meter by serial number – missing from the recording),
  `--prefer garmin` always takes Garmin's. Gear is paired by name or `--map`;
  missing gear is created with `--create`. Runs next to a running bridge
  (`docker exec`).
- **Gear totals:** Intervals computes a gear's recount but does not store it,
  so totals that drifted (reassignments by hand) stayed off. After writing,
  the bridge stores the recount for the touched gear and their components;
  `--recalc` for all paired gear. The plan lists activities that carry gear
  from before its purchase date (Intervals does not count those).

## 0.4.0 — 2026-10-11

More of the morning, what you drank and ate per activity, quicker recovery
when Garmin isn't ready right after a sync, and a guide for the Mac.

Upgrading needs no change to the configuration; the new activity fields are
created by the bridge. To fill fluid and food for past activities from the
local archive (no Garmin requests): `backfill --scope activities --from
2026-01-01 --intake --apply`.

### Changed

- **More of the morning.** Recovery time, acute load, endurance and hill
  scores, cycling VO₂max, fitness age and race predictions now arrive with the
  morning read, as Garmin reports them at wake-up, instead of the day after;
  the day's final read replaces them with the evening's values. Five more
  endpoints in the morning read: about 80 Garmin requests a day instead of 75.
- `GarminSleepSpO2Avg` and `GarminSleepRespirationAvg` are written in the
  default profile again (an AI coach reading Garmin's names finds them).
- A failed activity is retried after 10 minutes the first time, then after
  an hour, 6 hours, a day and a week (it was an hour first). Right after the
  watch syncs, Garmin sometimes answers with a server error for an activity
  it serves fine minutes later.
- Warnings show the HTTP status next to the error type, e.g.
  `failed with GarminConnectConnectionError (HTTP 503)`.

### Added

- **Fluid and food per activity:** what you log in Garmin (`waterConsumed`
  in ml, `caloriesConsumed` in kcal) goes into the activity fields
  `GarminFluidIntake` and `GarminCaloriesConsumed`, created by the bridge.
  The summary is read once more half a day after the activity (one request
  per activity); `backfill --scope activities --from DATE --intake` fills
  the past from the archive without asking Garmin.

### Fixed

- `health` no longer alerts "weight, bodyFat stopped arriving" after two days
  without stepping on the scale. The dropout check now looks only at finished
  days (the morning's file for today has no weigh-in yet) and only at what the
  device measures by itself, not at what you log or start (weight, food,
  drink, Health Snapshots).

### Documentation

- A step-by-step guide for the Mac (`docs/MAC.md`), like the Windows one:
  Python from python.org, the bridge in its own folder, and a LaunchAgent
  that keeps it running in the background after login.
- README: "Use it with an AI coach (MCP)" with the sister project's install
  channels (PyPI via `uvx`, Docker Hub, Claude Desktop bundle, MCP Registry).
- A project icon in the style of the sister project's: the Futureweb Intervals
  MCP's bars and endpoints, here as a bridge deck between two endpoints carried
  by the bars as piers (`docs/assets/icon-bridge*`, shown above the README).

## 0.3.1 — 2026-10-10

Easier diagnosis next to a running container.

### Added

- `--version`.

### Changed

- `gap` takes no lock: it only reads (and caches the two files it compares),
  so it can diagnose an activity next to a running `run` container.

## 0.3.0 — 2026-10-10

The night's values within minutes of the morning watch sync, a quarter of the
Garmin requests, and a mirror that now includes what the watch itself
recorded: the original wellness files of every day, Health Snapshots among
them, which Intervals now shows too.

Upgrading: systemd users add `--activity-interval 120` to the 30-minute
unit's `ExecStart` (the copy in `deploy/systemd/` has it). The first run
takes over the new schedule on its own. To mirror the past once:
`backfill --scope wellness --from 2020-01-01 --wellness-files --pause 3`,
`backfill --scope activities --from 2020-01-01 --archive-only --pause 3`
(adds Garmin's splits) and `snapshot-account --history-from 2020-01-01`.
If Intervals' Garmin settings import SpO2, untick it: the official
integration only ever delivers it from Health Snapshots.

### Changed

- **Wellness is read on evidence, not on a clock.** Last night's values
  (sleep, SpO₂, respiration, sleeping HR, HRV detail, sleep stages, Training
  Readiness, skin temperature) reach Intervals within about ten minutes of
  the morning watch sync instead of up to four hours later. The watch checks
  Intervals' record for today every ten minutes, which costs no Garmin
  request, and reads four Garmin endpoints once the official integration has
  delivered the sleep; Training Readiness gets two more tries if it lags. A
  finished day is read in full once the device has synced after it ended
  (proven by Garmin's last-sync time), so its totals are complete; a day
  without any sync is read anyway at 20:00 the day after. Without the
  official wellness sync, Garmin is checked at a few fixed morning times.
- The scheduled runs ask Garmin far less: no more four-hourly re-reads of
  today and yesterday, no re-read of the day before yesterday, no login on
  runs with nothing to do, and in enrich mode the Garmin activity list is
  scanned every two hours (`sync --activity-interval`, also in `run`); the
  watch enriches new activities in between. About 75 requests on a normal
  day instead of about 310.
- Manual container builds move `latest` only when asked; a release always
  does. The tag of a manual build is validated before it reaches the shell.

### Added

- **The device's original wellness files.** Every finished day's ZIP of the
  watch's own wellness FIT files is mirrored to `wellness-files/<day>.zip`
  with its final read (one request a day): all-day heart rate, respiration
  per minute, stress, SpO₂ readings, overnight HRV, sleep, skin temperature,
  and Health Snapshots, which exist nowhere else. An index next to it lists
  the files (each CRC-checked) and summarises every Health Snapshot (heart
  rate, RMSSD and SDRR, respiration, SpO₂, stress). `backfill --scope
  wellness --wellness-files` fetches the past.
- Garmin's own splits of every activity (typed splits and split summaries)
  in the activity extras; `backfill --archive-only` adds them to older
  archive entries without fetching anything else again.
- **Health Snapshots in Intervals**: the day's first snapshot (heart rate,
  RMSSD, SDRR, respiration, SpO₂, stress) in `GarminSnapshot…` fields with
  a new chart. Where the official integration writes a snapshot into
  resting HR, HRV or SpO₂, the night's value is put back, on the same day
  (one read of today's files when Intervals' HRV moves away from the
  night's); that is the only case besides a filtered file in which the
  bridge replaces a value.
- More of the night: lowest SpO₂, lowest and highest respiration, Body
  Battery change during sleep and Garmin's HRV baseline band, all from the
  archive (the HRV and SpO₂ charts show them).
- The container image is also on Docker Hub,
  `futurewebat/garmin-intervals-bridge`, for NAS container managers that
  only know Docker Hub.
- The account snapshot also keeps goals, gear defaults, training plan
  details, the calendar of scheduled workouts, Garmin's FTP (latest and
  daily history, cycling and running), running tolerance and the activity
  type table; `snapshot-account --history-from DATE` reaches back once.

### Fixed

- The regular enrich and upload runs now archive Garmin's summary, weather,
  gear and exercise sets of every activity they handle. Before, only
  `backfill --archive-only` did, so a mirror built once drifted as new
  activities came in (the recording was kept, the rest was not). Extras that
  Garmin has not attached yet to a fresh activity are asked for again on the
  next run instead of being archived as empty.
- Exercise sets are also fetched when the activity comes from the detail
  endpoint (`activityTypeDTO`), not only from the list.

### Documentation

- README links the sister project, the
  [Futureweb Intervals MCP](https://github.com/futureweb/intervals-mcp-server):
  it lets ChatGPT, Claude and other MCP clients read and analyse every field
  and stream the bridge writes. A table maps the bridge's data to the MCP
  tools that read it.

## 0.2.1 — 2026-10-09

The day Garmin's new partner terms surfaced: Intervals expects to have to
block Garmin-sourced data in its API; files an athlete uploads are expected
to stay accessible. This release makes the bridge's upload mode the
first-class answer and completes the local mirror.

### Added

- **Upload mode, first-class and live-verified.** `run --mode upload` polls
  Garmin every ten minutes and uploads the original of every new activity
  as the athlete's own file; `backfill --scope activities --mode upload`
  does the same for the past; a 10-minute upload timer in `deploy/`.
  Intervals computes every custom field and stream from the complete file
  itself, nothing is flagged as edited.
- A complete local mirror: eight more daily endpoints in the archive
  (all-day heart rate, intraday steps and floors, Body Battery and all-day
  events, four-week load balance, resting HR course, daily training status),
  `--endpoints` takes a list of keys to add to days fetched earlier,
  `backfill --scope activities --archive-only` downloads every original FIT
  plus Garmin's summary, weather, gear and exercise sets without touching
  Intervals, and `snapshot-account` archives profile, settings, devices,
  zones, gear, personal records, badges, workouts and training plans.
- Container image on ghcr.io (amd64 + arm64), built by GitHub Actions on
  every release; compose pulls it.
- Monthly `snapshot-account` timer in `deploy/`.
- README: legal note (your account, your data, Garmin's terms, trademarks),
  how login works in the container, screenshots.

### Changed

- Readiness: the score is the morning's, recovery time and acute load are
  the day's last reading (a hard session shows its recovery on its own day);
  `GarminRecoveryTimeHours` backs the chart; `backfill --rewrite` replaces
  the bridge's own `Garmin…` values from the archive after such a correction.
- VO₂max is written once the day is over, weigh-ins the same day, an
  unlogged hydration day stays empty, floors are whole numbers.
- Weight in the charts as a 7-day average; daily weigh-ins as dots.

### Fixed

- Chained FIT files (two complete files back to back in one Garmin
  original) are accepted and decoded together.
- A 4xx answer from a Garmin endpoint that did not exist for an old date no
  longer counts as an outage; a port number in an error message is no longer
  read as an HTTP status.
- The scheduled sync does the free scope while a backfill holds the other,
  instead of failing (and alerting).

## 0.2.0 — 2026-10-08

First version used in anger. Everything below was verified against a live
Garmin and Intervals.icu account; see `docs/PLAN.md` (in the git history) for the evidence.

### Changed

- **Enrich instead of upload.** The default mode keeps the official Garmin
  import and adds to the imported activity what its filtered file lacks,
  via `PUT /activity/{id}` and `PUT /activity/{id}/streams`. Intervals
  de-duplicates uploads by file hash, so the v0.1 upload created a
  duplicate whenever the official import was on. Upload remains available
  as `--mode upload` for accounts with the import switched off.
- **Field definitions come from the athlete's own custom items**
  (`fit_session_field`, `fit_record_field`, single-field stream scripts,
  first-import conversions). Nothing Garmin-specific is hard-coded.
- **`fitparse` replaced by Garmin's official FIT SDK.** CRC is verified;
  unknown messages and fields keep their numeric IDs with sample values,
  which is where the stripped data lives.
- Custom wellness fields are written as **top-level keys**; v0.1.1 used a
  nested `customFields` object that the API does not have, so every custom
  write would have been ignored.
- Activity matching recognises the official sync's bare Garmin ID, manual
  uploads (`<id>_ACTIVITY.fit`) and the bridge's own `garmin:<id>`.

### Added

- `gap`: original vs. the copy Intervals holds, per activity.
- `enrich`, `watch` (one-minute poll, Garmin only on new activities),
  `backfill` (paced, resumable), `--refresh-own-streams`.
- Per-activity failure isolation with exponential backoff; a Garmin-wide
  block aborts the run without blaming an activity; uploads with unknown
  outcome stay pending.
- Native wellness fields `spO2`, `respiration`, `avgSleepingHR`,
  `floorsClimbed`, `weight`, `bodyFat`, and `kcalConsumed`,
  `carbohydrates`, `protein`, `fatTotal` from Garmin's nutrition log.
  `BRIDGE_WELLNESS_PROFILE` (`recommended` / `all`).
- Per-scope instance locks, so a long wellness backfill does not stall the
  activity watcher.
- Hardened systemd units (`deploy/`), container image smoke-tested with
  Podman, CI with ruff, pip-audit and pytest.

- `setup-charts`: nineteen private fitness charts for the synced values, using
  Intervals' real chart field ids (read from its app bundle), unique item
  indexes (otherwise the chart picker hides them), and completion of the
  bridge's own charts when fields appear later.
- Past days are re-read once after local midnight so finished totals do not
  wait for the throttle; default throttle 4 h.
- The watcher logs in to Garmin lazily: a poll that finds nothing new makes
  no Garmin request at all.

- `health`: daily probe of both services with a configurable stale window
  and alert mail; failure alerts for the timers (`deploy/`).
- `run`: the three timers in one long-running process, for Windows and
  anything without systemd; `.env` file support; file locks on Windows;
  `python -m garmin_intervals_bridge`. Step-by-step Windows guide.

### Fixed after the code review

- A Garmin outage or rate limit at login time was reported as "login
  needed" and, in the watcher, booked against the activity being processed.
  It now ends the run as a Garmin block, and `health` tells the two apart.
- The library's own retries (4 attempts per endpoint) are off; a day whose
  endpoints fail three times in a row aborts the run instead of trying the
  remaining twenty.
- `watch` exits 0 when the sync or a backfill holds the activities lock; it
  used to fail, which fired the alert unit and used up its throttle.
- Dry runs now count as Garmin reads for the throttle, and the first
  `--apply` maps the archived snapshot instead of fetching again.
- Yesterday is re-read once after midnight and then every second refresh
  period, older days once after midnight; refreshes within a day read only
  the measurement endpoints. About 160 instead of 450 wellness requests a day.
- `backfill --scope wellness --from-archive` completes the past from the
  local archive after the mapping gained fields, without Garmin requests.
- An activity that failed once and then succeeded no longer stays "failed"
  in `status` and `health`.
- Intervals `Retry-After` is capped at 30 s; custom items are read once per
  process; Intervals activity ids are validated before they enter a URL.
- Matching: a bare numeric `external_id` counts only for `GARMIN_CONNECT`
  activities; Garmin's timer duration is compared with moving and elapsed
  time; numeric-string select options are understood.
- The alert unit template was committed empty; `deploy/` now ships it with
  the install step for `gib-alert`.
- Streams are only written when a stream both sides have (heart rate, else
  cadence) lines up point by point after the same alignment; a shifted
  origin is caught instead of written.
- Activities enriched earlier are revisited when the athlete's field
  definitions change; the partner copy is re-read when the Intervals
  activity was replaced.
- Today's resting HR is left to tomorrow (Garmin revises it during the
  day); a short activity window costs one Garmin request instead of two;
  the enrich candidate list is fetched with a field list; FIT downloads are
  capped at 32 MB.

### Known limitations

- Writing streams sets `icu_intervals_edited` on the activity; the API
  does not reset it.
- Garmin's endpoints are private; the mobile login path may answer 429.

## 0.1.1 — developer preview

Original-FIT download and archive, upload mode with pending state,
wellness mapping, Docker, synthetic tests. Never live-tested.
