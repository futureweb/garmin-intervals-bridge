"""Virtual-ride merge: the route of the virtual ride into the Garmin recording – unambiguous or not at all."""
import math
import random
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import requests
from garmin_fit_sdk import Encoder, Profile

from garmin_intervals_bridge import vmerge
from garmin_intervals_bridge.fit import FIT_EPOCH
from garmin_intervals_bridge.store import Store
from garmin_intervals_bridge.vmerge import (
    POWER2,
    TRAINER_POWER,
    Track,
    build_streams,
    find_offset,
    find_partner,
    forget,
    merge_activity,
    merge_state,
    retry_deletes,
)

MESG = Profile["mesg_num"]
R0 = 1_780_000_000            # the virtual ride's start, real time
WARMUP = 100                  # the Garmin recording starts this much later


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def http_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(str(status), response=response)


def truth(n=3000, seed=1):
    """What happened on the trainer, second by second: wandering like a real ride, never periodic."""
    rng = random.Random(seed)

    def walk(mean, keep, step, low, high):
        x, out = mean, []
        for _ in range(n):
            x = mean + keep * (x - mean) + rng.gauss(0, step)
            out.append(min(high, max(low, x)))
        return out
    return walk(200, 0.9, 40, 0, 600), walk(85, 0.95, 3, 40, 120), walk(140, 0.995, 1, 90, 190), \
        walk(9, 0.99, 0.2, 3, 15)


class Ride:
    """A Garmin recording (clock `clock` seconds behind) and a virtual ride of the same session."""

    def __init__(self, clock=0, base_seconds=2400, partner_seconds=2600, partner_watts=True, seed=1):
        power, cadence, hr, speed = truth(seed=seed)
        rng = random.Random(seed + 1)
        self.clock = clock
        b0 = R0 + WARMUP - clock                     # what the Garmin clock says
        self.base = {"id": "i100", "type": "VirtualRide", "device_name": "Garmin Edge 1040",
                     "source": "GARMIN_CONNECT", "external_id": "555", "start_date": iso(b0),
                     "elapsed_time": base_seconds, "moving_time": base_seconds,
                     "stream_types": ["time", "watts", "cadence", "heartrate", "distance", "velocity_smooth"]}
        self.base_streams = [{"type": "time", "data": list(range(base_seconds))},
                             {"type": "watts", "data": [round(power[WARMUP + i]) for i in range(base_seconds)]},
                             {"type": "cadence", "data": [round(cadence[WARMUP + i]) for i in range(base_seconds)]},
                             {"type": "heartrate", "data": [round(hr[WARMUP + i]) for i in range(base_seconds)]}]
        dist, d = [], 0.0
        for i in range(partner_seconds):
            d += speed[i]
            dist.append(round(d, 1))
        self.partner = {"id": "i200", "type": "VirtualRide", "device_name": "ZWIFT", "source": "GARMIN_CONNECT",
                        "external_id": "x_zwift-activity-1.fit", "start_date": iso(R0),
                        "elapsed_time": partner_seconds, "moving_time": partner_seconds,
                        "stream_types": ["time", "watts", "cadence", "heartrate", "distance", "velocity_smooth",
                                         "altitude", "latlng"]}
        self.partner_streams = [
            {"type": "time", "data": list(range(partner_seconds))},
            {"type": "cadence", "data": [round(cadence[i] + rng.uniform(-2, 2)) for i in range(partner_seconds)]},
            {"type": "heartrate", "data": [round(hr[i]) for i in range(partner_seconds)]},
            {"type": "distance", "data": dist},
            {"type": "velocity_smooth", "data": [round(speed[i], 3) for i in range(partner_seconds)]},
            {"type": "altitude", "data": [round(10 + 5 * math.sin(i / 200), 1) for i in range(partner_seconds)]},
            {"type": "latlng", "data": [-11.64 + i * 1e-5 for i in range(partner_seconds)],
             "data2": [166.95 + i * 1e-5 for i in range(partner_seconds)]}]
        if partner_watts:
            self.partner_streams.append({"type": "watts", "data": [round(power[i] * 1.03 + rng.uniform(-6, 6))
                                                                   for i in range(partner_seconds)]})


