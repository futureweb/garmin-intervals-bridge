"""The merged ride's values on Garmin Connect too (BRIDGE_VIRTUAL_MERGE_GARMIN=true, off by default).

After a virtual merge Intervals has the session's distance, speed and elevation from the virtual ride.
Garmin Connect still shows what the head unit made of the trainer: a distance and speed that are off
by whatever the trainer reported, no elevation, no map. With this setting the bridge corrects those
values on the Garmin activity as well – the way Garmin Connect's own "Edit" does, and nothing else:

- Values of the activity's summary, in one request: distance (Garmin then recalculates the average
  speed itself), maximum speed, elevation gain and loss, maximum and minimum elevation (Garmin refuses
  a negative minimum). Never the file, never a track, never a delete or an upload; load, Training
  Effect, heart rate, power and stamina stay the device's.
- The name follows the one in Intervals where the two differ: Garmin passes every edit on to
  Intervals, and Intervals then takes Garmin's name – which would undo the virtual ride's name, or a
  name given in Intervals by hand.
- Only an activity nobody has edited: Garmin marks an activity as no longer original once it was
  edited, and one edited by hand is left alone. Only the same ride: start within two minutes, as long.
- Only once Intervals has recalculated the merged ride: the run that merged it waits up to a minute for
  that; what is not ready by then comes with the next full run.
- Read back after the write. The values before are kept; `merge-virtual <id> --garmin-undo` puts them
  back (a value Garmin did not have before stays: Garmin keeps a value it was given).
- Only with a Garmin sign-in (direct or hybrid): Garmin's Personal API only reads.

Tested live on 15.12.2026 on an indoor ride (Edge 1040 + MyWhoosh): Garmin takes a partial
`summaryDTO`, validates every field it is sent (the whole summary back is refused: its pedal balance
"is not valid"), recalculates the average speed from a new distance and the vertical speed from new
elevation, and refuses a negative minimum elevation. Editing in Garmin Connect's web page cut the
start time to the minute and rounded the 20-minute power; a write of single values does neither.
"""
from __future__ import annotations

import json
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .garmin import GarminBlocked, _status_code
from .intervals import rate_limited
from .times import parse_utc

log = logging.getLogger(__name__)

GARMIN_KEY = "vmerge-garmin:"          # + Garmin activity's Intervals id: what was corrected on Garmin Connect
NOTICE_KEY = "vmerge-garmin-notice"    # the hint that this needs a Garmin sign-in, logged once
AUTO_DAYS = 14                         # the scheduled runs correct rides this recent; older ones by hand
MAX_ATTEMPTS = 3                       # a write that failed is tried again in this many runs, then left
WAITS = (5, 10, 15, 30)                # seconds between the looks at a ride merged just now: a minute in all
WAITS_KEY = "vmerge-garmin-waits:"     # + Intervals id: why it is not corrected yet, as logged last
# Garmin's summary field, the Intervals field it is corrected from
FIELDS = (("distance", ("icu_distance", "distance")), ("maxSpeed", ("max_speed",)),
          ("elevationGain", ("total_elevation_gain",)), ("elevationLoss", ("total_elevation_loss",)),
          ("maxElevation", ("max_altitude",)), ("minElevation", ("min_altitude",)))
ELEVATION = ("elevationGain", "elevationLoss", "maxElevation", "minElevation")
SLOWEST_KMH, FASTEST_KMH = 5.0, 70.0   # the average a corrected distance must give
TOP_SPEED = 120 / 3.6                  # m/s; a faster maximum is not a ride
FINAL = ("done", "partial", "nothing", "kept", "undone")
SAME_START = 120                       # seconds between the starts in Intervals and on Garmin (a hand edit
                                       # on Garmin Connect's page cuts Garmin's to the minute)


# ---------------------------------------------------------------------------
# What Garmin should say
# ---------------------------------------------------------------------------

def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None


