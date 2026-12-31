"""Virtual-ride merge: the route of a Zwift/MyWhoosh/Rouvy ride into the Garmin recording of the same session.

On the trainer the Garmin device and the virtual platform record the same ride. The Garmin recording
holds what the athlete's own sensors measured – power meter, heart rate, developer fields,
Performance Condition, Stamina; the virtual one the ride through the virtual world – position,
distance, speed, elevation. The bridge writes those four streams into the Garmin activity in
Intervals (PUT streams). The Garmin file stays as it is, so Intervals' "Reprocess file" undoes it;
after a reprocess the bridge writes them again, from its own copy of the virtual ride.

Fail closed, like the enrich step: exactly one virtual ride must overlap the Garmin one, and the
two recordings are lined up on a signal both carry (power, else cadence, else heart rate) – never
on the clocks alone: a head unit kept indoors for weeks drifts by seconds.

Optional, each behind its own setting: the virtual ride's power as Intervals' second power stream
"Power2" (power meter against trainer, as from a head unit recording two meters), its name, its laps
as the Garmin activity's intervals (a workout player marks every step), deleting the virtual ride
once its route is on the Garmin activity – otherwise Intervals counts the session's load twice – and
the merged distance, speed and elevation on the Garmin Connect activity too (vmerge_garmin.py).
"""
from __future__ import annotations

import bisect
import gzip
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .fit import FIT_EPOCH, decode_fit
from .intervals import rate_limited
from .times import parse_utc
from .vmerge_garmin import AUTO_DAYS as GARMIN_DAYS

log = logging.getLogger(__name__)

RIDE_TYPES = ("Ride", "VirtualRide")
# what the activity list has to carry for the pairing (a poll asks for less), and the planned workout
# the virtual ride is paired with, which moves to the Garmin activity before the virtual ride is deleted
LIST_FIELDS = ["id", "name", "start_date", "elapsed_time", "moving_time", "type", "source", "device_name",
               "stream_types", "external_id", "paired_event_id"]
BASE_STREAMS = ["time", "watts", "cadence", "heartrate"]
PARTNER_STREAMS = ["time", "watts", "cadence", "heartrate", "distance", "velocity_smooth", "altitude", "latlng"]
WRITTEN = ["distance", "velocity_smooth", "altitude", "latlng"]

MIN_OVERLAP = 0.8          # of the Garmin recording's elapsed time, covered by the virtual ride
SEARCH_SECONDS = 120       # clock difference searched in both directions
ALIGN_SIGNALS = ("watts", "cadence", "heartrate")
MIN_PAIRS = 120            # seconds both recordings carry the signal, for one candidate offset
# correlation the best offset needs; heart rate is smooth, two unrelated curves can look alike
MIN_R = {"watts": 0.8, "cadence": 0.8, "heartrate": 0.95}
PEAK_WIDTH = 10            # every offset further away than this from the best one ...
PEAK_RATIO = 2.0           # ... must miss a perfect match at least this many times as far (1 - r): a broad
                           # peak (heart rate: r 0.999 at the right second, 0.986 twelve seconds off) still counts
MIN_COVERAGE = 0.8         # Garmin time points the virtual ride covers after the alignment
GAP_SECONDS = 5            # a virtual sample further away than this: no speed there
LAP_EDGE = 10              # a first/last lap this close to the Garmin recording's start/end is stretched to it
REST_LAPS = ("rest", "recovery", "warmup", "cooldown")     # a lap's FIT intensity that is never work

STATE_KEY = "vmerge:"              # + Garmin activity's Intervals id: what was merged into it
PARTNER_KEY = "vmerge-partner:"    # + virtual ride's Intervals id: the Garmin activity it went into
DELETE_KEY = "vmerge-delete:"      # + virtual ride's Intervals id: a delete to try again
SKIP_KEY = "vmerge-skip:"          # + Garmin activity's Intervals id: the partner that did not fit (not again)
POWER2 = "secondary_power"         # Intervals' second power stream ("Power2"): where trainer power goes
TRAINER_POWER = "TrainerPower"     # the custom stream of 0.13.0b2-b4; still used when the Garmin ride has a
                                   # Power2 of its own (two power meters on the head unit), which stays
SEMICIRCLES = 180.0 / 2 ** 31
_ID = re.compile(r"i?\d{1,20}")


@dataclass
class Track:
    """One recording on absolute time: Unix seconds, ascending, and the values at those seconds."""
    ts: list[float] = field(default_factory=list)
    series: dict[str, list] = field(default_factory=dict)
    origin: str = ""
    laps: list = field(default_factory=list)       # [start, end, FIT intensity] on absolute time

    def has(self, key: str) -> bool:
        return any(isinstance(v, (int, float)) for v in self.series.get(key) or [])

    def to_json(self) -> dict:
        return {"ts": self.ts, "series": self.series, "origin": self.origin, "laps": self.laps}

    @classmethod
    def from_json(cls, obj: dict) -> Track:
        return cls(list(obj.get("ts") or []), dict(obj.get("series") or {}), str(obj.get("origin") or ""),
                   [list(lap) for lap in obj.get("laps") or [] if isinstance(lap, list) and len(lap) == 3])


# ---------------------------------------------------------------------------
# Which two activities
# ---------------------------------------------------------------------------

def garmin_device(name: Any) -> bool:
    """Recorded on a Garmin device: Intervals names them "GARMIN EDGE_1040", "Garmin Edge 1040" ..."""
    return str(name or "").strip().lower().startswith("garmin")


def _span(item: dict) -> tuple[datetime, datetime] | None:
    start = parse_utc(item.get("start_date"))
    seconds = item.get("elapsed_time") or item.get("moving_time")
    if start is None or not isinstance(seconds, (int, float)) or seconds <= 0:
        return None
    return start, start + timedelta(seconds=float(seconds))


def base_problem(base: dict) -> str | None:
    """Why this activity cannot take a virtual ride's route; None when it can."""
    if base.get("type") not in RIDE_TYPES:
        return f"not a ride ({base.get('type') or 'no type'})"
    if not garmin_device(base.get("device_name")):
        return f"not recorded on a Garmin device ({base.get('device_name') or 'unknown device'})"
    if "latlng" in (base.get("stream_types") or []):
        return "it has a GPS track of its own"
    if _span(base) is None:
        return "no start or duration"
    return None


def overlap(base: dict, other: dict) -> float:
    """The part of the base recording's elapsed time the other one covers (0..1)."""
    a, b = _span(base), _span(other)
    if a is None or b is None:
        return 0.0
    shared = (min(a[1], b[1]) - max(a[0], b[0])).total_seconds()
    return max(0.0, shared) / max(1.0, (a[1] - a[0]).total_seconds())


def virtual_ride(item: Any) -> bool:
    """A ride with a route from a device that is not Garmin's, not through Strava: a virtual ride the
    merge can take the route from."""
    return (isinstance(item, dict) and item.get("type") in RIDE_TYPES and bool(item.get("device_name"))
            and not garmin_device(item.get("device_name")) and "latlng" in (item.get("stream_types") or [])
            and str(item.get("source") or "").upper() != "STRAVA")


