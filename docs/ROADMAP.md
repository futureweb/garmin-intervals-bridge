# Roadmap

Where the bridge stands and where it goes. Ideas and reports:
[forum thread](https://forum.intervals.icu/t/132863) or
[issues](https://github.com/futureweb/garmin-intervals-bridge/issues). What changed when:
[CHANGELOG.md](../CHANGELOG.md).

## There

- **Activities:** Garmin's filtered copy completed from the original FIT (*enrich*), the
  original put into it (*swap*, in place since Intervals' *replace file*), or the originals
  uploaded with the official import off (*upload*); one activity again after Intervals'
  *Reprocess file*. The route of a Zwift/MyWhoosh/Rouvy ride into the Garmin recording of the
  same session, the Garmin file untouched (*virtual merge*) – and, if wanted, its distance, speed
  and elevation corrected on the Garmin Connect activity as well.
- **Wellness:** the values the official integration misses, read once the watch has synced;
  the device's own wellness files and Health Snapshots; backfills of the past.
- **More:** gear from Garmin onto the activities, ImReady4's training advice and an
  experimental HRV-trend advice, 25 charts, a complete local archive – or *backup* mode
  without Intervals at all.
- **Garmin, two ways in:** Garmin's official Personal API with a key, the Garmin Connect
  sign-in, or both (hybrid: each takes its part; an expired sign-in doesn't stop the key's part,
  and while the key needs replacing, the sign-in brings the shared data); reminders before a key
  expires.
- **Running it:** `setup` and autostart on Windows, Mac and Linux; containers for Synology,
  Unraid and Docker; a Home Assistant app; systemd units; a web page with the Garmin sign-in;
  alerts by calendar note, e-mail or push message.

## Next

- **Home Assistant app:** feedback from real installs, then the polish it asks for.
- **Umbrel and CasaOS:** entries in their app stores, once the Home Assistant app has settled.
- **History in backup mode** from the web page, not only from a terminal.

## Waiting for Intervals.icu

Asked for in the [feature request](https://forum.intervals.icu/t/api-upload-a-file-onto-an-existing-activity-and-a-new-activity-webhook-for-api-key-users/132953):

- ~~Upload a file onto an existing activity~~ – there since October 2026
  (`POST /activity/{id}/file`), swap mode's default now. The source keeps saying Garmin's import, but
  such a file [should be considered the athlete's own data](https://forum.intervals.icu/t/132953/14);
  Intervals will very likely add a flag for data from Garmin's API (December 2026). Once it exists: check
  that a replaced file clears it, also one replaced before.
- **Being told about a new activity** (a webhook per API key, or an event stream) instead of
  asking every few minutes.

Open between Garmin and Intervals.icu: what Intervals may still pass on through its API for
data that came in through Garmin's – activities and, perhaps, wellness
([forum](https://forum.intervals.icu/t/api-access-to-intervals-icu/609/883)). Files and values
you upload yourself, as the upload mode and the wellness sync do, are not data from Garmin's API.

## Deliberately not

- **A hosted service.** Garmin sign-ins collected in one place would be a target and a
  liability; the bridge runs where your data is.
- **A signed stand-alone program.** It would cost certificates every year; `py -m` keeps
  Windows' Smart App Control content for free.
- **Garmin data the device did not record.** Nothing is estimated or made up; what Garmin
  does not deliver stays empty.
- **Deleting or uploading anything on Garmin Connect.** The bridge reads from Garmin; the one thing
  it writes there, only when switched on, is the corrected values of a merged virtual ride – what
  Garmin Connect's *Edit* changes, never a file. A map on Garmin Connect would need the activity
  deleted and uploaded again: Garmin's load history, badges and partner syncs would not follow.