class Intervals:
    def __init__(self, ride):
        self.objs, self.stream_data = {}, {}
        self.add("i100", ride.base, ride.base_streams)
        self.add("i200", ride.partner, ride.partner_streams)
        self.puts, self.updates, self.deleted, self.items, self.created_items = [], [], [], [], []
        self.comments, self.delete_error, self.custom_put_error, self.reorders = {}, None, None, []
        self.hide_route = False                    # Intervals not yet listing the written route

    def add(self, iid, obj, streams):
        self.objs[iid] = {**obj, "id": iid, "stream_types": list(obj["stream_types"])}
        self.stream_data[iid] = list(streams)

    def activities(self, start, end, fields=None, limit=None):
        return [dict(o) for k, o in self.objs.items() if k not in self.deleted]

    def activity(self, iid):
        if iid in self.deleted or iid not in self.objs:
            raise http_error(404)
        obj = dict(self.objs[iid])
        if self.hide_route:
            obj["stream_types"] = [t for t in obj["stream_types"] if t != "latlng"]
        return obj

    def streams(self, iid, types=None):
        return [dict(s) for s in self.stream_data[iid] if types is None or s["type"] in types]

    def put_streams(self, iid, body):
        if any(b.get("custom") or b["type"] == POWER2 for b in body) and self.custom_put_error:
            raise self.custom_put_error                  # trainer power refused, the route not
        self.puts.append((iid, body))
        types, kept = self.objs[iid]["stream_types"], self.stream_data.setdefault(iid, [])
        gone = {b["type"] for b in body if all(v is None for v in b.get("data") or [])}   # emptied = removed
        types[:] = [t for t in types if t not in gone] + [b["type"] for b in body
                                                          if b["type"] not in types and b["type"] not in gone]
        kept[:] = [s for s in kept if s["type"] not in {b["type"] for b in body}] + [
            dict(b) for b in body if b["type"] not in gone]
        return {"updated": [b["type"] for b in body if b["type"] not in gone], "deleted": sorted(gone)}

    def reprocess(self, iid):
        """Intervals' "Reprocess file": the streams from the file again, the bridge's gone."""
        self.objs[iid]["stream_types"] = [t for t in self.objs[iid]["stream_types"]
                                          if t not in ("latlng", "altitude", TRAINER_POWER, POWER2)]

    def custom_items(self):
        return list(self.items)

    def create_custom_item(self, item):
        item = {**item, "id": 900 + len(self.items)}
        self.items.append(item)
        self.created_items.append(item)
        return item

    def reorder_custom_items(self, items):
        self.reorders.append(items)

    def activity_messages(self, iid):
        value = self.comments.get(iid, [])
        if isinstance(value, Exception):
            raise value
        return value

    def update_activity(self, iid, fields):
        self.updates.append((iid, fields))
        self.objs[iid].update(fields)
        return {"id": iid}

    def delete_activity(self, iid):
        if self.delete_error:
            raise self.delete_error
        self.deleted.append(iid)


def setup(tmp_path, **ride):
    r = Ride(**ride)
    return r, Intervals(r), Store(tmp_path)


def written(i, iid="i100"):
    """The last PUT of built-in streams into `iid`, by type."""
    body = [b for k, b in i.puts if k == iid and not any(s.get("custom") or s["type"] == POWER2 for s in b)][-1]
    return {s["type"]: s for s in body}


# --- lining up ------------------------------------------------------------------------------

@pytest.mark.parametrize("clock", [0, 4, -7, 95])
def test_the_offset_is_found_on_power_whatever_the_head_units_clock_says(clock):
    r = Ride(clock=clock)
    base = vmerge.track_from_streams(r.base_streams, datetime.fromisoformat(r.base["start_date"].replace("Z", "+00:00")))
    partner = vmerge.track_from_streams(r.partner_streams, datetime.fromtimestamp(R0, timezone.utc))
    found = find_offset(base, partner)
    assert found["offset"] == clock and found["method"] == "watts" and found["r"] > 0.9


def test_without_power_in_the_virtual_ride_cadence_lines_them_up():
    r = Ride(clock=4, partner_watts=False)          # MyWhoosh's direct upload lately
    base = vmerge.track_from_streams(r.base_streams, datetime.fromisoformat(r.base["start_date"].replace("Z", "+00:00")))
    partner = vmerge.track_from_streams(r.partner_streams, datetime.fromtimestamp(R0, timezone.utc))
    found = find_offset(base, partner)
    assert found["offset"] == 4 and found["method"] == "cadence"


@pytest.mark.parametrize("seed", [7, 8, 9, 10, 11])
def test_signals_that_do_not_match_give_no_offset(seed):
    r, other = Ride(), Ride(seed=seed)
    base = vmerge.track_from_streams(r.base_streams, datetime.fromtimestamp(R0, timezone.utc))
    partner = vmerge.track_from_streams(other.partner_streams, datetime.fromtimestamp(R0, timezone.utc))
    assert find_offset(base, partner)["offset"] is None
    for s in partner.series, base.series:              # heart rate alone: smooth, but not alike enough
        s.pop("watts", None)
        s.pop("cadence", None)
    assert find_offset(base, partner)["offset"] is None


def test_heart_rate_alone_lines_up_the_same_ride():
    r = Ride(clock=-7)
    base = vmerge.track_from_streams([s for s in r.base_streams if s["type"] in ("time", "heartrate")],
                                     datetime.fromisoformat(r.base["start_date"].replace("Z", "+00:00")))
    partner = vmerge.track_from_streams(r.partner_streams, datetime.fromtimestamp(R0, timezone.utc))
    found = find_offset(base, partner)
    assert found["offset"] == -7 and found["method"] == "heartrate"