def _differs(key: str, old: Any, new: float) -> bool:
    """Worth a write: Garmin has no value, or one off by more than rounding and the two recordings'
    small differences."""
    old = _number(old)
    if old is None:
        return True
    if key == "distance":
        return abs(new - old) > max(100.0, 0.02 * old)
    if key in ELEVATION:
        return abs(new - old) > max(5.0, 0.02 * abs(old))
    return abs(new - old) > max(0.3, 0.02 * old)


def corrections(base: dict, activity: dict) -> tuple[dict, str | None]:
    """The summary values Garmin should take from the merged Intervals activity: ({field: (Garmin's
    value, new value)}, None), or ({}, why not) when the merged values do not make a believable ride."""
    summary = activity.get("summaryDTO") or {}
    values = {}
    for key, names in FIELDS:
        new = next((_number(base.get(n)) for n in names if _number(base.get(n)) is not None), None)
        if new is not None:
            values[key] = new
    distance = values.get("distance")
    seconds = _number(summary.get("movingDuration")) or _number(summary.get("duration"))
    if distance is None or distance <= 0:
        return {}, "Intervals has no distance for it"
    if seconds and not SLOWEST_KMH <= distance / seconds * 3.6 <= FASTEST_KMH:
        return {}, f"{distance / 1000:.1f} km in {seconds / 60:.0f} min is not a ride"
    if values.get("maxSpeed", 0) > TOP_SPEED or values.get("maxSpeed", 1) <= 0:
        values.pop("maxSpeed", None)
    for key in ("minElevation", "maxElevation"):
        if values.get(key, 0) < 0:
            values.pop(key)                                     # Garmin refuses a negative one
    low = values.get("minElevation", _number(summary.get("minElevation")))
    high = values.get("maxElevation", _number(summary.get("maxElevation")))
    if low is not None and high is not None and low > high:   # one of ours beside one Garmin keeps
        values.pop("minElevation", None), values.pop("maxElevation", None)
    for key in ("elevationGain", "elevationLoss"):
        if values.get(key, 0) < 0 or (values.get(key) == 0 and _number(summary.get(key)) is None):
            values.pop(key, None)                               # a flat ride: nothing to add
    return {key: (summary.get(key), new) for key, new in values.items() if _differs(key, summary.get(key), new)}, None


def garmin_problem(activity: dict, base: dict, earlier: dict | None = None) -> str | None:
    """Why this Garmin activity is not one to correct; None when it is. `earlier`: the record of a write
    the bridge began in an earlier run – Garmin's mark that the activity was edited is then the bridge's
    own, as long as each value it touched is still Garmin's own or the bridge's."""
    meta = activity.get("metadataDTO") or {}
    summary = activity.get("summaryDTO") or {}
    if meta.get("manualActivity"):
        return "a manual activity on Garmin Connect"
    if meta.get("hasPolyline") or summary.get("startLatitude") is not None:
        return "it has a GPS track on Garmin Connect"
    start = parse_utc(base.get("start_date"))
    garmin_start = parse_utc(summary.get("startTimeGMT") or activity.get("startTimeGMT"), garmin_gmt=True)
    seconds, garmin_seconds = _number(base.get("elapsed_time")), (_number(summary.get("elapsedDuration"))
                                                                   or _number(summary.get("duration")))
    if start is None or garmin_start is None or abs((start - garmin_start).total_seconds()) > SAME_START:
        return "the Garmin activity behind it does not start with it"
    if seconds and garmin_seconds and abs(seconds - garmin_seconds) > max(60.0, 0.05 * seconds):
        return "the Garmin activity behind it is not as long as it"
    if meta.get("isOriginal") is not True:
        if not earlier:
            return "it was edited on Garmin Connect (by hand or by another tool)"
        before, planned = earlier.get("before") or {}, earlier.get("planned") or {}
        if any(not _same(_current(activity, k), before.get(k)) and not _same(_current(activity, k), v)
               for k, v in planned.items()):
            return "it was edited on Garmin Connect since the bridge began correcting it"
    return None


# ---------------------------------------------------------------------------
# Bookkeeping
# ---------------------------------------------------------------------------

