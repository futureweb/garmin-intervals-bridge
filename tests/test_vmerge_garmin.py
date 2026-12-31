"""0.14.0b1: the merged ride's values on Garmin Connect too (BRIDGE_VIRTUAL_MERGE_GARMIN, Andreas 15.12.2026).

Garmin Connect as tested live on 15.12.2026 (Edge 1040 + MyWhoosh): a partial summary is taken, the whole one
is refused (its pedal balance "is not valid"), a negative minimum elevation is refused, a new distance
recalculates the average speed, and an edited activity is no longer "original".
"""
import copy
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import requests
from test_sync import GarminFake
from test_vmerge import R0, WARMUP, Intervals, Ride, http_error, on, setup
from test_webui import call, csrf, env, page, signed_in  # noqa: F401  (fixtures)

from garmin_intervals_bridge import cli, config, sources, sync, vmerge, vmerge_garmin
from garmin_intervals_bridge.garmin import GarminBlocked, GarminSource
from garmin_intervals_bridge.vmerge import merge_activity, merge_state
from garmin_intervals_bridge.vmerge_garmin import GARMIN_KEY, NOTICE_KEY, correct, record, undo


@pytest.fixture(autouse=True)
def pauses(monkeypatch):
    """The waits for Intervals after a merge, noted instead of slept."""
    slept = []
    monkeypatch.setattr(vmerge_garmin.time, "sleep", slept.append)
    return slept