def indoor_garmin_ride(summary: dict) -> bool:
    """A Garmin Connect activity (its list entry) that is a ride without a GPS track: the half of a
    trainer session the merge writes the route into."""
    kind = summary.get("activityType") or summary.get("activityTypeDTO") or {}
    key = str(kind.get("typeKey") or "").lower() if isinstance(kind, dict) else ""
    ride = "cycling" in key or "biking" in key or key == "virtual_ride"
    return ride and summary.get("hasPolyline") is not True and summary.get("startLatitude") is None


def upload_blockers(summary: dict, remote: list[dict]) -> list[dict]:
    """The Intervals activities that may be a copy of this Garmin activity (upload mode uploads nothing
    with one of them nearby). With the merge on, a virtual ride beside an indoor Garmin ride is the
    other half of the session, not a copy: without the Garmin ride in Intervals there is nothing to
    merge into."""
    if not indoor_garmin_ride(summary):
        return remote
    return [x for x in remote if not virtual_ride(x)]


def find_partner(base: dict, listed: list[dict]) -> tuple[dict | None, str]:
    """The one virtual ride recorded alongside the Garmin one, or None and why not.

    A partner is a ride from a device that is not Garmin's, with a GPS track (the virtual world's),
    covering at least MIN_OVERLAP of the Garmin recording. Two or more such rides: no guess.
    """
    problem = base_problem(base)
    if problem:
        return None, problem
    found, strava = [], []
    for item in listed:
        if not isinstance(item, dict) or not item.get("id") or str(item["id"]) == str(base.get("id")):
            continue
        if item.get("type") not in RIDE_TYPES or not item.get("device_name") or garmin_device(item.get("device_name")):
            continue
        if "latlng" not in (item.get("stream_types") or []) or overlap(base, item) < MIN_OVERLAP:
            continue
        (strava if str(item.get("source") or "").upper() == "STRAVA" else found).append(item)
    if len(found) == 1:
        return found[0], ""
    if len(found) > 1:
        return None, f"{len(found)} virtual rides overlap it: which one is not certain"
    if strava:
        return None, "the virtual ride came in through Strava, whose streams Intervals does not hand out"
    return None, "no virtual ride recorded alongside"


# ---------------------------------------------------------------------------
# Reading the two recordings
# ---------------------------------------------------------------------------

def track_from_streams(streams: list[dict], start: datetime, origin: str = "intervals") -> Track:
    """Intervals streams (seconds from the activity's start) on absolute time."""
    by_type = {s.get("type"): s for s in streams if isinstance(s, dict)}
    times = (by_type.get("time") or {}).get("data") or []
    base = start.timestamp()
    keep = [i for i, t in enumerate(times) if isinstance(t, (int, float))]
    track = Track([base + float(times[i]) for i in keep], {}, origin)
    for stream_type, key, part in (("watts", "watts", "data"), ("cadence", "cadence", "data"),
                                   ("heartrate", "heartrate", "data"), ("distance", "distance", "data"),
                                   ("velocity_smooth", "velocity", "data"), ("altitude", "altitude", "data"),
                                   ("latlng", "lat", "data"), ("latlng", "lng", "data2")):
        data = (by_type.get(stream_type) or {}).get(part)
        if isinstance(data, list) and len(data) == len(times):
            track.series[key] = [data[i] for i in keep]
    return track


def _first(record: dict, *names: str) -> Any:
    return next((record[n] for n in names if isinstance(record.get(n), (int, float))), None)


def track_from_fit(messages: dict[str, list[dict]], origin: str = "garmin original") -> Track:
    """The record messages of a FIT file on absolute time (positions in degrees)."""
    records = sorted((r for r in messages.get("record", []) if isinstance(r.get("timestamp"), (int, float))),
                     key=lambda r: r["timestamp"])
    track = Track([float(r["timestamp"]) + FIT_EPOCH for r in records], {}, origin)
    columns = {"watts": ("power",), "cadence": ("cadence",), "heartrate": ("heart_rate",),
               "distance": ("distance",), "velocity": ("enhanced_speed", "speed"),
               "altitude": ("enhanced_altitude", "altitude"),
               "lat": ("position_lat",), "lng": ("position_long",)}
    for key, names in columns.items():
        values = [_first(r, *names) for r in records]
        if key in ("lat", "lng"):
            values = [round(v * SEMICIRCLES, 7) if v is not None else None for v in values]
        track.series[key] = values
    track.laps = laps_from_fit(messages)
    return track


def laps_from_fit(messages: dict[str, list[dict]]) -> list[list]:
    """The lap messages of a FIT file on absolute time, `[start, end, intensity]`: each lap up to the
    next one's start (a workout player leaves a second between them), the last to its own end."""
    laps = []
    for lap in messages.get("lap", []):
        start, length = lap.get("start_time"), lap.get("total_elapsed_time")
        if not isinstance(start, (int, float)):
            continue
        end = start + length if isinstance(length, (int, float)) and length > 0 else lap.get("timestamp")
        if isinstance(end, (int, float)) and end > start:
            laps.append([float(start) + FIT_EPOCH, float(end) + FIT_EPOCH, str(lap.get("intensity") or "")])
    laps.sort(key=lambda lap: lap[0])
    for this, following in zip(laps, laps[1:]):
        if following[0] > this[0]:
            this[1] = following[0]
    return laps


# ---------------------------------------------------------------------------
# Lining them up
# ---------------------------------------------------------------------------

def _grid(track: Track, key: str) -> dict[int, float]:
    return {int(round(t)): float(v) for t, v in zip(track.ts, track.series.get(key) or [])
            if isinstance(v, (int, float)) and math.isfinite(v)}


def _pearson(pairs: list[tuple[float, float]]) -> float | None:
    n = len(pairs)
    sx = sum(a for a, _ in pairs)
    sy = sum(b for _, b in pairs)
    sxx = sum(a * a for a, _ in pairs)
    syy = sum(b * b for _, b in pairs)
    sxy = sum(a * b for a, b in pairs)
    vx, vy = n * sxx - sx * sx, n * syy - sy * sy
    if vx <= 0 or vy <= 0:
        return None                    # a flat signal (ERG cadence, a dropped sensor) proves nothing
    return (n * sxy - sx * sy) / math.sqrt(vx * vy)