def record(store: Any, base_id: str) -> dict | None:
    raw = store.get_meta(GARMIN_KEY + base_id)
    try:
        value = json.loads(raw) if raw else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _save(store: Any, base_id: str, value: dict) -> None:
    """The record – Garmin's values from before a write, once kept, stay in it whatever comes later."""
    old = record(store, base_id) or {}
    if old.get("before") and "before" not in value:
        value = {**{k: old[k] for k in ("before", "planned", "after", "garmin_id") if k in old}, **value}
    store.set_meta(GARMIN_KEY + base_id, json.dumps({**value, "at": time.time()}, sort_keys=True))


def writer(garmin: Any) -> Any:
    """The Garmin source a write goes through – the signed-in one; None without a sign-in (Personal
    API only) or while it is unavailable."""
    writable = getattr(garmin, "writable", None)
    return writable() if callable(writable) else None


def _garmin_id(base_id: str, base: dict, store: Any) -> str | None:
    from .enrich import garmin_id_from
    gid = store.garmin_id_for(base_id) or garmin_id_from(base.get("external_id"))
    return gid if gid and gid.isdecimal() else None


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-4, abs_tol=0.05)
    return a == b


def _current(activity: dict, key: str) -> Any:
    return activity.get("activityName") if key == "activityName" else (activity.get("summaryDTO") or {}).get(key)


def _payload(values: dict) -> dict:
    summary = {k: v for k, v in values.items() if k != "activityName"}
    return {**({"summaryDTO": summary} if summary else {}),
            **({"activityName": values["activityName"]} if "activityName" in values else {})}


def _put(source: Any, gid: str, values: dict) -> list[str]:
    """One request; when Garmin refuses it (400: a value it does not accept), each value on its own.
    Returns the values Garmin refused."""
    try:
        source.update_activity(gid, _payload(values))
        return []
    except Exception as exc:
        if _status_code(exc) != 400 or len(values) == 1:
            if _status_code(exc) == 400:
                return list(values)
            raise
    refused = []
    for key, value in values.items():
        try:
            source.update_activity(gid, _payload({key: value}))
        except Exception as exc:
            if _status_code(exc) != 400:
                raise
            refused.append(key)
    return refused


# ---------------------------------------------------------------------------
# One activity
# ---------------------------------------------------------------------------

def _behind(base: dict, state: dict) -> str | None:
    """Why Intervals does not show the merged values yet; None when it does."""
    if "latlng" not in (base.get("stream_types") or []):
        return "the route is not on it (yet)"
    merged = _number(state.get("distance"))
    now = _number(base.get("icu_distance")) or _number(base.get("distance"))
    if merged and (now is None or abs(now - merged) > max(50.0, 0.02 * merged)):
        return "Intervals has not recalculated its distance yet"
    return None