def test_a_flat_signal_proves_nothing():
    flat = Track([R0 + i for i in range(600)], {"watts": [200] * 600, "cadence": [90] * 600}, "x")
    assert find_offset(flat, flat)["offset"] is None


# --- which two ------------------------------------------------------------------------------

def test_the_partner_is_the_one_non_garmin_ride_with_a_route_alongside():
    r = Ride()
    assert find_partner(r.base, [r.base, r.partner]) == (r.partner, "")
    outdoor = {**r.base, "stream_types": r.base["stream_types"] + ["latlng"]}
    assert "GPS track" in find_partner(outdoor, [r.partner])[1]
    watch = {**r.partner, "id": "i300", "device_name": "GARMIN FENIX6X"}
    assert find_partner(r.base, [watch])[0] is None                 # another Garmin recording: not a partner
    second = {**r.partner, "id": "i301"}
    partner, reason = find_partner(r.base, [r.partner, second])
    assert partner is None and "2 virtual rides" in reason
    strava = {**r.partner, "source": "STRAVA"}
    assert "Strava" in find_partner(r.base, [strava])[1]
    short = {**r.partner, "start_date": iso(R0 + WARMUP + 1000)}      # covers less than 80 %
    assert find_partner(r.base, [short])[0] is None
    run = {**r.base, "type": "Run"}
    assert "not a ride" in find_partner(run, [r.partner])[1]


# --- merging --------------------------------------------------------------------------------

def test_a_dry_run_plans_and_writes_nothing(tmp_path):
    r, i, st = setup(tmp_path, clock=4)
    plan = merge_activity("i100", i, st, apply=False)
    assert plan["outcome"] == "planned" and plan["partner"] == "i200" and plan["offset"] == 4
    assert plan["streams"] == ["distance", "velocity_smooth", "altitude", "latlng"]
    assert i.puts == [] and merge_state(st, "i100") is None
    st.close()


def test_the_route_goes_in_distance_from_zero_and_garmins_own_streams_stay(tmp_path):
    r, i, st = setup(tmp_path, clock=4)
    plan = merge_activity("i100", i, st, apply=True)
    assert plan["outcome"] == "merged" and plan["coverage"] == 1.0
    w = written(i)
    assert set(w) == {"distance", "velocity_smooth", "altitude", "latlng"}     # no power, heart rate, cadence
    dist = w["distance"]["data"]
    assert dist[0] == 0 and all(b >= a for a, b in zip(dist, dist[1:]))
    zwift = r.partner_streams[3]["data"]
    assert dist[-1] == pytest.approx(zwift[WARMUP + 2399] - zwift[WARMUP], abs=1)
    lat = w["latlng"]["data"]
    assert lat[0] == pytest.approx(r.partner_streams[6]["data"][WARMUP])
    assert len(lat) == len(w["latlng"]["data2"]) == 2400
    assert merge_state(st, "i100")["partner"] == "i200" and vmerge.merged_into(st, "i200") == "i100"
    assert vmerge.load_track(st, "i200") is not None                         # kept for a reprocess
    st.close()


def test_a_merged_activity_is_left_alone_and_a_partner_goes_into_one_activity_only(tmp_path):
    r, i, st = setup(tmp_path)
    merge_activity("i100", i, st, apply=True)
    assert merge_activity("i100", i, st, apply=True)["outcome"] == "already_merged"
    assert len(i.puts) == 1
    i.add("i101", Ride().base, r.base_streams)
    out = merge_activity("i101", i, st, apply=True)
    assert out["outcome"] == "no_partner" and "went into i100" in out["reason"]
    st.close()


def test_after_reprocess_the_route_goes_in_again_from_disk_even_with_the_virtual_ride_gone(tmp_path):
    r, i, st = setup(tmp_path, clock=-7)
    merge_activity("i100", i, st, apply=True)
    first = written(i)
    i.reprocess("i100")
    i.deleted.append("i200")
    out = merge_activity("i100", i, st, apply=True)
    assert out["outcome"] == "reapplied" and len(i.puts) == 2
    assert written(i)["distance"]["data"] == first["distance"]["data"]
    st.close()


def test_forgotten_merges_stay_undone_unless_the_partner_is_named(tmp_path):
    r, i, st = setup(tmp_path)
    merge_activity("i100", i, st, apply=True)
    forget(st, "i100")
    i.reprocess("i100")
    assert merge_activity("i100", i, st, apply=True)["outcome"] == "forgotten"
    assert merge_activity("i100", i, st, apply=True, partner_id="i200")["outcome"] == "merged"
    st.close()


def test_a_given_offset_and_partner_need_no_search(tmp_path):
    r, i, st = setup(tmp_path, clock=4, partner_watts=False)
    i.objs["i200"]["start_date"] = iso(R0 + WARMUP + 2000)               # overlaps a little only
    out = merge_activity("i100", i, st, apply=False, partner_id="i200", offset=4)
    assert out["method"] == "given" and out["outcome"] == "short_overlap"
    out = merge_activity("i100", i, st, apply=False, partner_id="i100")
    assert out["outcome"] == "no_partner" and "no GPS track" in out["reason"]
    st.close()


