"""Fail-closed Garmin -> Intervals sync orchestration."""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

from . import hrvtrend, imready4, polling, vmerge
from .config import Settings
from .enrich import (
    SUMMARY_PENDING_DAYS,
    SUMMARY_PENDING_KEY,
    enrich_activity,
    exact_match,
    load_field_mappings,
    match_activity,
    read_summary,
)
from .enrich import (
    settled as summary_settled,
)
from .fit import NOT_FIT_SUFFIXES, InvalidFIT, NotFIT, decode_fit, sha256, validate_fit, wellness_bundle_index
from .garmin import DAY_ENDPOINTS, ESSENTIAL_ENDPOINTS, EXTRA_KEYS, GarminBlocked, _status_code
from .intake import fit_intake_values, intake_values, write_intake
from .intervals import rate_limited, refused
from .mapping import (
    CUSTOM_FIELDS,
    PROVISIONAL_CODES,
    PROVISIONAL_NATIVE,
    RECENT_FIELDS,
    final_read,
    get,
    map_wellness,
    merge_wellness,
    number,
    snapshot_corrections,
)
from .sources import merge_snapshot, supports
from .store import REFUSED_TIMES, InstanceBusy, Store
from .times import external_id_names, parse_utc

log = logging.getLogger(__name__)


def _error_name(exc: BaseException) -> str:
    """The error's type and, when it has one, the HTTP status: a log line that says what happened.
    A refused FIT file names its reason (fixed texts, no data from the file)."""
    if isinstance(exc, InvalidFIT):
        return f"InvalidFIT ({exc})"
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if status is None:
        found = re.search(r"\b(?:API Error|HTTP) (\d{3})\b", str(exc))
        status = found.group(1) if found else None
    return f"{type(exc).__name__} (HTTP {status})" if status else type(exc).__name__


def _record_failure(store: Store, gid: str, exc: BaseException) -> int | None:
    """Book a failed activity for its retry; None when it is given up instead – the same FIT file
    was refused REFUSED_TIMES times in a row, so asking again would not help (logged here)."""
    attempts = store.record_failure(gid, f"{type(exc).__name__}: {exc}", refused=getattr(exc, "digest", None))
    if store.activity_status(gid) != "invalid":
        return attempts
    log.warning("Activity %s given up: the same file came %d times and fails the FIT check every time (%s); "
                "no more retries – the health check names it once, an update of the bridge tries it again",
                gid, REFUSED_TIMES, _error_name(exc))
    return None


def _not_a_fit(store: Store, gid: str, exc: BaseException, metrics: dict) -> bool:
    """Garmin's original is a GPX or TCX: kept in the archive next to where the FIT would be, the
    activity skipped for good (no retries); False for any other error."""
    if not isinstance(exc, NotFIT):
        return False
    suffix = "." + exc.name.rsplit(".", 1)[-1].lower()
    store.atomic_save(store.fit_path(gid).with_suffix(suffix), exc.data)
    store.record_activity(gid, "skipped")
    metrics["not_fit"] = metrics.get("not_fit", 0) + 1
    log.info("Activity %s: %s – nothing to add, archived and not asked again", gid, exc)
    return True


def _gone_from_garmin(garmin: Any, store: Store, gid: str, exc: BaseException, metrics: dict) -> bool:
    """A 404 for an activity asked for by its id, and Garmin does not know the activity itself either: it
    was deleted on Garmin Connect. Skipped for good, like a GPX – asking again every week would never
    help, and the health check would name it every day. False for any other error, and when Garmin
    still has the activity (then the 404 was about something else, and the usual retries apply)."""
    if _status_code(exc) != 404:
        return False
    try:
        garmin.activity(gid)
    except GarminBlocked:
        raise
    except Exception as again:
        if _status_code(again) != 404:
            return False
    else:
        return False
    store.record_activity(gid, "skipped")
    metrics["gone"] = metrics.get("gone", 0) + 1
    log.warning("Activity %s: Garmin answers 404 for it – deleted on Garmin Connect, not asked again", gid)
    return True


def _known_not_fit(store: Store, gid: str) -> bool:
    """Its original was a GPX or TCX before: no need to ask Garmin again."""
    return any(store.fit_path(gid).with_suffix(s).is_file() for s in NOT_FIT_SUFFIXES)


_time = parse_utc


def activity_match(garmin: dict, remote: list[dict], tolerance_seconds: int = 180) -> dict | None:
    """Conservative safeguard: a remote activity starting near Garmin's UTC start
    blocks automatic upload even if metadata are missing or sport differs.

    An activity imported from Strava comes from the API as a stub (Strava's terms): no UTC start, no
    external ID, only the local start – compared with Garmin's local start, the same wall clock.
    """
    gid = str(garmin.get("activityId", ""))
    gt = _time(garmin.get("startTimeGMT"), garmin_gmt=True)
    if gt is None:
        # No reliable timestamp means we cannot prove absence of duplicates.
        raise ValueError("Garmin activity lacks startTimeGMT; refusing automatic upload")
    local = _time(garmin.get("startTimeLocal"), garmin_gmt=True)     # naive wall clock, read as UTC on both sides
    for item in remote:
        if not isinstance(item, dict):
            continue
        external = str(item.get("external_id") or "")
        if external_id_names(external, gid):
            return item
        it = _time(item.get("start_date"), garmin_gmt=True)
        if not it and not external:
            stub = _time(item.get("start_date_local"), garmin_gmt=True)
            if stub is None or local is None:
                # Unknown start data => absence of duplicates cannot be established.
                raise ValueError("Intervals returned an activity without usable UTC start/external ID")
            if abs((stub - local).total_seconds()) <= tolerance_seconds:
                return item
            continue
        if it and abs((it - gt).total_seconds()) <= tolerance_seconds:
            return item
    return None


def _garmin_day(garmin: dict) -> date:
    ts = _time(garmin.get("startTimeGMT"), garmin_gmt=True)
    if ts is None:
        raise ValueError("Activity missing startTimeGMT")
    return ts.date()


ARCHIVE_SETTLE_DAYS = 2     # Garmin attaches weather and gear to a fresh activity a little after the upload


def _archived_extras(store: Store, gid: str) -> dict | None:
    path = store.activity_extras_path(gid)
    if not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def archive_activity(gid: str, activity: dict, garmin: Any, store: Store, *, now: datetime | None = None) -> str:
    """Complete the local mirror of one activity: the recording itself, Garmin's own
    summary of it (names what the FIT only numbers) and what is not in the file at
    all (weather, gear, exercise sets, Garmin's own splits).

    Returns `on_disk`, `archived` or `pending`: extras that came back incomplete
    for a fresh activity are not kept, the next pass asks again. Older activities
    keep whatever Garmin still has. An archive entry from an earlier version gets
    only the extras it lacks.
    """
    path, meta = store.fit_path(gid), store.activity_json_path(gid)
    old = _archived_extras(store, gid)
    needed = tuple(k for k in EXTRA_KEYS if old is None or k not in old)
    missing = tuple(k for k in needed if supports(garmin, k))
    pending_key = f"archive:direct:{gid}"
    deferred = needed and getattr(garmin, "source", "direct") == "hybrid" and not missing
    if deferred and path.is_file() and meta.is_file():
        store.set_meta(pending_key, "pending")
    if path.is_file() and meta.is_file() and not missing:
        return "pending" if deferred else "on_disk"
    if not path.is_file():
        store.atomic_save(path, garmin.original_fit(gid))
    if not meta.is_file():
        store.save_activity_json(gid, garmin.activity(gid))
    if deferred:
        store.set_meta(pending_key, "pending")
        return "pending"
    if missing:
        found = garmin.activity_extras(activity, keys=None if old is None else missing)
        started = _time(activity.get("startTimeGMT"), garmin_gmt=True)
        current = now or datetime.now(timezone.utc)
        fresh = started is not None and current - started < timedelta(days=ARCHIVE_SETTLE_DAYS)
        if found.get("deferred"):
            store.set_meta(pending_key, "pending")
            return "pending"
        if found.get("errors") and fresh:
            log.info("Extras of %s not complete yet (%s); asking again next run",
                     gid, ", ".join(sorted(found["errors"])))
            return "pending"
        if old is not None:
            found = {**old, **found, "errors": {**(old.get("errors") or {}), **found.get("errors", {})}}
        store.save_activity_extras(gid, found)
        if store.get_meta(pending_key):
            store.delete_meta(pending_key, time.time() + 1)
    return "archived"


def resume_direct_archives(garmin: Any, store: Store) -> None:
    """At most three deferred extras per full run, including activities outside its lookback."""
    if not supports(garmin, "gear"):
        return
    pending = [(key, key.rsplit(":", 1)[-1]) for key, value in store.meta_items("archive:direct:*")
               if value and (value == "pending" or value.replace(".", "", 1).isdigit()
                             and float(value) <= time.time())]
    attempted = 0
    for key, gid in pending:
        try:
            activity = json.loads(store.activity_json_path(gid).read_text())
            if not isinstance(activity, dict) or not store.fit_path(gid).is_file():
                raise ValueError("Incomplete activity archive")
        except (OSError, ValueError):
            store.delete_meta(key, time.time() + 1)     # discovery can archive it again; never block the queue
            continue
        if attempted >= 3:
            break
        attempted += 1
        try:
            state = archive_activity(gid, activity, garmin, store)
            if state in ("on_disk", "archived"):
                store.delete_meta(key, time.time() + 1)
            else:
                store.set_meta(key, str(time.time() + 3600))
        except GarminBlocked:
            raise
        except Exception as exc:
            store.set_meta(key, str(time.time() + 3600))
            log.warning("Deferred extras of %s still waiting: %s", gid, _error_name(exc))
        if getattr(garmin, "direct_unavailable", False):
            break


def deferred_days(garmin: Any, store: Store, prefix: str, today: date) -> list[date]:
    """Resume at most three finished days of direct data once the direct session works again."""
    if getattr(garmin, "source", "direct") == "personal" or getattr(garmin, "direct_unavailable", False):
        return []
    days = []
    for key, value in store.meta_items(prefix + "*"):
        try:
            day = date.fromisoformat(key.removeprefix(prefix))
        except ValueError:
            store.delete_meta(key, time.time() + 1)
            continue
        if not value:
            store.delete_meta(key, time.time() + 1)
        elif day < today:
            days.append(day)
    return sorted(days)[:3]


INTAKE_SETTLE_HOURS = 12      # drinks and gear are logged after the ride: Garmin is asked again once, later


def complete_intake(gid: str, activity: dict, intervals_id: str | None, garmin: Any, intervals: Any, store: Store,
                    metrics: dict, *, apply: bool, now: datetime | None = None) -> None:
    """Fluid and food logged for an activity, into its Intervals fields, once the athlete had time to log.

    What the device knows – asked for right after the activity, and its sweat estimate – is in
    the original file and written at once; the summary half a day later fills what is still empty.
    The summary archived with the activity is reused when it was fetched late enough;
    otherwise it is asked for once more (one request), and the archive keeps the newer one.
    The same goes for its gear, which many pick in the app after the run (one more request):
    the archive gets the newer answer, and the gear sync takes it from there.
    Dry runs ask nothing: the first real run does it.
    """
    key = f"intake:{gid}"
    if not apply or not intervals_id or store.get_meta(key) is not None:
        return
    _file_intake(gid, intervals_id, intervals, store, metrics)
    started = _time(activity.get("startTimeGMT"), garmin_gmt=True)
    current = now or datetime.now(timezone.utc)
    settled = started is not None and current - started >= timedelta(hours=INTAKE_SETTLE_HOURS)
    if not settled:
        return
    path = store.activity_json_path(gid)
    summary = None
    if path.is_file() and path.stat().st_mtime >= started.timestamp() + INTAKE_SETTLE_HOURS * 3600:
        try:
            summary = json.loads(path.read_text())
        except (OSError, ValueError):
            summary = None
    if summary is None:
        summary = garmin.activity(gid)
        store.save_activity_json(gid, summary)
    extras = store.activity_extras_path(gid)
    if (supports(garmin, "gear") and extras.is_file()
            and extras.stat().st_mtime < started.timestamp() + INTAKE_SETTLE_HOURS * 3600):
        _refresh_gear(gid, activity, garmin, store)
    values = intake_values(summary)
    written = write_intake(intervals_id, values, intervals, apply=apply)
    if written:
        metrics["intake_written"] = metrics.get("intake_written", 0) + 1
        log.info("Intake of %s -> %s: %s", gid, intervals_id, written)
    store.set_meta(key, json.dumps(values, sort_keys=True))


def _file_values(store: Store, gid: str) -> dict[str, int] | None:
    """Intake and sweat from the archived original file; None without one."""
    path = store.fit_path(gid)
    if not path.is_file():
        return None
    try:
        messages, _ = decode_fit(path.read_bytes(), checked=True)    # checked when it was downloaded
    except Exception as exc:              # a file the decoder cannot read must not hold up the summary
        log.warning("Intake of %s: original file not readable (%s); the summary half a day later fills it",
                    gid, _error_name(exc))
        return {}
    return fit_intake_values(messages)


def _file_intake(gid: str, intervals_id: str, intervals: Any, store: Store, metrics: dict) -> None:
    """Once per activity, as soon as its original is on disk."""
    key = f"intake-file:{gid}"
    if store.get_meta(key) is not None or (values := _file_values(store, gid)) is None:
        return
    written = write_intake(intervals_id, values, intervals, apply=True)
    if written:
        metrics["intake_written"] = metrics.get("intake_written", 0) + 1
        log.info("Intake of %s -> %s from the file: %s", gid, intervals_id, written)
    store.set_meta(key, json.dumps(values, sort_keys=True))