def find_offset(base: Track, partner: Track, *, search: int = SEARCH_SECONDS) -> dict:
    """Seconds to add to a Garmin timestamp to land on the same moment in the virtual ride.

    `{"offset": int, "method": signal, "r": correlation, "compared": seconds}`, or `{"offset": None,
    "tried": [...]}` when no signal gives one clear answer.
    """
    tried = []
    for key in ALIGN_SIGNALS:
        ours, theirs = _grid(base, key), _grid(partner, key)
        if len(ours) < MIN_PAIRS or len(theirs) < MIN_PAIRS:
            tried.append({"signal": key, "result": "not in both"})
            continue
        scores: dict[int, tuple[float, int]] = {}
        for shift in range(-search, search + 1):
            pairs = [(v, theirs[t + shift]) for t, v in ours.items() if t + shift in theirs]
            if len(pairs) >= MIN_PAIRS:
                r = _pearson(pairs)
                if r is not None:
                    scores[shift] = (r, len(pairs))
        if not scores:
            tried.append({"signal": key, "result": "no variation to compare"})
            continue
        best = max(scores, key=lambda s: scores[s][0])
        r, compared = scores[best]
        rivals = [s for s, (other, _) in scores.items()
                  if abs(s - best) > PEAK_WIDTH and 1 - other < PEAK_RATIO * (1 - r)]
        if r >= MIN_R[key] and not rivals:
            return {"offset": best, "method": key, "r": round(r, 3), "compared": compared}
        tried.append({"signal": key, "result": f"best {best:+d} s, r {r:.2f}"
                      + (f", {len(rivals)} other offsets as good" if rivals else "")})
    return {"offset": None, "tried": tried}


def _filled(values: list) -> list:
    """Gaps carried over from the value before (the first one back to the start)."""
    first = next((v for v in values if isinstance(v, (int, float))), None)
    out, last = [], first
    for v in values:
        if isinstance(v, (int, float)):
            last = v
        out.append(last)
    return out


def _power_stream(kind: str, data: list) -> dict:
    return {"type": kind, "data": data, **({"custom": True} if kind == TRAINER_POWER else {})}


def build_streams(base_time: list, base_start: float, partner: Track, offset: int, *,
                  trainer_power: bool = False, power_type: str = POWER2) -> tuple[list[dict], list[dict], dict]:
    """The virtual ride's streams on the Garmin activity's time axis.

    Distance starts at 0 with the Garmin recording; before the virtual ride and after it, position,
    elevation and distance hold, speed is 0. Returns (built-in streams, trainer power, stats) – the
    trainer power as `power_type`: Power2, or the custom stream TrainerPower.
    """
    ts = partner.ts
    s = partner.series
    if not ts or not partner.has("lat") or not partner.has("lng") or not partner.has("distance"):
        return [], [], {"points": len(base_time), "covered": 0, "coverage": 0.0}
    dist, alt = _filled(s.get("distance") or []), _filled(s.get("altitude") or [])
    lat, lng = _filled(s.get("lat") or []), _filled(s.get("lng") or [])
    speed, watts = s.get("velocity") or [], s.get("watts") or []
    out = {"distance": [], "velocity_smooth": [], "altitude": [], "lat": [], "lng": [], TRAINER_POWER: []}
    covered, dist0, last_dist = 0, None, 0.0
    for t in base_time:
        if not isinstance(t, (int, float)):
            for key in out:
                out[key].append(None)
            continue
        moment = base_start + float(t) + offset
        i = bisect.bisect_right(ts, moment) - 1
        near = i >= 0 and moment - ts[i] <= GAP_SECONDS
        covered += near
        j = min(max(i, 0), len(ts) - 1)
        if dist0 is None:
            dist0 = dist[j] if i >= 0 else (dist[0] if dist else 0.0)
        d = max(last_dist, round(max(0.0, (dist[j] if i >= 0 else dist0) - dist0), 1))
        last_dist = d
        out["distance"].append(d)
        v = speed[i] if near and i < len(speed) and isinstance(speed[i], (int, float)) else 0.0
        out["velocity_smooth"].append(v)
        out["altitude"].append(alt[j] if alt else None)
        out["lat"].append(lat[j])
        out["lng"].append(lng[j])
        w = watts[i] if near and i < len(watts) and isinstance(watts[i], (int, float)) else None
        out[TRAINER_POWER].append(w)
    builtin = [{"type": "distance", "data": out["distance"]},
               {"type": "velocity_smooth", "data": out["velocity_smooth"]}]
    if alt:
        builtin.append({"type": "altitude", "data": out["altitude"]})
    builtin.append({"type": "latlng", "data": out["lat"], "data2": out["lng"]})
    power = ([_power_stream(power_type, out[TRAINER_POWER])]
             if trainer_power and any(v is not None for v in out[TRAINER_POWER]) else [])
    points = sum(1 for t in base_time if isinstance(t, (int, float)))
    return builtin, power, {"points": points, "covered": covered,
                             "coverage": round(covered / points, 3) if points else 0.0}


def work_threshold(base: dict) -> float | None:
    """Watts from which a lap counts as work: where the athlete's zone 3 begins (Intervals' power
    zones, in % of FTP), else 76 % of FTP; None without an FTP."""
    ftp = base.get("icu_ftp")
    if not isinstance(ftp, (int, float)) or ftp <= 0:
        return None
    zones = base.get("icu_power_zones")
    top_of_z2 = zones[1] if isinstance(zones, list) and len(zones) > 2 and isinstance(zones[1], (int, float)) else 75
    return ftp * top_of_z2 / 100


def build_intervals(laps: list, base_time: list, base_start: float, offset: int, *, watts: list | None = None,
                    threshold: float | None = None) -> list[dict]:
    """The virtual ride's laps as intervals of the Garmin activity: `start_index`/`end_index` (end
    exclusive) on its streams, shifted by the clock offset. A lap counts as work unless the workout
    player marked it as rest, warm-up or cool-down, or – with an FTP – its average power (the power
    meter's, on the Garmin activity) stays below zone 3. Fewer than two laps: nothing (one lap is the
    whole ride)."""
    n = len(base_time)
    times, last = [], float("-inf")
    for t in base_time:
        last = float(t) if isinstance(t, (int, float)) else last
        times.append(last)
    spans: list[list] = []
    for k, (start, end, intensity) in enumerate(laps):
        a = bisect.bisect_left(times, start - offset - base_start)
        if k < len(laps) - 1:
            b = bisect.bisect_left(times, end - offset - base_start)
        else:
            b = bisect.bisect_right(times, end - offset - base_start)
        a, b = max(0, min(a, n)), max(0, min(b, n))
        if b > a:
            spans.append([a, b, intensity])
    if len(spans) < 2:
        return []
    if spans[0][0] > 0:                    # the Garmin recording started before the virtual ride
        if spans[0][0] <= LAP_EDGE:
            spans[0][0] = 0
        else:
            spans.insert(0, [0, spans[0][0], ""])
    if spans[-1][1] < n:                   # ... or ended after it
        if n - spans[-1][1] <= LAP_EDGE:
            spans[-1][1] = n
        else:
            spans.append([spans[-1][1], n, ""])
    out = []
    for a, b, intensity in spans:
        kind = "WORK"
        if intensity in REST_LAPS:
            kind = "RECOVERY"
        elif threshold and watts:
            values = [w for w in watts[a:b] if isinstance(w, (int, float))]
            if values and sum(values) / len(values) < threshold:
                kind = "RECOVERY"
        out.append({"start_index": a, "end_index": b, "type": kind})
    return out