def test_unaligned_recordings_are_not_merged(tmp_path):
    r, i, st = setup(tmp_path)
    other = Ride(seed=9)
    i.stream_data["i200"] = other.partner_streams                       # another ride's signals
    out = merge_activity("i100", i, st, apply=True)
    assert out["outcome"] == "unaligned" and i.puts == []
    st.close()


def test_the_virtual_ride_is_read_from_its_garmin_original_when_the_bridge_keeps_it(tmp_path):
    r, i, st = setup(tmp_path, clock=4)
    enc = Encoder()
    enc.write_mesg({"mesg_num": MESG["FILE_ID"], "type": "activity", "manufacturer": "zwift", "product": 0,
                    "time_created": R0 - FIT_EPOCH})
    streams = {s["type"]: s for s in r.partner_streams}
    for k in range(2600):
        enc.write_mesg({"mesg_num": MESG["RECORD"], "timestamp": R0 - FIT_EPOCH + k,
                        "position_lat": round(streams["latlng"]["data"][k] / vmerge.SEMICIRCLES),
                        "position_long": round(streams["latlng"]["data2"][k] / vmerge.SEMICIRCLES),
                        "distance": streams["distance"]["data"][k], "speed": streams["velocity_smooth"]["data"][k],
                        "altitude": streams["altitude"]["data"][k], "power": streams["watts"]["data"][k],
                        "cadence": streams["cadence"]["data"][k], "heart_rate": streams["heartrate"]["data"][k]})
    st.atomic_save(st.fit_path("777"), enc.close())
    st.record_enrichment("777", "i200", "sha", [], [])
    i.stream_data["i200"] = []                                           # Intervals would give nothing
    plan = merge_activity("i100", i, st, apply=False)
    assert plan["outcome"] == "planned" and plan["read_from"] == "garmin original" and plan["offset"] == 4
    assert st.garmin_id_for("i200") == "777"
    st.close()


def test_a_damaged_original_falls_back_to_intervals_streams(tmp_path):
    r, i, st = setup(tmp_path)
    st.atomic_save(st.fit_path("777"), b"not a fit file at all")
    st.record_enrichment("777", "i200", "sha", [], [])
    plan = merge_activity("i100", i, st, apply=False)
    assert plan["outcome"] == "planned" and plan["read_from"] == "intervals"
    st.close()


def test_a_partner_merged_into_an_activity_that_is_gone_can_go_into_its_successor(tmp_path):
    r, i, st = setup(tmp_path)
    merge_activity("i100", i, st, apply=True)
    i.deleted.append("i100")                         # a swap uploaded the original as i101
    i.add("i101", Ride().base, r.base_streams)
    assert merge_activity("i101", i, st, apply=True)["outcome"] == "merged"
    assert vmerge.merged_into(st, "i200") == "i101"
    st.close()


# --- trainer power --------------------------------------------------------------------------

def test_trainer_power_goes_into_power2_with_a_put_of_its_own(tmp_path):
    r, i, st = setup(tmp_path)
    out = merge_activity("i100", i, st, apply=True, trainer_power=True)
    assert out["streams"][-1] == POWER2 and "trainer_power_field" not in out["result"]
    assert [s["type"] for s in i.puts[1][1]] == [POWER2] and "custom" not in i.puts[1][1][0]
    assert not i.created_items                                          # no custom stream field
    assert POWER2 in merge_state(st, "i100")["streams"] and not merge_state(st, "i100").get("power2_own")
    st.close()


def test_a_garmin_ride_with_a_power2_of_its_own_keeps_it(tmp_path):
    r = Ride()
    r.base["stream_types"].append(POWER2)                               # two power meters on the head unit
    r.base_streams.append({"type": POWER2, "data": [150] * 2400})
    i, st = Intervals(r), Store(tmp_path)
    out = merge_activity("i100", i, st, apply=True, trainer_power=True)
    assert out["streams"][-1] == TRAINER_POWER and out["result"]["trainer_power_field"] == "created"
    assert [s["type"] for s in i.puts[1][1]] == [TRAINER_POWER] and i.puts[1][1][0]["custom"] is True
    assert i.created_items[0]["type"] == "ACTIVITY_STREAM" and i.reorders
    assert not any(s["type"] == POWER2 for _, body in i.puts for s in body)
    assert merge_state(st, "i100")["power2_own"] is True and vmerge.power_todo(st) == []
    st.close()


def test_a_refused_trainer_power_keeps_the_route(tmp_path):
    r, i, st = setup(tmp_path)
    i.custom_put_error = http_error(422)
    out = merge_activity("i100", i, st, apply=True, trainer_power=True)
    assert out["outcome"] == "merged" and out["result"]["trainer_power"].startswith("failed")
    assert "latlng" in written(i)
    st.close()