def restore_intake(gid: str, intervals_id: str, intervals: Any, store: Store, *, apply: bool) -> dict:
    """The logged intake again, from the archived summary – or before it is archived, from the
    original file – with no Garmin request: Intervals' "Reprocess file" empties fields the file
    does not fill. Only empty fields are written."""
    path = store.activity_json_path(gid)
    try:
        summary = json.loads(path.read_text()) if path.is_file() else None
    except (OSError, ValueError):
        summary = None
    values = intake_values(summary) if summary else _file_values(store, gid)
    return write_intake(intervals_id, values, intervals, apply=apply) if values else {}


def _refresh_gear(gid: str, activity: dict, garmin: Any, store: Store) -> None:
    """The archived extras with Garmin's current gear of the activity; an error keeps the old answer."""
    found = garmin.activity_extras(activity, keys=("gear",))
    if "gear" in found.get("errors", {}) or "gear" not in found:
        return
    try:
        archived = json.loads(store.activity_extras_path(gid).read_text())
    except (OSError, ValueError):
        return
    if archived.get("gear") != found["gear"]:
        log.info("Gear of %s changed after the activity (picked later in the app)", gid)
    errors = {k: v for k, v in (archived.get("errors") or {}).items() if k != "gear"}
    store.save_activity_extras(gid, {**archived, "gear": found["gear"], "errors": errors})


def _complete_intake(gid: str, activity: dict, intervals_id: str | None, garmin: Any, intervals: Any, store: Store,
                     metrics: dict, *, apply: bool) -> None:
    """Like _complete_archive: a failure here is logged and tried next run, never held against the activity."""
    try:
        complete_intake(gid, activity, intervals_id, garmin, intervals, store, metrics, apply=apply)
    except GarminBlocked:
        raise
    except Exception as exc:
        if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
            raise
        log.warning("Intake of %s not written: %s; next run tries again", gid, _error_name(exc))
    try:
        complete_summary_fields(gid, activity, intervals_id, garmin, intervals, store, metrics, apply=apply)
    except GarminBlocked:
        raise
    except Exception as exc:
        if rate_limited(exc) is not None:
            raise
        log.warning("Training Effect and load of %s from Garmin's summary not written: %s; next run tries again",
                    gid, _error_name(exc))


def _mark(value: str | None) -> dict:
    try:
        mark = json.loads(value) if value else {}
    except ValueError:
        return {}
    return mark if isinstance(mark, dict) else {}


def complete_summary_fields(gid: str, activity: dict, intervals_id: str | None, garmin: Any, intervals: Any,
                            store: Store, metrics: dict, *, apply: bool, now: datetime | None = None) -> bool:
    """Training Effect and load the device's file does not carry, from Garmin's settled summary: once the
    activity is twelve hours old, when its enrichment marked such fields (an Edge 510 writes none;
    Garmin Connect computes them afterwards). The summary archived late enough – by the intake, say –
    is reused, else asked for once. The mark stays until a pass went through. True when it ran."""
    key = SUMMARY_PENDING_KEY + gid
    mark = _mark(store.get_meta(key))
    if not apply or not mark:
        return False
    # the activity the bridge knows now: a swap may have replaced the one marked
    intervals_id = intervals_id or store.activity_intervals_id(gid) or mark.get("intervals_id")
    started = _time(mark.get("start")) or _time(activity.get("startTimeGMT"), garmin_gmt=True)
    current = now or datetime.now(timezone.utc)
    if not intervals_id or started is None:
        store.delete_meta(key, time.time() + 1)     # nothing to go on
        return False
    if current - started < timedelta(hours=INTAKE_SETTLE_HOURS):
        return False
    summary, saved = read_summary(store, gid)
    if summary is None or not summary_settled(started, saved):
        summary = garmin.activity(gid)
        store.save_activity_json(gid, summary)
    result = enrich_activity(gid, garmin, intervals, store, apply=True, intervals_id=str(intervals_id),
                             recheck=True, summary=summary)
    filled = (result.get("fields") or {}).get("from_garmin_summary") or []
    if filled and result.get("outcome") == "enriched":
        metrics["fields_written"] = metrics.get("fields_written", 0) + len(filled)
        log.info("Garmin's summary of %s -> %s: %s", gid, intervals_id, filled)
    return True


SUMMARIES_BY_ID = 5              # per full run: marked activities that left the scan window
SUMMARY_RETRY_HOURS = 6          # after a failed attempt, the others go first


def _complete_marked_summaries(garmin: Any, intervals: Any, store: Store, metrics: dict, listed: set[str], *,
                               apply: bool, now: datetime | None = None) -> None:
    """Marked activities the scan no longer lists (a short scan window, an evening ride), by their mark:
    the longest waiting first, a failed one again after SUMMARY_RETRY_HOURS. A mark older than
    SUMMARY_PENDING_DAYS is given up."""
    if not apply:
        return
    current = now or datetime.now(timezone.utc)
    due: list[tuple[float, str, dict]] = []
    for key, value in store.meta_items(SUMMARY_PENDING_KEY + "*"):
        gid = key.removeprefix(SUMMARY_PENDING_KEY)
        mark = _mark(value)
        started = _time(mark.get("start"))
        if started is None or current - started > timedelta(days=SUMMARY_PENDING_DAYS):
            store.delete_meta(key, time.time() + 1)
            log.info("Garmin's summary of %s: no longer waited for", gid)
            continue
        if gid in listed or current - started < timedelta(hours=INTAKE_SETTLE_HOURS):
            continue                              # the scan does it, or not yet
        tried = mark.get("tried")
        if isinstance(tried, (int, float)) and current.timestamp() - tried < SUMMARY_RETRY_HOURS * 3600:
            continue
        due.append((float(tried or 0), gid, mark))
    for _, gid, mark in sorted(due)[:SUMMARIES_BY_ID]:
        try:
            complete_summary_fields(gid, {}, None, garmin, intervals, store, metrics, apply=apply, now=current)
        except GarminBlocked:
            raise
        except Exception as exc:
            if rate_limited(exc) is not None:
                raise
            if store.get_meta(SUMMARY_PENDING_KEY + gid):
                store.set_meta(SUMMARY_PENDING_KEY + gid, json.dumps({**mark, "tried": current.timestamp()}))
            log.warning("Training Effect and load of %s from Garmin's summary not written: %s; tried again "
                        "later", gid, _error_name(exc))


def backfill_intake(intervals: Any, store: Store, *, start: date, end: date, apply: bool,
                    pause_seconds: float = 0) -> dict:
    """Intake and sweat fields for past activities from the archived Garmin summaries: no Garmin request.

    The Intervals activity is the one the bridge enriched or uploaded, else the one whose
    external id names the Garmin activity (a bare number only from the official sync), else the
    one copy of the official sync whose start and duration agree: Intervals' first Garmin
    import names Garmin's file (`<user>_<file id>.fit`), not the activity. `pause_seconds`
    after each activity read from Intervals: a few hundred in a row draw an HTTP 429.
    """
    found = []
    for path in sorted((store.base / "raw" / "activities").glob("*.json")):
        gid = path.stem
        if path.name.endswith(".extras.json") or not gid.isdecimal():
            continue
        try:
            summary = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        dto = summary.get("summaryDTO") or {}
        day = str(dto.get("startTimeLocal") or "")[:10]
        if start.isoformat() <= day <= end.isoformat() and (values := intake_values(summary)):
            found.append((day, gid, values, {"activityId": gid, "startTimeGMT": dto.get("startTimeGMT"),
                                             "duration": dto.get("duration")}))
    metrics = {"with_intake": len(found), "written": 0, "already": 0, "unmatched": 0}
    months: dict[str, list[dict]] = {}
    items = intervals.custom_items() if found else []      # read once: which fields exist, an own sweat field
    for day, gid, values, garmin in found:
        intervals_id = store.activity_intervals_id(gid)
        if not intervals_id:
            month = day[:7]
            if month not in months:
                first = date.fromisoformat(f"{month}-01")
                after = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
                months[month] = intervals.activities(first - timedelta(days=1), after,
                                                     fields=["id", "external_id", "source", "start_date",
                                                             "moving_time", "elapsed_time"])
            match = exact_match(months[month], gid) or match_activity(garmin, months[month])
            intervals_id = str(match["id"]) if match else None
        if not intervals_id:
            metrics["unmatched"] += 1
            continue
        written = write_intake(intervals_id, values, intervals, apply=apply, items=items)
        metrics["written" if written else "already"] += 1
        if apply:
            store.set_meta(f"intake:{gid}", json.dumps(values, sort_keys=True))
        if pause_seconds:
            time.sleep(pause_seconds)
    return metrics


def files_missing(store: Store, day: date, now: datetime | None = None) -> bool:
    """No original files of this day on disk – or only those of the morning (kept while the day runs,
    until it is over) – or Garmin said "none" before a late device sync could have brought them (within
    two days of the day): worth asking once more."""
    index = store.load_wellness_index(day)
    if index is None:
        return True
    now = now or datetime.now(timezone.utc)
    if index.get("partial") and not index.get("final_none"):
        try:
            return now >= datetime.fromisoformat(str(index.get("until")))
        except (TypeError, ValueError):
            return True
    if index.get("files") and not index.get("final_none"):
        return False
    try:
        fetched = datetime.fromisoformat(str(index.get("final_none") or index.get("fetched")))
    except ValueError:
        return False
    late = datetime.combine(day + timedelta(days=2), datetime.min.time(), tzinfo=timezone.utc)
    return fetched < late <= now


def _utc_now(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


def mirror_wellness_files(day: date, garmin: Any, store: Store, now: datetime | None = None) -> str:
    """Keep the device's original wellness files of a finished day: `on_disk`, `saved`, or
    `none` when Garmin has no files for it (recorded too; asked once more if that came early).
    The files kept this morning (see keep_running_day_files) are replaced by the complete ones;
    if Garmin has none now, they stay."""
    if not supports(garmin, "wellness_files"):
        return "unsupported" if getattr(garmin, "source", "direct") == "personal" else "deferred"
    if not files_missing(store, day, now):
        return "on_disk"
    data = garmin.wellness_files(day)
    if not supports(garmin, "wellness_files"):
        return "deferred"
    fetched = _utc_now(now)
    if not data:
        old = store.load_wellness_index(day)
        if old and old.get("partial") and old.get("files"):
            store.save_wellness_files(day, None, {**old, "final_none": fetched})     # the ZIP stays as it is
            log.info("Wellness files of %s: Garmin has none now; the files of the morning stay", day)
            return "none"
        store.save_wellness_files(day, None, {"files": 0, "kinds": {}, "invalid": [], "health_snapshots": [],
                                              "fetched": fetched})
        return "none"
    index = {**wellness_bundle_index(data), "fetched": fetched}
    store.save_wellness_files(day, data, index)
    if index["invalid"]:
        log.warning("Wellness files of %s: %d of %d failed the FIT check; kept as delivered",
                    day, len(index["invalid"]), index["files"])
    return "saved"


def night_files_on_disk(store: Store, day: date) -> bool:
    """Whether the files kept for the day include the night's sleep file (SLEEP_DATA, with the sleep scores)."""
    return bool(((store.load_wellness_index(day) or {}).get("kinds") or {}).get(NIGHT_FILE_KIND))


def keep_running_day_files(day: date, data: bytes | None, store: Store, tz: Any,
                           now: datetime | None = None) -> str:
    """Keep today's original files as far as the device has synced: `night` once the night's sleep
    file is among them, `no-night` before that, `none` when Garmin has none yet.

    Garmin files the night under the day you wake up, so the sleep file (with the sleep scores) is
    in today's files, not yesterday's. They are kept as a partial until the day is over; then the final
    read replaces them with the complete files. A later download replaces an earlier one of the same
    day only if it has at least as many files."""
    if data:
        index = {**wellness_bundle_index(data), "fetched": _utc_now(now), "partial": True,
                 "until": datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=tz).isoformat()}
        old = store.load_wellness_index(day)
        if index["files"] and (old is None or (old.get("partial") and int(old.get("files") or 0) <= index["files"])):
            store.save_wellness_files(day, data, index)
            if index["invalid"]:
                log.warning("Wellness files of %s so far: %d of %d failed the FIT check; kept as delivered",
                            day, len(index["invalid"]), index["files"])
    if night_files_on_disk(store, day):
        return "night"
    return "no-night" if data else "none"


def sync_wellness_files(settings: Settings, garmin: Any, store: Store, *, days: list[date],
                        pause_seconds: float = 0.0) -> dict:
    """Backfill: mirror the original wellness files of every given day not on disk yet."""
    metrics = {"days": len(days), "saved": 0, "on_disk": 0, "none": 0, "failed": 0, "health_snapshots": 0}
    if not supports(garmin, "wellness_files"):
        return {**metrics, "unsupported": len(days)}
    for day in days:
        try:
            state = mirror_wellness_files(day, garmin, store)
        except GarminBlocked:
            raise
        except Exception as exc:
            metrics["failed"] += 1
            log.warning("Wellness files of %s not mirrored: %s", day, _error_name(exc))
            continue
        metrics[state] = metrics.get(state, 0) + 1
        if state == "saved":
            metrics["health_snapshots"] += len((store.load_wellness_index(day) or {}).get("health_snapshots") or [])
            log.info("Mirrored wellness files of %s", day)
        if state != "on_disk" and pause_seconds:
            time.sleep(pause_seconds)
    return metrics


