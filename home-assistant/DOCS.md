# Garmin Intervals Bridge

Garmin filters the FIT files it sends to Intervals.icu. This app puts the data back – Stamina,
Recovery Time, VO₂max, Training Effect … on every activity – syncs the wellness data the
official integration misses, puts your Garmin gear on the activities, and can write
ImReady4's training advice. Or, in backup mode, it simply keeps all your Garmin data here in
Home Assistant, no Intervals needed. It reads Garmin through Garmin's official Personal API with
a key, with your Garmin Connect sign-in, or both – see below.

## First start

1. **Configuration** tab: your **Intervals.icu API key** (Intervals.icu → Settings → Developer
   Settings → API key) and the **mode** – `enrich` is the usual one (Garmin's official import
   stays on), `backup` needs no key at all. Leave **Write to Intervals** off for now. *Save*.
2. **Start** the app, then open **Garmin Bridge** in the sidebar (or *Open web UI*):
   **Garmin** → your Garmin Connect e-mail and password, and the code if Garmin sends one.
   The password goes to Garmin once and is not stored; the session renews itself for about a
   year.
3. The **Log** tab (or the web page's *Log*) now shows what the bridge *would* write. When
   that looks right: **Write to Intervals** on, *Save*, restart the app.

That's it. It checks Intervals every 5 minutes and enriches a new activity within minutes
of Garmin's import; last night's wellness arrives once your watch has synced.

## Moving in from a NAS or another computer

Your Garmin session and archive can come along: stop the bridge there, copy its data folder
into Home Assistant's **share** folder as `share/garmin-bridge` (e.g. through the *Samba
share* app), then start this app. On its first start it takes the folder over – never over
data it already has – and carries on without a new Garmin sign-in.

## The web page

In the sidebar: what the bridge did, *Check now* for new activities and last night's values, the Garmin sign-in, gear and chart plans with a button
to carry them out, one activity again after Intervals' *Reprocess file*, the past (*Actions → The past*:
activities or wellness for a date range, optionally swapping in the originals, or wellness from the archive for
fields an update added – in the background, no terminal needed), today's training advice, the log. Home Assistant signs you in; nothing else can reach the page.
The page's *Log* shows the bridge's log with date and time.

## Options

| Option | |
| --- | --- |
| Mode | `enrich` (usual), `upload` (Garmin's official activity import switched off), `backup` (no Intervals) |
| Write to Intervals | off = dry run |
| Swap Garmin's filtered file for the original | puts your original file in place of the filtered copy – "Reprocess file" then keeps everything; nothing on Garmin Connect is touched |
| How to swap | `replace` (default): into the same activity, nothing deleted · `upload`: a new activity of your own, Garmin's copy deleted |
| Merge virtual rides into the Garmin ride | Zwift, MyWhoosh, Rouvy … and your Garmin on the same trainer session: the virtual ride's route, distance, speed and elevation go into the Garmin activity, the Garmin file stays as it is; optionally the trainer's power as Power2, the virtual ride's name, its laps as the intervals, the virtual ride deleted afterwards, and distance, speed and elevation corrected on the Garmin Connect activity too (needs the Garmin sign-in) |
| ImReady4 / HRV trend advice | the morning training advice into your wellness fields |
| Poll hours / interval / quiet interval | look for new activities less often, only during the day, or slower at night |
| Adaptive polling (beta) | learns when your activities usually end and checks often only then – fewer requests for Intervals.icu |
| Blood pressure | which reading of a day goes into Intervals' systolic and diastolic: `first` (default, usually the morning's), `average` or `off` |
| Calendar note when Garmin needs a sign-in | one note in your Intervals calendar when Garmin's session has ended (on by default) |
| Backup interval | backup mode: hours between runs (default 12) |
| Alert e-mail / Push messages (ntfy) | when Garmin wants a new sign-in or something has been failing for a day |
| Notify URL | tools that want to know about new activities and wellness data (several comma-separated), e.g. the Intervals Summits app: `http://<its hostname>:8766/sync` (hostname on its *Info* tab) |
| Time zone | empty = Home Assistant's |

Everything else, the backfill of the past and what each value means:
<https://github.com/futureweb/garmin-intervals-bridge>. Questions and reports:
<https://forum.intervals.icu/t/132863>.

For a Garmin Personal API key, leave `garmin_source` at `auto` (or choose an explicit source) and
enter `garmin_personal_api_key` in the password field. Optionally set
`garmin_personal_api_key_expires` to its `YYYY-MM-DD` expiry for reminders. Hybrid credentials must
belong to the same account. See [Personal API coverage](https://github.com/futureweb/garmin-intervals-bridge/blob/main/docs/PERSONAL_API.md) for what each mode reads.