# --- deleting the virtual ride ----------------------------------------------------------------

def test_the_virtual_ride_is_deleted_after_the_merge_and_its_workout_moves_over(tmp_path):
    r, i, st = setup(tmp_path)
    i.objs["i200"]["paired_event_id"] = 55
    out = merge_activity("i100", i, st, apply=True, delete_partner=True)
    assert out["delete"] == "deleted" and i.deleted == ["i200"]
    assert ("i100", {"paired_event_id": 55}) in i.updates
    assert merge_state(st, "i100")["partner_deleted"]
    st.close()


class OnlyAskedFields(Intervals):
    """Like Intervals' list: an activity comes back with the fields asked for, nothing else."""

    def activities(self, start, end, fields=None, limit=None):
        rows = super().activities(start, end, fields, limit)
        return [{k: v for k, v in row.items() if k in fields} for row in rows] if fields else rows


def test_the_workout_moves_over_when_the_virtual_ride_was_found_in_the_list(tmp_path):
    r = Ride()
    i, st = OnlyAskedFields(r), Store(tmp_path)
    i.objs["i200"]["paired_event_id"] = 55
    out = merge_activity("i100", i, st, apply=True, delete_partner=True)
    assert out["delete"] == "deleted" and i.deleted == ["i200"]
    assert ("i100", {"paired_event_id": 55}) in i.updates
    st.close()


def test_a_virtual_ride_with_comments_stays_and_is_not_offered_again(tmp_path):
    r, i, st = setup(tmp_path)
    i.comments["i200"] = [{"content": "nice"}]
    out = merge_activity("i100", i, st, apply=True, delete_partner=True)
    assert out["outcome"] == "merged" and out["delete"] == "kept: it has comments" and i.deleted == []
    assert merge_state(st, "i100")["partner_kept"] == "it has comments" and vmerge.undeleted(st) == []
    st.close()


def test_comments_that_cannot_be_read_keep_the_virtual_ride_this_time_only(tmp_path):
    r, i, st = setup(tmp_path)
    i.comments["i200"] = http_error(500)             # unreadable counts as comments ...
    out = merge_activity("i100", i, st, apply=True, delete_partner=True)
    assert out["delete"] == "kept: its comments could not be read" and i.deleted == []
    assert [b["partner"] for b in vmerge.undeleted(st)] == ["i200"]       # ... but may be deleted later
    st.close()


def test_a_delete_waits_for_the_route_and_a_failed_one_is_tried_again(tmp_path):
    r, i, st = setup(tmp_path)
    i.hide_route = True
    assert merge_activity("i100", i, st, apply=True, delete_partner=True)["delete"] == "delete_pending"
    assert retry_deletes(i, st) == 0 and i.deleted == []                # still not listed: waits
    i.hide_route, i.delete_error = False, http_error(500)
    assert retry_deletes(i, st) == 0 and i.deleted == []                # failed: kept for the next run
    i.delete_error = None
    assert retry_deletes(i, st) == 1 and i.deleted == ["i200"]
    assert retry_deletes(i, st) == 0                                    # done
    st.close()


def test_a_forgotten_merge_never_deletes_the_virtual_ride(tmp_path):
    r, i, st = setup(tmp_path)
    i.hide_route = True
    merge_activity("i100", i, st, apply=True, delete_partner=True)
    forget(st, "i100")
    i.hide_route = False
    assert retry_deletes(i, st) == 0 and i.deleted == []
    st.close()


# --- deleting switched on after the merge: only when asked for --------------------------------

def test_a_box_ticked_later_deletes_nothing_by_itself(tmp_path):
    r = Ride()
    i, st, m = Counting(r), Store(tmp_path), {}
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m)            # merged, deleting off
    assert m == {"vmerge_merged": 1}
    m = {}
    vmerge.merge_pass(on(virtual_merge_delete=True), i, st, None, None, apply=True, metrics=m)
    assert m == {} and i.deleted == []                                           # ticked later: stays
    assert vmerge.undeleted(st) == [{"base": "i100", "partner": "i200", "device": "ZWIFT",
                                     "at": merge_state(st, "i100")["at"]}]
    st.close()


def test_asked_for_the_virtual_ride_of_an_earlier_merge_is_deleted_with_the_same_checks(tmp_path):
    r, i, st = setup(tmp_path)
    i.objs["i200"]["paired_event_id"] = 55
    merge_activity("i100", i, st, apply=True)
    out = merge_activity("i100", i, st, apply=False, delete_merged=True)
    assert out["outcome"] == "already_merged" and out["delete"] == "planned" and i.deleted == []
    assert merge_activity("i100", i, st, apply=True)["outcome"] == "already_merged" and i.deleted == []
    out = merge_activity("i100", i, st, apply=True, delete_merged=True)
    assert out["delete"] == "deleted" and i.deleted == ["i200"]
    assert ("i100", {"paired_event_id": 55}) in i.updates
    assert merge_state(st, "i100")["partner_deleted"] and vmerge.undeleted(st) == []
    assert "delete" not in merge_activity("i100", i, st, apply=True, delete_merged=True)    # done
    st.close()