def _complete_archive(gid: str, activity: dict, garmin: Any, store: Store, metrics: dict) -> str:
    """The regular runs keep the mirror complete for every activity they handle, so
    `--archive-only` is only ever needed for the past. A failure here is logged and
    tried again next run, never held against the activity: the enrichment or upload
    it belongs to has already succeeded.
    """
    try:
        state = archive_activity(gid, activity, garmin, store)
    except GarminBlocked:
        raise
    except Exception as exc:
        metrics["archive_failed"] += 1
        log.warning("Archiving the summary of %s failed with %s; next run tries again", gid, _error_name(exc))
        return "failed"
    if state == "archived":
        metrics["archived"] += 1
        log.info("Archived summary and extras of %s", gid)
    elif state == "pending":
        metrics["archive_pending"] += 1
    return state


def _beside_virtual(activity: dict, remote: list[dict]) -> bool:
    """An indoor Garmin ride with a virtual ride in Intervals covering it: the merge's other half."""
    if not vmerge.indoor_garmin_ride(activity):
        return False
    start = _time(activity.get("startTimeGMT"), garmin_gmt=True)
    seconds = activity.get("elapsedDuration") or activity.get("duration")
    if start is None or not isinstance(seconds, (int, float)) or seconds <= 0:
        return False
    base = {"start_date": start.isoformat(), "elapsed_time": seconds}
    return any(vmerge.virtual_ride(x) and vmerge.overlap(base, x) >= vmerge.MIN_OVERLAP for x in remote)


def _sync_one_activity(activity: dict, gid: str, garmin: Any, intervals: Any, store: Store,
                       remote: list[dict], metrics: dict, *, apply: bool, allow_upload: bool,
                       virtual_merge: bool = False) -> None:
    path = store.fit_path(gid)
    if not path.is_file():
        fit = garmin.original_fit(gid)
        store.atomic_save(path, fit)
        metrics["downloaded"] += 1
    else:
        try:
            validate_fit(path.read_bytes())
        except ValueError:
            fit = garmin.original_fit(gid)
            store.atomic_save(path, fit)
            metrics["downloaded"] += 1
    digest = sha256(path.read_bytes())
    status = store.activity_status(gid)
    if status in ("uploaded", "pending"):
        metrics["pending"] += int(status == "pending")
        log.info("FIT %s already tracked as %s; not reposting", gid, status)
        return
    known = store.activity_row(gid)[1]
    if status == "remote_exists" and known and vmerge.deleted_partner(store, known):
        log.info("FIT %s: its route went into %s (virtual merge) and it was deleted; not uploaded", gid,
                 vmerge.merged_into(store, known))
        return
    # Always re-evaluate remote existence; old manual imports need preservation. With the virtual
    # merge on, a virtual ride beside an indoor Garmin ride is the other half, not a copy.
    candidates = vmerge.upload_blockers(activity, remote) if virtual_merge else remote
    duplicate = activity_match(activity, candidates)
    if duplicate is None and len(candidates) < len(remote) and activity_match(activity, remote) is not None:
        log.info("FIT %s: the ride beside it in Intervals is a virtual ride, not a copy – it goes in for the merge",
                 gid)
    if duplicate is not None:
        store.record_activity(gid, "remote_exists", digest, str(duplicate.get("id") or ""))
        metrics["remote_exists"] += 1
        log.info("FIT %s already present remotely; not replacing", gid)
        return
    store.record_activity(gid, "downloaded", digest)
    if not apply or not allow_upload:
        metrics["would_upload"] += 1
        log.info("DRY/SAFE FIT %s: new original ready; upload NOT performed", gid)
        return
    # Query Intervals again immediately before upload for race protection.
    nearby = intervals.nearby_activities(_garmin_day(activity))
    duplicate = activity_match(activity, vmerge.upload_blockers(activity, nearby) if virtual_merge else nearby)
    if duplicate is not None:
        store.record_activity(gid, "remote_exists", digest, str(duplicate.get("id") or ""))
        metrics["remote_exists"] += 1
        return
    # Pending is durable: after a timeout/crash, NEVER automatically retry
    # a potentially successful upload. Manual reconciliation required.
    store.record_activity(gid, "pending", digest)
    result = intervals.upload_fit(gid, path)
    if not result.get("created"):
        # 200 means *no* new activity. Keep the pending lock; diagnose
        # what Intervals considered a duplicate before trying again.
        log.warning("Intervals did not create Garmin activity %s; manual reconciliation needed", gid)
        metrics["pending"] += 1
        return
    entries = result.get("items", [])
    imported_id = str(entries[0].get("id", "")) if entries and isinstance(entries[0], dict) else ""
    store.record_activity(gid, "uploaded", digest, imported_id)
    metrics["uploaded"] += 1
    log.info("Uploaded original FIT for Garmin ID %s", gid)


CATCH_UP_DAYS = 14              # after a pause the scheduled runs look back to the last one, at most this far
CATCH_UP_KEY = "catchup:"       # + scope: the first day a pause left to read, until a run has read it


def _garmin_nights(store: Store, day: date) -> bool:
    """Whether Garmin delivers this person's nights: a morning read found sleep within the last week."""
    return any(store.get_meta(f"wellness:morning:{day - timedelta(days=o)}") for o in range(1, GARMIN_NIGHT_DAYS + 1))


def note_pause(settings: Settings, store: Store, today: date) -> None:
    """A computer switched on once a week, a server down for days, a Garmin sign-in that waited:
    the bridge's last run is older than its usual window. Remember, for activities and wellness,
    the first day the scheduled runs have to read again – the window as it was at the last run,
    at most CATCH_UP_DAYS back. A new install has no last run: the usual window.

    A pause is a whole day without a run: the night of a bridge that runs on (last run yesterday)
    only moves the window. Each pause is noted once – the same run asks again after its
    activities are caught up, before it is recorded itself."""
    last = max(store.last_run("sync") or 0, store.last_run("watch") or 0)
    if not last:
        return
    last_day = datetime.fromtimestamp(last, settings.timezone).date()
    if (today - last_day).days < 2 or store.get_meta(CATCH_UP_KEY + "from") == f"{last:.0f}":
        return
    store.set_meta(CATCH_UP_KEY + "from", f"{last:.0f}")
    for scope, base in (("activities", settings.activity_days), ("wellness", settings.wellness_days)):
        start = max(last_day - timedelta(days=base - 1), today - timedelta(days=CATCH_UP_DAYS - 1))
        if start >= today - timedelta(days=base - 1):
            continue                                  # no pause: the usual window covers it
        saved = store.get_meta(CATCH_UP_KEY + scope)
        if saved and date.fromisoformat(saved) <= start:
            continue
        store.set_meta(CATCH_UP_KEY + scope, start.isoformat())
        log.info("Back after a pause (last run %s): %s from %s on", last_day, scope, start)


def catch_up_days(store: Store, scope: str, base: int, today: date) -> int:
    """The scheduled run's lookback: `base`, or back to the first day a pause left to read."""
    saved = store.get_meta(CATCH_UP_KEY + scope)
    if not saved:
        return base
    start = max(date.fromisoformat(saved), today - timedelta(days=max(base, CATCH_UP_DAYS) - 1))
    return max(base, (today - start).days + 1)


def caught_up(store: Store, scope: str) -> None:
    if store.get_meta(CATCH_UP_KEY + scope):
        store.set_meta(CATCH_UP_KEY + scope, "")
        log.info("Caught up: %s", scope)


def sync_activities(settings: Settings, garmin: Any, intervals: Any, store: Store,
                    *, apply: bool, allow_upload: bool, activity_days: int | None = None,
                    today: date | None = None, date_range: tuple[date, date] | None = None,
                    pause_seconds: float = 0.0, catch_up: bool = False, virtual_only: bool = False) -> dict:
    """Upload mode: every Garmin activity Intervals does not have is uploaded as the athlete's
    own file. `date_range` replaces the lookback for a backfill; `pause_seconds` paces it.
    `catch_up` (the scheduled full runs): after a pause, back to the bridge's last run.
    `virtual_only` (a backfill for the merge): only the indoor Garmin rides a virtual ride in
    Intervals covers – those deleted in favour of the virtual ride come back and are merged."""
    store.retry_after_update()
    if not date_range:
        resume_direct_archives(garmin, store)
    if date_range:
        start, current = date_range
    else:
        current = today or datetime.now(settings.timezone).date()
        lookback = activity_days or settings.activity_days
        if catch_up:
            note_pause(settings, store, current)
            lookback = catch_up_days(store, "activities", lookback, current)
        start = current - timedelta(days=lookback - 1)
    activities = garmin.activities(start, current)
    metrics = {"seen": 0, "downloaded": 0, "remote_exists": 0, "uploaded": 0, "pending": 0,
               "would_upload": 0, "skipped": 0, "deferred": 0, "failed": 0,
               "archived": 0, "archive_pending": 0, "archive_failed": 0}
    merge_on = bool(getattr(settings, "virtual_merge", False)) or virtual_only
    # Never rely solely on the hash of partner-filtered and original FIT files.
    remote = intervals.activities(start - timedelta(days=1), current + timedelta(days=1))
    for activity in sorted(activities, key=lambda a: str(a.get("startTimeGMT") or "")):
        gid = str(activity["activityId"])
        if not gid.isdecimal():
            log.warning("Ignoring invalid Garmin activity ID")
            continue
        metrics["seen"] += 1
        if activity.get("manualActivity") is True:
            # Manual entries carry no device recording; Garmin's original export
            # has nothing to return for them and would fail on every run.
            if store.activity_status(gid) != "skipped":
                store.record_activity(gid, "skipped")
            metrics["skipped"] += 1
            continue
        if _known_not_fit(store, gid):
            metrics["skipped"] += 1
            continue
        if store.is_deferred(gid):
            metrics["deferred"] += 1
            continue
        if virtual_only and not _beside_virtual(activity, remote):
            metrics["not_beside_virtual"] = metrics.get("not_beside_virtual", 0) + 1
            continue
        # One broken activity must never stop the others. Errors are recorded
        # per activity with backoff; only a Garmin-wide block aborts the run.
        try:
            before = metrics["downloaded"] + metrics["uploaded"] + metrics["would_upload"]
            _sync_one_activity(activity, gid, garmin, intervals, store, remote, metrics,
                               apply=apply, allow_upload=allow_upload, virtual_merge=merge_on)
            asked = _complete_archive(gid, activity, garmin, store, metrics) != "on_disk"
            _complete_intake(gid, activity, store.activity_intervals_id(gid), garmin, intervals, store, metrics,
                             apply=apply)
            moved = metrics["downloaded"] + metrics["uploaded"] + metrics["would_upload"] > before
            if pause_seconds and (asked or moved):
                time.sleep(pause_seconds)
        except GarminBlocked:
            raise
        except Exception as exc:
            if store.activity_status(gid) == "pending" and refused(exc):
                store.record_activity(gid, "downloaded")    # Intervals refused it: nothing went in
            if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
                raise
            if store.activity_status(gid) == "pending":
                # The upload request itself failed after the pending lock was taken:
                # its outcome is unknown, so it stays pending and is never retried blindly.
                metrics["pending"] += 1
                log.error("Upload of %s ended with %s; outcome unknown, left pending for manual check",
                          gid, _error_name(exc))
                continue
            if _not_a_fit(store, gid, exc, metrics):
                continue
            attempts = _record_failure(store, gid, exc)
            metrics["failed"] += 1
            if attempts is not None:
                log.warning("Activity %s failed with %s (attempt %d); retrying later with backoff",
                            gid, _error_name(exc), attempts)
    if metrics["uploaded"] or (catch_up and not date_range):     # a backfill merges what it brought too
        vmerge.merge_pass(settings, intervals, store, start - timedelta(days=1), current + timedelta(days=1),
                          apply=apply, metrics=metrics, garmin=garmin)
    if catch_up and not date_range and not metrics["failed"]:
        caught_up(store, "activities")                 # a failed one keeps the window: retried in it
    return metrics