# ---------------------------------------------------------------------------
# The bridge's own bookkeeping
# ---------------------------------------------------------------------------

def _checked(intervals_id: str) -> str:
    if not _ID.fullmatch(str(intervals_id)):
        raise ValueError("Intervals activity id expected")
    return str(intervals_id)


def archive_path(store: Any, partner_id: str):
    """The virtual ride kept on disk: a reprocess can be answered even after it was deleted."""
    return store.base / "vmerge" / f"{_checked(partner_id)}.json.gz"


def save_track(store: Any, partner_id: str, track: Track, about: dict) -> None:
    data = json.dumps({"partner": partner_id, **about, "track": track.to_json()}, separators=(",", ":"))
    store.atomic_save(archive_path(store, partner_id), gzip.compress(data.encode("utf-8")))


def load_track(store: Any, partner_id: str) -> Track | None:
    path = archive_path(store, partner_id)
    if not path.is_file():
        return None
    try:
        return Track.from_json(json.loads(gzip.decompress(path.read_bytes()))["track"])
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("Virtual merge: the copy of %s on disk is unreadable", partner_id)
        return None


def merge_state(store: Any, base_id: str) -> dict | None:
    raw = store.get_meta(STATE_KEY + _checked(base_id))
    try:
        state = json.loads(raw) if raw else None
    except ValueError:
        return None
    return state if isinstance(state, dict) else None


def _save_state(store: Any, base_id: str, state: dict) -> None:
    store.set_meta(STATE_KEY + _checked(base_id), json.dumps(state, sort_keys=True))


def merged_into(store: Any, partner_id: str) -> str | None:
    """The Garmin activity a virtual ride went into, when the bridge merged it."""
    return store.get_meta(PARTNER_KEY + _checked(partner_id)) or None


def forget(store: Any, base_id: str) -> dict | None:
    """After "Reprocess file" by choice: the bridge leaves this activity alone from now on (a merge
    by hand with an explicit partner still works). Returns what was merged."""
    state = merge_state(store, base_id)
    _save_state(store, base_id, {"forgotten": True, "at": time.time(),
                                 "partner": (state or {}).get("partner")})
    return state


# ---------------------------------------------------------------------------
# One Garmin activity, end to end
# ---------------------------------------------------------------------------

def file_laps(intervals: Any, partner_id: str) -> list:
    """The laps of the virtual ride from the file Intervals keeps of it (one request); none when that
    is not a FIT file or cannot be read."""
    try:
        data = intervals.activity_file(partner_id)
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        return laps_from_fit(decode_fit(data)[0])
    except Exception as exc:
        if rate_limited(exc) is not None:
            raise
        log.info("Virtual merge: no laps from %s's file (%s)", partner_id, type(exc).__name__)
        return []


def _partner_track(partner: dict, intervals: Any, store: Any, *, laps: bool = False) -> Track:
    """The virtual ride: from its Garmin original when it came through Garmin and the bridge keeps
    that file, otherwise from Intervals' streams (and, for `laps`, the laps from its file)."""
    from .enrich import garmin_id_from
    pid = str(partner["id"])
    gid = store.garmin_id_for(pid) or garmin_id_from(partner.get("external_id"))
    if gid and gid.isdecimal() and store.fit_path(gid).is_file():
        try:
            track = track_from_fit(decode_fit(store.fit_path(gid).read_bytes())[0])
        except ValueError as exc:                  # a damaged file on disk: Intervals' copy instead
            log.warning("Virtual merge: the original of %s is unreadable (%s); reading Intervals' streams",
                        pid, exc)
        else:
            if track.has("lat"):
                return track
    start = parse_utc(partner.get("start_date"))
    if start is None:
        raise ValueError(f"virtual ride {pid} has no start")
    track = track_from_streams(intervals.streams(pid, PARTNER_STREAMS), start)
    if laps:
        track.laps = file_laps(intervals, pid)
    return track


def _write_name(base_id: str, base: dict, partner: dict, intervals: Any) -> str | None:
    """The virtual ride's name on the Garmin activity; None when there is none to give or it has it."""
    name = str(partner.get("name") or "").strip()
    if not name or name == str(base.get("name") or "").strip():
        return None
    try:
        intervals.update_activity(base_id, {"name": name})
    except Exception as exc:
        if rate_limited(exc) is not None:
            raise
        log.warning("Virtual merge into %s: the name not written (%s)", base_id, type(exc).__name__)
        return f"failed: {type(exc).__name__}"
    return name


def _write_laps(base_id: str, base: dict, built: list[dict], intervals: Any) -> str:
    """The laps as the Garmin activity's intervals – never over intervals edited by hand."""
    if base.get("icu_intervals_edited"):
        return "kept: its intervals were edited"
    try:
        intervals.put_intervals(base_id, built)
    except Exception as exc:
        if rate_limited(exc) is not None:
            raise
        log.warning("Virtual merge into %s: laps not written (%s)", base_id, type(exc).__name__)
        return f"failed: {type(exc).__name__}"
    return f"{len(built)} intervals"


def _base_axis(base: dict, intervals: Any, base_id: str) -> tuple[list, float, Track]:
    start = parse_utc(base.get("start_date"))
    if start is None:
        raise ValueError(f"activity {base_id} has no start")
    streams = intervals.streams(base_id, BASE_STREAMS)
    times = next((s.get("data") for s in streams if isinstance(s, dict) and s.get("type") == "time"), None) or []
    return times, start.timestamp(), track_from_streams(streams, start, "intervals")


def ensure_trainer_power(intervals: Any) -> bool:
    """The private custom stream TrainerPower; True when it was created now."""
    from .charts import BRIDGE_MARK, assign_indexes
    have = any(it.get("type") == "ACTIVITY_STREAM" and (it.get("content") or {}).get("code") == TRAINER_POWER
               for it in intervals.custom_items() if isinstance(it, dict))
    if have:
        return False
    intervals.create_custom_item({"type": "ACTIVITY_STREAM", "visibility": "PRIVATE", "name": "Trainer power",
                                  "description": BRIDGE_MARK,
                                  "content": {"code": TRAINER_POWER, "name": "Trainer power"}})
    assign_indexes(intervals)          # else the chart picker does not list it
    return True


def _power_type(base: dict, state: dict | None = None) -> str:
    """Power2 – unless the Garmin ride has a Power2 of its own (two power meters on the head unit,
    from its file): that one stays, and trainer power goes into the custom stream TrainerPower."""
    mine = POWER2 in ((state or {}).get("streams") or [])
    own = (len(base.get("power_field_names") or []) > 1
           or (POWER2 in (base.get("stream_types") or []) and not mine))
    return TRAINER_POWER if own else POWER2