def test_a_virtual_ride_deleted_by_hand_is_not_offered_again(tmp_path):
    r, i, st = setup(tmp_path)
    merge_activity("i100", i, st, apply=True)
    i.deleted.append("i200")                                             # gone in Intervals meanwhile
    assert vmerge.delete_merged_partner("i100", i, st, apply=True) == "gone already"
    assert vmerge.undeleted(st) == [] and not vmerge.deleted_partner(st, "i200")
    st.close()


def test_a_range_by_hand_plans_and_deletes_the_virtual_rides_of_earlier_merges(tmp_path):
    r = Ride()
    i, st = Counting(r), Store(tmp_path)
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics={})
    m: dict = {}
    vmerge.merge_pass(on(virtual_merge_delete=True), i, st, None, None, apply=False, metrics=m, delete_merged=True)
    assert m == {"vmerge_already_merged": 1, "vmerge_delete_planned": 1} and i.deleted == []
    m = {}
    vmerge.merge_pass(on(virtual_merge_delete=True), i, st, None, None, apply=True, metrics=m, delete_merged=True)
    assert m == {"vmerge_already_merged": 1, "vmerge_deleted": 1} and i.deleted == ["i200"]
    st.close()


def test_build_streams_holds_the_route_before_and_after_the_virtual_ride():
    track = Track([R0 + 10 + k for k in range(20)],
                  {"distance": [float(k * 5) for k in range(20)], "velocity": [5.0] * 20,
                   "altitude": [100.0 + k for k in range(20)], "lat": [1.0 + k for k in range(20)],
                   "lng": [2.0] * 20, "watts": [200] * 20}, "x")
    builtin, custom, stats = build_streams(list(range(40)), R0, track, 0, trainer_power=True)
    s = {b["type"]: b["data"] for b in builtin}
    assert s["distance"][:11] == [0.0] * 11 and s["distance"][29] == 95.0 and s["distance"][39] == 95.0
    assert s["velocity_smooth"][5] == 0.0 and s["velocity_smooth"][15] == 5.0 and s["velocity_smooth"][39] == 0.0
    assert s["latlng"][0] == 1.0 and s["latlng"][39] == 20.0
    assert custom[0]["data"][5] is None and custom[0]["data"][15] == 200
    assert stats["covered"] == 25                     # 10..29 plus 5 s of grace after the end


# --- the scheduled runs -----------------------------------------------------------------------

def on(**extra):
    from zoneinfo import ZoneInfo
    return SimpleNamespace(**{"virtual_merge": True, "virtual_merge_trainer_power": False,
                              "virtual_merge_delete": False, "timezone": ZoneInfo("Europe/Vienna"),
                              "activity_days": 3, "wellness_days": 3, "swap": False, **extra})


class Counting(Intervals):
    """Counts what a pass costs."""

    def __init__(self, ride):
        super().__init__(ride)
        self.lists, self.gets, self.stream_reads = [], 0, 0

    def activities(self, start, end, fields=None, limit=None):
        self.lists.append(fields)
        return super().activities(start, end, fields, limit)

    def activity(self, iid):
        self.gets += 1
        return super().activity(iid)

    def streams(self, iid, types=None):
        self.stream_reads += 1
        return super().streams(iid, types)


def test_the_merge_pass_merges_once_and_again_only_after_a_reprocess(tmp_path):
    r = Ride(clock=4)
    i, st, m = Counting(r), Store(tmp_path), {}
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m)
    assert m == {"vmerge_merged": 1} and i.lists == [vmerge.LIST_FIELDS]
    i.gets, m = 0, {}
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m)
    assert m == {} and i.gets == 0                       # merged: nothing asked about it
    i.reprocess("i100")
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m)
    assert m == {"vmerge_reapplied": 1}
    st.close()


def test_without_the_setting_the_pass_asks_nothing(tmp_path):
    r = Ride()
    i, st, m = Counting(r), Store(tmp_path), {}
    vmerge.merge_pass(SimpleNamespace(), i, st, None, None, apply=True, metrics=m)
    assert m == {} and i.lists == [] and i.gets == 0
    st.close()


def test_a_pair_that_does_not_line_up_is_not_tried_on_every_run(tmp_path):
    r = Ride()
    i, st, m = Counting(r), Store(tmp_path), {}
    i.stream_data["i200"] = Ride(seed=9).partner_streams
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m)
    assert m == {"vmerge_unaligned": 1} and st.get_meta(vmerge.SKIP_KEY + "i100") == "i200"
    i.gets, i.stream_reads, m = 0, 0, {}
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m)
    assert m == {} and i.gets == 0 and i.stream_reads == 0
    out = merge_activity("i100", i, st, apply=False, partner_id="i200", offset=0)   # by hand: still possible
    assert out["outcome"] == "planned"
    st.close()