def sync_enrich(settings: Settings, garmin: Any, intervals: Any, store: Store, *, apply: bool,
                activity_days: int | None = None, today: date | None = None,
                date_range: tuple[date, date] | None = None, pause_seconds: float = 0.0,
                archive_only: bool = False, scan_interval_minutes: int = 0, swap: bool = False,
                catch_up: bool = False) -> dict:
    """Scheduled enrich mode: for every recent Garmin activity, add to the officially
    synced Intervals activity what the partner copy lacks. Never uploads, never deletes.

    `date_range` replaces the lookback for a backfill; `pause_seconds` spaces the
    activities out so a long backfill stays polite towards Garmin. `archive_only`
    downloads the originals that are not on disk yet and leaves Intervals alone: a
    local mirror of every recording, for whatever is extracted from it later.

    `scan_interval_minutes` is for the scheduled runs: the watch already enriches every
    activity the moment Intervals imports it, so the scan of Garmin's list is a safety
    net (late imports, retries, new field definitions) and is skipped while the last one
    is younger than this, unless a failed activity is due for its retry.
    """
    store.retry_after_update()
    if not date_range:
        resume_direct_archives(garmin, store)
    if catch_up and not date_range and not archive_only:
        note_pause(settings, store, today or datetime.now(settings.timezone).date())
    if (scan_interval_minutes and not date_range and not archive_only
            and not store.get_meta(CATCH_UP_KEY + "activities")):     # a pause to catch up: the scan now
        last = store.meta_updated("activity_scan")
        retry_due = any(not f["next_retry"] or f["next_retry"] <= time.time() for f in store.failed_activities())
        if last and time.time() - last < scan_interval_minutes * 60 and not retry_due:
            return {"seen": 0, "skipped": 0, "deferred": 0, "failed": 0, "unmatched": 0,
                    "already_enriched": 0, "nothing_to_add": 0, "planned": 0, "enriched": 0,
                    "fields_written": 0, "streams_written": 0, "archived": 0, "on_disk": 0,
                    "archive_pending": 0, "archive_failed": 0, "scan_skipped": 1}
    if date_range:
        start, current = date_range
    else:
        current = today or datetime.now(settings.timezone).date()
        lookback = activity_days or settings.activity_days
        if catch_up and not archive_only:
            lookback = catch_up_days(store, "activities", lookback, current)
        start = current - timedelta(days=lookback - 1)
    activities = garmin.activities(start, current)
    metrics = {"seen": 0, "skipped": 0, "deferred": 0, "failed": 0, "unmatched": 0,
               "already_enriched": 0, "nothing_to_add": 0, "planned": 0, "enriched": 0,
               "fields_written": 0, "streams_written": 0, "archived": 0, "on_disk": 0,
               "archive_pending": 0, "archive_failed": 0, "merged_away": 0}
    if not archive_only:
        remote = intervals.activities(start - timedelta(days=1), current + timedelta(days=1),
                                      fields=["id", "external_id", "source", "start_date", "moving_time",
                                              "elapsed_time"])
        mappings = load_field_mappings(intervals.custom_items())
    for activity in sorted(activities, key=lambda a: str(a.get("startTimeGMT") or "")):
        gid = str(activity["activityId"])
        if not gid.isdecimal():
            continue
        metrics["seen"] += 1
        if activity.get("manualActivity") is True or _known_not_fit(store, gid):
            metrics["skipped"] += 1
            continue
        if store.is_deferred(gid):
            metrics["deferred"] += 1
            continue
        try:
            if archive_only:
                state = archive_activity(gid, activity, garmin, store)
                if state == "on_disk":
                    metrics["on_disk"] += 1
                    continue
                metrics["archived" if state == "archived" else "archive_pending"] += 1
                if state == "archived":
                    log.info("Archived original of %s (%s)", gid, str(activity.get("startTimeLocal") or "")[:10])
                if pause_seconds:
                    time.sleep(pause_seconds)
                store.clear_failure(gid)
                continue
            result = None
            copy = next((c for c in remote if str(c.get("source") or "").upper() == "GARMIN_CONNECT"
                         and str(c.get("external_id") or "") == gid), None)
            # swap mode, and a backfill with --swap: the original into Garmin's copy (in place, so the past too)
            if copy is not None and (swap or (getattr(settings, "swap", False) and not date_range)):
                swapped = _try_swap(settings, gid, str(copy["id"]), garmin, intervals, store, metrics, apply=apply,
                                    method="replace" if swap else None)
                if swapped:
                    result = {"outcome": "swapped", "intervals_id": swapped}
            elif copy is None and swap:
                # a backfill with --swap: an upload of your own of this recording takes the original too
                from .swap import own_upload_pair
                upload, reason = own_upload_pair(activity, remote, activities)
                if reason:
                    metrics["swap_kept"] = metrics.get("swap_kept", 0) + 1
                    log.info("Swap: no upload of yours takes the original of %s: %s", gid, reason)
                elif upload is not None:
                    swapped = _try_swap(settings, gid, str(upload["id"]), garmin, intervals, store, metrics,
                                        apply=apply, method="replace", own=True)
                    if swapped:
                        result = {"outcome": "swapped", "intervals_id": swapped}
            if result is None and vmerge.deleted_partner(store, store.activity_intervals_id(gid) or ""):
                result = {"outcome": "merged_away"}     # a virtual ride: its route is in a Garmin ride, it is gone
            if result is None:
                result = enrich_activity(gid, garmin, intervals, store, apply=apply,
                                         remote_candidates=remote, mappings=mappings, garmin_activity=activity)
            asked = _complete_archive(gid, activity, garmin, store, metrics) != "on_disk"
            _complete_intake(gid, activity, result.get("intervals_id"), garmin, intervals, store, metrics,
                             apply=apply)
            if pause_seconds and (asked or result["outcome"] not in ("already_enriched",)):
                time.sleep(pause_seconds)
        except GarminBlocked:
            raise
        except Exception as exc:
            if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
                raise
            if _not_a_fit(store, gid, exc, metrics):
                continue
            attempts = _record_failure(store, gid, exc)
            metrics["failed"] += 1
            if attempts is not None:
                log.warning("Enrich %s failed with %s (attempt %d); retrying later", gid, _error_name(exc), attempts)
            continue
        store.clear_failure(gid)
        outcome = result["outcome"]
        if outcome == "swapped":
            continue                                   # counted by _try_swap
        metrics[outcome] += 1
        if outcome == "unmatched":
            log.info("Activity %s has no Intervals counterpart yet; will look again next run", gid)
        elif outcome in ("planned", "enriched"):
            fields = sorted(result["fields"]["writes"])
            streams = [w["type"] for w in result["streams"]["writes"]]
            if outcome == "enriched":
                metrics["fields_written"] += len(fields)
                metrics["streams_written"] += len(streams)
            log.info("%s %s -> %s: fields %s, streams %s",
                     "ENRICHED" if outcome == "enriched" else "DRY-RUN would enrich",
                     gid, result["intervals_id"], fields, streams)
    if not date_range and not archive_only:
        listed = {str(a.get("activityId")) for a in activities}
        _retry_overdue(garmin, intervals, store, metrics, listed, mappings, apply=apply)
        _complete_marked_summaries(garmin, intervals, store, metrics, listed, apply=apply)
        vmerge.merge_pass(settings, intervals, store, start - timedelta(days=1), current + timedelta(days=1),
                          apply=apply, metrics=metrics, garmin=garmin)
        store.set_meta("activity_scan")
        if catch_up:
            caught_up(store, "activities")             # gone through; a failed one is retried by its id
    return metrics


RETRIES_BY_ID = 3               # per full run: failed activities that left the scan window


def _retry_overdue(garmin: Any, intervals: Any, store: Store, metrics: dict, listed: set[str], mappings: Any, *,
                   apply: bool) -> None:
    """Failures whose retry is due but whose activity is older than the scan window: by their id
    (else they would stay failed for good, and keep the scan from skipping)."""
    now = time.time()
    overdue = [f["garmin_id"] for f in store.failed_activities()
               if f["garmin_id"] not in listed and (not f["next_retry"] or f["next_retry"] <= now)]
    for gid in overdue[:RETRIES_BY_ID]:
        try:
            result = enrich_activity(gid, garmin, intervals, store, apply=apply, mappings=mappings)
        except GarminBlocked:
            raise
        except Exception as exc:
            if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
                raise
            if _not_a_fit(store, gid, exc, metrics) or _gone_from_garmin(garmin, store, gid, exc, metrics):
                continue
            attempts = _record_failure(store, gid, exc)
            metrics["failed"] += 1
            if attempts is not None:
                log.warning("Retry of %s (outside the scan window) failed with %s (attempt %d)", gid,
                            _error_name(exc), attempts)
            continue
        store.clear_failure(gid)
        metrics[result["outcome"]] = metrics.get(result["outcome"], 0) + 1
        log.info("Retried %s (outside the scan window): %s", gid, result["outcome"])


def wellness_due(day: date, current: date, fetched: float | None, midnight: float,
                 refresh_seconds: float, now: float | None = None) -> bool:
    """When a day's Garmin data is read again.

    Today: every refresh period (its values keep changing). Yesterday: once after local
    midnight, when its totals became final, then every second refresh period, because a
    watch that syncs in the morning still carries yesterday's evening. Older days: once
    after midnight and not again; the archive keeps their snapshot.
    """
    if fetched is None:
        return True
    now = now if now is not None else time.time()
    age = (current - day).days
    if age <= 0:
        return now - fetched >= refresh_seconds
    if fetched < midnight:
        return True
    return age == 1 and now - fetched >= 2 * refresh_seconds


def _short(value: Any) -> str:
    """A value for the log: 40.29546436714866 as 40.3, 48.0 as 48, 12345.0 as 12345."""
    return f"{value:.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


def _write_wellness_day(day: date, raw: dict, current: date, settings: Settings, intervals: Any,
                        metrics: dict, *, apply: bool, rewrite: set[str] | None = None,
                        night: dict | None = None, store: Store | None = None,
                        trust_old_archive: bool = False) -> bool:
    """Map one snapshot and add what Intervals lacks. False when the day is locked there.

    With `store`, the running day's provisional natives the bridge writes are remembered, and a
    finished day's are replaced by the day's values while Intervals still holds the bridge's."""
    old_trusted = (trust_old_archive and _old_archive(day, raw)) or None
    native, custom = map_wellness(raw, day, current, getattr(settings, "wellness_profile", "recommended"),
                                  getattr(settings, "blood_pressure", "first"), old_trusted)
    if not native and not custom:
        log.info("No supported Garmin scalar wellness data for %s", day)
        return True
    existing = intervals.wellness(day)
    if existing.get("locked") is True:
        metrics["days_locked"] += 1
        log.info("Skipping locked wellness day %s", day)
        return False
    changes = merge_wellness(existing, native, custom, rewrite)
    fixes = snapshot_corrections(existing, {**native, **(night or {})},
                                 (raw.get("data") or {}).get("health_snapshots") or [])
    if fixes:
        log.info("Wellness %s: %s put back to the night's values (a Health Snapshot had replaced them)",
                 day, ", ".join(sorted(fixes)))
        changes.update(fixes)
        metrics["snapshot_fixes"] = metrics.get("snapshot_fixes", 0) + 1
    provisional_key = f"wellness:provisional:{day}"
    ours = json.loads(store.get_meta(provisional_key) or "{}") if store is not None else {}
    kept = _still_ours(ours, existing)
    if apply and store is not None and kept != ours:     # kept even if a write below fails
        _save_provisional(store, provisional_key, kept)
        ours = dict(kept)
    settled = {field for field in kept if day < current and store.get_meta(f"wellness:final:{day}")
               and _final_dataset(raw, PROVISIONAL_NATIVE[field][0])
               and number(get(raw.get("data") or {}, *PROVISIONAL_NATIVE[field])) is not None}
    replaced = sorted(field for field in settled
                      if native.get(field) is not None and native[field] != kept[field] and field not in fixes)
    if replaced:
        log.info("Wellness %s: %s of the morning replaced by the day's value", day, ", ".join(replaced))
        changes.update({field: native[field] for field in replaced})
    if changes:
        metrics["days_with_changes"] += 1
        # "new" only for what Intervals had empty; a value the bridge replaces gets its own line, else a
        # day's final read that replaces the morning's looks like a field that had gone missing
        empty = sorted(k for k in changes if existing.get(k) is None)
        if empty:
            log.info("Wellness %s new fields: %s", day, ", ".join(empty))
        rewritten = sorted(k for k in changes if existing.get(k) is not None and k not in fixes and k not in replaced)
        if rewritten:
            log.info("Wellness %s: replaced %s", day,
                     ", ".join(f"{k} {_short(existing[k])} → {_short(changes[k])}" for k in rewritten))
        missing_custom = set(custom).intersection(changes)
        if missing_custom:
            # Create only needed, nonexisting fields. The private custom-field
            # list is queried before writes; no global athlete config reset.
            created = intervals.provision_fields(apply=apply, needed=missing_custom)
            metrics["new_fields"].extend(created)
        if apply:
            intervals.write_wellness(day, changes)
            metrics["writes"] += 1
            metrics.setdefault("written_days", []).append(day.isoformat())     # BRIDGE_NOTIFY_URL
            if day >= current:          # ours only what went into an empty field (no snapshot correction)
                kept.update({k: changes[k] for k in PROVISIONAL_NATIVE if k in changes and existing.get(k) is None})
    if apply and store is not None:
        left = {field: value for field, value in kept.items() if field not in settled}
        if left != ours:
            _save_provisional(store, provisional_key, left)
    return True


def _still_ours(ours: dict, record: dict) -> dict:
    """The provisional values Intervals does not hold differently; an empty field proves nothing."""
    return {field: value for field, value in ours.items() if record.get(field) in (None, value)}


def _save_provisional(store: Store, key: str, values: dict) -> None:
    if values:
        store.set_meta(key, json.dumps(values))
    else:
        store.delete_meta(key, time.time() + 1)


_final_dataset = final_read             # `name` came in with the day's final read (mapping.final_read)


# 0.12.0 (24 Oct 2026) records per-endpoint provenance; a day before it is in the past for every newer
# version, so each of their reads of it marks it final - with provenance
OLD_ARCHIVE_BEFORE = date(2026, 10, 24)


def _old_archive(day: date, raw: dict) -> bool:
    """backfill --from-archive --trust-old-archive: a snapshot of a day before 0.12.0 that records no
    provenance, so an older version saved it last; the user vouches that its blood pressure was read
    after the day ended. (A later day's direct read records provenance only from its final read on:
    until then it looks the same, so later days never count.)"""
    return (day < OLD_ARCHIVE_BEFORE and "provenance" not in raw and raw.get("final") is not False
            and "blood_pressure" not in (raw.get("errors") or {}))