def _write(base_id: str, builtin: list[dict], power: list[dict], intervals: Any) -> dict:
    result = {"streams": intervals.put_streams(base_id, builtin)}
    if power:
        # a PUT is all or nothing: trainer power on its own, so a problem there keeps the route
        try:
            created = bool(power[0].get("custom")) and ensure_trainer_power(intervals)
            result["trainer_power"] = intervals.put_streams(base_id, power)
            if created:
                result["trainer_power_field"] = "created"
        except Exception as exc:
            log.warning("Virtual merge into %s: trainer power not written (%s)", base_id, type(exc).__name__)
            result["trainer_power"] = f"failed: {type(exc).__name__}"
    return result


def _exists(intervals: Any, activity_id: str) -> bool:
    """False only when Intervals says the activity is gone (a swap's upload replaced it, say)."""
    try:
        intervals.activity(activity_id)
    except Exception as exc:
        return _status(exc) != 404
    return True


def merge_activity(base_id: str, intervals: Any, store: Any, *, apply: bool, listed: list[dict] | None = None,
                   partner_id: str | None = None, offset: int | None = None, trainer_power: bool = False,
                   delete_partner: bool = False, delete_merged: bool = False, recheck: bool = False,
                   name: bool = False, laps: bool = False, power_merged: bool = False) -> dict:
    """Merge the virtual ride recorded alongside into this Garmin activity (dry run unless `apply`).

    Outcomes:
      not_suitable    the activity cannot take a route (outdoor, not a ride, not a Garmin device)
      no_partner      no single readable virtual ride alongside (`reason` says which)
      unaligned       no signal lines the two recordings up clearly (`tried`)
      short_overlap   after the alignment the virtual ride covers too little of it
      forgotten       merged once and undone by choice (`forget`); an explicit `partner_id` merges again
      already_merged  its route is on the activity
      planned         dry run: what would be written
      merged          written
      reapplied       written again after Intervals rebuilt the streams ("Reprocess file")
    `partner_id` names the virtual ride (no search), `offset` the clock difference (no alignment).
    `delete_merged` (only by hand: `merge-virtual … --delete`): an activity merged while deleting was
    off has its virtual ride deleted now – `delete` says how that went. `name` gives the Garmin
    activity the virtual ride's name, `laps` its laps as intervals (both with the first merge).
    `power_merged` (only by hand: the page's button, `merge-virtual … --trainer-power`): an activity
    merged while trainer power was off gets it now, from the copy on disk – `trainer_power` says how.
    """
    base_id = _checked(base_id)
    base = intervals.activity(base_id)
    base["id"] = base_id
    plan: dict = {"intervals_id": base_id, "apply": apply}
    state = merge_state(store, base_id)
    if state and state.get("forgotten") and partner_id is None:
        return {**plan, "outcome": "forgotten", "partner": state.get("partner")}
    if state and state.get("partner") and not state.get("forgotten") and partner_id in (None, state["partner"]):
        if "latlng" in (base.get("stream_types") or []) and not recheck:
            out = {**plan, "outcome": "already_merged", "partner": state["partner"]}
            if power_merged and _power_todo(state):
                out["trainer_power"] = add_trainer_power(base_id, intervals, store, apply=apply, base=base)
            if delete_merged and _undeleted(state):
                out["delete"] = delete_merged_partner(base_id, intervals, store, apply=apply)
            return out
        return _reapply(base_id, base, state, intervals, store, apply=apply, trainer_power=trainer_power,
                        laps=laps)

    if partner_id is not None:
        partner_id = _checked(partner_id)
        problem = base_problem(base)
        partner = intervals.activity(partner_id)
        partner["id"] = partner_id
        if problem is None and "latlng" not in (partner.get("stream_types") or []):
            problem = f"{partner_id} has no GPS track to give"
        elif problem is None and str(partner.get("source") or "").upper() == "STRAVA":
            problem = f"{partner_id} came in through Strava, whose streams Intervals does not hand out"
        elif problem is None and overlap(base, partner) <= 0:
            problem = f"{partner_id} was not recorded at the same time"
        if problem:
            return {**plan, "outcome": "not_suitable" if base_problem(base) else "no_partner", "reason": problem}
    else:
        problem = base_problem(base)
        if problem:
            return {**plan, "outcome": "not_suitable", "reason": problem}
        if listed is None:
            day = parse_utc(base.get("start_date")).date()
            listed = intervals.activities(day - timedelta(days=1), day + timedelta(days=1), fields=LIST_FIELDS)
        partner, reason = find_partner(base, listed)
        if partner is None:
            return {**plan, "outcome": "no_partner", "reason": reason}
        partner_id = _checked(str(partner["id"]))
    owner = merged_into(store, partner_id)
    if owner and owner != base_id and _exists(intervals, owner):
        return {**plan, "outcome": "no_partner", "partner": partner_id,
                "reason": f"{partner_id} went into {owner} already"}

    track = _partner_track(partner, intervals, store, laps=laps)
    base_time, base_start, base_track = _base_axis(base, intervals, base_id)
    plan.update(partner=partner_id, partner_device=partner.get("device_name"), read_from=track.origin)
    if offset is None:
        found = find_offset(base_track, track)
        if found["offset"] is None:
            return {**plan, "outcome": "unaligned", "tried": found["tried"]}
        plan.update(offset=found["offset"], method=found["method"], r=found["r"])
    else:
        plan.update(offset=int(offset), method="given", r=None)
    power_type = _power_type(base, state)
    builtin, power, stats = build_streams(base_time, base_start, track, plan["offset"], trainer_power=trainer_power,
                                          power_type=power_type)
    plan["coverage"] = stats["coverage"]
    if not builtin:
        return {**plan, "outcome": "no_partner", "reason": f"{partner_id} lacks position or distance"}
    if stats["coverage"] < MIN_COVERAGE:
        return {**plan, "outcome": "short_overlap"}
    plan["streams"] = [s["type"] for s in builtin + power]
    built = (build_intervals(track.laps, base_time, base_start, plan["offset"], watts=base_track.series.get("watts"),
                             threshold=work_threshold(base)) if laps else [])
    if laps:
        plan["laps"] = len(built) if built else "none: fewer than two laps"
    new_name = str(partner.get("name") or "").strip() if name else ""
    if not apply:
        plan["outcome"] = "planned"
        if new_name and new_name != str(base.get("name") or "").strip():
            plan["name"] = new_name
        if delete_partner:
            plan["delete"] = "planned"
        return plan
    save_track(store, partner_id, track, {"device": partner.get("device_name"), "base": base_id,
                                          "name": partner.get("name")})
    plan["result"] = _write(base_id, builtin, power, intervals)
    extra: dict = {}
    if built:
        plan["laps"] = extra["laps"] = _write_laps(base_id, base, built, intervals)
    if name:
        written_name = _write_name(base_id, base, partner, intervals)
        if written_name:
            plan["name"] = written_name
            if not written_name.startswith("failed"):
                extra["name_was"] = base.get("name")
    power_failed = str(plan["result"].get("trainer_power", "")).startswith("failed")
    written = [t for t in plan["streams"] if t not in (POWER2, TRAINER_POWER) or not power_failed]
    if TRAINER_POWER in written:
        extra["power2_own"] = True              # the Garmin ride's own Power2 stays: not offered for moving
    distance = next((v for v in reversed(builtin[0]["data"]) if isinstance(v, (int, float))), None)
    if distance is not None:
        extra["distance"] = distance         # what Intervals' distance becomes once it has recalculated
    _save_state(store, base_id, {"partner": partner_id, "device": partner.get("device_name"),
                                 "offset": plan["offset"], "method": plan["method"], "r": plan["r"],
                                 "coverage": stats["coverage"], "streams": written, "at": time.time(),
                                 **extra})
    store.set_meta(PARTNER_KEY + partner_id, base_id)
    if store.get_meta(SKIP_KEY + base_id):
        store.set_meta(SKIP_KEY + base_id, "")               # merged after all (by hand): no longer skipped
    log.info("Virtual merge: %s (%s) into %s, offset %+d s by %s, %.0f %% covered: %s", partner_id,
             partner.get("device_name"), base_id, plan["offset"], plan["method"], stats["coverage"] * 100,
             plan["streams"])
    if delete_partner:
        plan["delete"] = delete_partner_activity(base_id, partner, intervals, store)
    plan["outcome"] = "merged"
    return plan