def correct(base_id: str, intervals: Any, garmin: Any, store: Any, *, apply: bool, base: dict | None = None,
            again: bool = False) -> dict:
    """The merged values onto the Garmin activity behind this Intervals activity (dry run unless `apply`).

    Outcomes:
      not_merged   the bridge did not merge a virtual ride into it (or forgot it)
      done         handled earlier (`record` says how); `again` (by hand) looks once more at one with
                   nothing to correct or left alone
      no_sign_in   no Garmin sign-in to write with (the Personal API only reads)
      not_now      the route is not on the Intervals activity (yet), Intervals has not recalculated it,
                   or the sign-in is there but not available
      kept         left alone for good (`reason`): edited on Garmin Connect, a GPS track, not the same
                   ride, not believable
      nothing      Garmin's values are right already
      planned      dry run: `changes` {field: [Garmin's, new]}
      corrected    written and read back (`refused`: values Garmin did not take, or not as sent)
    """
    from .vmerge import _checked, merge_state
    base_id = _checked(base_id)
    plan: dict = {"intervals_id": base_id, "apply": apply}
    state = merge_state(store, base_id)
    if not state or not state.get("partner") or state.get("forgotten"):
        return {**plan, "outcome": "not_merged"}
    known = record(store, base_id)
    if known and known.get("status") in (("done", "partial", "undone") if again else FINAL):
        return {**plan, "outcome": "done", "record": known}
    if not callable(getattr(garmin, "writable", None)):
        return {**plan, "outcome": "no_sign_in"}
    base = base if base is not None else intervals.activity(base_id)
    behind = _behind(base, state)
    if behind:
        return {**plan, "outcome": "not_now", "reason": behind}
    gid = _garmin_id(base_id, base, store)
    if gid is None:
        if apply:
            _save(store, base_id, {"status": "kept", "reason": "no Garmin activity behind it"})
        return {**plan, "outcome": "kept", "reason": "no Garmin activity behind it"}
    plan["garmin_id"] = gid
    source = writer(garmin)
    if source is None:
        return {**plan, "outcome": "not_now", "reason": "the Garmin sign-in is not available right now"}
    activity = source.activity(gid)
    earlier = known if known and known.get("before") else {}      # a write that broke off in an earlier run
    problem = garmin_problem(activity, base, earlier)
    changes, why = ({}, problem) if problem else corrections(base, activity)
    if why:
        if apply:
            _save(store, base_id, {"status": "kept", "reason": why, "garmin_id": gid})
        return {**plan, "outcome": "kept", "reason": why}
    garmin_name = activity.get("activityName")
    name = (earlier.get("planned") or {}).get("activityName") or str(base.get("name") or "").strip()
    if (changes or earlier) and name and name != str(garmin_name or "").strip():
        # Garmin passes the edit on to Intervals, and Intervals takes Garmin's name: Garmin's follows the
        # one in Intervals (or the one planned before an interrupted write, which Intervals lost meanwhile)
        changes["activityName"] = (garmin_name, name)
    # Garmin's own values: from before the first write, where an earlier run began one
    before = {**{k: old for k, (old, _) in changes.items()}, **(earlier.get("before") or {})}
    planned = {**(earlier.get("planned") or {}), **{k: new for k, (_, new) in changes.items()}}
    if not changes and not earlier:
        if apply:
            _save(store, base_id, {"status": "nothing", "garmin_id": gid})
        return {**plan, "outcome": "nothing"}
    plan["changes"] = {k: list(v) for k, v in changes.items()}
    if not apply:
        return {**plan, "outcome": "planned"}
    _save(store, base_id, {"status": "writing", "garmin_id": gid, "before": before, "planned": planned,
                           "attempts": int((known or {}).get("attempts") or 0)})       # kept if the write breaks off
    refused = _put(source, gid, {k: new for k, (_, new) in changes.items()}) if changes else []
    shown = source.activity(gid) if changes else activity
    sent = [k for k in planned if k not in refused]
    after = {k: _current(shown, k) for k in sent}                 # as Garmin shows it: what an undo looks for
    missed = sorted(k for k in sent if not _same(after[k], planned[k]))
    _save(store, base_id, {"status": "done" if not refused and not missed else "partial", "garmin_id": gid,
                           "before": {k: before.get(k) for k in sent}, "after": after, "planned": planned,
                           "refused": refused, "not_taken": missed})
    log.info("Virtual merge: Garmin activity %s (%s) corrected: %s%s", gid, base_id,
             ", ".join(f"{k} {_short(before.get(k))} -> {_short(v)}" for k, v in after.items()),
             f"; refused by Garmin or not taken as sent: {', '.join(refused + missed)}" if refused or missed else "")
    return {**plan, "outcome": "corrected", "written": after, "refused": refused + missed}


def _short(value: Any) -> str:
    return f"{value:.1f}" if isinstance(value, float) else repr(value)