def forget_foreign_provisional(store: Store, day: date, record: dict) -> None:
    """Intervals holds another value than the bridge's provisional one: it is not the bridge's any more."""
    key = f"wellness:provisional:{day}"
    ours = json.loads(store.get_meta(key) or "{}")
    if (kept := _still_ours(ours, record)) != ours:
        _save_provisional(store, key, kept)


def _today_in_intervals(intervals: Any, day: date) -> dict:
    """Today's record, for what a forced read has to know; an Intervals hiccup does not keep Garmin from being read."""
    try:
        return intervals.wellness(day)
    except Exception as exc:
        if rate_limited(exc) is not None:              # Intervals asked for a break: the whole run pauses
            raise
        return {}


def sync_wellness(settings: Settings, garmin: Any, intervals: Any, store: Store,
                  *, apply: bool, force: bool = False, wellness_days: int | None = None,
                  today: date | None = None, days: list[date] | None = None,
                  pause_seconds: float = 0.0, endpoints: tuple[str, ...] | None = None,
                  from_archive: bool = False, rewrite: set[str] | None = None,
                  now: datetime | None = None, trust_old_archive: bool = False) -> dict:
    """Daily wellness.

    The scheduled run (no `days`, no `force`) goes through `wellness_check`: the
    night's values as soon as the watch has synced, the finished day once the device
    has synced after it ended. Explicit runs read what they are told: `days` (a
    backfill) replaces the lookback, `force` reads the whole lookback now, which counts as the
    morning read once Garmin has the night, with the advice that follows it;
    `pause_seconds` is slept between days because each day costs up to 30 Garmin
    requests. `from_archive` maps the locally archived snapshots instead of asking
    Garmin: after the mapping gained fields, the past is completed without a single
    Garmin request. `trust_old_archive` (with `from_archive`): blood pressure also from snapshots saved
    before 0.12.0, which do not record whether it was read after the day ended.
    """
    if days is None and not force and endpoints is None and not from_archive and rewrite is None:
        return wellness_check(settings, garmin, intervals, store, apply=apply, now=now,
                              lookback=wellness_days, throttle=False)
    now = now or datetime.now(settings.timezone)
    current = today or now.date()
    lookback = wellness_days or settings.wellness_days
    metrics = {"days_checked": 0, "days_skipped_recent": 0, "days_from_archive": 0, "days_locked": 0,
               "days_with_changes": 0, "writes": 0, "failed": 0, "new_fields": []}
    day_list = days if days is not None else [current - timedelta(days=o) for o in reversed(range(lookback))]
    midnight = datetime.combine(current, datetime.min.time(), tzinfo=settings.timezone).timestamp()
    refresh = settings.wellness_refresh_hours * 3600
    without_status = []                  # archived days whose read left out Garmin's training status
    shown: dict = {}                     # a forced sync: today in Intervals before anything is written
    night_in = False                     # and whether it read last night
    incomplete = []                      # a backfill: days some endpoint of which did not answer
    worked = False                       # the day before was read or written, not skipped
    for day in day_list:
        if pause_seconds and worked:
            time.sleep(pause_seconds)
        worked = False
        fetched, written = store.wellness_state(day)
        raw, missed = None, ()
        if from_archive:
            raw = store.load_snapshot(day)
            if raw is None:
                log.info("No archived snapshot for %s; nothing to map", day)
                continue
            metrics["days_from_archive"] += 1
            if "daily_training_status" not in (raw.get("data") or {}):
                without_status.append(day)
        elif not force and not wellness_due(day, current, fetched, midnight, refresh):
            missed = missed_endpoints(garmin, store, day, endpoints)     # the connection broke in the middle of it
            if not missed:
                if written or not apply:
                    metrics["days_skipped_recent"] += 1
                    continue
                # Fetched by a dry run and never written: map the archived snapshot, do not ask again.
                raw = store.load_snapshot(day)
                if raw is not None:
                    metrics["days_from_archive"] += 1
        worked = True
        if raw is None:
            # The first read of a day (and the one after midnight) takes every endpoint; the
            # refreshes within a day only the measurements, which is what changes during a day.
            chosen = (missed if missed else endpoints if endpoints is not None
                      else None if fetched is None or fetched < midnight else ESSENTIAL_ENDPOINTS)
            tonight = force and days is None and day == current
            if tonight:
                shown = _today_in_intervals(intervals, day)
                in_intervals = _official_sleep(store, day, shown)
                if chosen and not store.get_meta(f"wellness:morning:{day}"):     # also what the morning read brings
                    chosen = tuple(dict.fromkeys((*chosen, *MORNING_ENDPOINTS)))
            fresh = garmin.snapshot(day, **({"endpoints": chosen} if chosen else {}))
            if day < current:
                fresh["final"] = True
            # a full read too: an endpoint that failed this time keeps what the archive had
            raw = _merge_partial(store.load_snapshot(day), fresh)
            store.save_snapshot(day, raw)
            metrics["days_checked"] += 1
            if days is not None and (transient_errors(fresh) or fresh.get("deferred")):
                incomplete.append(day)
            if missed and not fresh.get("data") and (written or not apply):
                continue                                 # still no answer: nothing new to write
            if not raw.get("data"):
                log.warning("No Garmin wellness payload for %s; not marking complete", day)
                continue
            store.mark_wellness(day)                     # the throttle counts the read, not the write
            if tonight and not _note_night(garmin, store, day, raw, now.timestamp()):
                _no_night(store, day, now, in_intervals)
        try:
            unlocked = _write_wellness_day(day, _with_files(store, day, raw), current, settings, intervals, metrics,
                                           store=store, apply=apply, rewrite=rewrite,
                                           trust_old_archive=from_archive and trust_old_archive)
        except Exception as exc:                         # one day's Intervals trouble must not end the run
            if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
                raise
            metrics["failed"] += 1
            log.warning("Wellness %s not written: %s", day, _error_name(exc))
            continue
        if apply and unlocked:
            store.mark_wellness(day, written=True)
        night_in = night_in or (force and days is None and day == current and _has_sleep(raw))
    if night_in and _advice_due(settings, store, current, now, apply=apply, asked=True):
        if _hrv_moved(garmin, store, current, shown.get("hrv")):
            # the scheduled check looks for the Health Snapshot in today's files and puts the night's values back
            for key, value in wellness_check(settings, garmin, intervals, store, apply=apply, now=now,
                                             lookback=wellness_days, throttle=False).items():
                metrics[key] = metrics[key] + value if key in metrics and isinstance(value, (int, list)) else value
        _advise(settings, intervals, store, current, now, metrics, apply=apply, asked=True)
    if incomplete:
        metrics["days_incomplete"] = len(incomplete)
        log.info("Garmin did not answer everything for %d days (%s%s): the same backfill again reads only what is "
                 "missing%s", len(incomplete), ", ".join(str(d) for d in incomplete[:5]),
                 " ..." if len(incomplete) > 5 else "",
                 ", once the Garmin sign-in works again (after an outage: in 15 minutes)"
                 if getattr(garmin, "direct_unavailable", False) else "")
    if without_status:
        # a backfill reads it only on request: the load fields cannot come from the archive for these
        log.info("%d archived days (%s to %s) have no training status, the source of the load fields: "
                 "backfill --scope wellness --from %s --to %s --endpoints daily_training_status "
                 "--force-wellness --apply reads it, one Garmin request per day", len(without_status),
                 without_status[0], without_status[-1], without_status[0], without_status[-1])
    metrics["new_fields"] = sorted(set(metrics["new_fields"]))
    return metrics


def _with_files(store: Store, day: date, raw: dict) -> dict:
    """The day's Health Snapshots (from the index of its original files) next to Garmin's JSON."""
    snapshots = (store.load_wellness_index(day) or {}).get("health_snapshots") or []
    if not snapshots:
        return raw
    return {**raw, "data": {**(raw.get("data") or {}), "health_snapshots": snapshots}}


def _merge_partial(previous: dict | None, raw: dict) -> dict:
    """A partial read must not shrink the archived day: keep what was not re-read."""
    return merge_snapshot(previous, raw)


# Garmin answered, but with something that cannot be read (no JSON, an unexpected shape): another
# read brings the same answer, so it is no reason to wait.
DATA_ERRORS = frozenset(("PersonalDataError", "ValueError", "JSONDecodeError"))


def transient_errors(raw: dict) -> list[str]:
    """Endpoints that failed for a passing reason (5xx, timeout, connection) – worth another read;
    a 4xx, an unreadable answer or a method this Garmin library lacks is no reason to wait."""
    out = []
    for key, error in (raw.get("errors") or {}).items():
        code = re.search(r"\b([1-5]\d\d)$", str(error))
        if (str(error) != "MethodNotAvailable" and str(error).split(" ")[0] not in DATA_ERRORS
                and (code is None or code.group(1).startswith("5"))):
            out.append(key)
    return out


def missed_endpoints(garmin: Any, store: Store, day: date, endpoints: tuple[str, ...] | None = None
                     ) -> tuple[str, ...]:
    """What an earlier read of this day asked for and did not get for a passing reason: a connection that broke
    (a laptop that went to sleep in the middle of a backfill), a Garmin sign-in that had to wait. Only among
    `endpoints`, when given.

    Of the ones Garmin answered with a server error at most two at a time: should they fail for good on
    this day, they must not look like an outage (three in a row) and hold up the days after it."""
    try:
        raw = store.load_snapshot(day) or {}
    except (OSError, ValueError):
        return ()
    failed = transient_errors(raw)
    answered = [k for k in failed if re.search(r"\b5\d\d$", str(raw["errors"][k]))]
    wanted = set(failed) - set(answered[2:])
    if raw.get("deferred") and not getattr(garmin, "direct_unavailable", False):
        wanted |= set(raw["deferred"])
    return tuple(k for k in (endpoints or DAY_ENDPOINTS) if k in wanted)


def unreadable_errors(raw: dict) -> list[str]:
    """Endpoints whose answer could not be read."""
    return [key for key, error in (raw.get("errors") or {}).items() if str(error).split(" ")[0] in DATA_ERRORS]


def failures(raw: dict, keys: list[str]) -> str:
    """'nutrition (PersonalDataError)': what failed and how, for the log."""
    errors = raw.get("errors") or {}
    return ", ".join(f"{key} ({errors[key]})" if errors.get(key) else key for key in keys)


FINAL_TRIES = 3                 # a day with passing endpoint failures is final after this many reads


# ---- when Garmin is asked for a day's wellness ----
#
# What can be written for today comes from four endpoints and only exists once the watch
# has synced after waking up; everything else about a day is final once the day is over
# and the device has synced after it. So instead of re-reading on a clock, the bridge
# waits for evidence, which it gets from Intervals for free: the official integration
# puts last night's sleep into today's record within minutes of the watch syncing.

MORNING_ENDPOINTS = ("sleep", "hrv", "training_readiness", "body_composition",
                     # Garmin's status metrics as of this morning (replaced at the final read)
                     "endurance_score", "hill_score", "max_metrics", "fitness_age", "race_predictions")
CHECK_MINUTES = 10              # Intervals pre-check cadence; costs no Garmin request
SIGNAL_DAYS = 2                 # official sleep seen this recently: wait for it instead of asking Garmin
GARMIN_NIGHT_DAYS = 7           # no night from Garmin this long: the advice does not wait for one
FALLBACK_SLOTS = ((6, 30), (7, 30), (8, 30), (10, 0), (12, 0), (16, 0), (20, 0))
LATE_SLOTS = ((12, 0), (16, 0), (20, 0))     # with a signal: in case it stays silent all day
MORNING_BACKOFF_MINUTES = (30, 60, 120, 240)
READINESS_RETRIES, READINESS_RETRY_MINUTES = 2, 30
VERIFY_BACKOFF_MINUTES = (60, 120, 240)
FINAL_ANYWAY_HOUR = 20          # a past day is read at 20:00 the day after, synced or not
# Today's original files, once the night is read (20.12.2026, GwenBZH in the forum): Garmin files the night under
# the day you wake up, so its sleep file (SLEEP_DATA.fit, the sleep scores) came with the finished day, a day late.
NIGHT_FILE_KIND = "SLEEP_DATA"
EARLY_FILES_TRIES = 3                       # today's files: the first download and two more ...
EARLY_FILES_RETRY_MINUTES = (60, 120)       # ... this much later, while the night's sleep file is not in them