def _reapply(base_id: str, base: dict, state: dict, intervals: Any, store: Any, *, apply: bool,
             trainer_power: bool, laps: bool = False) -> dict:
    """Intervals rebuilt the streams from the file: the merge again, from the copy on disk (with the
    laps when they are wanted: a reprocess rebuilds the intervals too)."""
    partner_id = state["partner"]
    plan = {"intervals_id": base_id, "apply": apply, "partner": partner_id, "offset": state.get("offset")}
    track = load_track(store, partner_id)
    if track is None:
        try:
            partner = intervals.activity(partner_id)
            partner["id"] = partner_id
            track = _partner_track(partner, intervals, store, laps=laps)
        except Exception as exc:
            return {**plan, "outcome": "no_partner",
                    "reason": f"no copy of {partner_id} on disk and Intervals cannot give it ({type(exc).__name__})"}
    elif laps and not track.laps and not state.get("partner_deleted"):
        track.laps = file_laps(intervals, partner_id)      # a copy from before laps were kept
    base_time, base_start, base_track = _base_axis(base, intervals, base_id)
    had = [t for t in (state.get("streams") or []) if t in (POWER2, TRAINER_POWER)]    # as it was written
    builtin, power, stats = build_streams(base_time, base_start, track, int(state.get("offset") or 0),
                                          trainer_power=trainer_power and bool(had),
                                          power_type=had[0] if had else POWER2)
    plan["coverage"] = stats["coverage"]
    if not builtin or stats["coverage"] < MIN_COVERAGE:
        return {**plan, "outcome": "short_overlap"}
    plan["streams"] = [s["type"] for s in builtin + power]
    built = (build_intervals(track.laps, base_time, base_start, int(state.get("offset") or 0),
                             watts=base_track.series.get("watts"), threshold=work_threshold(base)) if laps else [])
    if laps:
        plan["laps"] = len(built) if built else "none: fewer than two laps"
    if not apply:
        return {**plan, "outcome": "planned"}
    plan["result"] = _write(base_id, builtin, power, intervals)
    if built:
        plan["laps"] = _write_laps(base_id, base, built, intervals)
    distance = next((v for v in reversed(builtin[0]["data"]) if isinstance(v, (int, float))), None)
    _save_state(store, base_id, {**state, "reapplied": time.time(),
                                 **({"distance": distance} if distance is not None else {})})
    log.info("Virtual merge: %s written into %s again (its streams were rebuilt)", partner_id, base_id)
    return {**plan, "outcome": "reapplied"}


# ---------------------------------------------------------------------------
# Deleting the virtual ride (opt-in)
# ---------------------------------------------------------------------------

def _status(exc: BaseException) -> int | None:
    return getattr(getattr(exc, "response", None), "status_code", None)


def delete_partner_activity(base_id: str, partner: dict, intervals: Any, store: Any) -> str:
    """Delete the virtual ride once its route is on the Garmin activity – only then, only without
    comments, and with a planned workout it was paired with moved to the Garmin activity first.
    Returns `deleted`, `kept: <reason>`, or `delete_pending` / `delete_failed` (both tried again by
    `retry_deletes`)."""
    partner_id = str(partner["id"])
    state = merge_state(store, base_id) or {}
    if state.get("forgotten") or state.get("partner") != partner_id:
        return "kept: it is not merged into the Garmin activity (any more)"
    if load_track(store, partner_id) is None:
        return _kept(store, base_id, state, "no copy of it on disk")
    base = intervals.activity(base_id)
    if "latlng" not in (base.get("stream_types") or []):
        store.set_meta(DELETE_KEY + partner_id, base_id)        # Intervals may list it a moment later
        return "delete_pending"
    try:
        comments = intervals.activity_messages(partner_id)
    except Exception:
        return "kept: its comments could not be read"         # as if it had some – this time
    if comments:
        return _kept(store, base_id, state, "it has comments")
    event = partner.get("paired_event_id")
    if event and not base.get("paired_event_id"):
        try:
            intervals.update_activity(base_id, {"paired_event_id": event})
        except Exception as exc:
            log.warning("Virtual merge: workout %s not paired with %s (%s); %s kept", event, base_id,
                        type(exc).__name__, partner_id)
            return "kept: its planned workout could not be paired with the Garmin activity"
    return _delete(partner_id, base_id, intervals, store)


def _delete(partner_id: str, base_id: str, intervals: Any, store: Any) -> str:
    try:
        intervals.delete_activity(partner_id)
    except Exception as exc:
        if _status(exc) != 404:                    # 404: gone already
            log.warning("Virtual merge: %s not deleted (%s); tried again next run", partner_id, type(exc).__name__)
            store.set_meta(DELETE_KEY + partner_id, base_id)
            return "delete_failed"
    if store.get_meta(DELETE_KEY + partner_id):
        store.set_meta(DELETE_KEY + partner_id, "")
    state = merge_state(store, base_id) or {}
    _save_state(store, base_id, {**state, "partner_deleted": time.time()})
    log.info("Virtual merge: %s deleted, its route is on %s", partner_id, base_id)
    return "deleted"


def _kept(store: Any, base_id: str, state: dict, reason: str) -> str:
    """A virtual ride that stays for good (comments, no copy on disk): not offered for deleting again."""
    _save_state(store, base_id, {**state, "partner_kept": reason})
    return f"kept: {reason}"


def _undeleted(state: dict | None) -> bool:
    return bool(state and state.get("partner") and not state.get("forgotten") and not state.get("partner_deleted")
                and not state.get("partner_gone") and not state.get("partner_kept"))


def _records(store: Any, wanted: Any, extra: Any = None) -> list[dict]:
    found = []
    for key, raw in store.meta_items(STATE_KEY + "*"):
        base_id = key[len(STATE_KEY):]
        try:
            state = json.loads(raw) if raw else None
        except ValueError:
            continue
        if isinstance(state, dict) and _ID.fullmatch(base_id) and wanted(state):
            found.append({"base": base_id, "partner": str(state["partner"]), "device": state.get("device"),
                          "at": state.get("at"), **(extra(state) if extra else {})})
    return sorted(found, key=lambda item: item.get("at") or 0)