def undo(base_id: str, garmin: Any, store: Any, *, apply: bool) -> dict:
    """Garmin's values from before the correction, back (dry run unless `apply`) – each only where Garmin
    still shows the bridge's value; one Garmin did not have before stays (Garmin keeps a value it was
    given). Garmin's mark that the activity was edited stays too."""
    from .vmerge import _checked
    base_id = _checked(base_id)
    known = record(store, base_id)
    plan: dict = {"intervals_id": base_id, "apply": apply}
    if not known or known.get("status") not in ("done", "partial") or not known.get("after"):
        return {**plan, "outcome": "nothing to undo", "record": known}
    gid = str(known["garmin_id"])
    plan["garmin_id"] = gid
    source = writer(garmin)
    if source is None:
        return {**plan, "outcome": "no_sign_in"}
    activity = source.activity(gid)
    back, stays = {}, {}
    for key, value in known["after"].items():
        before = known.get("before", {}).get(key)
        if not _same(_current(activity, key), value):
            stays[key] = "changed since"
        elif before is None:
            stays[key] = "Garmin had no value before"
        else:
            back[key] = before
    plan.update(back=back, stays=stays)
    if not apply or not back:
        return {**plan, "outcome": "planned" if back else "nothing to undo"}
    refused = _put(source, gid, back)
    _save(store, base_id, {**known, "status": "undone", "undo_refused": refused})
    log.info("Virtual merge: correction of Garmin activity %s undone: %s", gid, sorted(set(back) - set(refused)))
    return {**plan, "outcome": "undone", "refused": refused}


# ---------------------------------------------------------------------------
# The scheduled runs
# ---------------------------------------------------------------------------

def _due(store: Any, base_id: str, again: bool = False) -> bool:
    known = record(store, base_id)
    if not known:
        return True
    if again and known.get("status") in ("nothing", "kept"):
        return True
    return known.get("status") in ("failed", "writing") and int(known.get("attempts") or 0) < MAX_ATTEMPTS


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _recent(item: dict, now: datetime, days: int | None) -> bool:
    start = parse_utc(item.get("start_date"))
    return start is not None and (days is None or now - start <= timedelta(days=days))


def _count(metrics: dict, key: str) -> None:
    metrics[key] = metrics.get(key, 0) + 1


def _can_write(garmin: Any, store: Any, *, apply: bool, metrics: dict) -> bool:
    """Whether there is a Garmin sign-in at all; without one the log says so once."""
    if callable(getattr(garmin, "writable", None)):
        return True
    if not store.get_meta(NOTICE_KEY):
        log.warning("Virtual merge: correcting Garmin Connect (BRIDGE_VIRTUAL_MERGE_GARMIN) needs a Garmin "
                    "sign-in – the Personal API only reads; nothing is written there")
        if apply:
            store.set_meta(NOTICE_KEY, "yes")
    _count(metrics, "vmerge_garmin_no_sign_in")
    return False


def _correct_one(iid: str, intervals: Any, garmin: Any, store: Any, *, apply: bool, metrics: dict,
                 again: bool = False, base: dict | None = None) -> bool:
    """One ride of a scheduled run: logged and counted, never raised – but for a break Intervals asks for.
    False: Garmin is not reachable, the rest waits for the next run."""
    tries = int((record(store, iid) or {}).get("attempts") or 0)
    try:
        out = correct(iid, intervals, garmin, store, apply=apply, again=again, base=base)
    except GarminBlocked as exc:
        known = record(store, iid)
        if apply and known and known.get("status") == "writing":      # blocked while writing: a try
            _save(store, iid, {**known, "attempts": tries + 1})
        log.warning("Virtual merge: Garmin not reachable for the correction of %s (%s); next run", iid, exc)
        _count(metrics, "vmerge_garmin_failed")
        return False
    except Exception as exc:
        if rate_limited(exc) is not None:
            raise
        if apply:                       # what an interrupted write kept (Garmin's values before) stays
            _save(store, iid, {**(record(store, iid) or {}), "status": "failed", "attempts": tries + 1,
                               "error": type(exc).__name__})
        log.warning("Virtual merge: correction of %s on Garmin Connect failed (%s, attempt %d of %d)",
                    iid, type(exc).__name__, tries + 1, MAX_ATTEMPTS)
        _count(metrics, "vmerge_garmin_failed")
        return True
    outcome = out["outcome"]
    if outcome == "corrected" and store.get_meta(NOTICE_KEY):
        store.set_meta(NOTICE_KEY, "")
    if outcome == "kept":
        log.info("Virtual merge: Garmin activity of %s left as it is – %s", iid, out.get("reason"))
    elif outcome == "not_now":
        _log_waiting(store, iid, str(out.get("reason")), apply=apply)
    elif outcome == "planned":
        log.info("DRY-RUN would correct Garmin activity %s (%s): %s", out.get("garmin_id"), iid,
                 ", ".join(f"{k} {_short(a)} -> {_short(b)}" for k, (a, b) in out["changes"].items()))
    if outcome not in ("done", "not_merged"):
        _count(metrics, f"vmerge_garmin_{outcome}")
    return True