def _positive(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _has_sleep(raw: dict | None) -> bool:
    sleep = ((raw or {}).get("data", {}).get("sleep") or {}).get("dailySleepDTO") or {}
    return _positive(sleep.get("sleepTimeSeconds"))


def _has_morning_readiness(raw: dict | None) -> bool:
    entries = (raw or {}).get("data", {}).get("training_readiness")
    return isinstance(entries, list) and any(
        isinstance(x, dict) and x.get("inputContext") in ("AFTER_WAKEUP_RESET", "MORNING_REPORT") for x in entries)


def _last_device_sync(raw: dict | None) -> datetime | None:
    """Garmin reports the device's last sync only in the current day's summary."""
    stats = (raw or {}).get("data", {}).get("stats") or {}
    return _time(stats.get("lastSyncTimestampGMT"), garmin_gmt=True)


def _slot_times(day: date, tz: Any, slots: tuple) -> list[datetime]:
    midnight = datetime.combine(day, datetime.min.time(), tzinfo=tz)
    return [midnight + timedelta(hours=h, minutes=m) for h, m in slots]


def _slot_due(store: Store, day: date, now: datetime, slots: tuple) -> bool:
    """True once per slot that has passed; a run that comes late uses up all passed slots at once."""
    passed = [i for i, at in enumerate(_slot_times(day, now.tzinfo, slots)) if now >= at]
    key = f"wellness:slot:{day}:{len(slots)}"
    used = int(store.get_meta(key) or -1)
    if not passed or passed[-1] <= used:
        return False
    store.set_meta(key, str(passed[-1]))
    return True


def _backoff(store: Store, key: str, steps: tuple, now_ts: float) -> float:
    """Postpone `key`; returns when it is due again."""
    tries = int(store.get_meta(f"{key}:tries") or 0)
    store.set_meta(f"{key}:tries", str(tries + 1))
    due = now_ts + steps[min(tries, len(steps) - 1)] * 60
    store.set_meta(key, str(due))
    return due


# A postponed read due within this much of a run happens in that run. The steps are multiples of the
# 30-minute run, so the due time lands at a run's start, and a few seconds decided whether a read came
# with that run or half an hour later (17.11.2026, Michael.0000 #186: 1 h + 2 h took almost four).
DUE_SLACK_SECONDS = 300


def _due(store: Store, key: str, now_ts: float) -> bool:
    """Whether the read postponed under `key` may happen now."""
    return now_ts + DUE_SLACK_SECONDS >= float(store.get_meta(key) or 0)


def _from(due: float, now: datetime) -> str:
    """When a postponed read comes again, for the log: "11:31", or "2026-11-17 00:31" on another day."""
    at = datetime.fromtimestamp(due, now.tzinfo)
    return f"{at:%H:%M}" if at.date() == now.date() else f"{at:%Y-%m-%d %H:%M}"


def _official_signal(store: Store, day: date) -> bool:
    """The official integration delivered a night lately: its sleep is waited for, Garmin asked late."""
    seen = store.get_meta("wellness:official_sleep")
    return bool(seen) and (day - date.fromisoformat(seen)).days <= SIGNAL_DAYS


def _official_sleep(store: Store, day: date, record: dict) -> bool:
    """Whether Intervals has a sleep for today. It proves the official integration only while the archive has
    none: else it may be the bridge's own (a forced sync, a backfill of today), and the next mornings would
    wait until noon for a sleep that never comes that way."""
    there = _positive(record.get("sleepSecs"))
    if there and not _has_sleep(store.load_snapshot(day)):
        store.set_meta("wellness:official_sleep", day.isoformat())
    return there


def _night_when(store: Store, day: date, now: datetime, in_intervals: bool) -> str | None:
    """When the scheduled runs ask Garmin for today's night, for the log; None: not today any more.
    `in_intervals`: a sleep is there already, so a run asks once the waiting time is over."""
    signal = _official_signal(store, day) and not in_intervals
    slots = LATE_SLOTS if signal else FALLBACK_SLOTS
    at = datetime.fromtimestamp(float(store.get_meta(f"wellness:next:{day}") or 0), now.tzinfo)
    if not in_intervals:
        used = int(store.get_meta(f"wellness:slot:{day}:{len(slots)}") or -1)
        left = _slot_times(day, now.tzinfo, slots)[used + 1:]
        if not left:
            return "once Intervals has it" if signal else None
        at = max(left[0], at)
    if at.date() > day:
        return None
    when = f"from {at:%H:%M}" if at > now else "with the next run"
    return f"once Intervals has it, or {when}" if signal else when


def _no_night(store: Store, day: date, now: datetime, in_intervals: bool) -> None:
    when = _night_when(store, day, now, in_intervals)
    log.info("Garmin has no sleep for %s yet; %s", day, f"asking again {when}" if when else "not asking again today")


def _morning_deferred(raw: dict) -> bool:
    """Part of the morning read waits for the direct login. What else a full read left out does not count: no
    morning read asks for it, so the night would be read again at every check."""
    return bool(set(raw.get("deferred") or ()) & set(MORNING_ENDPOINTS))


def _note_night(garmin: Any, store: Store, day: date, raw: dict, now_ts: float) -> str | None:
    """Garmin has today's sleep: this was the morning read. Its state; None while there is no sleep."""
    if not _has_sleep(raw):
        return None
    before = store.get_meta(f"wellness:morning:{day}")
    if _morning_deferred(raw) and before in ("ok", "no-readiness"):
        return before                    # read earlier; a forced read without the direct login takes nothing back
    morning = ("direct-pending" if _morning_deferred(raw) else "ok"
               if _has_morning_readiness(raw) or not supports(garmin, "training_readiness")
               else "no-readiness")
    store.set_meta(f"wellness:morning:{day}", morning)
    data = raw.get("data") or {}
    night = {"hrv": ((data.get("hrv") or {}).get("hrvSummary") or {}).get("lastNightAvg"),
             "restingHR": (data.get("sleep") or {}).get("restingHeartRate")}
    store.set_meta(f"wellness:night:{day}", json.dumps({k: v for k, v in night.items() if _positive(v)}))
    store.set_meta(f"wellness:readiness:{day}", str(now_ts + READINESS_RETRY_MINUTES * 60))
    log.info("Morning values of %s read (%s)", day,
             "with readiness" if _has_morning_readiness(raw) else "available data only"
             if morning != "no-readiness" else "readiness not there yet")
    return morning


def _hrv_moved(garmin: Any, store: Store, day: date, shown: Any) -> bool:
    """Intervals' HRV of today is not the night's, and no run has looked into it yet: a Health Snapshot may
    have replaced it."""
    night = json.loads(store.get_meta(f"wellness:night:{day}") or "{}")
    return (supports(garmin, "wellness_files") and _positive(night.get("hrv")) and _positive(shown)
            and abs(shown - night["hrv"]) >= 0.5 and store.get_meta(f"wellness:snapshot:{day}") != str(shown))


def _advice_due(settings: Settings, store: Store, day: date, now: datetime, *, apply: bool, asked: bool) -> bool:
    """`asked`: someone wants the values now, so an advice that waits for its next try is due."""
    at = float("inf") if asked else now.timestamp()
    return any(feature.due(settings, store, day, at, apply=apply) for feature in (imready4, hrvtrend))


def _advise(settings: Settings, intervals: Any, store: Store, day: date, now: datetime, metrics: dict, *,
            apply: bool, asked: bool = False) -> None:
    """The advice once the night (and any Health Snapshot correction) is in Intervals: Intervals requests only."""
    at = float("inf") if asked else now.timestamp()
    for key, feature in (("advice", imready4), ("trend_advice", hrvtrend)):
        if feature.due(settings, store, day, at, apply=apply):
            try:
                metrics[key] = feature.morning(settings, intervals, store, day, now, apply=apply, asked=asked)
            except Exception as exc:                     # never at the cost of the wellness run
                if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
                    raise
                log.warning("%s for %s failed: %s", key, day, _error_name(exc))


ASKED_KEY = "wellness:asked"    # the last "Check now" (polling.NOW_KEY) a wellness check has answered
ASKED_SECONDS = 3600            # an older one is over: the bridge was down or paused for longer


def _asked_now(store: Store, now_ts: float) -> str | None:
    """The "Check now" (web page or HTTP trigger) no wellness check has answered yet. The check notes it under
    ASKED_KEY once Intervals has answered and before Garmin is asked: an outage of Intervals does not lose it,
    and one of Garmin is not asked again with every poll."""
    asked = store.get_meta(polling.NOW_KEY)
    return asked if asked and asked != store.get_meta(ASKED_KEY) and now_ts - float(asked) < ASKED_SECONDS else None


def _wellness_metrics() -> dict:
    return {"days_checked": 0, "days_skipped_recent": 0, "days_from_archive": 0, "days_locked": 0,
            "days_with_changes": 0, "writes": 0, "failed": 0, "new_fields": [],
            "intervals_checks": 0, "sync_checks": 0, "morning": 0, "final": 0, "files": 0}


def _early_files_due(garmin: Any, store: Store, day: date, morning: str | None, now_ts: float) -> bool:
    """Today's night is read, its sleep file is not on disk yet, and a download of today's files is due."""
    key = f"wellness:early_files:{day}"
    return (supports(garmin, "wellness_files") and bool(morning) and morning != "direct-pending"
            and not night_files_on_disk(store, day)
            and int(store.get_meta(f"{key}:tries") or 0) < EARLY_FILES_TRIES and _due(store, key, now_ts))


def early_files(day: date, keep: Any, store: Store, now: datetime, metrics: dict) -> str:
    """Download today's files once the night is read, for the night's sleep file (sleep scores the same
    morning instead of the next): kept as a partial until the day is over. Without the sleep file yet,
    asked again 60 and 120 minutes later, then left to the final read. A failure is logged and tried
    again the same way; it never ends the run (the morning values are written before)."""
    key, now_ts = f"wellness:early_files:{day}", now.timestamp()
    try:
        state = keep()                                       # keep_running_day_files' answer, or "deferred"
    except GarminBlocked:
        raise
    except Exception as exc:
        due = _backoff(store, key, EARLY_FILES_RETRY_MINUTES, now_ts)
        log.warning("Today's wellness files (%s) not downloaded: %s; trying again from %s", day, _error_name(exc),
                    _from(due, now))
        return "failed"
    if state == "deferred":                                  # the direct login went down meanwhile: no try used
        return state
    if state == "night":
        metrics["files_today"] = 1
        log.info("Today's wellness files so far (%s) kept: the night's sleep file is in; the complete files "
                 "follow after the day", day)
        return state
    due = _backoff(store, key, EARLY_FILES_RETRY_MINUTES, now_ts)
    if int(store.get_meta(f"{key}:tries") or 0) < EARLY_FILES_TRIES:
        log.info("Today's wellness files (%s): the night's sleep file is not in them yet; asking again from %s",
                 day, _from(due, now))
    else:
        log.info("Today's wellness files (%s): no sleep file of the night after %d tries; the complete files "
                 "follow after the day", day, EARLY_FILES_TRIES)
    return state


def wellness_check(settings: Settings, garmin: Any, intervals: Any, store: Store, *, apply: bool,
                   now: datetime | None = None, lookback: int | None = None, throttle: bool = True) -> dict:
    """The scheduled wellness run; cheap enough to be called with every poll.

    Today: nothing is asked of Garmin until there is a night to read. The evidence is
    Intervals' own record for today: once the official integration has put the sleep
    there, the watch has synced, and the four endpoints that make today's values are
    read exactly once (Training Readiness gets two more tries if it lags behind).
    Without that signal (official wellness sync off, or Intervals no longer passing
    Garmin data through its API) Garmin itself is checked at a few fixed times.

    Today's original files: once the night is read, today's files so far are downloaded once
    (one Garmin request), for the night's sleep file; kept as a partial until the day is over.

    Past days: read in full once the device has synced after the day ended, so the
    day's totals are complete; that is proven by today's sleep, or by Garmin's last
    sync time once Intervals shows anything new for today. A day that never gets a
    sync is read anyway at 20:00 the day after.

    Every check of Intervals costs one small request and none of Garmin; when nothing
    is pending, not even that.

    "Check now" on the web page asks Garmin for what today still lacks at once: the night,
    its readiness, the advice – whatever the fixed times and waiting times say, and
    without moving them. A run that leaves the night for later says when (`night`).
    """
    tz = settings.timezone
    now = now or datetime.now(tz)
    now_ts = now.timestamp()
    current = now.date()
    midnight = datetime.combine(current, datetime.min.time(), tzinfo=tz)
    metrics = _wellness_metrics()
    asked = _asked_now(store, now_ts)
    base = lookback or settings.wellness_days
    note_pause(settings, store, current)
    days = catch_up_days(store, "wellness", base, current)       # after a pause: back to the last run
    resumed = set(deferred_days(garmin, store, "deferred:wellness:", current))
    past = sorted(set(current - timedelta(days=o) for o in range(1, max(days, 1))) | resumed)

    if store.get_meta("wellness:since") is None:
        # First run of this schedule: days already read after they ended count as final, and the
        # official integration is assumed to deliver sleep until two mornings prove otherwise.
        for day in past:
            fetched, _ = store.wellness_state(day)
            day_end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=tz).timestamp()
            if fetched and fetched >= day_end:
                store.set_meta(f"wellness:final:{day}", "migrated")
        store.set_meta("wellness:official_sleep", (current - timedelta(days=1)).isoformat())
        store.set_meta("wellness:since", now.isoformat(timespec="seconds"))
        _note_fields(store)                           # a new install has no past to fill

    morning = store.get_meta(f"wellness:morning:{current}")
    night_key, snapshot_key = f"wellness:night:{current}", f"wellness:snapshot:{current}"
    if morning == "direct-pending" and not getattr(garmin, "direct_unavailable", False):
        morning = None
    watching = (supports(garmin, "wellness_files") and bool(morning)
                and store.get_meta(night_key) is not None)     # a snapshot may replace the night
    pending_past = [d for d in past if store.get_meta(f"wellness:final:{d}") is None or (
        d in resumed)]
    pending_past = [d for d in pending_past if not store.get_meta(f"deferred:wellness:{d}") or d in resumed]
    if days > base and not any(d < current - timedelta(days=base - 1) for d in pending_past):
        caught_up(store, "wellness")                  # the days a pause left are read
    readiness_key = f"wellness:readiness:{current}"
    no_readiness = supports(garmin, "training_readiness") and morning == "no-readiness"
    readiness_due = (no_readiness and int(store.get_meta(f"{readiness_key}:tries") or 0) < READINESS_RETRIES
                     and _due(store, readiness_key, now_ts))
    files_due = [d for d in past if supports(garmin, "wellness_files")
                 and (not store.get_meta(f"deferred:wellness:{d}") or d in resumed)
                 and store.get_meta(f"wellness:final:{d}") and files_missing(store, d, now)
                 and _due(store, f"wellness:files:{d}", now_ts)]
    unwritten = [d for d in past + [current]
                 if apply and (state := store.wellness_state(d))[0] and not state[1]
                 and (d == current and morning or store.get_meta(f"wellness:final:{d}"))]
    # the advice waits for the night Garmin reads – unless Garmin has none: no Garmin watch at night,
    # HRV and resting HR come into Intervals from elsewhere, and the advice takes them from there
    night_read = bool(morning) or not _garmin_nights(store, current)
    advice_due = night_read and _advice_due(settings, store, current, now, apply=apply, asked=bool(asked))
    # once a day, when yesterday's final values are in Intervals: the energy balance of the last days
    # follows the intake Intervals holds (asked again at the end: this check may finish yesterday)
    balance_key = f"wellness:balance:{current}"

    def balance_ready() -> bool:
        yesterday = current - timedelta(days=1)
        return bool(apply and not store.get_meta(balance_key) and store.get_meta(f"wellness:final:{yesterday}")
                    and store.wellness_state(yesterday)[1] is not None)
    balance_due = balance_ready()
    early_due = _early_files_due(garmin, store, current, morning, now_ts)
    new_codes = new_field_codes(store)
    fill_due = bool(apply and new_codes and _due(store, FILL_KEY, now_ts))
    if (morning and not watching and not pending_past and not readiness_due and not unwritten and not files_due
            and not advice_due and not balance_due and not early_due and not fill_due
            and not (asked and no_readiness)):
        if asked:
            store.set_meta(ASKED_KEY, asked)
        return metrics
    last = float(store.get_meta("wellness:check") or 0)        # the time of the last check, as the caller has it
    if (throttle and not asked and not unwritten and not files_due and last
            and 0 <= now_ts - last < CHECK_MINUTES * 60 - 5):
        return metrics
    if not asked:                                 # a "Check now" leaves the next scheduled check where it is
        store.set_meta("wellness:check", f"{now_ts:.0f}")

    def read(day: date, endpoints: tuple[str, ...] | None) -> dict:
        fresh = garmin.snapshot(day, **({"endpoints": endpoints} if endpoints else {}))
        if day < current and endpoints is None:
            fresh["final"] = True
        raw = _merge_partial(store.load_snapshot(day), fresh)       # a failed endpoint keeps the archive's
        store.save_snapshot(day, raw)
        store.mark_wellness(day)
        metrics["days_checked"] += 1
        return {**raw, "transient": transient_errors(fresh), "unreadable": unreadable_errors(fresh)}

    def write(day: date, raw: dict, rewrite: set[str] | frozenset[str] | None = None) -> None:
        if rewrite and apply:
            store.set_meta(f"wellness:rewrite:{day}", "1")     # kept until written: a retry rewrites too
        try:
            unlocked = _write_wellness_day(day, _with_files(store, day, raw), current, settings, intervals, metrics,
                                           store=store, apply=apply, rewrite=set(rewrite) if rewrite else None)
            if apply:
                store.mark_wellness(day, written=True)   # a locked day too: asked again after its next fetch
                if rewrite and unlocked:
                    store.set_meta(f"wellness:rewrite:{day}", "")
        except Exception as exc:                         # one day's Intervals trouble must not end the run
            if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
                raise
            metrics["failed"] += 1
            log.warning("Wellness %s not written: %s; written from the archive next time", day, _error_name(exc))

    def mirror(day: date) -> bool:
        """The device's original files of a finished day; True when they were just saved."""
        try:
            saved = mirror_wellness_files(day, garmin, store, now) == "saved"
        except GarminBlocked:
            raise
        except Exception as exc:
            due = _backoff(store, f"wellness:files:{day}", VERIFY_BACKOFF_MINUTES, now_ts)
            log.warning("Wellness files of %s not mirrored: %s; trying again from %s", day, _error_name(exc),
                        _from(due, now))
            return False
        metrics["files"] += int(saved)
        return saved

    for day in unwritten:                  # read, never written (a dry run, a failed write): no new request
        if (raw := store.load_snapshot(day)) is not None:
            metrics["days_from_archive"] += 1
            write(day, raw, rewrite=PROVISIONAL_CODES if store.get_meta(f"wellness:rewrite:{day}") else None)

    record = intervals.wellness(current)
    if apply:
        forget_foreign_provisional(store, current, record)
    metrics["intervals_checks"] += 1
    if asked:
        store.set_meta(ASKED_KEY, asked)
    official_sleep = _positive(record.get("sleepSecs")) if morning else _official_sleep(store, current, record)
    touched = official_sleep or any(_positive(record.get(k)) for k in ("steps", "restingHR", "hrv", "weight"))
    signal = _official_signal(store, current)
    synced = official_sleep          # the official integration had the night: the device synced after midnight

    morning_key = f"wellness:next:{current}"
    scheduled = not morning and _due(store, morning_key, now_ts) and (
        official_sleep or _slot_due(store, current, now, LATE_SLOTS if signal else FALLBACK_SLOTS))
    if scheduled or (asked and not morning):
        raw = {} if scheduled else read(current, ("sleep",))     # asked by hand: one request while there is no night
        if scheduled or _has_sleep(raw) or _morning_deferred(raw):
            # Personal sleep has no resting HR of the night: the daily summary brings today's so far
            raw = read(current, MORNING_ENDPOINTS + (("stats",) if getattr(garmin, "source", "direct") != "direct"
                                                     else ()))
        if morning := _note_night(garmin, store, current, raw, now_ts):
            metrics["morning"] = 1
            synced = True
            write(current, raw)
        elif _morning_deferred(raw):
            morning = "direct-pending"
            store.set_meta(f"wellness:morning:{current}", morning)
            write(current, raw)                       # HRV still arrives while direct sleep waits
        else:
            if scheduled:                         # a "Check now" does not postpone the scheduled reads
                _backoff(store, morning_key, MORNING_BACKOFF_MINUTES, now_ts)
            _no_night(store, current, now, official_sleep)
    elif not morning and (not signal or store.get_meta(morning_key)):      # else it comes by way of Intervals
        when = _night_when(store, current, now, official_sleep)
        metrics["night"] = f"asking Garmin {when}" if when else "not asking Garmin again today"
    elif readiness_due or (asked and no_readiness):
        raw = read(current, ("training_readiness",))
        if _has_morning_readiness(raw):
            store.set_meta(f"wellness:morning:{current}", "ok")
            write(current, raw)
        elif readiness_due:
            _backoff(store, readiness_key, (READINESS_RETRY_MINUTES,), now_ts)

    if morning and morning != "direct-pending":
        synced = True                    # Garmin has today's sleep: the device synced after midnight
    today_cache: dict = {}

    def keep_today() -> str:
        """Today's files as far as the device has synced, kept as a partial; downloaded at most once per run."""
        if "state" not in today_cache:
            data = today_cache["data"] = garmin.wellness_files(current)
            today_cache["state"] = (keep_running_day_files(current, data, store, tz, now)
                                    if supports(garmin, "wellness_files") else "deferred")
        return today_cache["state"]

    night = json.loads(store.get_meta(night_key) or "{}")
    shown = record.get("hrv")
    if morning and _hrv_moved(garmin, store, current, shown):
        # Intervals' HRV moved away from the night's: the official integration has just written a Health
        # Snapshot over it (it does so for resting HR too). Today's files say which values were the snapshot's;
        # they are kept as today's files so far, the final read keeps the complete day.
        metrics["snapshot_checks"] = metrics.get("snapshot_checks", 0) + 1
        try:
            keep_today()
            files = today_cache["data"]
            snapshots = wellness_bundle_index(files)["health_snapshots"] if files else []
            if snapshots and (raw := store.load_snapshot(current)) is not None:
                raw = {**raw, "data": {**(raw.get("data") or {}), "health_snapshots": snapshots}}
                _write_wellness_day(current, raw, current, settings, intervals, metrics, apply=apply, night=night,
                                    store=store)
            store.set_meta(snapshot_key, str(shown))     # done: only now not asked again
        except GarminBlocked:
            raise
        except Exception as exc:
            if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
                raise
            metrics["failed"] += 1
            if "state" not in today_cache:
                today_cache["failed"] = True         # the download itself failed: not asked again in this run
            log.warning("Health Snapshot check of %s not done: %s; again at the next check", current,
                        _error_name(exc))
    if "failed" not in today_cache and _early_files_due(garmin, store, current, morning, now_ts):
        early_files(current, keep_today, store, now, metrics)
    verify_key = f"wellness:verify:{current}"
    source = getattr(garmin, "source", "direct")
    if (source in ("direct", "hybrid") and pending_past and not synced and touched
            and _due(store, verify_key, now_ts)
            and not (source == "hybrid" and garmin.direct_unavailable)):      # nothing to ask, no backoff
        # Something new arrived in Intervals for today; ask Garmin whether that was a device sync.
        if source == "direct":
            raw = garmin.snapshot(current, endpoints=("stats",))
            store.save_snapshot(current, _merge_partial(store.load_snapshot(current), raw))
        else:                   # Personal stats have no sync time; the direct login knows it
            raw = garmin.device_sync_stats(current)
        metrics["sync_checks"] += 1
        last_sync = _last_device_sync(raw)
        if last_sync is not None and last_sync >= midnight:
            synced = True
        else:
            _backoff(store, verify_key, VERIFY_BACKOFF_MINUTES, now_ts)
    for day in pending_past:
        anyway = now >= datetime.combine(day + timedelta(days=1), datetime.min.time(),
                                         tzinfo=tz) + timedelta(hours=FINAL_ANYWAY_HOUR)
        retry_key = f"wellness:retry:{day}"
        if not (synced or anyway) or not _due(store, retry_key, now_ts):
            continue
        if day in resumed:
            if getattr(garmin, "direct_unavailable", False):
                continue
            time.sleep(2)                       # recovery is paced like the historical backfill
        raw = read(day, None)
        if not raw.get("data"):
            due = _backoff(store, retry_key, VERIFY_BACKOFF_MINUTES, now_ts)
            log.warning("No Garmin wellness payload for %s; trying again from %s", day, _from(due, now))
            continue
        # 17.11.2026 (Michael.0000 #184, #186: nutrition "PersonalHTTPError 500" every day): the same answer
        # as when the day before was finished is no passing hiccup; waiting for it again only makes every day
        # three hours late. Only an answer with an HTTP status: a connection or token outage may pass.
        day_before = day - timedelta(days=1)
        before = ((store.load_snapshot(day_before) or {}).get("errors") or {}
                  if raw["transient"] and day_before not in pending_past
                  and store.get_meta(f"wellness:final:{day_before}") else {})
        again = [key for key in raw["transient"] if re.search(r"\b[1-5]\d\d$", str(before.get(key, "")))
                 and before[key] == (raw.get("errors") or {}).get(key)]
        waiting = [key for key in raw["transient"] if key not in again]
        if waiting and int(store.get_meta(f"{retry_key}:tries") or 0) < FINAL_TRIES - 1:
            due = _backoff(store, retry_key, VERIFY_BACKOFF_MINUTES, now_ts)
            # 16.11.2026 (Michael.0000 #182): say when - the day is written by itself then, at the latest by the
            # last of FINAL_TRIES reads with whatever Garmin has
            log.info("Final read of %s: %s failed this time; reading again from %s (read %d of %d, the last "
                     "writes what Garmin has)", day, failures(raw, waiting), _from(due, now),
                     int(store.get_meta(f"{retry_key}:tries") or 1), FINAL_TRIES)
            continue
        if again:
            log.info("Final read of %s: %s failed as on %s; not waiting for it", day, failures(raw, again),
                     day_before)
        if raw["unreadable"]:
            log.info("Final read of %s: Garmin's answer for %s could not be read; not waiting for it, another "
                     "read brings the same", day, failures(raw, raw["unreadable"]))
        if raw.get("deferred"):
            store.set_meta(f"deferred:wellness:{day}", "pending")
        else:
            store.delete_meta(f"deferred:wellness:{day}", time.time() + 1)
        store.set_meta(f"wellness:final:{day}", "synced" if synced else "anyway")
        metrics["final"] += 1
        log.info("Final read of %s (%s)", day, "device synced after the day" if synced else "no sync by 20:00")
        mirror(day)                                     # its Health Snapshots belong to the same write
        write(day, raw, rewrite=PROVISIONAL_CODES)      # the evening's values replace this morning's

    for day in files_due:                               # finished earlier, files still missing
        if mirror(day) and (raw := store.load_snapshot(day)) is not None:
            write(day, raw)

    if morning or night_read:
        _advise(settings, intervals, store, current, now, metrics, apply=apply, asked=bool(asked))

    if balance_ready():
        try:
            done = kcal_balance(intervals, current - timedelta(days=BALANCE_DAYS), current - timedelta(days=1),
                                apply=apply)
            if done["written"]:
                metrics["balance"] = done["written"]
            store.set_meta(balance_key, "done")
        except Exception as exc:                         # never at the cost of the wellness run; next check again
            if rate_limited(exc) is not None:
                raise
            log.warning("Energy balance check failed: %s", _error_name(exc))

    if fill_due:
        # a day still waiting for its final read, and today before the night is read, get every field then
        days = [d for o in range(1, FILL_DAYS + 1) if (d := current - timedelta(days=o)) not in pending_past]
        if morning and morning != "direct-pending":
            days.append(current)
        fill_after_update(settings, intervals, store, days, current, new_codes, now, metrics)

    if store.get_meta("wellness:pruned") != current.strftime("%Y-%m"):
        store.delete_meta("wellness:*:20*", now_ts - 40 * 86400)     # per-day bookkeeping, once a month
        store.delete_meta("imready4:*20*", now_ts - 40 * 86400)
        store.delete_meta("hrvtrend:*20*", now_ts - 40 * 86400)
        store.set_meta("wellness:pruned", current.strftime("%Y-%m"))
    metrics["new_fields"] = sorted(set(metrics["new_fields"]))
    return metrics