def undeleted(store: Any) -> list[dict]:
    """Merges whose virtual ride is still in Intervals as far as the bridge knows – made while deleting
    was off. From the bridge's own records, no request: what the page offers to delete."""
    return _records(store, _undeleted)


def delete_merged_partner(base_id: str, intervals: Any, store: Any, *, apply: bool) -> str:
    """The virtual ride of an earlier merge, made while deleting was off – only when asked for (the
    page's button, `merge-virtual … --delete`), never because the box was ticked later; with the
    same checks as right after a merge."""
    state = merge_state(store, base_id)
    if state is None or not _undeleted(state):
        return "nothing to delete"
    partner_id = str(state["partner"])
    try:
        partner = intervals.activity(partner_id)
    except Exception as exc:
        if _status(exc) != 404:
            raise
        _save_state(store, base_id, {**state, "partner_gone": time.time()})
        return "gone already"
    partner["id"] = partner_id
    if not apply:
        return "planned"
    return delete_partner_activity(base_id, partner, intervals, store)


def retry_deletes(intervals: Any, store: Any) -> int:
    """Deletes that failed: again, with the same checks."""
    done = 0
    for key, base_id in store.meta_items(DELETE_KEY + "*"):
        partner_id = key[len(DELETE_KEY):]
        if not base_id:
            continue
        try:
            partner = intervals.activity(partner_id)
        except Exception as exc:
            if _status(exc) == 404:
                store.set_meta(key, "")            # gone meanwhile
            continue
        partner["id"] = partner_id
        try:
            outcome = delete_partner_activity(base_id, partner, intervals, store)
        except Exception as exc:
            log.warning("Virtual merge: delete of %s not retried (%s)", partner_id, type(exc).__name__)
            continue
        if outcome.startswith("kept"):
            log.warning("Virtual merge: %s stays – %s", partner_id, outcome[len("kept: "):])
            store.set_meta(key, "")
        done += outcome == "deleted"
    return done


# ---------------------------------------------------------------------------
# Trainer power for merges made while it was off
# ---------------------------------------------------------------------------

def _power_todo(state: dict | None) -> bool:
    """Merged, and trainer power not (yet) in Power2: merged while that box was off, or by a beta that
    wrote the custom stream TrainerPower (0.13.0b2-b4) – except where the Garmin ride has a Power2 of
    its own, or the virtual ride gives no power."""
    if not (state and state.get("partner") and not state.get("forgotten")) or state.get("no_trainer_power"):
        return False
    streams = state.get("streams") or []
    return POWER2 not in streams and not (TRAINER_POWER in streams and state.get("power2_own"))


def power_todo(store: Any) -> list[dict]:
    """Merges without trainer power in Power2 (`custom`: it is in the custom stream TrainerPower). From
    the bridge's own records, no request: what the page offers to complete."""
    return _records(store, _power_todo, lambda state: {"custom": TRAINER_POWER in (state.get("streams") or [])})


def _copy_power(base_id: str, base: dict, state: dict, intervals: Any, store: Any) -> tuple[list | None, str]:
    """The virtual ride's power on the Garmin activity's time axis, from the copy the bridge kept (so one
    deleted since is no obstacle) or, without a copy, from Intervals; (None, why) when there is none."""
    partner_id = str(state["partner"])
    track = load_track(store, partner_id)
    if track is None and not state.get("partner_deleted"):
        try:
            partner = intervals.activity(partner_id)
        except Exception as exc:
            if _status(exc) != 404:
                raise
        else:
            partner["id"] = partner_id
            track = _partner_track(partner, intervals, store)
    if track is None or not track.has("watts"):
        return None, "no copy of the virtual ride" if track is None else "the virtual ride has no power"
    base_time, base_start, _ = _base_axis(base, intervals, base_id)
    _, power, _ = build_streams(base_time, base_start, track, int(state.get("offset") or 0), trainer_power=True)
    return (power[0]["data"], "") if power else (None, "no power where the two rides overlap")


def _stream_data(intervals: Any, activity_id: str, kind: str) -> list | None:
    for s in intervals.streams(activity_id, [kind]):
        values = s.get("data") or [] if isinstance(s, dict) and s.get("type") == kind else []
        if any(isinstance(v, (int, float)) for v in values):
            return list(values)
    return None


def add_trainer_power(base_id: str, intervals: Any, store: Any, *, apply: bool, base: dict | None = None) -> str:
    """Trainer power into Power2 for an earlier merge – only when asked for (the page's button,
    `merge-virtual … --trainer-power`), never because the box was ticked later; the route stays as it is.

    Merged while trainer power was off: the power from the copy of the virtual ride (`added`). Merged
    by 0.13.0b2-b4, which wrote the custom stream TrainerPower: that stream's values go into Power2 and
    the custom stream is emptied, which removes it – one PUT, so it is both or neither (`moved`). A Garmin
    ride with a Power2 of its own keeps it; trainer power then goes into (or stays in) TrainerPower. A
    virtual ride without power is noted and not offered again."""
    state = merge_state(store, base_id)
    if not _power_todo(state):
        return "nothing to add"
    moving = TRAINER_POWER in (state.get("streams") or [])
    if base is None:
        base = intervals.activity(base_id)
    if "latlng" not in (base.get("stream_types") or []):
        return "not now: a reprocess took the route out; the next run writes it again"
    kind = _power_type(base, state)
    if kind == TRAINER_POWER and moving:
        if apply:
            _save_state(store, base_id, {**state, "power2_own": True})
        return "kept: the Garmin ride has a Power2 of its own; trainer power stays in TrainerPower"
    data = _stream_data(intervals, base_id, TRAINER_POWER) if moving else None
    if data is None:
        data, why = _copy_power(base_id, base, state, intervals, store)
        if data is None:
            if apply:
                _save_state(store, base_id, {**state, "no_trainer_power": why})
            return f"none: {why}"
    if not apply:
        return "planned"
    body = [_power_stream(kind, data)]
    if moving:
        body.append({"type": TRAINER_POWER, "custom": True, "data": [None] * len(data)})   # emptied = removed
    elif kind == TRAINER_POWER:
        ensure_trainer_power(intervals)
    intervals.put_streams(base_id, body)
    new = {**state, "streams": [t for t in state.get("streams") or [] if t != TRAINER_POWER] + [kind],
           ("trainer_power_moved" if moving else "trainer_power_added"): time.time()}
    if kind == TRAINER_POWER:
        new["power2_own"] = True
    _save_state(store, base_id, new)
    log.info("Virtual merge: trainer power of %s %s %s on %s", state["partner"],
             "moved from TrainerPower into" if moving else "added as", "Power2" if kind == POWER2 else kind, base_id)
    return "moved" if moving else "added"