def test_a_problem_in_the_pass_never_fails_the_run_but_a_429_pauses_it(tmp_path):
    r = Ride()
    i, st, m = Counting(r), Store(tmp_path), {}
    i.stream_data["i100"] = None                         # reading it breaks
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m)
    assert m == {"vmerge_failed": 1}
    i.stream_data["i100"] = r.base_streams

    def busy(*a, **k):
        raise http_error(429)
    i.streams = busy
    with pytest.raises(requests.HTTPError):
        vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m)
    st.close()


def test_the_pass_deletes_when_asked_and_retries_what_waited(tmp_path):
    r = Ride()
    i, st, m = Counting(r), Store(tmp_path), {}
    i.hide_route = True
    vmerge.merge_pass(on(virtual_merge_delete=True), i, st, None, None, apply=True, metrics=m)
    assert m == {"vmerge_merged": 1} and i.deleted == []
    i.hide_route, m = False, {}
    vmerge.merge_pass(on(virtual_merge_delete=True), i, st, None, None, apply=True, metrics=m)
    assert m == {"vmerge_deleted": 1} and i.deleted == ["i200"]
    st.close()


def test_the_watch_merges_when_the_virtual_ride_arrives_and_stays_quiet_otherwise(tmp_path):
    from datetime import date

    from garmin_intervals_bridge.sync import watch_once
    r = Ride()
    i, st = Counting(r), Store(tmp_path)
    st.mark_intervals_seen("i100", "555", "GARMIN_CONNECT")            # the Garmin ride came earlier
    m = watch_once(on(), None, i, st, apply=True, today=date(2026, 5, 28))
    assert m["new"] == 1 and m["ignored"] == 1 and m["vmerge_merged"] == 1
    lists = len(i.lists)
    m = watch_once(on(), None, i, st, apply=True, today=date(2026, 5, 28))
    assert m["new"] == 0 and "vmerge_merged" not in m and len(i.lists) == lists + 1   # the poll only
    st.close()


def test_upload_mode_does_not_upload_a_merged_and_deleted_virtual_ride_again(tmp_path):
    from test_fit import build_fit

    from garmin_intervals_bridge.sync import _sync_one_activity
    r = Ride()
    i, st = Intervals(r), Store(tmp_path)
    merge_activity("i100", i, st, apply=True, delete_partner=True)
    st.atomic_save(st.fit_path("777"), build_fit())
    st.record_activity("777", "remote_exists", "sha", "i200")           # Zwift's Garmin copy, matched to i200
    i.upload_fit = lambda *a, **k: pytest.fail("uploaded again")
    metrics = {"downloaded": 0, "pending": 0, "remote_exists": 0, "would_upload": 0, "uploaded": 0}
    _sync_one_activity({"activityId": 777, "startTimeGMT": "2026-05-28 20:00:00"}, "777", None, i, st, [],
                       metrics, apply=True, allow_upload=True)
    assert metrics["uploaded"] == 0 and st.activity_status("777") == "remote_exists"
    st.close()


def test_enrich_mode_leaves_a_merged_and_deleted_virtual_ride_alone(tmp_path):
    from datetime import date

    from test_sync_enrich import GarminFake, IntervalsFake, settings

    from garmin_intervals_bridge.sync import sync_enrich
    st = Store(tmp_path)
    st.record_enrichment("42", "i42", "sha", [], [])                    # Garmin activity 42 is the virtual ride
    st.set_meta(vmerge.PARTNER_KEY + "i42", "i100")
    vmerge._save_state(st, "i100", {"partner": "i42", "partner_deleted": 1})
    m = sync_enrich(settings(tmp_path), GarminFake(), IntervalsFake(), st, apply=True, today=date(2026, 10, 8))
    assert m["merged_away"] == 1 and m["enriched"] == 0 and m["unmatched"] == 0
    st.close()


def test_the_three_settings_are_off_unless_set(monkeypatch):
    from garmin_intervals_bridge import config
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    s = config.Settings.from_env()
    assert (s.virtual_merge, s.virtual_merge_trainer_power, s.virtual_merge_delete) == (False, False, False)
    for name in ("BRIDGE_VIRTUAL_MERGE", "BRIDGE_VIRTUAL_MERGE_TRAINER_POWER", "BRIDGE_VIRTUAL_MERGE_DELETE"):
        monkeypatch.setenv(name, "true")
    s = config.Settings.from_env()
    assert (s.virtual_merge, s.virtual_merge_trainer_power, s.virtual_merge_delete) == (True, True, True)
    monkeypatch.setenv("BRIDGE_VIRTUAL_MERGE", "maybe")
    with pytest.raises(ValueError, match="BRIDGE_VIRTUAL_MERGE"):
        config.Settings.from_env()
    assert config.OPTIONS["virtual_merge_delete"] == "BRIDGE_VIRTUAL_MERGE_DELETE"     # Home Assistant's form