FILL_DAYS = 14                  # finished days that get the fields an update brought, from the archive
FILL_KEY = "wellness:fill"
FILL_TRIES = 3


def new_field_codes(store: Store) -> set[str]:
    """The wellness fields this version writes and the one before it did not."""
    noted = store.get_meta("wellness:fields")
    return set(CUSTOM_FIELDS) - set(json.loads(noted)) if noted else set(RECENT_FIELDS)


def _note_fields(store: Store) -> None:
    store.set_meta("wellness:fields", json.dumps(sorted(CUSTOM_FIELDS)))


def fill_after_update(settings: Settings, intervals: Any, store: Store, days: list[date], current: date,
                      codes: set[str], now: datetime, metrics: dict) -> None:
    """Once after an update with new wellness fields: the last days get them from the archive, else their
    charts start empty (23.12.2026, Howie and David_Bannister in the forum). Never at the cost of the run:
    a failure is tried again later, and after FILL_TRIES left to a backfill by hand."""
    try:
        filled = fill_new_fields(settings, intervals, store, days, current, codes, metrics)
    except Exception as exc:
        if rate_limited(exc) is not None:              # Intervals asked for a break: the whole run pauses
            raise
        due = _backoff(store, FILL_KEY, VERIFY_BACKOFF_MINUTES, now.timestamp())
        if int(store.get_meta(f"{FILL_KEY}:tries") or 0) < FILL_TRIES:
            log.warning("New wellness fields of this version not filled for the last days: %s; trying again from %s",
                        _error_name(exc), _from(due, now))
            return
        log.warning("New wellness fields of this version not filled for the last days: %s; not tried again. "
                    "backfill --scope wellness --from-archive --from %s --apply does it", _error_name(exc), min(days))
    else:
        if filled:
            metrics["filled"] = len(filled)
            log.info("New wellness fields of this version filled from the archive for %d days (%s to %s); for the "
                     "time before: backfill --scope wellness --from-archive --from <date> --apply", len(filled),
                     filled[0], filled[-1])
    _note_fields(store)
    for key in (FILL_KEY, f"{FILL_KEY}:tries"):        # the next update starts from zero
        store.set_meta(key, "0")