# ---------------------------------------------------------------------------
# The scheduled runs
# ---------------------------------------------------------------------------

def deleted_partner(store: Any, intervals_id: str) -> bool:
    """A virtual ride the bridge merged and then deleted: not to be looked for or uploaded again."""
    if not _ID.fullmatch(str(intervals_id or "")):
        return False
    base_id = merged_into(store, intervals_id)
    return bool(base_id and (merge_state(store, base_id) or {}).get("partner_deleted"))


# what Intervals shows as the device of a ride from a training platform
PLATFORMS = ("zwift", "mywhoosh", "rouvy", "trainerroad", "fulgaz", "kinomap", "bkool", "indievelo", "biketerra",
             "rgt", "systm")


def platform_device(name: Any) -> bool:
    """Recorded by a training platform: "ZWIFT", "MYWHOOSH 3570", "Rouvy" ..."""
    return any(word.startswith(PLATFORMS) for word in re.findall(r"[a-z0-9]+", str(name or "").lower()))


def virtual_rides(listed: list[dict]) -> int:
    """Rides from Zwift, MyWhoosh, Rouvy ... (a virtual ride, or one from a known platform): whether the
    feature is worth asking about in the setup. An outdoor ride from another brand's bike computer
    (Wahoo, Hammerhead ...) is not one, nor a Garmin ride whose device name lacks "Garmin"."""
    return sum(1 for x in listed if virtual_ride(x)
               and (x.get("type") == "VirtualRide" or platform_device(x.get("device_name"))))


def due(item: dict, listed: list[dict], store: Any) -> bool:
    """Whether a listed activity needs the merge (or the merge again) – from the list alone, so the
    many activities without a virtual partner cost no request."""
    iid = str(item.get("id") or "")
    if not _ID.fullmatch(iid):
        return False
    state = merge_state(store, iid)
    if state and state.get("forgotten"):
        return False
    if state and state.get("partner"):
        return "latlng" not in (item.get("stream_types") or [])       # rebuilt by a reprocess: again
    partner, _ = find_partner(item, listed)
    if partner is None:
        return False
    pid = str(partner["id"])
    if store.get_meta(SKIP_KEY + iid) == pid:
        return False                                                   # did not fit last time
    owner = merged_into(store, pid)
    return not owner or owner == iid or owner not in {str(x.get("id")) for x in listed}


def merge_pass(settings: Any, intervals: Any, store: Any, oldest: Any, newest: Any, *, apply: bool,
               metrics: dict, delete_merged: bool = False, power_merged: bool = False, garmin: Any = None,
               garmin_days: int | None = GARMIN_DAYS, garmin_again: bool = False) -> None:
    """The scheduled part (BRIDGE_VIRTUAL_MERGE=true): every Garmin ride in the window with a
    virtual ride alongside, and every merged one whose streams a reprocess rebuilt – then, with
    BRIDGE_VIRTUAL_MERGE_GARMIN and a `garmin` source, the merged values on Garmin Connect: of rides
    merged in an earlier run, then of those merged now, once Intervals has recalculated them (not by
    hand, `garmin_again`: a long range would wait for each). Problems are logged and counted; they
    never fail the run they are part of."""
    if not getattr(settings, "virtual_merge", False):
        return
    delete = bool(getattr(settings, "virtual_merge_delete", False))
    power = bool(getattr(settings, "virtual_merge_trainer_power", False))
    name = bool(getattr(settings, "virtual_merge_name", False))
    laps = bool(getattr(settings, "virtual_merge_laps", False))

    def count(key: str, n: int = 1) -> None:
        if n:
            metrics[key] = metrics.get(key, 0) + n
    written: set[str] = set()              # merged in this run: Intervals recalculates them after the write
    try:
        if delete and apply:
            count("vmerge_deleted", retry_deletes(intervals, store))
        listed = intervals.activities(oldest, newest, fields=LIST_FIELDS)
    except Exception as exc:
        if rate_limited(exc) is not None:
            raise
        log.warning("Virtual merge: activities not listed (%s); next run", type(exc).__name__)
        count("vmerge_failed")
        return
    for item in listed:
        if not isinstance(item, dict):
            continue
        iid = str(item.get("id") or "")
        known = merge_state(store, iid) if _ID.fullmatch(iid) else None
        earlier = (delete_merged and _undeleted(known)) or (power_merged and power and _power_todo(known))
        if not earlier and not due(item, listed, store):
            continue
        try:
            out = merge_activity(iid, intervals, store, apply=apply, listed=listed, trainer_power=power,
                                 delete_partner=delete, delete_merged=delete_merged, name=name, laps=laps,
                                 power_merged=power_merged)
        except Exception as exc:
            if rate_limited(exc) is not None:
                raise
            log.warning("Virtual merge into %s failed (%s); next run", iid, type(exc).__name__)
            count("vmerge_failed")
            continue
        outcome = out["outcome"]
        count(f"vmerge_{outcome}")
        if outcome in ("merged", "reapplied"):
            written.add(iid)
        if outcome in ("unaligned", "short_overlap", "no_partner") and out.get("partner"):
            store.set_meta(SKIP_KEY + iid, str(out["partner"]))
            why = (out.get("reason") or ("no signal lines them up" if outcome == "unaligned"
                                         else f"the virtual ride covers {out.get('coverage', 0):.0%} of it"))
            log.info("Virtual merge: %s and %s not merged – %s (`merge-virtual %s` tries it by hand)",
                     iid, out["partner"], why, iid)
        elif outcome == "planned":
            log.info("DRY-RUN would merge %s into %s: offset %+d s by %s, %.0f %% covered", out["partner"], iid,
                     out["offset"], out["method"], out["coverage"] * 100)
        elif outcome == "already_merged" and out.get("delete") == "planned":
            log.info("DRY-RUN would delete %s: its route went into %s earlier", out["partner"], iid)
        power_added = str(out.get("trainer_power") or "")
        if power_added in ("added", "moved", "planned"):
            count("vmerge_trainer_power_" + power_added)
        elif power_added.startswith(("none", "kept")):
            count("vmerge_trainer_power_" + power_added.split(":")[0])
        deleted = str(out.get("delete") or "")
        if deleted == "deleted":
            count("vmerge_deleted")
        elif deleted == "planned" and outcome == "already_merged":
            count("vmerge_delete_planned")
        elif deleted.startswith("kept"):
            count("vmerge_delete_kept")
    if garmin is not None and getattr(settings, "virtual_merge_garmin", False):
        from .vmerge_garmin import correct_merged, correct_pass
        earlier = [x for x in listed if not (isinstance(x, dict) and str(x.get("id")) in written)]
        correct_pass(intervals, garmin, store, earlier, apply=apply, metrics=metrics, days=garmin_days,
                     again=garmin_again)
        if written and not garmin_again:
            correct_merged(intervals, garmin, store,
                           [x for x in listed if isinstance(x, dict) and str(x.get("id")) in written],
                           metrics=metrics, days=garmin_days)