# --- the command ------------------------------------------------------------------------------

def test_the_command_plans_merges_forgets_and_does_ranges_without_garmin(tmp_path, monkeypatch, capsys):
    import json

    from garmin_intervals_bridge import cli
    i = Intervals(Ride(clock=4))
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GARMIN_TOKEN_DIR", str(tmp_path / "tokens"))
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    monkeypatch.setenv("BRIDGE_TIMEZONE", "Europe/Vienna")
    monkeypatch.setattr(cli, "IntervalsClient", lambda *a, **k: i)
    monkeypatch.setattr(cli, "GarminSource", lambda *a, **k: pytest.fail("no Garmin for a merge"))
    assert cli.main(["merge-virtual", "https://intervals.icu/activities/i100"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["outcome"] == "planned" and out["offset"] == 4 and i.puts == []
    assert cli.main(["merge-virtual", "i100", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "merged" and len(i.puts) == 1
    assert cli.main(["merge-virtual", "i100", "--forget"]) == 0
    assert json.loads(capsys.readouterr().out)["forgotten"]["partner"] == "i200"
    i.reprocess("i100")
    assert cli.main(["merge-virtual", "--from", "2026-05-27", "--to", "2026-05-29", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == {}                  # forgotten: left alone
    assert cli.main(["merge-virtual", "i200"]) == 1                             # the virtual ride is not the base
    assert "not recorded on a Garmin device" in json.loads(capsys.readouterr().out)["reason"]
    assert cli.main(["merge-virtual"]) == 1 and cli.main(["merge-virtual", "i100", "--from", "2026-05-27"]) == 1
    assert cli.main(["merge-virtual", "--from", "2026-05-27", "--forget"]) == 1


def test_the_command_deletes_the_virtual_ride_of_an_earlier_merge_only_with_delete(tmp_path, monkeypatch, capsys):
    import json

    from garmin_intervals_bridge import cli
    i = Intervals(Ride(clock=4))
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GARMIN_TOKEN_DIR", str(tmp_path / "tokens"))
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    monkeypatch.setenv("BRIDGE_TIMEZONE", "Europe/Vienna")
    monkeypatch.setattr(cli, "IntervalsClient", lambda *a, **k: i)
    assert cli.main(["merge-virtual", "i100", "--apply"]) == 0
    capsys.readouterr()
    monkeypatch.setenv("BRIDGE_VIRTUAL_MERGE_DELETE", "true")                  # the box, ticked later
    assert cli.main(["merge-virtual", "i100", "--apply"]) == 0
    assert "delete" not in json.loads(capsys.readouterr().out) and i.deleted == []
    assert cli.main(["merge-virtual", "i100", "--delete"]) == 0
    assert json.loads(capsys.readouterr().out)["delete"] == "planned" and i.deleted == []
    assert cli.main(["merge-virtual", "i100", "--delete", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["delete"] == "deleted" and i.deleted == ["i200"]


def test_setup_counts_only_rides_from_a_training_platform():
    route = ["time", "watts", "latlng"]
    rides = [
        {"id": "i1", "type": "VirtualRide", "device_name": "ZWIFT", "stream_types": route},
        {"id": "i2", "type": "Ride", "device_name": "MYWHOOSH 3570", "stream_types": route},       # file not marked virtual
        {"id": "i3", "type": "VirtualRide", "device_name": "Rouvy", "stream_types": route},
        {"id": "i4", "type": "Ride", "device_name": "Wahoo ELEMNT BOLT", "stream_types": route},   # outdoors
        {"id": "i5", "type": "Ride", "device_name": "Hammerhead Karoo", "stream_types": route},
        {"id": "i6", "type": "Ride", "device_name": "Edge 840", "stream_types": route},            # a Garmin, named so
        {"id": "i7", "type": "VirtualRide", "device_name": "Garmin Edge 1040", "stream_types": route},
        {"id": "i8", "type": "VirtualRide", "device_name": "ZWIFT", "stream_types": ["time", "watts"]},  # no route
        {"id": "i9", "type": "Run", "device_name": "ZWIFT", "stream_types": route},
    ]
    assert vmerge.virtual_rides(rides) == 3
    assert vmerge.platform_device("MYWHOOSH 3570") and vmerge.platform_device("TrainerRoad")
    assert not vmerge.platform_device("Wahoo ELEMNT ROAM") and not vmerge.platform_device(None)


def test_setup_does_not_ask_about_the_merge_for_outdoor_rides_of_another_brand():
    from garmin_intervals_bridge import wizard

    class Outdoors:
        def activities(self, *a, **k):
            return [{"id": f"i{n}", "type": "Ride", "device_name": "Wahoo ELEMNT BOLT",
                     "stream_types": ["time", "latlng"]} for n in range(22)]

    assert wizard._virtual_rides(Outdoors()) == 0