def fill_new_fields(settings: Settings, intervals: Any, store: Store, days: list[date], current: date,
                    codes: set[str], metrics: dict) -> list[date]:
    """Write the fields in `codes` from the archived days where Intervals has none; returns the days written.

    Only these fields: whatever else is empty in Intervals stays empty. One Intervals request for the whole
    range, one write per day that lacks something, none at all when the archive has no value for them; no
    Garmin request. Locked days are left alone."""
    plan: dict[date, dict] = {}
    for day in sorted(days):
        if (raw := store.load_snapshot(day)) is None:
            continue
        _, custom = map_wellness(_with_files(store, day, raw), day, current,
                                 getattr(settings, "wellness_profile", "recommended"),
                                 getattr(settings, "blood_pressure", "first"))
        if values := {code: value for code, value in custom.items() if code in codes}:
            plan[day] = values
    if not plan:
        return []
    needed = set().union(*plan.values())
    metrics["new_fields"].extend(intervals.provision_fields(apply=True, needed=needed))
    rows = {str(row.get("id")): row for row in
            intervals.wellness_range(min(plan), max(plan), cols=[*sorted(needed), "locked"])}
    written = []
    for day, values in plan.items():
        existing = rows.get(day.isoformat()) or {}
        if not (changes := merge_wellness(existing, {}, values)):       # nothing missing, or the day is locked
            continue
        if written:
            time.sleep(0.25)
        intervals.write_wellness(day, changes)
        written.append(day)
        metrics["writes"] += 1
        metrics.setdefault("written_days", []).append(day.isoformat())  # BRIDGE_NOTIFY_URL
    return written


BALANCE_DAYS = 7                # finished days whose energy balance the daily check keeps in line


def kcal_balance(intervals: Any, start: date, end: date, *, apply: bool) -> dict:
    """`GarminKcalBalance` = the intake Intervals holds minus Garmin's total burn, for finished days.

    The intake may come from Garmin, another app or a value typed in later; the balance (the bridge's
    own field) follows it, so weekly and monthly totals include it. One Intervals request for the range,
    one write per day that differs; no Garmin request. Days without intake or burn, and locked days,
    are left alone."""
    rows = intervals.wellness_range(start, end, cols=["kcalConsumed", "GarminTotalCalories", "GarminKcalBalance",
                                                      "locked"])
    done = "written" if apply else "would write"
    out: dict = {"days": len(rows), done: {}, "same": 0, "without": 0, "locked": 0}
    plan = {}
    for row in rows:
        consumed = number(row.get("kcalConsumed"), low=1, high=20000)
        burned = number(row.get("GarminTotalCalories"), low=1, high=30000)
        if consumed is None or burned is None:
            out["without"] += 1
        elif row.get("locked") is True:
            out["locked"] += 1
        elif (want := round(consumed - burned)) == row.get("GarminKcalBalance"):
            out["same"] += 1
        else:
            plan[str(row.get("id"))] = want
    if plan and apply:
        intervals.provision_fields(apply=True, needed={"GarminKcalBalance"})
    for day, value in plan.items():
        if apply:
            intervals.write_wellness(date.fromisoformat(day), {"GarminKcalBalance": value})
            time.sleep(0.25)
        out[done][day] = value
    if apply and plan:
        log.info("Energy balance of %s from the intake in Intervals", ", ".join(sorted(plan)))
    return out


def _try_swap(settings: Any, gid: str, iid: str, garmin: Any, intervals: Any, store: Store, metrics: dict, *,
              apply: bool, method: str | None = None, own: bool = False) -> str | None:
    """Swap mode: the original for Garmin's copy – into the same activity (replace) or as a new
    one of your own (upload); `own`: into an upload of your own, in place. The Intervals id the
    activity has now when the swap took it (or planned it); None when the copy stays and is
    completed as usual."""
    from .swap import replace_activity, replace_own_upload, swap_activity
    method = method or getattr(settings, "swap_method", "replace")
    try:
        if own:
            result = replace_own_upload(gid, iid, garmin, intervals, store, apply=apply)
        elif method == "replace":
            result = replace_activity(gid, iid, garmin, intervals, store, apply=apply)
        else:
            result = swap_activity(gid, iid, garmin, intervals, store, apply=apply,
                                   window_hours=settings.swap_hours)
    except GarminBlocked:
        raise
    except InstanceBusy:                     # a swap by hand right now: the next full run looks again
        log.info("Swap of %s waits: another swap is running", gid)
        return iid
    except Exception as exc:
        if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
            raise
        # nothing deleted; an upload already sent is recorded (pending/uploaded) and never sent twice
        log.warning("Swap of %s not done (%s); completing Garmin's copy instead", gid, _error_name(exc))
        return None
    outcome = result["outcome"]
    metrics[f"swap_{outcome}"] = metrics.get(f"swap_{outcome}", 0) + 1
    if outcome in ("kept", "same"):
        if outcome == "kept":
            log.info("Swap: %s stays %s: %s", iid, "as it is" if own else "Garmin's copy", result["reason"])
        return None
    if outcome == "planned":
        if own:
            log.info("DRY-RUN would put the original of %s into your upload %s (%s)", gid, iid, result["checked"])
        elif method == "replace":
            log.info("DRY-RUN would put the original of %s into Garmin's copy %s", gid, iid)
        else:
            log.info("DRY-RUN would swap %s: Garmin's copy %s for the original (carrying %s)", gid, iid,
                     result["carry"])
        return iid
    return result.get("new_id") or iid


def watch_once(settings: Settings, garmin: Any, intervals: Any, store: Store, *, apply: bool,
               today: date | None = None) -> dict:
    """One cheap poll of Intervals; Garmin is contacted only for activities seen for the first time.

    Intervals offers no push. A poll (every 5 minutes by default) costs one ~450-byte request;
    the official import then triggers exactly one original download per new
    Garmin activity, typically within minutes of the activity appearing. An
    activity seen before as someone else's copy (Strava's, typically, when it
    arrived first) that Intervals has since turned into Garmin's own is taken up
    then too, instead of waiting for the next full scan.
    """
    current = today or datetime.now(settings.timezone).date()
    note_pause(settings, store, current)               # back after a pause: the full run reads it all
    if getattr(settings, "swap", False) and apply:
        from .swap import retry_deletes
        retry_deletes(intervals, store)                # copies whose delete failed last time
    recent = intervals.activities(current - timedelta(days=2), current + timedelta(days=1),
                                  fields=["id", "external_id", "source", "start_date"], limit=50)
    metrics = {"polled": len(recent), "new": 0, "ignored": 0, "failed": 0,
               "enriched": 0, "planned": 0, "nothing_to_add": 0, "already_enriched": 0, "unmatched": 0}
    arrived: list[str] = []                # Garmin activities seen for the first time
    for item in recent:
        iid = str(item.get("id") or "")
        if not iid:
            continue
        external = str(item.get("external_id") or "")
        source = str(item.get("source") or "")
        seen_as = store.intervals_seen_source(iid)
        if seen_as is not None:
            if seen_as.upper() == "GARMIN_CONNECT" or source.upper() != "GARMIN_CONNECT":
                continue
            log.info("Watch: %s is Garmin's own copy now (was %s); enriching it", iid, seen_as or "unknown")
            metrics["switched"] = metrics.get("switched", 0) + 1
        store.mark_intervals_seen(iid, external, source)
        metrics["new"] += 1
        if source.upper() != "GARMIN_CONNECT" or not external.isdecimal():
            metrics["ignored"] += 1          # manual uploads, Strava, ... : not ours to touch
            continue
        if store.is_deferred(external) or _known_not_fit(store, external):
            continue
        arrived.append(external)
        if getattr(settings, "swap", False):
            done = _try_swap(settings, external, iid, garmin, intervals, store, metrics, apply=apply)
            if done:
                continue
        try:
            result = enrich_activity(external, garmin, intervals, store, apply=apply, intervals_id=iid)
        except GarminBlocked:
            raise
        except Exception as exc:
            if rate_limited(exc) is not None:          # Intervals asked for a break: the whole run pauses
                raise
            if _not_a_fit(store, external, exc, metrics):
                continue
            metrics["failed"] += 1
            if _record_failure(store, external, exc) is not None:
                log.warning("Watch: enrich of %s failed with %s; the scheduled run will retry",
                            external, _error_name(exc))
            continue
        store.clear_failure(external)
        metrics[result["outcome"]] += 1
        if result["outcome"] in ("planned", "enriched"):
            log.info("Watch: %s %s -> %s fields %s streams %s", result["outcome"].upper(), external, iid,
                     sorted(result["fields"]["writes"]), [w["type"] for w in result["streams"]["writes"]])
    if metrics["new"]:                 # a Garmin ride or a virtual one arrived: either may complete a pair
        vmerge.merge_pass(settings, intervals, store, current - timedelta(days=2), current + timedelta(days=1),
                          apply=apply, metrics=metrics, garmin=garmin)
    gear_now(settings, arrived, garmin, intervals, store, metrics, apply=apply)
    return metrics


def gear_now(settings: Any, gids: list[str], garmin: Any, intervals: Any, store: Store, metrics: dict, *,
             apply: bool) -> None:
    """The gear of activities that just arrived, not only in the next full run: an auto-assign rule
    of Intervals may have put another bike on them meanwhile (an indoor ride counts as a "Ride").

    Only once `gear --apply` has set the choices. Garmin's summary and gear of the activity go into
    the archive first – two requests the full run then does not make again; gear not chosen in
    Garmin yet keeps nothing, and the full run asks as before. Never fails the watch.
    """
    from .gear import load_config, sync_recent
    if not apply or not gids or not supports(garmin, "gear") or not load_config(store):
        return
    try:
        known = False
        for gid in gids:
            old = _archived_extras(store, gid)
            if old is not None and "gear" in old and "gear" not in (old.get("errors") or {}):
                known = True
                continue
            meta = store.activity_json_path(gid)
            summary = json.loads(meta.read_text()) if meta.is_file() else None
            if not isinstance(summary, dict):
                summary = garmin.activity(gid)
                store.save_activity_json(gid, summary)
            found = garmin.activity_extras({**summary, "activityId": gid}, keys=("gear",))
            if found.get("deferred") or "gear" in (found.get("errors") or {}) or not found.get("gear"):
                continue
            errors = {k: v for k, v in ((old or {}).get("errors") or {}).items() if k != "gear"}
            store.save_activity_extras(gid, {**(old or {}), "gear": found["gear"], "errors": errors})
            known = True
        if not known:
            return
        result = sync_recent(settings, store, intervals, apply=True, days=1)
        if result.get("to_assign"):
            metrics["gear"] = result
    except GarminBlocked:
        raise
    except Exception as exc:
        if rate_limited(exc) is not None:              # Intervals asked for a break: the whole run pauses
            raise
        log.warning("Watch: gear not checked this time (%s); the full run does it", _error_name(exc))
