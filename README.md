<p align="center"><img src="https://raw.githubusercontent.com/futureweb/garmin-intervals-bridge/main/docs/assets/icon-bridge-128.png" alt="Garmin Intervals Bridge icon" width="128" height="128"></p>

# Garmin → Intervals.icu Bridge

**Garmin filters the FIT files it sends to Intervals.icu. This puts the data back — and syncs a lot more.**

**Set up in five minutes:** [Windows](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/WINDOWS.md) · [Mac](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/MAC.md) · [Synology](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/SYNOLOGY.md) · [Unraid](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/UNRAID.md) · [Home Assistant](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/HOME_ASSISTANT.md) · [Linux & Docker](https://github.com/futureweb/garmin-intervals-bridge#running-it)

- **Your Garmin metrics back** on every activity — Stamina, Recovery Time, VO₂max, Performance
  Condition, Training Effect, Sweat Loss … from the original file, nothing duplicated. The bridge
  never writes Intervals' training load.
- **The wellness the official sync misses** — night SpO₂, respiration, HRV details, sleep
  stages, Body Battery, stress, readiness, logged nutrition, endurance & hill scores, race
  predictions … and the past, backfilled.
- **Garmin's official Personal API** — with a key you create in Garmin Connect: no password, no
  MFA. Together with the sign-in the bridge uses both, and nothing is missing –
  [which data comes from where](https://github.com/futureweb/garmin-intervals-bridge#which-data-comes-from-where).
- **And more** — your Garmin gear (bikes, shoes, skis) on the activities, ImReady4's daily
  training advice, 25 ready-made charts, a web page, a note or push message when it needs
  you. It runs quietly in the background on your own computer, NAS or server.
- **Not on Intervals?** [Backup mode](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/BACKUP.md) keeps all your Garmin data
  – original activity files, every day's wellness, the watch's own files – in a folder of yours.

> **Why:** since late September 2026 Garmin strips its own metrics from the FIT files it
> hands to partners. The bridge fetches the original from Garmin Connect – through Garmin's
> official Personal API or with your own login – and completes the activity the official sync created — or, in
> [swap mode](https://github.com/futureweb/garmin-intervals-bridge#modes), puts the original file into it.

<p align="center">
<img src="https://raw.githubusercontent.com/futureweb/garmin-intervals-bridge/main/docs/images/activity-fields.png" alt="Activity fields filled from the original FIT: training effect, VO2max, performance condition, recovery time, stamina, sweat loss" width="900"><br>
<sub>An officially imported run after the bridge: Training Effect, VO₂max, Performance Condition, Recovery Time, Stamina at start/end, Sweat Loss — all stripped by Garmin, all back.</sub>
</p>
<p align="center">
<img src="https://raw.githubusercontent.com/futureweb/garmin-intervals-bridge/main/docs/images/activity-stream-ga-speed.png" alt="Grade-adjusted speed stream added to the activity" width="900"><br>
<sub>A custom stream (grade-adjusted speed) written into the same activity, aligned by timestamp.</sub>
</p>
<p align="center">
<img src="https://raw.githubusercontent.com/futureweb/garmin-intervals-bridge/main/docs/images/fitness-charts.png" alt="Fitness page with Garmin Bridge charts: sleep stages, stress and Body Battery, kcal consumed vs. burned" width="900"><br>
<sub>Three of the charts from the chart library: sleep stages, stress & Body Battery, intake vs. total burn.</sub>
</p>

Since the end of September 2026 the file Garmin hands to partners is not
the file your device recorded. (Garmin first switched the filter on in
March 2026, rolled it back after a week of protest, and switched it back
on half a year later.) The recording survives (power, heart rate, GPS, cadence,
developer fields); Garmin's own metrics do not. Open the same activity in
Intervals.icu and in Garmin Connect and you will miss Performance
Condition, Stamina, Recovery Time, VO₂max, Training Effect and Sweat Loss.
The original file you can download from Garmin Connect still has them.

This bridge is a small self-hosted service that:

- fetches the **original FIT** through Garmin's official Personal API or with your Garmin Connect sign-in, byte-identical to the browser export;
- finds the activity the **official sync already created** in Intervals.icu — the sync stays on, nothing is duplicated, deleted or recomputed;
- adds exactly **what Garmin stripped**, into the custom fields and streams *you* have configured (Stamina curve, Recovery Time, VO₂max, Performance Condition, Sweat Loss, Training Effect …);
- fills the **daily wellness values the official sync does not deliver**: night SpO₂, respiration, sleeping heart rate, Body Battery, HRV details, sleep stages, sleep need, bedtime and wake time against the bedtime Garmin recommends and its optimal sleep window, stress (average, maximum, time per level), readiness, floors, scale data — and your **logged nutrition** (kcal, carbs, protein, fat);
- can **backfill the past** (on the reference account SpO₂ had silently stopped arriving in mid-2025);
- reacts within minutes of the official import (it asks Intervals every 5 minutes – or, [adaptive](#how-often-it-looks), mostly around the hours you usually finish an activity), with Garmin contacted only when there is something new.

Everything is a dry run until you say `--apply`. Values that exist are never
overwritten unless they demonstrably came from a filtered file – apart from the
bridge's own derived values, such as the energy balance that follows your intake.

**Sister project:** the [Futureweb Intervals MCP](https://github.com/futureweb/intervals-mcp-server)
lets ChatGPT, Claude and any other MCP client read and analyse everything the bridge writes:
every custom activity field and stream, every native and `Garmin…` wellness field, with the
names and units of your own definitions. Install with `uvx futureweb-intervals-mcp@1.0.0b2`,
from Docker Hub or as a Claude Desktop bundle; [more below](#use-it-with-an-ai-coach-mcp).

**For the mountains:** [intervals-summits](https://github.com/futureweb/intervals-summits) finds the summits, huts and
passes on your activities, from any source and all your history, writes them into activity fields
and builds your own summit log. It runs next to the bridge with the same settings; with
`BRIDGE_NOTIFY_URL` the bridge tells it when there is something new.

## What gets synced

| | Activities (enrich mode) | Daily wellness |
| --- | --- | --- |
| **Source** | Original FIT from Garmin Connect | Garmin's daily endpoints (up to 30 of them) |
| **Target** | Your Intervals custom activity fields and custom streams, defined by you, read from your own definitions | Native Intervals wellness fields first, private `Garmin…` custom fields for the rest |
| **Examples** | Stamina / Potential Stamina streams, Recovery Time, VO₂max, Performance Condition, Sweat Loss, fluid and food logged with fluid balance and sweat rate, Aerobic/Anaerobic Effect, Stamina at start/end, EPOC, Training Load, grade-adjusted speed | SpO₂, respiration, sleeping HR, resting HR, HRV (+5-min high, 7-day avg), sleep seconds/score/quality/stages, Body Battery max/min/charged/drained, training readiness, recovery time, acute and chronic load and their ratio, stress (average, max, minutes in rest/low/medium/high, activity and unmeasured time), intensity minutes, floors, steps, hydration, sweat loss, weight, body fat, kcal consumed, total and active burn, carbohydrates, protein, fat (g and kcal), endurance & hill scores, fitness age, race predictions, VO₂max (run/bike) |
| **Rule** | Only what the partner copy lacks; aligned by timestamp; idempotent | Only empty values; locked days skipped; today's running totals wait until tomorrow, today's resting HR is the night's until then |
| **Archive** | Original + partner copy of every activity, Garmin's summary, weather, gear, splits | Raw JSON of every endpoint and the watch's original wellness files (Health Snapshots included), every day – today's from the morning on |

Verified end to end on one account (fenix 8, Edge 1040). The current version is the one on
[PyPI](https://pypi.org/project/garmin-intervals-bridge/); what changed when is in the
[CHANGELOG](CHANGELOG.md), where it goes next in the [roadmap](docs/ROADMAP.md).

### Which data comes from where

The bridge reads Garmin in two ways: with a **Personal API key** – Garmin's official interface for your
own data, a key you create in Garmin Connect ([how](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/PERSONAL_API.md)) – and with your **Garmin
Connect sign-in**, the way the Garmin Connect web page reads it. `GARMIN_SOURCE=auto` (the default) uses
what you have; with both, each takes its part:

| Data | Sign-in | Key | Both: from |
| --- | :---: | :---: | --- |
| New activities and their original FIT – all of Garmin's metrics | ✓ | ✓ | key |
| Activity extras: weather, splits, exercise sets | ✓ | – | sign-in |
| Gear (bike, shoes) on the activities | ✓ | – | sign-in |
| Daily summary: resting HR, steps, floors, calories, stress, intensity minutes, Body Battery | ✓ | ✓ | key |
| HRV: night average, 5-minute high, 7-day average, baseline | ✓ | ✓ | key |
| Sleep: duration, score and quality, stages, sleeping HR, SpO₂, respiration, stress | ✓ | ✓ | sign-in |
| Sleep: skin temperature deviation, overnight Body Battery change | ✓ | – | sign-in |
| Nutrition | ✓ | ✓ | key |
| Hydration (the sweat loss: sign-in only) | ✓ | ✓ | sign-in |
| Weight and body fat; fitness age | ✓ | ✓ | sign-in |
| Blood pressure | ✓ | – | sign-in |
| Training Readiness, recovery time, acute and chronic load | ✓ | – | sign-in |
| VO₂max (running, cycling) | ✓ | ✓ | sign-in |
| Endurance and hill scores, race predictions | ✓ | – | sign-in |
| Health Snapshots and the watch's own wellness files | ✓ | – | sign-in |
| Account backup: devices, records, workouts, training plans | ✓ | – | sign-in |

With both, an expired sign-in doesn't stop what comes through the key, and while the key needs replacing,
the sign-in brings the shared data.
Field by field: [docs/FIELD_MAPPING.md](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/FIELD_MAPPING.md) (column *Key alone*).

## How it works

1. **Original FIT.** `garminconnect` downloads the activity's original
   export; the ZIP is unpacked in memory, the FIT is CRC-checked with
   Garmin's official FIT SDK and archived unchanged.
2. **Match.** The Intervals activity is found by `external_id` (the official
   sync stores the Garmin activity ID) or, failing that, by source, start
   time (±120 s) and duration (±5 %). Anything ambiguous is left alone.
3. **Gap.** The file Intervals received (`GET /activity/{id}/file`) is
   decoded next to the original. What only the original carries is the gap:
   whole message types, record fields (stream candidates), session fields
   (scalar candidates), developer fields, and Garmin-internal numeric IDs.
4. **Write back.** *Your own custom items* say what to write and from where.
   Intervals fills custom activity fields and custom streams from the FIT
   itself, and every definition names its source (`fit_session_field:
   "140.9"`, `fit_record_field: "stance_time"`, or a one-line script reading
   `m.f_138`), plus an optional first-import conversion. The bridge reuses
   those definitions verbatim: same fields, same source, same units, nothing
   Garmin-specific hard-coded. Scalars go through `PUT /activity/{id}`,
   streams through `PUT /activity/{id}/streams`, aligned to the activity's
   `time` stream by timestamp.
5. **Never overwrite real data.** An existing value is replaced only when
   its FIT source is present in the original and absent from the partner
   copy; then it cannot have come from data (Intervals stores `0` for a
   stripped source). A second run writes nothing.

Garmin does not filter every activity. The gap is measured per activity
and never assumed.

## Quick start

**On your own computer** (Windows, Mac, Linux desktop), Python 3.12 or newer:

```bash
pip install garmin-intervals-bridge          # Windows: py -m pip install garmin-intervals-bridge
garmin-intervals-bridge setup                # Windows: py -m garmin_intervals_bridge setup
```

On Linux (and with Homebrew's Python on a Mac) pip refuses to install into the system's
Python – never use `--break-system-packages`; give the bridge its own environment instead:
`pipx install garmin-intervals-bridge`, or `python3 -m venv ~/GarminBridge/venv`, then
`~/GarminBridge/venv/bin/pip install garmin-intervals-bridge` and
`~/GarminBridge/venv/bin/garmin-intervals-bridge setup` (Debian/Ubuntu: `apt install
python3-venv` first). The autostart uses that environment.

`setup` asks for the Intervals API key (checked on the spot), confirms the time
zone, signs in to Garmin (MFA supported), offers gear, charts, the training
advice, the swap and the virtual-ride merge, shows a trial run that writes nothing and, on your yes, starts the bridge
in the background at every login: Task Scheduler on Windows (no window), a
LaunchAgent on the Mac, a systemd user service on Linux. Settings, log and data
live in `~/GarminBridge`. Step by step: [Windows](docs/WINDOWS.md), [Mac](docs/MAC.md).

**For development**, or to try single commands by hand:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest -q                                   # synthetic tests, no accounts needed

export INTERVALS_API_KEY=...                # Intervals → Settings → Developer
export INTERVALS_ATHLETE_ID=0               # 0 = the key's owner
export BRIDGE_DATA_DIR=./data               # FITs, raw JSON, SQLite, tokens

garmin-intervals-bridge login               # once, interactive, MFA supported; stores tokens only
garmin-intervals-bridge probe               # newest original FIT, archived; no Intervals access
garmin-intervals-bridge gap --activity-id <garmin id>      # what did Garmin strip? read-only
garmin-intervals-bridge enrich --activity-id <garmin id>   # dry run: the exact plan
garmin-intervals-bridge enrich --activity-id <garmin id> --apply
```

Then let it run on its own:

```bash
garmin-intervals-bridge watch --apply       # one cheap Intervals poll; Garmin only on new activities
garmin-intervals-bridge sync --apply        # full run over the last days, activities + wellness
```

Everything is a dry run until `--apply` is given. The plan printed by a dry
run is exactly what `--apply` would send.

## Commands

How a command is called depends on the installation; what follows the name is the same everywhere:

| Installed | Call |
| --- | --- |
| with `pip` or `pipx`, or in a container's terminal | `garmin-intervals-bridge backfill …` |
| Windows ([guide](docs/WINDOWS.md)) | `py -m garmin_intervals_bridge backfill …` |
| Mac ([guide](docs/MAC.md)) | `cd ~/GarminBridge`, then `venv/bin/garmin-intervals-bridge backfill …` |
| container, from outside | `docker exec <container> garmin-intervals-bridge backfill …` |

The changelog and the forum often name just the command (`backfill …`): put the call for your
installation in front. In Home Assistant the web page's *Actions* take the place of a terminal.

| Command | What it does |
| --- | --- |
| `setup` | Interactive setup: API key, time zone, Garmin sign-in, extras, a trial run, start at login. Again = change settings. |
| `autostart [--status \| --remove \| --dry-run]` | Run `run --apply` in the background at every login (Windows Task Scheduler, macOS LaunchAgent, Linux systemd user service); again = restart. |
| `ui [--port 8765] [--no-browser]` | The bridge's web page in your browser: status in plain words, Garmin sign-in with MFA, settings, gear and chart actions, the log. See [The web page](#the-web-page). |
| `backup [--from DATE [--to DATE]] [--scope …]` | Back up Garmin into the data folder, no Intervals needed: without `--from` what backup mode does every `BRIDGE_BACKUP_HOURS`, with `--from` the past. Runs next to a running bridge. |
| `swap <id or link> [--method replace\|upload] [--apply]` | The original into Garmin's filtered copy of one activity, also an older one, or into an upload of your own of the same recording (see [Modes](#modes), *swap*). |
| `notify-test` | Send a test e-mail / push message to the alert channels that are set up. |
| `update [--skip \| --unskip]` | Is a newer version out? Asks pypi.org now and says what is new and how to update this install; installs nothing. `--skip`: no more hints about that version (a newer one is told again). |
| `login` | Interactive Garmin sign-in (email, password, MFA). Only session tokens are stored. |
| `personal-check` | Check the configured Personal API key and report HTTP statuses and token metadata without secrets. See [Personal API](docs/PERSONAL_API.md). |
| `probe [--activity-id]` | Download and archive one original FIT. |
| `gap --activity-id` | Original vs. the copy Intervals holds; lists everything only the original carries. |
| `compare-fit A B` | Same comparison for two local files (e.g. against a manual browser export). |
| `merge-virtual <id or link> [--with ID] [--offset S] [--apply]` | The route of a Zwift/MyWhoosh/Rouvy ride into the Garmin recording of the same session; `--from DATE` for every pair since then, `--delete` also for earlier merges, `--forget` after undoing it. See [docs/VIRTUAL_MERGE.md](docs/VIRTUAL_MERGE.md). |
| `enrich <id or link> [--apply]` | One activity again, compared with what Intervals holds now – after Intervals' *Reprocess file*, or a new custom field or stream. Works next to a running bridge; `--activity-id <garmin id>` instead names the Garmin side. |
| `watch [--apply]` | Poll Intervals once (~450 bytes); enrich activities seen for the first time. |
| `sync [--scope all\|activities\|wellness] [--mode enrich\|upload] [--lock-wait SECONDS] [--apply]` | Scheduled run over the last days. A part another bridge process is working on (the minute's `watch`) it waits for up to `--lock-wait` seconds (default 120, 0: skip at once), then skips it this time. |
| `backfill --scope wellness\|activities --from DATE [--to DATE] [--apply]` | Paced, resumable run over the past; with `--swap` the originals go into Garmin's copies, and into your own uploads of the same recordings (in place). |
| `setup-fields [--apply]` | Create the private custom wellness fields the mapping uses. |
| `setup-charts [--apply]` | Create (and later complete) private fitness charts for the synced values. |
| `gear [--prefer intervals\|evidence\|garmin] [--map G=I] [--create] [--apply]` | Put Garmin's gear (bikes, shoes, skis …) on the Intervals activities, from the archive; see [Gear](#gear). |
| `imready4 [--date D \| --from D [--to D]] [--compare] [--apply] [--overwrite]` | ImReady4-compatible training advice into `TrainingAdvice`: preview, comparison with existing values, filling the past; see [Training advice](#training-advice-imready4). |
| `hrvtrend [--date D \| --from D [--to D]] [--compare] [--apply] [--overwrite]` | Experimental trend advice into its own field `HRVTrendAdvice`, compared with ImReady4's; see [docs/HRV_TREND.md](docs/HRV_TREND.md). |
| `kcal-balance [--from D] [--to D] [--apply]` | The energy balance `GarminKcalBalance` from the intake Intervals holds – also one typed in later – minus Garmin's burn, for finished days. The scheduled run keeps the last 7 days in line; this is for older ones (also on the web page, *Actions → The past*). |
| `run [--apply] [--mode …] [--scope activities\|wellness] [--poll-seconds N] [--sync-minutes N]` | Keep running in one process (`--scope`: only activities or only wellness): a poll every 5 minutes (see [How often it looks](#how-often-it-looks)), a full run every 30 minutes, the daily health check (what autostart, the containers and the Home Assistant app start). See [Running it](#running-it). |
| `status [--check]` | Pending uploads and failed activities with their retry time. `--check`: exit 1 when the bridge has stopped working – no run for twice the expected time (the container image's healthcheck). |
| `reset-pending --activity-id <garmin id> --i-checked-intervals` | Upload mode: clear a pending upload after you checked Intervals by hand. |
| `snapshot-account [--history-from DATE]` | Archive what is not a time series: profile, settings, devices, zones, gear, records, badges, workouts, plans, the calendar. |
| `health` | Daily digest: probes both services and reports errors that would otherwise stay silent (dead timers, endpoints failing for days, fields Garmin stopped delivering, activities failing repeatedly – and once, not every day, an activity given up because Garmin hands out the same file again and it fails the FIT check). Exit 2 only when a human is needed. |

## Modes

**enrich** (default). The official Garmin import stays on. Each imported
activity is completed with what its file lacks. This is the mode for
everyone who wants to keep Intervals' own import, training load and workout
pairing.

**upload** (`--mode upload`). The v0.1 behaviour for accounts that switched
the official activity import off: originals are posted as new activities,
guarded by a persistent *pending* state so a timed-out upload is never
replayed blindly, and blocked when an activity already exists nearby.
Intervals de-duplicates uploads by file hash, so with the official import
on this mode *would* create duplicates. Use it only with the import off.

**backup** (`BRIDGE_MODE=backup`, or `run --mode backup`). Garmin only, no Intervals: every
activity's original file with Garmin's summary and extras, each day's wellness (all
endpoints, plus the watch's original wellness files) and weekly the account, into the
data folder. Kind to Garmin – a day is read once it is final and once more three days
later, about 60 requests a day. `backup --from DATE` fills in the past. See
[docs/BACKUP.md](docs/BACKUP.md).

**swap** (`BRIDGE_SWAP=true` on top of enrich, off by default). The official import
stays on and is the trigger: with the next poll after Garmin's filtered copy arrives, the
bridge puts the device's original into Intervals instead of the filtered file. Intervals
then holds the complete file: every custom field and stream is computed by Intervals
itself, and *Reprocess file* keeps them. No polling of Garmin (one original download per
new activity), and with the bridge down the copy simply stays and is completed or
swapped later. Nothing on Garmin Connect is touched (the bridge reads from Garmin; the only
thing it ever writes there is the corrected values of a merged virtual ride, and only with
`BRIDGE_VIRTUAL_MERGE_GARMIN`). Two methods, `BRIDGE_SWAP_METHOD`:

- `replace` (the default): the original goes into **the same activity** (Intervals'
  *replace file*, `POST /activity/{id}/file`). Same id and link; name, description,
  comments, edited intervals, RPE, gear and tags stay (intervals nobody edited are found anew
  in the complete file); **nothing is deleted**. Intervals
  still shows the activity as Garmin's import (`source: GARMIN_CONNECT`), but its developer
  considers the replaced file [your own data](https://forum.intervals.icu/t/132953/14)
  and will very likely add a flag for where the data came from. Works for the
  past too: `backfill --scope activities --from DATE --swap --apply`. It replaces every copy that
  is not the original byte for byte, also where Garmin left nothing out: Intervals then holds the
  original itself. The bridge does not write the training load here either, but Intervals reads the
  activity anew from the new file, and one user saw the load of a few walks move by 1–2 points.
- `upload`: the original as **a new activity of your own** (your upload, not
  Garmin-sourced data), carrying over what you may have set already (name, description,
  the paired workout, type, RPE, feel, tags, gear, commute/race, ignore settings), then
  **deletes the copy Garmin's import created in Intervals**. Apart from the
  virtual ride of a merge (`BRIDGE_VIRTUAL_MERGE_DELETE`, off by default) this is the only
  thing the bridge ever deletes, so it is careful: only Garmin's import, only within
  `BRIDGE_SWAP_HOURS` (48) of its import, never with comments or hand-edited intervals
  on it, not when Garmin sent the unfiltered file anyway; upload first, delete last – a
  failure leaves a duplicate to see, never a loss; an unknown upload outcome stays
  *pending* and deletes nothing. The new activity has a new id, so links to the copy end.

`swap <id or link> [--method replace|upload] [--apply]` does it for one activity by hand,
also an older one.

**Your own uploads** (`source: UPLOAD` – a Strava archive, files you uploaded by hand) take the
original too, always in place (`replace`), with `swap <id or link>` and with
`backfill --scope activities --from DATE --swap`, never automatically. No Garmin id names them, so
the bridge pairs them by start (±2 min) and duration, and only one to one: one upload, one Garmin
activity, and no import of Garmin's own of it beside them. The file Intervals holds must be the
same recording – its FIT names the same device and creation time; a FIT of another device (an
Edge, a Wahoo, Zwift on the same ride) is never replaced. A file that cannot tell (a GPX or TCX)
only by hand, after the dry run. Activities Intervals got through its Strava connection cannot be
changed by anyone (`source: STRAVA`).

**Virtual rides** (`BRIDGE_VIRTUAL_MERGE=true`, in every mode that writes to Intervals, off by
default). When the Garmin device and Zwift, MyWhoosh, Rouvy … recorded the same trainer session,
the bridge writes the virtual ride's distance, speed, elevation and position into the Garmin
activity – power, heart rate, developer fields and everything else stay the Garmin recording's,
and the Garmin file stays untouched (*Reprocess file* undoes it; the next run writes it again
unless you `merge-virtual <id> --forget`). Only for a Garmin ride without a GPS track and exactly
one virtual ride covering it, lined up on power, cadence or heart rate – a drifting head-unit
clock does not matter. Optionally the trainer's power as *Power2*, Intervals' second power stream
(`BRIDGE_VIRTUAL_MERGE_TRAINER_POWER`), the virtual ride's name (`BRIDGE_VIRTUAL_MERGE_NAME`), its laps
as the intervals (`BRIDGE_VIRTUAL_MERGE_LAPS`), and the virtual ride deleted afterwards so its load is
not counted twice (`BRIDGE_VIRTUAL_MERGE_DELETE`, never one with comments; for merges from then on –
those before, *Settings* lists with a button). And optionally the merged distance, speed and elevation
on the Garmin Connect activity too, the way Garmin Connect's *Edit* does (`BRIDGE_VIRTUAL_MERGE_GARMIN`,
needs the Garmin sign-in; never a ride edited there, never a delete or an upload). Details:
[docs/VIRTUAL_MERGE.md](docs/VIRTUAL_MERGE.md).

## Wellness

Garmin's daily endpoints (sleep, HRV, stress, Body Battery, readiness,
respiration, SpO₂, hydration, scale, nutrition, intensity minutes, scores,
predictions, fitness age, lactate threshold, …) are fetched per day; every
raw response is archived as JSON. Values are written to Intervals only where
the day has nothing yet, locked days are skipped, and running totals of the
current day wait for tomorrow. A resting HR or weight Intervals only carries
over from another day (shown in the calendar, empty in the day's wellness
dialog) counts as nothing; before 0.12.15 the bridge took it for the day's
own, and `backfill --scope wellness --from DATE --from-archive --apply` fills
those days from the archive.

**When Garmin is asked: on evidence, not on a clock.** Today's values come
from nine endpoints (sleep, HRV, Training Readiness, scale and Garmin's
status metrics) and only exist once the watch has synced after you wake up.
Every ten minutes the bridge looks at Intervals' own record for today, which
costs no Garmin request; as soon as the official integration has put last
night's sleep there, it reads those endpoints once, typically within ten
minutes of the watch sync, and asks twice more for Training Readiness if that
lags behind. Recovery time, acute load, endurance and hill scores, cycling
VO₂max, fitness age and race predictions arrive in the morning as Garmin
sees them then; the day's final read replaces them with the evening's. Right
after the morning read the bridge also downloads today's original wellness
files once. Garmin files the night under the day you wake up, so the sleep
file (`SLEEP_DATA.fit`, with the sleep scores) is on disk the same morning,
not a day later. If it is not in them yet, the bridge asks again after one and
two hours, then leaves it to the final read. These files are kept until the
day is over; the final read replaces them with the complete ones. A finished
day is read in full once the device has synced after it ended, so its
totals are complete; a night-time phone sync is enough. If Garmin fails an
endpoint at that read, the day is read again after one and two more hours,
and the third read writes what Garmin has; an answer that cannot be read, or
the same HTTP error as on the day before, holds nothing back. Without the official
wellness sync, Garmin itself is checked at a few fixed times – 6:30, 7:30, 8:30,
10:00, 12:00, 16:00 and 20:00, at least half an hour after it had no sleep yet and
longer after several such answers; the log names the next time –
and a day that never sees a sync is read anyway at 20:00 the day after. Not
waiting for that: *Check now* on the web page, or `sync --scope wellness
--force-wellness --apply`, reads the night at once, with the training advice. A
normal day costs about 80 Garmin requests (today's files in the morning are
one of them), plus a few per new activity.

Native Intervals fields filled when empty: `restingHR`, `hrv`, `sleepSecs`,
`sleepScore`, `sleepQuality`, `readiness`, `vo2max`, `steps`, `floorsClimbed`,
`hydrationVolume`, `spO2`, `respiration`, `avgSleepingHR`, `weight`,
`bodyFat`, `systolic` and `diastolic` (blood pressure), and from logged food `kcalConsumed`,
`carbohydrates`, `protein`, `fatTotal`. Everything else goes to private custom fields, most named
`Garmin…`, listed in [docs/FIELD_MAPPING.md](docs/FIELD_MAPPING.md).
`BRIDGE_WELLNESS_PROFILE=recommended` (default) leaves out a handful of duplicates and
goals; `all` keeps every code.

Blood pressure typed into Garmin Connect, or measured with an Index BPM (one entry per
measuring session), goes into `systolic` and `diastolic` with the day's final read,
usually the next morning – the official sync does not bring it. With several readings on
a day it takes the first one (usually the morning's); `BRIDGE_BLOOD_PRESSURE=average`
takes the day's average, `off` leaves blood pressure out. Only a read after the day
ended counts, and a half typed into Intervals by hand keeps the other half empty. Older
days: where the bridge has read the blood pressure after the day ended since 0.12.0 (the
scheduled runs do, and a backfill that included it), it comes from the archive without a
Garmin request (`backfill --scope wellness --from 2026-10-24 --from-archive --apply`, or
*Actions → The past → Wellness from the archive*). An archive saved by 0.11 or older
does not record when it was read: if you know it was read after the days (a backfill
with `--endpoints all`), add `--trust-old-archive` for the days before 24 October 2026,
e.g. `backfill --scope wellness --from 2020-01-01 --to 2026-10-23 --from-archive
--trust-old-archive --apply`. Otherwise `backfill --scope wellness --from 2026-01-01
--endpoints blood_pressure --force-wellness --apply` asks Garmin once per day. Reading
it from Garmin needs the sign-in: the Personal API has no blood pressure.

Backfill the past when the official sync has gaps (on the reference account
SpO₂ stopped arriving in mid-2025):

```bash
garmin-intervals-bridge backfill --scope wellness --from 2025-01-01            # dry run
garmin-intervals-bridge backfill --scope wellness --from 2025-01-01 --pause 3 --apply
```

A backfill reads fifteen endpoints per day by default: the per-day measurements plus
endurance & hill score and race predictions (`--endpoints essential` for the twelve
measurements only, `--endpoints all` for every endpoint). It pauses between days and
skips days already fetched, so it can be interrupted and resumed: start the same line again,
also after the computer went to sleep or the connection broke. Of a day Garmin did not answer
completely it then reads only what is missing. To add endpoints to
days backfilled before, name them and force the re-read, e.g.
`--endpoints endurance_score,hill_score,race_predictions --force-wellness`.
Fields a new version added come for the last 14 days by themselves after the update
(0.14.7 and later), and for all days read before with `--from-archive`, or on the web
page *Actions → The past → Wellness from the archive*: both from the archive, without a
Garmin request. Intervals allows an API key
[5000 requests a day and 2500 in 15 minutes](https://forum.intervals.icu/t/609/1) (December
2026; the day starts at midnight UTC). Each day of a backfill costs one, and one more when
something is written; a dry run costs one per day too. So take about five years per day, and
try a dry run on a week, not on all of them: only empty fields are filled anyway. At the
limit the backfill stops and says for how long, and the background bridge waits too;
the same command later fills what is still missing. The load
fields need Garmin's training status, which a backfill reads only with
`--endpoints all`; for days backfilled without it,
`--endpoints daily_training_status --force-wellness` adds it (one request per day).

## Gear

The official sync does not pass gear to Intervals. The bridge keeps each
activity's gear (bike, shoes, skis …) in its archive anyway, so `gear` puts it
on the Intervals activities **without a single Garmin request**. Intervals
then counts distance, time and its gear reminders itself, and a bike's
components follow the bike. The bridge never writes gear to Garmin and never
removes gear from Intervals.

```bash
garmin-intervals-bridge gear                    # the plan: pairs, gaps, conflicts; writes nothing
garmin-intervals-bridge gear --create --apply   # create missing gear in Intervals, fill the gaps
```

In a container, next to the running bridge: `docker exec <container>
garmin-intervals-bridge gear …` (it does not wait for the running bridge).

- **Gaps** (Intervals has no gear on the activity, Garmin has) are filled
  whatever you choose.
- **Conflicts** (both have different gear) follow `--prefer`:
  `intervals` (default) keeps Intervals' — its auto-assign rules or your
  corrections; `evidence` takes Garmin's only when the record proves
  Intervals' wrong: that gear was not bought yet or already retired on that
  day, or the bike's own sensors (Di2, power meter … by serial number,
  learned from the rides both sides agree on) are not in the recording;
  `garmin` always takes Garmin's. Every conflict is listed in the plan,
  with the proof where there is one. The first `--prefer evidence` run
  reads the sensors of every archived ride once (a few minutes; cached in
  `gear-sensors.json`).
- **Pairs** are found by name (`Grail CF SLX 8 Di2` = `Canyon Grail CF SLX
  8 Di2`); different names are paired with `--map 'GARMIN NAME=INTERVALS
  NAME'`. The same name comes first, and gear already named after one Garmin
  gear is not handed to another: next to `SC Elite V5`, Garmin's `SC Elite V5
  Green` is a new pair, not the old one. Gear Intervals does not have is listed, or created with `--create`
  (retired gear only with `--include-retired`).
- **Totals:** Intervals adds each assignment to a gear's totals, but totals
  that drifted earlier (reassignments by hand) stay off, and it computes a
  recount without storing it. So after writing, the bridge stores Intervals'
  own recount for the gear it touched and their components; `--recalc` does
  that for all paired gear (dry run first: the plan shows each change).
  Intervals counts a gear only from its purchase date; the plan lists
  activities that carry gear from before it was bought (an older pair?).
- **Afterwards** the scheduled runs keep the last week in line with the same
  choices, and a new activity gets its gear within a minute of arriving, before
  an auto-assign rule of Intervals (an indoor ride counts as a `Ride`) leaves
  another bike on it until the next full run. Gear chosen on the watch comes with the activity; gear picked in
  the Garmin Connect app after the run is read once more half a day later.
  Once `--create` was used with `--apply`, a new pair you add in Garmin
  Connect is created in Intervals by the scheduled runs too (`--no-create`
  stops that). The choices live in the data folder: a restart or a new
  container with the same folder carries on.
- **History:** the bridge knows the gear of the activities in its archive —
  those since it started, plus what `backfill --scope activities --from DATE
  --archive-only` adds once (a few Garmin requests per activity; it runs
  next to the running bridge). Activities from Strava cannot be changed through
  Intervals' API and are left alone.

## Training advice (ImReady4)

If you use [ImReady4](https://forum.intervals.icu/t/how-to-guide-imready4-app-for-hrv-guided-training/25778)
(by @Inigo_Tolosa and @MedTechCD) for HRV-guided training, you know the
morning routine: open MATLAB Mobile, run the script, and it writes Rest, LIT,
Planned or HIT into the `TrainingAdvice` wellness field. With
`BRIDGE_IMREADY4_ENABLED=true` the bridge does that step itself, a few minutes
after your watch's morning sync has brought last night's HRV and resting heart
rate into Intervals: same inputs, same 30-day z-scores, same zones, same field,
so your existing chart keeps working. It reads Intervals only, writes only an
empty `TrainingAdvice` (never one you or the script set, never a locked day),
and writes nothing when the night's values or enough history are missing.
`garmin-intervals-bridge imready4` shows today's advice with its reasoning,
compares past days with what the field already holds, and fills days that have
none – also from the web page (*Actions → The past*), for Home Assistant. It is
off by default. On the reference account it agrees with ImReady4's
own results on 97.6 % of 1,225 days; the details, the differences and how to
set it up are in [docs/IMREADY4.md](docs/IMREADY4.md).

Experimental, next to it: `BRIDGE_HRVTREND_ENABLED=true` writes a second
advice into a field of its own, `HRVTrendAdvice`, from the 7-day HRV trend
against a 60-day normal range and the night's heart rate, as the HRV-guided
training studies did – calmer than the single-day score, meant for comparing
both side by side. It never touches `TrainingAdvice`; see
[docs/HRV_TREND.md](docs/HRV_TREND.md).

## Charts

The bridge's fitness charts are published in Intervals' chart
library: Fitness page → a tab → *custom charts* → search for **Garmin
Bridge** and tick what you want: readiness & recovery, sleep stages, sleep
timing (bedtime, midpoint and wake time against Garmin's optimal sleep window, and
how far the night's midpoint was from the optimal one, with its 7-day average), sleep
against the sleep need and bedtime against the recommended one (both from Garmin's sleep
coach, on watches that have it), sleep
score & sleeping HR, SpO₂ & respiration, stress & Body Battery, HRV detail,
nutrition intake vs. burn, macro energy, energy balance per week and month
with weight, endurance & hill scores, VO₂max & fitness age, race
predictions, intensity minutes & sweat loss, hydration, steps, body
composition, skin temperature, Health Snapshot, and **stress levels** (the day's
minutes in rest, low, medium and high stress, stacked as in Garmin Connect, the time in
activities and the time Garmin could not measure on top in grey, and the day's maximum):

<p align="center">
<img src="https://raw.githubusercontent.com/futureweb/garmin-intervals-bridge/main/docs/images/chart-stress-levels.png" alt="Stress levels chart: the minutes in rest, low, medium and high stress stacked per day, activity and unmeasured time in grey on top, the day's maximum as a line" width="900">
</p>

The sleep timing charts give times in hours from midnight, as Garmin counts its
window: 23:30 is −0.5, 01:15 is 1.25, so a bedtime around midnight stays one line.

Each is built from the fields the bridge
writes, with one axis per unit and values that hold until the next
measurement carried across the days in between.

Prefer your own copies? `setup-charts --apply` creates the same charts as
private items in your account, only with the fields that already exist,
and completes them later as fields appear (for example after a backfill
with every endpoint). Charts you made yourself are never touched, even with
the same name. Intervals' API cannot place a chart on a Fitness tab; that
last click is yours either way.

## Use it with an AI coach (MCP)

The sister project [Futureweb Intervals MCP](https://github.com/futureweb/intervals-mcp-server)
lets ChatGPT, Claude and any other MCP client coach from everything the bridge writes:
Stamina per interval, Training Effect, Recovery Time, VO₂max, running dynamics, sleep and
HRV details, fueling and sweat loss, read with the names and units of your own fields and
set against your personal baselines. It talks to the Intervals.icu API only, never to
Garmin, and is read-only by default. Until the bridge has written this morning's values,
the MCP reports them as "not yet available" rather than as missing or zero; each project
also works without the other.

```bash
uvx futureweb-intervals-mcp@1.0.0b2                                                  # from PyPI, starts on stdio
docker run --rm -i -e API_KEY=... -e ATHLETE_ID=i123456 futurewebat/futureweb-intervals-mcp:1.0.0b2
```

Claude Desktop: open `futureweb-intervals-mcp-1.0.0b2.mcpb` from the
[release page](https://github.com/futureweb/intervals-mcp-server/releases/tag/v1.0.0b2).
[GitHub](https://github.com/futureweb/intervals-mcp-server) ·
[PyPI](https://pypi.org/project/futureweb-intervals-mcp/) ·
[MCP Registry](https://registry.modelcontextprotocol.io/v0/servers?search=io.github.futureweb/intervals-mcp-server) ·
[how it reads the bridge's data](https://github.com/futureweb/intervals-mcp-server/blob/main/docs/GARMIN_BRIDGE.md)

## Running it

**systemd (recommended, no container):** an unprivileged service user, a
`watch` timer (it starts every minute and looks when due, every 5 minutes by default) and a 30-minute full run, secrets in an
`EnvironmentFile`, hardened units. See [deploy/README.md](deploy/README.md).

**Windows, macOS or any PC without systemd:** `pip install garmin-intervals-bridge`
(it is on [PyPI](https://pypi.org/project/garmin-intervals-bridge/)), then `garmin-intervals-bridge setup`
(on Windows `py -m garmin_intervals_bridge setup`, which Smart App Control does not block).
In the background it runs `run --apply`: one process that polls Intervals every 5 minutes, does a
full run every 30 minutes and a health probe once a day, logging to `~/GarminBridge/bridge.log`.
`garmin-intervals-bridge run --apply` does the same in a window. Step-by-step guides for
non-technical users: [Windows](docs/WINDOWS.md), [Mac](docs/MAC.md).

### Upload mode: when the official import is off

Garmin's partner terms now bar Intervals from passing Garmin-sourced data on
through its own API, and Intervals has said it will probably have to block
that. Data you upload yourself is not affected. The bridge's **upload mode**
is built for exactly this: switch the official Garmin import off in
Intervals, and the bridge uploads the **original, unfiltered FIT** of every
new activity as your own file (`source: UPLOAD`, `external_id: garmin:<id>`).
Intervals then computes everything from the complete file itself: Stamina
streams, Recovery Time, VO₂max, Performance Condition, Training Effect,
Sweat Loss and your other custom items appear without any enrichment, no
`icu_intervals_edited` flag is set, and Intervals' *Reprocess file* keeps all of it.
Wellness and gear work the same in both modes. Turn off a Strava connection's activity
import as well: a Strava copy that arrives first blocks the original's upload. New
activities arrive within ten minutes of Garmin's sync (the bridge asks Garmin every 10
minutes, about 450 requests a day); activities imported before stay as they are.

```bash
garmin-intervals-bridge sync --scope activities --mode upload --activity-days 2          # dry run
garmin-intervals-bridge sync --scope activities --mode upload --allow-activity-upload --apply
garmin-intervals-bridge run --mode upload --apply       # keeps polling Garmin every 10 minutes
garmin-intervals-bridge backfill --scope activities --mode upload --from 2026-01-01 --apply   # the past, as your uploads
garmin-intervals-bridge backfill --scope activities --from 2026-01-01 --archive-only     # mirror first, upload later
```

Uploads are de-duplicated against what Intervals already has (external id,
file hash, start time) and never retried blindly: an upload with an unknown
outcome stays `pending` until you check. Systemd users swap the watch timer
for `deploy/systemd/garmin-intervals-bridge-upload.timer` (10 minutes) and
keep the 30-minute unit for wellness.

**Home Assistant:** an app (add-on) – settings in a form, the web page with the Garmin
sign-in in the sidebar through ingress, no terminal: add this repository in Home Assistant's
app store, see [docs/HOME_ASSISTANT.md](docs/HOME_ASSISTANT.md).

**Docker / Podman:** a ready-made image is on the GitHub Container Registry,
`ghcr.io/futureweb/garmin-intervals-bridge`, and on Docker Hub,
`futurewebat/garmin-intervals-bridge` (for NAS boxes whose container manager
only knows Docker Hub, e.g. Synology – step by step in [docs/SYNOLOGY.md](docs/SYNOLOGY.md), with a project
file to paste; for Unraid there is a container template, [docs/UNRAID.md](docs/UNRAID.md)). Tags `latest` and the
version, amd64 and arm64. It runs as a non-root user and takes the same environment
variables; without compose:

```bash
docker run --rm -it -v $PWD/data:/data -e INTERVALS_API_KEY=... -e BRIDGE_TIMEZONE=Europe/London ghcr.io/futureweb/garmin-intervals-bridge login
docker run --rm    -v $PWD/data:/data -e INTERVALS_API_KEY=... -e BRIDGE_TIMEZONE=Europe/London ghcr.io/futureweb/garmin-intervals-bridge sync --apply
```

`BRIDGE_TIMEZONE` is your own zone (`Europe/London` above is an example): a
container has no time zone of its own, and the zone decides which date last
night's sleep and a day's totals belong to.

```bash
cp .env.example .env            # fill INTERVALS_API_KEY and BRIDGE_TIMEZONE
mkdir -p data && chown 10001:10001 data
docker compose pull             # ghcr.io/futureweb/garmin-intervals-bridge (amd64 + arm64); or: docker compose build
docker compose run --rm bridge login
docker compose up -d            # `run`: a dry run, always on; docker compose logs -f shows what it would do
# then command: ["run", "--apply"] in compose.yaml, and: docker compose up -d
```

`login` is the one interactive step: `run --rm` gives it a terminal, it asks
for your Garmin e-mail, password and MFA code, uses the password once and
keeps only Garmin's session tokens in the mounted `data/` volume
(`data/tokens`), where they refresh themselves for about a year. Every
other command just uses those tokens. If Garmin answers the login with
429, wait an hour and try again.

The compose service runs `run` and restarts with the machine. It checks itself every 5 minutes
(`status --check`, no request to anyone; the compose file, the Unraid template and the Synology
guide set this healthcheck): `docker ps`, Portainer, Unraid or Synology show the container as
*unhealthy* when no run came for about an hour – not during a break Intervals asked for, nor
while it waits for a Garmin sign-in (the alerts tell you about that). With a plain `docker run`,
add `--health-cmd "garmin-intervals-bridge status --check" --health-interval 5m`.
Prefer cron? Leave
the service stopped and schedule `docker compose run --rm -T bridge watch --apply`
every 5 minutes and `... sync --apply` every 30 minutes instead.

### The web page

`garmin-intervals-bridge ui` opens a page in your browser: whether the bridge runs and
what it did last, the Garmin sign-in (MFA included – the way to renew an expired session
without a terminal), the settings (the API key can be replaced, never shown), when it looks
for new activities with a *Check now* button, the gear and chart plans with a button to carry
them out, the past (*Actions → The past*: a backfill of activities or wellness for a date range, optionally
with swap, or the training advice of earlier days, started in the background – no terminal needed, which
matters in Home Assistant), today's training advice, the log. With a Personal API key alone it also says
which data stay empty. It
listens on 127.0.0.1 only, and the link it opens carries a random key, so neither other
users of the computer nor web pages in your browser can use it.

Next to a running bridge – a container on a NAS – set `BRIDGE_UI_PORT=8765` and
`BRIDGE_UI_PASSWORD` (8 characters or more) and publish the port; the page then asks
for that password. With the systemd units, `deploy/systemd/garmin-intervals-bridge-ui.service`
serves it the same way (see [deploy/README.md](deploy/README.md)). It is plain http: keep it in your home network or put it behind your
NAS's HTTPS reverse proxy. Every form carries a per-session token, a page on 127.0.0.1
answers only to its own host name, and nothing is written to Intervals or Garmin without
a button that says so. Standard library only, no JavaScript.

To use *Check now* from a phone or an arrival automation, see
[HTTP trigger and Apple Shortcuts](docs/WEB_PAGE.md#check-now-from-a-phone).

### How often it looks

Each look for new activities is one small request to Intervals.icu (in upload mode three to
Garmin). By default the bridge looks every 5 minutes, day and night. Intervals.icu serves a
lot of athletes on its own servers; fewer requests are kinder to it:

- `BRIDGE_POLL_HOURS=7-23`: look only in these hours, not at all outside them …
- `BRIDGE_POLL_QUIET_SECONDS=1800`: … or every 30 minutes outside them instead. Then, for an
  hour after a new activity, it looks at the full pace again – a second session or the
  cool-down may follow.
- `BRIDGE_POLL_MODE=adaptive` (**beta**): the bridge learns from its own archive when your
  activities usually end – per weekday and hour, the last twelve weeks, recent weeks counting
  most – and looks at the full pace (`BRIDGE_POLL_SECONDS`) only then, every few minutes
  around those hours, and every 30 minutes (`BRIDGE_POLL_QUIET_SECONDS`) at times you hardly
  ever finish one. It never looks faster than `BRIDGE_POLL_SECONDS`, and never outside
  `BRIDGE_POLL_HOURS` unless a quiet pace is set. It needs 15 activities in the archive; until
  then it keeps the full pace. What it learned is in the log and on the web page; feedback is
  welcome in the [forum thread](https://forum.intervals.icu/t/132863).
- *Check now* on the web page looks at once, and at the full pace for the hour after. If last night's
  values are not in yet, it asks Garmin for them as well: one request, and about ten more when the night is there.

The full runs every 30 minutes go on regardless, and they read Garmin's activity list every
two hours: nothing is missed, a slower pace only means an activity may arrive later.

**After a pause** – a computer switched on once or twice a week, a server down for days, a
Garmin sign-in that waited – the first runs read back to where the bridge's last run left
off, up to 14 days: the activities and wellness days in between are completed as if it had
run all along (each missed wellness day once, about 15 Garmin requests). If a run is cut short
(Garmin limits it, the computer goes off), the next one carries on. Longer pauses: a
`backfill`.

### When the bridge needs you

Garmin's session can end (a password change, a revoked device); then nothing syncs until
someone signs in again – and nobody reads a log file. So the bridge tells you: a note in
your Intervals calendar (from a bridge running with `--apply`), and, when set up, an
**e-mail** and/or a **push message** – once per episode, and once a day for anything the
daily health check finds that needs a person.

- E-mail goes out through your own mailbox (SMTP) to yourself: `BRIDGE_ALERT_EMAIL` and
  `BRIDGE_SMTP_PASSWORD` – for Gmail, iCloud and Yahoo an app password; GMX and web.de
  need "POP3/IMAP access" switched on. The server is known for the common providers;
  any other one is `BRIDGE_SMTP_HOST` / `BRIDGE_SMTP_PORT` / `BRIDGE_SMTP_USER`.
- Push messages go through [ntfy](https://ntfy.sh) (free app, no account):
  `BRIDGE_NTFY_URL=https://ntfy.sh/<a long topic name only you know>`; they carry the
  headline only.

`setup` and the web page set both up and send a test message; `notify-test` does that too.

## Configuration

Garmin sources default to `auto`: direct without a key, Personal with a key, hybrid with both a key
and saved direct session. See [Personal API setup, recovery and coverage](docs/PERSONAL_API.md).

Variables can also come from a settings file: the one named by `--env-file` or
`BRIDGE_ENV_FILE`, else `.env` in the working directory, else `~/GarminBridge/.env`
(what `setup` writes; on Windows in your user folder). Variables already set always
win. Relative paths in a settings file count from its folder.

| Variable | Default | Meaning |
| --- | --- | --- |
| `INTERVALS_API_KEY` | | Intervals API key (HTTP Basic, user `API_KEY`) |
| `INTERVALS_ATHLETE_ID` | `0` | `0` addresses the key's owner |
| `BRIDGE_DATA_DIR` | `./data` | Originals, partner copies, raw wellness JSON, SQLite state, lock files |
| `GARMIN_SOURCE` | `auto` | Auto selection, or explicit `direct`, `personal`, `hybrid` |
| `GARMIN_PERSONAL_API_KEY` | empty | Secret Personal key; [coverage and setup](docs/PERSONAL_API.md) |
| `GARMIN_PERSONAL_API_KEY_EXPIRES` | empty | Optional `YYYY-MM-DD`; reminders at 14 and 3 days |
| `GARMIN_TOKEN_DIR` | `$BRIDGE_DATA_DIR/tokens` | Garmin session tokens (mode 0700) |
| `BRIDGE_TIMEZONE` | this computer's time zone | Your local day boundary (which date last night's sleep belongs to), e.g. `Europe/London`. A container has none of its own: set it there (otherwise UTC) |
| `BRIDGE_ACTIVITY_LOOKBACK_DAYS` | `4` | `sync` window for activities (1–30); after a pause back to the last run, up to 14 days |
| `BRIDGE_WELLNESS_LOOKBACK_DAYS` | `3` | `sync` window for wellness (1–30); after a pause back to the last run, up to 14 days |
| `BRIDGE_WELLNESS_REFRESH_HOURS` | `4` | Backfills only: how soon a backfill re-reads today or yesterday. The scheduled runs read on evidence instead (see [Wellness](#wellness)) |
| `BRIDGE_WELLNESS_PROFILE` | `recommended` | `recommended` or `all` custom fields |
| `BRIDGE_BLOOD_PRESSURE` | `first` | Which reading of a day goes into `systolic`/`diastolic`: `first` (usually the morning's), `average` (of the day, once it is over) or `off` |
| `BRIDGE_GARMIN_REQUEST_DELAY` | `0.5` | Seconds between Garmin requests (minimum 0.25) |
| `BRIDGE_STALE_HOURS` | `24` | `health` alerts once a service has failed this long |
| `BRIDGE_IMREADY4_ENABLED` | `false` | `true`: write ImReady4's training advice into `TrainingAdvice` each morning (see [docs/IMREADY4.md](docs/IMREADY4.md)) |
| `BRIDGE_HRVTREND_ENABLED` | `false` | `true`: write the experimental trend advice into `HRVTrendAdvice` each morning (see [docs/HRV_TREND.md](docs/HRV_TREND.md)) |
| `BRIDGE_LOG_FILE` | | Also log to this file (5 MB, three old ones kept); `setup` sets `bridge.log` |
| `BRIDGE_ALLOW_ADMIN` | `false` | Windows: `true` lets the bridge run in a window opened *as administrator* (refused otherwise: folders created there are closed to the background bridge; see [docs/WINDOWS.md](docs/WINDOWS.md)) |
| `BRIDGE_UPDATE_CHECK` | `true` | Once a day, ask pypi.org for the newest version (a container also hub.docker.com, whether its image is out) and log a hint with what is new and the update command – on the web page with *Skip this version*; a version pypi.org withdrew is told even when skipped. `false` turns it off; `update` asks at once |
| `BRIDGE_UI_PORT` | | `run` also serves the web page on this port (needs `BRIDGE_UI_PASSWORD`) |
| `BRIDGE_UI_TRIGGER_TOKEN` | | Optional secret (24+ characters) for [Check now over HTTP](docs/WEB_PAGE.md#check-now-from-a-phone); not used with Home Assistant ingress |
| `BRIDGE_UI_PASSWORD` | | Password for the web page next to `run`, or for `ui --host` other than 127.0.0.1; 8+ characters |
| `BRIDGE_UI_HOST` | `127.0.0.1` (container: `0.0.0.0`) | Where the page next to `run` listens |
| `BRIDGE_ALERT_EMAIL` | | Alerts by e-mail to this address, sent from its own mailbox (see [When the bridge needs you](#when-the-bridge-needs-you)) |
| `BRIDGE_SMTP_PASSWORD` | | Password to send from that mailbox (often an app password) |
| `BRIDGE_SMTP_HOST`, `_PORT`, `_USER`, `_FROM` | known for common providers; `587`; the address | Another mail server (465 = SSL, otherwise STARTTLS) |
| `BRIDGE_NTFY_URL`, `BRIDGE_NTFY_TOKEN` | | Alerts as push messages (ntfy topic URL; a token for a protected server) |
| `BRIDGE_NOTIFY_URL` | | Tools next to the bridge that want to know what is new (several: comma-separated). One small POST each, no values: `{"event": "activities", "new": 2}` after a run that saw or brought new activities, `{"event": "wellness", "days": ["2026-11-01"]}` after one that wrote wellness values, the night's included (plus `source` and `version`). For [intervals-summits](https://github.com/futureweb/intervals-summits): `http://127.0.0.1:8766/sync` |
| `BRIDGE_BACKUP_HOURS` | `12` | Backup mode: hours between runs (1–168); a day's wellness is taken once it is final either way |
| `BRIDGE_MODE` | `enrich` | What `run` does without `--mode`: `enrich`, `upload` or `backup` (Garmin only, no Intervals) |
| `BRIDGE_SCOPE` | `all` | What `run` works on without `--scope`: `all`, `activities` or `wellness`; not used in backup mode |
| `BRIDGE_POLL_SECONDS` | `300` (upload mode `600`) | Seconds between the looks for new activities, of `run` (`--poll-seconds` wins) and of the `watch` timer; the fastest pace, in the adaptive mode too ([How often it looks](#how-often-it-looks)) |
| `BRIDGE_POLL_HOURS` | always | Look only in these hours, e.g. `10-18` or `6-9,16-22` (`22-6` runs over midnight). Outside them not at all – or every `BRIDGE_POLL_QUIET_SECONDS`; the half-hourly full runs go on, so an activity still arrives (within about two hours) and so does last night's wellness |
| `BRIDGE_POLL_QUIET_SECONDS` | | Outside `BRIDGE_POLL_HOURS` look this often instead of not at all, and at unusual times in the adaptive mode (there `1800` by default); at the full pace again for an hour after a new activity |
| `BRIDGE_POLL_MODE` | `fixed` | `adaptive` (beta): learn when your activities usually end, look at the full pace only then |
| `BRIDGE_SWAP` | `false` | `true`: the original of each new activity instead of Garmin's filtered copy (see [Modes](#modes)) |
| `BRIDGE_SWAP_METHOD` | `replace` | `replace`: the original into the same activity, nothing deleted; `upload`: a new activity of your own, Garmin's copy deleted |
| `BRIDGE_SWAP_HOURS` | `48` | `upload` only: only copies imported this recently are swapped automatically |
| `BRIDGE_VIRTUAL_MERGE` | `false` | `true`: the route of a Zwift/MyWhoosh/Rouvy ride into the Garmin recording of the same session ([docs/VIRTUAL_MERGE.md](docs/VIRTUAL_MERGE.md)) |
| `BRIDGE_VIRTUAL_MERGE_TRAINER_POWER` | `false` | `true`: also the virtual ride's power, as *Power2* – Intervals' second power stream, next to your power meter's |
| `BRIDGE_VIRTUAL_MERGE_NAME` | `false` | `true`: the Garmin activity takes the virtual ride's name instead of Garmin's ("Indoor Cycling") |
| `BRIDGE_VIRTUAL_MERGE_LAPS` | `false` | `true`: the virtual ride's laps (a workout player marks every step) as the Garmin activity's intervals; never over intervals you edited |
| `BRIDGE_VIRTUAL_MERGE_DELETE` | `false` | `true`: delete the virtual ride once its route is in – else Intervals counts the session's load twice; never one with comments |
| `BRIDGE_VIRTUAL_MERGE_GARMIN` | `false` | `true`: the merged distance, speed and elevation on the Garmin Connect activity too, the way Garmin Connect's *Edit* does – the one thing the bridge writes on Garmin Connect; never a ride edited there, never a delete; needs the Garmin sign-in ([docs/VIRTUAL_MERGE.md](docs/VIRTUAL_MERGE.md#on-garmin-connect-too)) |
| `BRIDGE_OPTIONS_FILE` | `/data/options.json` | A Home Assistant app's form, read when there is no settings file (its keys: `home-assistant/config.yaml`) |
| `BRIDGE_INTERVALS_NOTES` | `true` | When Garmin's session ends and a new `login` is needed, a bridge running with `--apply` puts one note in your Intervals calendar (once per episode, never deleted by the bridge); `false` turns it off |

Two more are set by the images themselves: `BRIDGE_IN_CONTAINER` (the container image: no
autostart, web page on all interfaces) and `BRIDGE_UI_INGRESS` (the Home Assistant app:
the page answers only Home Assistant's ingress).

## Known limitations

- **Garmin's endpoints are private and undocumented.** They can change,
  rate-limit or block without notice. The mobile login path answers 429
  for some clients; the web path with MFA works. Keep request delays.
- **Writing streams marks the activity's intervals as edited**
  (`icu_intervals_edited = true`, not resettable through the API).
  Intervals then no longer regenerates that activity's intervals on
  re-analysis. Harmless for an imported activity whose laps exist, but
  permanent. Writing scalar fields does not trigger it.
- **Only definitions the bridge can read safely are used.** Field scripts
  of the forms `activity.X / 60`, `activity.X == 0 ? NaN : activity.X / 36`
  and stream scripts reading one `m.f_<n>` with constant factors are
  understood; anything else is listed as unsupported and left alone.
- **Intervals' "Reprocess file" undoes the enrichment** of that activity: Intervals
  re-reads its own, filtered copy. `enrich <id or link> --apply` (or the web
  page's *Actions → One activity again*) puts Garmin's values back. In upload mode
  Intervals holds the original itself, and reprocessing keeps everything.
- **Manual activities** (no device file) are skipped. **Strava-sourced**
  activities are never touched.
- One Garmin account and one Intervals athlete per data directory.
- Intraday series (stress, heart rate, Body Battery curves) have no place
  in Intervals' one-value-per-day wellness model; they stay in the raw
  archive.

## Troubleshooting

| Symptom | Meaning |
| --- | --- |
| `Garmin login needed` (also as a note in the Intervals calendar) | Run `login` interactively in the same environment the service uses. |
| `429` during `login` | The mobile login path was refused; the web path usually follows. Do not retry in a loop. |
| `Another bridge instance is running (wellness)` | A backfill holds that part; the rest keeps running, and the bridge goes on with it once the backfill is done. A scheduled `sync` first waits up to two minutes for it (`--lock-wait`), long enough for the minute's `watch`. For a backfill: another one is still working on that part. `(run)`: a background bridge runs already. |
| Garmin values gone after *Reprocess file* in Intervals | `enrich <the activity's id or link> --apply`, or the web page's *Actions → One activity again*. |
| Training Effect, its label or load empty although Garmin Connect shows them | The device writes none into its file (an Edge 510, say); the bridge takes them from Garmin's summary, final in the next scheduled activity scan at least twelve hours after the start (enrich mode), or at once with `enrich <id or link> --apply`. See [docs/FIELD_MAPPING.md](docs/FIELD_MAPPING.md). |
| `Expected exactly one FIT in archive, found 0` | Up to 0.12.7: Garmin's original of that activity is a GPX or TCX upload, not a FIT. 0.12.8 archives it and skips the activity. |
| `outcome: unmatched` | The official import has not created the activity yet; the next run looks again. An old activity of Intervals' first Garmin import is found by start and duration – not when two copies agree (two devices on the same ride). |
| `status` lists a *pending* upload | Upload mode: the request's outcome is unknown. Check Intervals before `reset-pending`. |
| `203/EXEC Permission denied` under systemd | SELinux: the virtualenv must not live under a web document root. |

## Security and privacy

Read [SECURITY.md](SECURITY.md) and [PRIVACY.md](PRIVACY.md). In short: no passwords stored,
tokens and the API key readable by the service user only, the data
directory is personal (routes, health data) and must never be committed or
shared, dry run by default, no deletions – except in Intervals, and only when you
switch it on: Garmin's filtered copy (swap mode with the `upload` method) and the virtual ride of a
merge (`BRIDGE_VIRTUAL_MERGE_DELETE`). The bridge talks to Garmin Connect, Intervals.icu, once a day pypi.org for
the update hint (a container also hub.docker.com), and the mail or ntfy server you set up for alerts – nothing else.

## Legal note

- With a **Personal API key**, the bridge reads **your** data through Garmin's official
  [Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-api/),
  the interface Garmin offers for exactly that.
- With the **sign-in**, the bridge signs in to Garmin Connect with **your** credentials and reads
  **your** data through the same private endpoints the Garmin Connect web app uses. Garmin's
  [Terms of Use](https://www.garmin.com/en-US/legal/terms-of-use/) prohibit automated access to the
  site. Using the sign-in is your decision and your risk; the consequence Garmin's terms provide
  for is suspension of your Garmin account. No such case is known for any of the long-standing
  open-source Garmin clients, but there is no guarantee.
- Keep the load modest. The defaults – one download per new activity, a few wellness reads a
  day, paced backfills – make the bridge behave like a person using the site. Don't shorten the
  pauses to hammer the API; it would hurt everyone using tools like this one.
- Everything the bridge fetches stays on your machine. Nothing leaves it except what you choose
  to write into your own Intervals.icu account.
- In the EU, the Data Act (Regulation (EU) 2023/2854) and the GDPR give you a right to the data
  your device generates; this tool is one way of exercising it for your own use.
- Independent hobby project: not affiliated with, endorsed by or supported by Garmin Ltd. or
  Intervals.icu. Garmin is a trademark of Garmin Ltd.; names are used only to describe
  compatibility. MIT licence: provided as is, without warranty of any kind.

## Acknowledgements

[cyberjunky/python-garminconnect](https://github.com/cyberjunky/python-garminconnect),
Garmin's [FIT SDK](https://developer.garmin.com/fit/), the
[Intervals.icu API](https://intervals.icu/api/v1/docs), and the
[forum thread](https://forum.intervals.icu/t/garmin-fit-fields-not-coming-in-possible-garmin-is-filtering-data-prior-to-sending-to-intervals-icu/124287)
that documented the problem.

MIT licensed.