def _log_waiting(store: Any, iid: str, reason: str, *, apply: bool) -> None:
    """Why a ride is not corrected yet – said once per reason, not with every run."""
    if store.get_meta(WAITS_KEY + iid) == reason:
        return
    log.info("Virtual merge: Garmin Connect not corrected yet for %s – %s; the next full run tries again", iid, reason)
    if apply:
        store.set_meta(WAITS_KEY + iid, reason)


def correct_pass(intervals: Any, garmin: Any, store: Any, listed: list[dict], *, apply: bool, metrics: dict,
                 days: int | None = AUTO_DAYS, again: bool = False) -> None:
    """The merged rides of the last `days` days (None: all listed – by hand) not corrected on Garmin
    Connect yet, once Intervals lists the route on them – not those merged in this run (`correct_merged`).
    Nothing to do: no request at all. A problem is logged and counted and never fails the run. `again`
    (by hand): rides found with nothing to correct, or left alone, looked at once more."""
    from .vmerge import _ID, merge_state
    now = _now()
    due = []
    for item in listed:
        iid = str(item.get("id") or "") if isinstance(item, dict) else ""
        if not _ID.fullmatch(iid) or "latlng" not in (item.get("stream_types") or []) or not _recent(item, now, days):
            continue
        state = merge_state(store, iid)
        if state and state.get("partner") and not state.get("forgotten") and _due(store, iid, again):
            due.append(iid)
    if not due or not _can_write(garmin, store, apply=apply, metrics=metrics):
        return
    for iid in due:
        if not _correct_one(iid, intervals, garmin, store, apply=apply, metrics=metrics, again=again):
            return


def _settled(base: dict, state: dict) -> tuple | None:
    """The merged ride's values in Intervals; None while one of them is still missing or the old one."""
    if _behind(base, state) or ("altitude" in (state.get("streams") or [])
                                and _number(base.get("total_elevation_gain")) is None):
        return None
    return tuple(next((_number(base.get(n)) for n in names if _number(base.get(n)) is not None), None)
                 for _, names in FIELDS)


def correct_merged(intervals: Any, garmin: Any, store: Any, items: list[dict], *, metrics: dict,
                   days: int | None = AUTO_DAYS) -> None:
    """The rides merged in this run (`items`, as listed before the merge), in the same run: Intervals
    recalculates a merged ride after the write, so the bridge looks at it for up to a minute (`WAITS`)
    and goes on once two looks in a row show the same merged values. One that is not ready by then comes
    with the next full run (`correct_pass`)."""
    from .vmerge import merge_state
    now = _now()
    waiting = [str(x["id"]) for x in items if _recent(x, now, days) and _due(store, str(x["id"]))]
    if not waiting or not _can_write(garmin, store, apply=True, metrics=metrics):
        return
    log.info("Virtual merge: up to a minute for Intervals to recalculate %s, then the values go to Garmin Connect",
             ", ".join(waiting))
    seen: dict = {}
    for pause in (0, *WAITS):
        if pause:
            time.sleep(pause)
        for iid in list(waiting):
            try:
                base = intervals.activity(iid)
            except Exception as exc:
                if rate_limited(exc) is not None:
                    raise
                continue                                    # the next look, or the next run
            values = _settled(base, merge_state(store, iid) or {})
            if values is not None and seen.get(iid) == values:
                waiting.remove(iid)
                if not _correct_one(iid, intervals, garmin, store, apply=True, metrics=metrics, base=base):
                    return
            seen[iid] = values
        if not waiting:
            return
    for iid in waiting:
        _log_waiting(store, iid, "Intervals has not recalculated the ride yet", apply=True)
        _count(metrics, "vmerge_garmin_not_now")