GID = "555"                              # the Garmin activity behind i100 (its external_id)
START = datetime.fromtimestamp(R0 + WARMUP - 4, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.0")   # Ride(clock=4)
MERGED = {"max_speed": 16.901, "total_elevation_gain": 209.0, "total_elevation_loss": 202.6,
          "max_altitude": 8.6, "min_altitude": -16.2}


class Refused(Exception):
    """What garminconnect raises for Garmin's 400 (the body – which field – is not passed on)."""


class Garmin:
    """Garmin Connect's activity as the signed-in source sees it, with Garmin's rules for an edit."""

    def __init__(self, *, original=True, polyline=False, manual=False, name="Indoor Cycling", refuse=(),
                 rounds=()):
        self.rounds = set(rounds)            # values Garmin keeps rounded to whole units
        self.act = {"activityId": int(GID), "activityName": name,
                    "summaryDTO": {"startTimeGMT": START, "distance": 33095.51, "duration": 2400.4,
                                   "elapsedDuration": 2400.4, "movingDuration": 2400.0,
                                   "averageSpeed": 13.79, "maxSpeed": 15.2, "calories": 382.0,
                                   "trainingEffect": 2.1, "leftBalance": 53.77},
                    "metadataDTO": {"isOriginal": original, "hasPolyline": polyline, "manualActivity": manual}}
        self.puts, self.reads, self.refuse, self.error = [], 0, set(refuse), None
        self.break_at = None                 # the n-th write breaks off (the connection, say)

    def writable(self):
        return self

    def activity(self, gid):
        assert str(gid) == GID
        self.reads += 1
        return copy.deepcopy(self.act)

    def update_activity(self, gid, fields):
        if self.error:
            raise self.error
        if self.break_at is not None and len(self.puts) + 1 == self.break_at:
            self.break_at = None
            raise ConnectionError("Connection aborted")
        self.puts.append(copy.deepcopy(fields))
        summary = fields.get("summaryDTO") or {}
        bad = [k for k, v in summary.items() if k in self.refuse or k == "leftBalance"
               or (k == "minElevation" and v < 0)]
        if bad or ("activityName" in fields and "activityName" in self.refuse):
            raise Refused("API Error 400")
        s = self.act["summaryDTO"]
        s.update({k: float(round(v)) if k in self.rounds else v for k, v in summary.items()})
        if "distance" in summary:
            s["averageSpeed"] = s["distance"] / s["duration"]
        if "activityName" in fields:
            self.act["activityName"] = fields["activityName"]
        self.act["metadataDTO"]["isOriginal"] = False


def merged(tmp_path, *, recalculated=True, name=None):
    """i100 merged with its virtual ride, and – as Intervals does after the write – recalculated."""
    r, i, st = setup(tmp_path, clock=4)
    if name:
        i.objs["i200"]["name"] = name
    assert merge_activity("i100", i, st, apply=True, name=bool(name))["outcome"] == "merged"
    if recalculated:
        i.objs["i100"].update(icu_distance=merge_state(st, "i100")["distance"], **MERGED)
    return r, i, st


# --- one activity -------------------------------------------------------------------------------

def test_a_merged_ride_is_corrected_on_garmin_connect_in_one_write(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin()
    out = correct("i100", i, g, st, apply=True)
    assert out["outcome"] == "corrected" and out["refused"] == []
    assert len(g.puts) == 1 and set(g.puts[0]) == {"summaryDTO"}
    sent = g.puts[0]["summaryDTO"]
    assert set(sent) == {"distance", "maxSpeed", "elevationGain", "elevationLoss", "maxElevation"}
    assert sent["distance"] == merge_state(st, "i100")["distance"] and sent["maxSpeed"] == 16.901
    s = g.act["summaryDTO"]
    assert s["trainingEffect"] == 2.1 and s["calories"] == 382.0 and s["leftBalance"] == 53.77   # the device's
    rec = record(st, "i100")
    assert rec["status"] == "done" and rec["garmin_id"] == GID
    assert rec["before"]["distance"] == 33095.51 and rec["before"]["elevationGain"] is None
    assert g.reads == 2                                       # before, and once more to check


def test_a_negative_minimum_elevation_is_left_out(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin()
    correct("i100", i, g, st, apply=True)
    assert "minElevation" not in g.puts[0]["summaryDTO"]
    i2 = Intervals(Ride(clock=4))
    assert vmerge_garmin.corrections({**i2.objs["i100"], "icu_distance": 20000.0, "min_altitude": 112.0,
                                      "max_altitude": 130.0}, Garmin().act)[0]["minElevation"] == (None, 112.0)


def test_a_dry_run_writes_nothing_and_keeps_no_record(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin()
    out = correct("i100", i, g, st, apply=False)
    assert out["outcome"] == "planned" and out["changes"]["distance"][0] == 33095.51
    assert g.puts == [] and record(st, "i100") is None


@pytest.mark.parametrize("garmin, why", [(Garmin(original=False), "edited on Garmin Connect"),
                                         (Garmin(polyline=True), "GPS track"),
                                         (Garmin(manual=True), "manual activity")])
def test_an_edited_outdoor_or_manual_activity_is_left_alone(tmp_path, garmin, why):
    _, i, st = merged(tmp_path)
    out = correct("i100", i, garmin, st, apply=True)
    assert out["outcome"] == "kept" and why in out["reason"]
    assert garmin.puts == [] and record(st, "i100")["status"] == "kept"
    assert correct("i100", i, garmin, st, apply=True)["outcome"] == "done"     # and stays so


def test_not_before_intervals_has_recalculated_the_merged_ride(tmp_path):
    _, i, st = merged(tmp_path, recalculated=False)
    g = Garmin()
    out = correct("i100", i, g, st, apply=True)
    assert out["outcome"] == "not_now" and g.reads == 0 and record(st, "i100") is None


def test_not_without_the_route_on_it(tmp_path):
    _, i, st = merged(tmp_path)
    i.reprocess("i100")
    assert correct("i100", i, Garmin(), st, apply=True)["outcome"] == "not_now"


def test_only_a_ride_the_bridge_merged(tmp_path):
    _, i, st = setup(tmp_path)
    assert correct("i100", i, Garmin(), st, apply=True)["outcome"] == "not_merged"
    vmerge.forget(st, "i100")
    assert correct("i100", i, Garmin(), st, apply=True)["outcome"] == "not_merged"


def test_a_distance_that_is_no_ride_is_not_written(tmp_path):
    _, i, st = merged(tmp_path)
    i.objs["i100"]["icu_distance"] = 400.0
    vmerge._save_state(st, "i100", {**merge_state(st, "i100"), "distance": 400.0})
    g = Garmin()
    out = correct("i100", i, g, st, apply=True)
    assert out["outcome"] == "kept" and "is not a ride" in out["reason"] and g.puts == []


def test_nothing_is_written_when_garmin_is_right_already(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin()
    s = g.act["summaryDTO"]
    s.update(distance=i.objs["i100"]["icu_distance"] + 30, maxSpeed=16.95, elevationGain=207.0, elevationLoss=203.0,
             maxElevation=8.6)
    assert correct("i100", i, g, st, apply=True)["outcome"] == "nothing" and g.puts == []
    assert record(st, "i100")["status"] == "nothing"


def test_the_name_follows_intervals_so_garmins_edit_renames_nothing_there(tmp_path):
    _, i, st = merged(tmp_path, name="Nachtradfahrt")
    assert i.objs["i100"]["name"] == "Nachtradfahrt"
    g = Garmin(name="Zwift – Comeback Endurance 45")
    correct("i100", i, g, st, apply=True)
    assert g.puts[0]["activityName"] == "Nachtradfahrt" and g.act["activityName"] == "Nachtradfahrt"
    assert record(st, "i100")["before"]["activityName"] == "Zwift – Comeback Endurance 45"


def test_the_same_name_is_not_sent(tmp_path):
    _, i, st = merged(tmp_path)
    i.objs["i100"]["name"] = "Indoor Cycling"
    g = Garmin(name="Indoor Cycling")
    correct("i100", i, g, st, apply=True)
    assert "activityName" not in g.puts[0]


def test_a_value_garmin_refuses_is_left_out_and_the_rest_written(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin(refuse={"maxElevation"})
    out = correct("i100", i, g, st, apply=True)
    assert out["outcome"] == "corrected" and out["refused"] == ["maxElevation"]
    assert len(g.puts) == 1 + 5                               # all at once, refused; then each on its own
    assert g.act["summaryDTO"]["distance"] == i.objs["i100"]["icu_distance"]
    assert record(st, "i100")["status"] == "partial"


def test_without_a_sign_in_nothing_is_written(tmp_path):
    _, i, st = merged(tmp_path)
    personal = SimpleNamespace(activity=lambda gid: pytest.fail("the Personal API is not asked"))
    assert correct("i100", i, personal, st, apply=True)["outcome"] == "no_sign_in"
    hybrid_down = SimpleNamespace(writable=lambda: None)
    assert correct("i100", i, hybrid_down, st, apply=True)["outcome"] == "not_now"
    assert record(st, "i100") is None


def test_a_write_that_broke_off_is_finished_next_run_with_garmins_own_values_kept(tmp_path, may):
    _, i, st = merged(tmp_path)
    g = Garmin(refuse={"maxElevation"})
    g.break_at = 3                     # all at once refused; distance on its own taken; then the line drops
    m = {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    rec = record(st, "i100")
    assert m == {"vmerge_garmin_failed": 1} and rec["status"] == "failed" and rec["before"]["distance"] == 33095.51
    assert g.act["metadataDTO"]["isOriginal"] is False                   # Garmin's mark: from the bridge's write
    m = {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    rec = record(st, "i100")
    assert m == {"vmerge_garmin_corrected": 1} and rec["status"] == "partial" and rec["refused"] == ["maxElevation"]
    assert rec["before"]["distance"] == 33095.51 and rec["after"]["distance"] == i.objs["i100"]["icu_distance"]
    assert undo("i100", g, st, apply=True)["outcome"] == "undone"
    assert g.act["summaryDTO"]["distance"] == 33095.51


def test_garmin_blocking_in_the_middle_of_a_write_keeps_what_is_needed_for_the_next_run(tmp_path, may):
    _, i, st = merged(tmp_path)
    g = Garmin()
    g.error = GarminBlocked("Garmin API blocked request: TooManyRequests")
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)
    assert record(st, "i100")["status"] == "writing" and record(st, "i100")["before"]["distance"] == 33095.51
    g.error = None
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)
    assert record(st, "i100")["status"] == "done"


def test_an_elevation_of_ours_never_lands_below_a_minimum_garmin_keeps(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin()
    g.act["summaryDTO"].update(minElevation=600.0, maxElevation=605.0)        # a barometer's, on a watch
    correct("i100", i, g, st, apply=True)
    sent = g.puts[0]["summaryDTO"]
    assert "maxElevation" not in sent and "minElevation" not in sent and "elevationGain" in sent


@pytest.mark.parametrize("field, value", [("startTimeGMT", "2026-05-28T21:00:00.0"), ("elapsedDuration", 5400.0)])
def test_a_garmin_activity_that_is_not_the_same_ride_is_left_alone(tmp_path, field, value):
    _, i, st = merged(tmp_path)
    g = Garmin()
    g.act["summaryDTO"][field] = value
    out = correct("i100", i, g, st, apply=True)
    assert out["outcome"] == "kept" and "Garmin activity behind it" in out["reason"] and g.puts == []


def test_a_start_cut_to_the_minute_by_a_hand_edit_is_still_the_same_ride(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin()
    g.act["summaryDTO"]["startTimeGMT"] = START[:17] + "00.0"
    assert vmerge_garmin.garmin_problem(g.act, i.objs["i100"]) is None


def test_a_value_garmin_keeps_rounded_can_still_be_undone(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin(rounds={"elevationLoss"})
    out = correct("i100", i, g, st, apply=True)
    rec = record(st, "i100")
    assert out["refused"] == ["elevationLoss"] and rec["status"] == "partial"
    assert rec["before"]["elevationLoss"] is None and rec["after"]["elevationLoss"] == 203.0
    assert rec["before"]["distance"] == 33095.51
    assert undo("i100", g, st, apply=True)["outcome"] == "undone"
    assert g.act["summaryDTO"]["distance"] == 33095.51


def test_a_resumed_write_still_gives_garmin_the_name_intervals_lost_meanwhile(tmp_path, may):
    _, i, st = merged(tmp_path, name="Nachtradfahrt")
    g = Garmin(name="Indoor Cycling", refuse={"maxElevation"})
    g.break_at = 3                       # all at once refused, distance taken, then the line drops
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)
    i.objs["i100"]["name"] = "Indoor Cycling"          # Garmin passed the edit on; Intervals took Garmin's name
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)
    assert g.act["activityName"] == "Nachtradfahrt"
    assert record(st, "i100")["before"]["activityName"] == "Indoor Cycling"


def test_a_resumed_write_leaves_a_value_edited_by_hand_in_between(tmp_path, may):
    _, i, st = merged(tmp_path)
    g = Garmin()
    g.error = ConnectionError("Connection aborted")    # the write never reached Garmin ...
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)
    assert record(st, "i100")["status"] == "failed"
    g.error = None
    g.act["summaryDTO"]["distance"] = 17000.0          # ... and someone corrected it by hand meanwhile
    g.act["metadataDTO"]["isOriginal"] = False
    m = {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    assert m == {"vmerge_garmin_kept": 1} and g.puts == []
    rec = record(st, "i100")
    assert rec["status"] == "kept" and rec["before"]["distance"] == 33095.51   # kept with Garmin's values before


def test_by_hand_a_ride_with_nothing_to_correct_is_looked_at_again(tmp_path):
    _, i, st = merged(tmp_path, recalculated=False)
    vmerge._save_state(st, "i100", {k: v for k, v in merge_state(st, "i100").items() if k != "distance"})  # pre-0.14
    i.objs["i100"]["icu_distance"] = 33090.0          # read before Intervals recalculated: Garmin's own
    g = Garmin()
    assert correct("i100", i, g, st, apply=True)["outcome"] == "nothing"
    i.objs["i100"].update(icu_distance=21000.0, **MERGED)
    assert correct("i100", i, g, st, apply=True)["outcome"] == "done"
    assert correct("i100", i, g, st, apply=True, again=True)["outcome"] == "corrected"


def test_a_reprocess_keeps_the_merged_distance_for_the_check(tmp_path):
    _, i, st = merged(tmp_path)
    vmerge._save_state(st, "i100", {k: v for k, v in merge_state(st, "i100").items() if k != "distance"})
    i.reprocess("i100")
    assert merge_activity("i100", i, st, apply=True)["outcome"] == "reapplied"
    assert merge_state(st, "i100")["distance"] > 0


# --- undo ---------------------------------------------------------------------------------------

def test_undo_puts_garmins_values_back_where_it_had_some(tmp_path):
    _, i, st = merged(tmp_path, name="Nachtradfahrt")
    g = Garmin()
    correct("i100", i, g, st, apply=True)
    plan = undo("i100", g, st, apply=False)
    assert plan["outcome"] == "planned" and set(plan["back"]) == {"distance", "maxSpeed", "activityName"}
    assert plan["stays"]["elevationGain"] == "Garmin had no value before"
    assert undo("i100", g, st, apply=True)["outcome"] == "undone"
    s = g.act["summaryDTO"]
    assert s["distance"] == 33095.51 and s["maxSpeed"] == 15.2 and g.act["activityName"] == "Indoor Cycling"
    assert record(st, "i100")["status"] == "undone"
    assert undo("i100", g, st, apply=True)["outcome"] == "nothing to undo"
    assert correct("i100", i, g, st, apply=True)["outcome"] == "done"                # not corrected again


def test_undo_leaves_a_value_changed_since(tmp_path):
    _, i, st = merged(tmp_path)
    g = Garmin()
    correct("i100", i, g, st, apply=True)
    g.act["summaryDTO"]["distance"] = 12345.0                    # edited by hand afterwards
    plan = undo("i100", g, st, apply=False)
    assert plan["stays"]["distance"] == "changed since" and "distance" not in plan["back"]


# --- the scheduled runs -------------------------------------------------------------------------

@pytest.fixture
def may(monkeypatch):
    """'Now' the day after the test ride (28.05.2026), and the merged values once Intervals recalculated."""
    monkeypatch.setattr(vmerge_garmin, "_now", lambda: datetime(2026, 5, 29, 12, tzinfo=timezone.utc))


class Recalculating(Intervals):
    """Intervals recalculates a merged ride only after the run that wrote it (as far as the bridge can tell)."""

    def recalc(self, st):
        self.objs["i100"].update(icu_distance=merge_state(st, "i100")["distance"], **MERGED)


def test_the_run_corrects_garmin_once_intervals_has_recalculated(tmp_path, may, pauses, caplog):
    st = setup(tmp_path, clock=4)[2]
    i = Recalculating(Ride(clock=4))
    g = Garmin()
    m = {}
    caplog.set_level("INFO")
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    assert m == {"vmerge_merged": 1, "vmerge_garmin_not_now": 1} and g.reads == 0      # not within the minute
    assert pauses == [5, 10, 15, 30] and "the next full run tries again" in caplog.text
    for _ in range(2):
        m = {}
        caplog.clear()
        vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
        assert m == {"vmerge_garmin_not_now": 1} and g.reads == 0         # Intervals still on the old values
        assert ("not corrected yet" in caplog.text) is (_ == 0)           # each reason said once
    assert len(pauses) == 4                                               # only the run that merged waits
    i.recalc(st)
    m = {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    assert m == {"vmerge_garmin_corrected": 1} and len(g.puts) == 1
    m, reads = {}, g.reads
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    assert m == {} and g.reads == reads                       # done: no Garmin request any more


class Slowly(Intervals):
    """Intervals recalculates the merged ride only at the n-th look after the merge, the elevation one later."""

    def __init__(self, ride, st, at):
        super().__init__(ride)
        self.st, self.at, self.looks = st, at, 0

    def activity(self, iid):
        state = merge_state(self.st, "i100") if iid == "i100" and self.puts else None
        if state:
            self.looks += 1
            new = {"icu_distance": state["distance"], **MERGED}
            if self.looks >= self.at:
                self.objs["i100"].update({k: v for k, v in new.items() if "e" not in k[:1] and "elevation" not in k})
            if self.looks > self.at:
                self.objs["i100"].update(new)
        return super().activity(iid)


@pytest.mark.parametrize("at, slept", [(0, [5]), (1, [5, 10]), (2, [5, 10, 15]), (3, [5, 10, 15, 30])])
def test_the_run_that_merged_waits_for_intervals_and_corrects(tmp_path, may, pauses, at, slept):
    st = setup(tmp_path, clock=4)[2]
    i, g, m = Slowly(Ride(clock=4), st, at), Garmin(), {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    assert m == {"vmerge_merged": 1, "vmerge_garmin_corrected": 1} and len(g.puts) == 1
    assert g.puts[0]["summaryDTO"]["elevationGain"] == 209.0 and pauses == slept     # complete, and seen twice
    m = {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    assert m == {} and len(g.puts) == 1 and pauses == slept


class VirtualFirst(Slowly):
    """Upload mode: only the virtual ride is in Intervals; the Garmin ride exists once it was uploaded."""

    def __init__(self, ride, st):
        super().__init__(ride, st, 1)
        self.waiting = {**self.objs.pop("i100"), "source": "UPLOAD", "external_id": f"{GID}_ACTIVITY.fit",
                        "name": "Indoor Cycling"}
        self.objs["i200"]["name"] = "MyWhoosh - Tempo"

    def nearby_activities(self, day):
        return self.activities(None, None)

    def upload_fit(self, gid, path):
        self.objs["i100"] = self.waiting
        return {"created": True, "items": [{"id": "i100"}]}


class SignedIn(GarminFake):
    def __init__(self, connect):
        super().__init__()
        self.connect = connect
        self.acts = [{"activityId": int(GID), "startTimeGMT": START[:19], "elapsedDuration": 2400.4,
                      "activityName": "Indoor Cycling", "activityType": {"typeKey": "indoor_cycling"}}]

    def writable(self):
        return self.connect


def test_one_sync_in_upload_mode_uploads_merges_deletes_and_corrects(tmp_path, may):
    """Forum #331 (Michael.0000): the virtual ride first, then the Edge, then one `sync` from his own timer."""
    st, g = setup(tmp_path, clock=4)[2], Garmin()
    for key in ("distance", "averageSpeed", "maxSpeed"):
        g.act["summaryDTO"][key] = None                    # no speed on the trainer: Garmin has no distance
    i = VirtualFirst(Ride(clock=4), st)
    settings = on(virtual_merge_garmin=True, virtual_merge_delete=True, virtual_merge_name=True, data_dir=tmp_path,
                  timezone=ZoneInfo("Europe/Berlin"))
    m = sync.sync_activities(settings, SignedIn(g), i, st, apply=True, allow_upload=True, activity_days=2,
                             today=date(2026, 5, 29), catch_up=True)
    assert (m["uploaded"], m["vmerge_merged"], m["vmerge_deleted"], m["vmerge_garmin_corrected"]) == (1, 1, 1, 1)
    s = g.act["summaryDTO"]
    assert s["distance"] == merge_state(st, "i100")["distance"] and s["elevationGain"] == 209.0
    assert g.act["activityName"] == "MyWhoosh - Tempo" and i.deleted == ["i200"]


def test_the_wait_is_only_for_a_ride_it_can_correct(tmp_path, monkeypatch, pauses):
    monkeypatch.setattr(vmerge_garmin, "_now", lambda: datetime(2026, 6, 20, tzinfo=timezone.utc))      # too old
    i, st = Recalculating(Ride(clock=4)), setup(tmp_path / "a", clock=4)[2]
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=Garmin())
    monkeypatch.setattr(vmerge_garmin, "_now", lambda: datetime(2026, 5, 29, 12, tzinfo=timezone.utc))
    i, st, m = Recalculating(Ride(clock=4)), setup(tmp_path / "b", clock=4)[2], {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m,
                      garmin=SimpleNamespace())                                                     # key alone
    assert m == {"vmerge_merged": 1, "vmerge_garmin_no_sign_in": 1}
    i, st = Recalculating(Ride(clock=4)), setup(tmp_path / "c", clock=4)[2]
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=Garmin(),
                      garmin_days=None, garmin_again=True)                       # merge-virtual --from … --garmin
    vmerge.merge_pass(on(), Recalculating(Ride(clock=4)), setup(tmp_path / "d", clock=4)[2], None, None, apply=True,
                      metrics={}, garmin=Garmin())                                                  # switched off
    assert pauses == []


def test_a_look_that_fails_does_not_end_the_wait_but_a_break_does(tmp_path, may, pauses):
    st = setup(tmp_path, clock=4)[2]
    i, g, m = Slowly(Ride(clock=4), st, 0), Garmin(), {}
    real, fail = i.activity, [http_error(502)]

    def activity(iid):
        if st.get_meta("vmerge:i100") and fail:
            raise fail.pop()
        return real(iid)
    i.activity = activity
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    assert m == {"vmerge_merged": 1, "vmerge_garmin_corrected": 1} and pauses == [5, 10]
    st = setup(tmp_path / "b", clock=4)[2]
    i = Slowly(Ride(clock=4), st, 0)
    real = i.activity
    fail.append(http_error(429))
    i.activity = activity
    with pytest.raises(requests.HTTPError):                # Intervals asked for a break: the whole run pauses
        vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)


def test_the_run_writes_nothing_on_garmin_unless_switched_on(tmp_path, may):
    _, i, st = merged(tmp_path)
    g = Garmin()
    m = {}
    vmerge.merge_pass(on(), i, st, None, None, apply=True, metrics=m, garmin=g)
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m)    # no source
    assert g.reads == 0 and g.puts == [] and record(st, "i100") is None


def test_the_run_leaves_rides_older_than_two_weeks(tmp_path, monkeypatch):
    monkeypatch.setattr(vmerge_garmin, "_now", lambda: datetime(2026, 6, 20, tzinfo=timezone.utc))
    _, i, st = merged(tmp_path)
    g = Garmin()
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)
    assert g.reads == 0
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g,
                      garmin_days=None)                       # merge-virtual --from … --garmin
    assert len(g.puts) == 1


def test_a_failed_write_is_tried_in_three_runs_then_left(tmp_path, may):
    _, i, st = merged(tmp_path)
    g = Garmin()
    g.error = RuntimeError("something odd")
    for _ in range(5):
        vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)
    assert record(st, "i100")["attempts"] == 3 and g.reads == 3


def test_a_write_blocked_again_and_again_counts_as_a_try(tmp_path, may):
    _, i, st = merged(tmp_path)
    g = Garmin()
    g.error = GarminBlocked("Garmin API blocked request: TooManyRequests")
    for _ in range(5):
        vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=g)
    assert record(st, "i100")["attempts"] == 3 and g.reads == 3


def test_garmin_blocking_ends_the_correction_not_the_run(tmp_path, may):
    _, i, st = merged(tmp_path)
    g = Garmin()
    g.error = GarminBlocked("Garmin API blocked request: TooManyRequests")
    m = {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics=m, garmin=g)
    assert m == {"vmerge_garmin_failed": 1} and record(st, "i100")["status"] == "writing"     # again next run


def test_without_a_sign_in_the_log_says_so_once_and_intervals_is_not_asked(tmp_path, may, caplog):
    _, i, st = merged(tmp_path)
    personal = SimpleNamespace()
    i.activity = lambda iid: pytest.fail("no request for a correction that cannot be written")
    for _ in range(2):
        vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=True, metrics={}, garmin=personal)
    assert sum("needs a Garmin sign-in" in r.getMessage() for r in caplog.records) == 1
    assert st.get_meta(NOTICE_KEY) == "yes"


def test_a_dry_run_pass_logs_the_plan(tmp_path, may, caplog):
    import logging
    caplog.set_level(logging.INFO)
    _, i, st = merged(tmp_path)
    g = Garmin()
    m = {}
    vmerge.merge_pass(on(virtual_merge_garmin=True), i, st, None, None, apply=False, metrics=m, garmin=g)
    assert m == {"vmerge_garmin_planned": 1} and g.puts == []
    assert any("DRY-RUN would correct Garmin activity 555" in r.getMessage() for r in caplog.records)
    assert st.get_meta(GARMIN_KEY + "i100") is None


# --- the sources --------------------------------------------------------------------------------

def test_the_signed_in_source_writes_through_the_library(tmp_path):
    calls = []
    src = GarminSource(tmp_path, delay=0)
    src.client = SimpleNamespace(update_activity=lambda gid, fields: calls.append((gid, fields)) or {})
    assert src.writable() is src
    src.update_activity(555, {"summaryDTO": {"distance": 1.0}})
    assert calls == [("555", {"summaryDTO": {"distance": 1.0}})] and src.requests == 1
    with pytest.raises(ValueError):
        src.update_activity("../555", {"activityName": "x"})


def test_hybrid_writes_with_the_sign_in_only_while_it_is_there(tmp_path):
    direct = SimpleNamespace(client=object(), requests=0)
    hybrid = object.__new__(sources.HybridGarminSource)
    hybrid.direct, hybrid._blocked_until, hybrid._direct_waiting, hybrid._prepared = direct, 0, False, True
    hybrid.store = None
    assert hybrid.writable() is direct
    hybrid._blocked_until = 4_000_000_000
    assert hybrid.writable() is None
    assert not hasattr(sources.PersonalGarminSource, "writable")         # the key only reads


# --- settings, command, page --------------------------------------------------------------------

def test_the_setting_is_off_unless_set(monkeypatch):
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    assert config.Settings.from_env().virtual_merge_garmin is False
    monkeypatch.setenv("BRIDGE_VIRTUAL_MERGE_GARMIN", "true")
    assert config.Settings.from_env().virtual_merge_garmin is True
    assert config.OPTIONS["virtual_merge_garmin"] == "BRIDGE_VIRTUAL_MERGE_GARMIN"         # Home Assistant's form


def _command(tmp_path, monkeypatch, i, g):
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GARMIN_TOKEN_DIR", str(tmp_path / "tokens"))
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    monkeypatch.setenv("BRIDGE_TIMEZONE", "Europe/Vienna")
    monkeypatch.setattr(cli, "IntervalsClient", lambda *a, **k: i)
    monkeypatch.setattr(cli, "_source", lambda *a, **k: g)


def test_the_command_corrects_and_undoes_one_activity(tmp_path, monkeypatch, capsys):
    i = Intervals(Ride(clock=4))
    g = Garmin()
    _command(tmp_path, monkeypatch, i, g)
    assert cli.main(["merge-virtual", "i100", "--apply"]) == 0
    capsys.readouterr()
    from garmin_intervals_bridge.store import Store
    st = Store(tmp_path)
    i.objs["i100"].update(icu_distance=merge_state(st, "i100")["distance"], **MERGED)
    st.close()
    assert cli.main(["merge-virtual", "i100", "--garmin"]) == 0
    assert json.loads(capsys.readouterr().out)["garmin"]["outcome"] == "planned" and g.puts == []
    assert cli.main(["merge-virtual", "i100", "--garmin", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["garmin"]["outcome"] == "corrected" and len(g.puts) == 1
    assert cli.main(["merge-virtual", "i100", "--garmin-undo", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "undone"
    assert g.act["summaryDTO"]["distance"] == 33095.51


def test_the_command_says_when_garmin_could_not_be_corrected(tmp_path, monkeypatch, capsys):
    i = Intervals(Ride(clock=4))
    _command(tmp_path, monkeypatch, i, SimpleNamespace())        # the Personal API only
    assert cli.main(["merge-virtual", "i100", "--apply"]) == 0
    assert cli.main(["merge-virtual", "i100", "--garmin", "--apply"]) == 1
    capsys.readouterr()
    assert cli.main(["merge-virtual", "--from", "2026-05-27", "--to", "2026-05-29", "--garmin", "--apply"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["result"]["vmerge_garmin_no_sign_in"] == 1


def test_the_command_prints_the_merge_even_when_garmin_fails(tmp_path, monkeypatch, capsys):
    i = Intervals(Ride(clock=4))
    g = Garmin()
    g.error = RuntimeError("odd")
    _command(tmp_path, monkeypatch, i, g)
    assert cli.main(["merge-virtual", "i100", "--apply"]) == 0
    from garmin_intervals_bridge.store import Store
    st = Store(tmp_path)
    i.objs["i100"].update(icu_distance=merge_state(st, "i100")["distance"], **MERGED)
    st.close()
    capsys.readouterr()
    assert cli.main(["merge-virtual", "i100", "--garmin", "--apply"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["outcome"] == "already_merged" and out["garmin"] == {"outcome": "failed", "error": "RuntimeError"}


def test_the_command_without_garmin_never_signs_in(tmp_path, monkeypatch, capsys):
    i = Intervals(Ride(clock=4))
    _command(tmp_path, monkeypatch, i, None)
    monkeypatch.setattr(cli, "_source", lambda *a, **k: pytest.fail("no Garmin sign-in for a merge"))
    monkeypatch.setenv("BRIDGE_VIRTUAL_MERGE_GARMIN", "true")
    assert cli.main(["merge-virtual", "i100", "--apply"]) == 0


def test_the_settings_page_saves_the_box(page, env):  # noqa: F811  (fixtures from test_webui)
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert 'name="virtual_merge_garmin"' in text
    call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna", "virtual_merge": "1",
                                     "virtual_merge_garmin": "1"}, cookie=cookie)
    assert config.parse_env_file(env)["BRIDGE_VIRTUAL_MERGE_GARMIN"] == "true"
