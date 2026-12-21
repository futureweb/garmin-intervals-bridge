import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from garmin_intervals_bridge import gear
from garmin_intervals_bridge.store import Store

HAIBIKE = {"uuid": "u-hai", "displayName": "Haibike", "gearTypeName": "Bike", "dateBegin": "2017-12-31T00:00:00.0",
           "gearStatusName": "active"}
GRAIL = {"uuid": "u-grail", "displayName": "Grail CF SLX 8 Di2", "gearTypeName": "Bike",
         "dateBegin": "2023-06-02T00:00:00.0", "gearStatusName": "active"}
SHOES = {"uuid": "u-shoe", "displayName": '"Zoom Fly" Orange', "gearTypeName": "Shoes",
         "dateBegin": "2025-05-04T00:00:00.0", "gearStatusName": "active"}
OLD_SHOES = {"uuid": "u-old", "displayName": "Salewa Wildfire", "gearTypeName": "Shoes",
             "dateBegin": "2020-09-11T00:00:00.0", "dateEnd": "2024-06-06T00:00:00.0", "gearStatusName": "retired"}

INTERVALS_GEAR = [
    {"id": "b-hai", "name": "Haibike", "type": "Bike"},
    {"id": "b-grail", "name": "Canyon Grail CF SLX 8 Di2", "type": "Bike"},
    {"id": "c-frame", "name": "Grail CF SLX 8 Di2", "type": "Frame", "component": True},
    {"id": "s-zoom", "name": "Nike Zoom Fly - Rot", "type": "Shoes"},
]


class IntervalsFake:
    def __init__(self, activities, gear_list=None):
        self.remote = activities
        self.gear_list = gear_list if gear_list is not None else [dict(g) for g in INTERVALS_GEAR]
        self.assigned, self.recalculated, self.created, self.updated = [], [], [], []
        self.fail_for = set()

    def gear(self):
        return self.gear_list

    def activities(self, oldest, newest, fields=None, limit=None):
        return [a for a in self.remote if oldest.isoformat() <= a["start_date"][:10] <= newest.isoformat()]

    def set_activity_gear(self, activity_id, gear_id):
        if activity_id in self.fail_for:
            raise ConnectionError("down")
        self.assigned.append((activity_id, gear_id))
        for a in self.remote:
            if a["id"] == activity_id:
                a["gear"] = {"id": gear_id}

    def recalc_gear(self, gear_id):
        self.recalculated.append(gear_id)
        return {"distance": 4556000.0, "moving_time": 3600.0, "elapsed_time": 4000.0, "activities": 108}

    def update_gear(self, gear_id, fields):
        self.updated.append((gear_id, fields))

    def create_gear(self, payload):
        self.created.append(payload)
        made = {"id": f"g{len(self.created)}", **payload}
        self.gear_list.append(made)                                  # Intervals lists it from now on
        return made


def archive(store, gid, day, sport, gear_items, km=40):
    store.save_activity_json(gid, {"activityTypeDTO": {"typeKey": sport}, "startTimeGMT": f"{day} 08:00:00",
                                   "summaryDTO": {"startTimeLocal": f"{day}T10:00:00.0", "distance": km * 1000}})
    store.save_activity_extras(gid, {"gear": gear_items, "errors": {}})


def remote(iid, gid, day, gear_id=None, source="GARMIN_CONNECT", external=None):
    return {"id": iid, "start_date": f"{day}T08:00:00Z", "external_id": external if external is not None else gid,
            "source": source, "gear": {"id": gear_id} if gear_id else None, "type": "Ride", "distance": 40000}


class FakeSensors:
    def __init__(self, by_gid):
        self.by_gid = by_gid

    def get(self, gid):
        return frozenset(self.by_gid.get(gid, ()))

    def save(self):
        pass


def test_names_pair_without_components_and_with_an_explicit_map():
    assert gear.same_name("Grail CF SLX 8 Di2", "Canyon Grail CF SLX 8 Di2")
    assert gear.same_name("Blizzard Zero G 95", "Blizzard Zero G95")
    assert not gear.same_name('"Zoom Fly" Orange', "Nike Zoom Fly - Rot")
    ggear = {g["uuid"]: gear._garmin_gear(g) for g in (HAIBIKE, GRAIL, SHOES, OLD_SHOES)}
    pairs, why = gear.pair_gear(ggear, INTERVALS_GEAR)
    assert pairs == {"u-hai": "b-hai", "u-grail": "b-grail"}            # the frame component is no candidate
    assert why == {"u-shoe": "not in Intervals", "u-old": "not in Intervals"}
    pairs, _ = gear.pair_gear(ggear, INTERVALS_GEAR, ["Zoom Fly Orange=Nike Zoom Fly - Rot"])
    assert pairs["u-shoe"] == "s-zoom"
    with pytest.raises(ValueError):
        gear.pair_gear(ggear, INTERVALS_GEAR, ["Nonexistent=Haibike"])


ELITE = {"uuid": "u-elite", "displayName": "SC Elite V5", "gearTypeName": "Shoes", "dateBegin": "2026-03-01T00:00:00.0",
         "gearStatusName": "active"}
ELITE_GREEN = {"uuid": "u-green", "displayName": "SC Elite V5 Green", "gearTypeName": "Shoes",
               "dateBegin": "2026-11-20T00:00:00.0", "gearStatusName": "active"}
ELITE_INTERVALS = [{"id": "s-elite", "name": "SC Elite V5", "type": "Shoes"}]


def test_a_longer_name_is_new_gear_when_the_shorter_one_has_its_own_match():
    # forum #193: same brand and model, only Garmin's nickname differs - the new pair is not the old one
    ggear = {g["uuid"]: gear._garmin_gear(g) for g in (ELITE, ELITE_GREEN)}
    pairs, why = gear.pair_gear(ggear, ELITE_INTERVALS)
    assert pairs == {"u-elite": "s-elite"}
    assert why == {"u-green": "not in Intervals"}
    # a pair the looser match saved before is decided again; the old pair keeps its own
    pairs, why = gear.pair_gear(ggear, ELITE_INTERVALS, saved={"u-elite": "s-elite", "u-green": "s-elite"})
    assert pairs == {"u-elite": "s-elite"} and why == {"u-green": "not in Intervals"}
    # once both are in Intervals each finds its own, also where the short name used to be ambiguous
    both = ELITE_INTERVALS + [{"id": "s-green", "name": "SC Elite V5 Green", "type": "Shoes"}]
    assert gear.pair_gear(ggear, both) == ({"u-elite": "s-elite", "u-green": "s-green"}, {})
    # alone, the longer name still finds the shorter one (as "Grail" finds "Canyon Grail")
    assert gear.pair_gear({"u-green": ggear["u-green"]}, ELITE_INTERVALS) == ({"u-green": "s-elite"}, {})


def test_two_garmin_gear_never_share_one_intervals_gear_by_the_looser_match():
    ggear = {u: gear._garmin_gear({"uuid": u, "displayName": n, "gearTypeName": "Shoes"})
             for u, n in (("u-blue", "Pegasus 40 Blue"), ("u-red", "Pegasus 40 Red"))}
    pairs, why = gear.pair_gear(ggear, [{"id": "s-peg", "name": "Pegasus 40", "type": "Shoes"}])
    assert pairs == {}
    assert why == {"u-blue": "ambiguous: Pegasus 40 (also fits Garmin's Pegasus 40 Red)",
                   "u-red": "ambiguous: Pegasus 40 (also fits Garmin's Pegasus 40 Blue)"}


def test_new_shoes_with_a_longer_name_are_created_and_get_their_run(tmp_path):
    st = Store(tmp_path)
    archive(st, "301", "2026-11-15", "running", [ELITE], km=10)
    archive(st, "302", "2026-11-22", "running", [ELITE_GREEN], km=12)
    fake = IntervalsFake([remote("i301", "301", "2026-11-15", "s-elite"), remote("i302", "302", "2026-11-22")],
                         gear_list=[dict(g) for g in ELITE_INTERVALS])
    plan = gear.build_plan(st, fake, create=True)
    assert [c["payload"]["name"] for c in plan["create"]] == ["SC Elite V5 Green"]
    assert [(a["intervals_id"], a["target"]) for a in plan["assign"]] == [("i302", "new:u-green")]
    done = gear.apply_plan(plan, fake, recalc=False)
    assert fake.assigned == [("i302", "g1")] and done["created"] == ["SC Elite V5 Green"]

def scene(tmp_path):
    st = Store(tmp_path)
    archive(st, "101", "2023-05-01", "mountain_biking", [HAIBIKE])        # gap
    archive(st, "102", "2023-05-06", "mountain_biking", [HAIBIKE])        # Intervals: Grail, bought only in June
    archive(st, "103", "2024-07-01", "indoor_cycling", [GRAIL])           # Intervals: Haibike, no proof
    archive(st, "104", "2025-01-10", "backcountry_skiing", [])            # Intervals only
    archive(st, "105", "2025-06-01", "running", [SHOES])                  # gap, shoes paired by --map
    archive(st, "106", "2025-06-03", "mountain_biking", [HAIBIKE])        # a Strava copy in Intervals
    archive(st, "107", "2023-09-10", "mountain_biking", [GRAIL])          # same on both sides
    acts = [remote("i101", "101", "2023-05-01"), remote("i102", "102", "2023-05-06", "b-grail"),
            remote("i103", "103", "2024-07-01", "b-hai"), remote("i104", "104", "2025-01-10", "b-hai"),
            remote("i105", "x_105.fit", "2025-06-01", external="user_999999999.fit"),     # matched by start time
            remote("i106", "106", "2025-06-03", source="STRAVA"), remote("i107", "107", "2023-09-10", "b-grail")]
    return st, IntervalsFake(acts)


def test_default_fills_gaps_only_and_never_removes(tmp_path):
    st, iv = scene(tmp_path)
    plan = gear.build_plan(st, iv, explicit=["Zoom Fly Orange=Nike Zoom Fly - Rot"])
    assert sorted((r["intervals_id"], r["target"], r["reason"]) for r in plan["assign"]) == [
        ("i101", "b-hai", "gap"), ("i105", "s-zoom", "gap")]
    kept = {r["intervals_id"]: r for r in plan["kept"]}
    assert set(kept) == {"i102", "i103"}
    assert kept["i102"]["proof"] == "Canyon Grail CF SLX 8 Di2 not bought until 2023-06-02"   # shown, not acted on
    assert plan["intervals_only"] == {"Haibike": 1}
    assert plan["skipped"] == {"Strava activity (Intervals does not let it be changed)": 1}
    st.close()


def test_evidence_replaces_only_what_the_record_disproves_and_garmin_replaces_all(tmp_path):
    st, iv = scene(tmp_path)
    plan = gear.build_plan(st, iv, policy="evidence")
    replaced = {r["intervals_id"]: r["reason"] for r in plan["assign"] if r.get("replaces")}
    assert replaced == {"i102": "evidence: Canyon Grail CF SLX 8 Di2 not bought until 2023-06-02"}
    plan = gear.build_plan(st, iv, policy="garmin")
    assert {r["intervals_id"] for r in plan["assign"] if r.get("replaces")} == {"i102", "i103"}
    st.close()


def test_sensor_evidence_needs_the_bike_s_own_sensors_missing(tmp_path):
    st = Store(tmp_path)
    acts, sensors = [], {}
    di2, strap, pedals = ("1", "shimano", "28728", "2864"), ("hr", "garmin", "hrm", "7"), ("pw", "garmin", "rally", "5")
    for n in range(6):                                     # agreed rides teach the bikes' sensors
        archive(st, f"2{n}", f"2024-0{n + 1}-01", "gravel_cycling", [GRAIL])
        acts.append(remote(f"i2{n}", f"2{n}", f"2024-0{n + 1}-01", "b-grail"))
        sensors[f"2{n}"] = {di2, strap, pedals}
        archive(st, f"3{n}", f"2024-0{n + 1}-02", "mountain_biking", [HAIBIKE])
        acts.append(remote(f"i3{n}", f"3{n}", f"2024-0{n + 1}-02", "b-hai"))
        sensors[f"3{n}"] = {strap}
    archive(st, "40", "2024-08-01", "mountain_biking", [HAIBIKE])        # Intervals says Grail, no Di2 or pedals
    acts.append(remote("i40", "40", "2024-08-01", "b-grail"))
    sensors["40"] = {strap}
    archive(st, "41", "2024-08-02", "mountain_biking", [HAIBIKE])        # Intervals says Grail, and its Di2 is there
    acts.append(remote("i41", "41", "2024-08-02", "b-grail"))
    sensors["41"] = {strap, di2}
    plan = gear.build_plan(st, IntervalsFake(acts), policy="evidence", sensors=FakeSensors(sensors))
    assert [(r["intervals_id"], r["reason"]) for r in plan["assign"]] == [
        ("i40", "evidence: none of Canyon Grail CF SLX 8 Di2's own sensors in the recording")]
    assert [r["intervals_id"] for r in plan["kept"]] == ["i41"]
    assert set(map(tuple, plan["signatures"]["b-grail"])) == {di2, pedals}    # the chest strap is on every bike
    st.close()


def test_apply_creates_assigns_recalculates_and_remembers(tmp_path):
    st, iv = scene(tmp_path)
    iv.fail_for = {"i105"}
    plan = gear.build_plan(st, iv, create=True)
    assert [c["payload"] for c in plan["create"]] == [
        {"name": '"Zoom Fly" Orange', "type": "Shoes", "purchased": "2025-05-04"}]   # retired shoes left out
    done = gear.apply_plan(plan, iv)
    assert iv.assigned == [("i101", "b-hai")] and done["failed"] == 1 and done["written"] == 1
    assert iv.recalculated == ["b-hai"] and done["created"] == ['"Zoom Fly" Orange']
    assert iv.updated == [("b-hai", {"distance": 4556000.0, "activities": 108, "time": 3600.0})]
    assert done["totals_corrected"] == [{"gear": "Haibike", "km": [0, 4556], "activities": [None, 108]}]
    gear.save_config(st, plan, done["ids"])
    config = gear.load_config(st)
    assert config["policy"] == "intervals" and config["map"]["u-shoe"] == "g1"
    st.close()


def test_scheduled_runs_follow_the_saved_choices_for_the_last_week(tmp_path):
    st, iv = scene(tmp_path)
    settings = SimpleNamespace(timezone=ZoneInfo("Europe/Vienna"))
    now = datetime(2025, 6, 5, 12, tzinfo=ZoneInfo("Europe/Vienna"))
    assert gear.sync_recent(settings, st, iv, apply=True, now=now) == {}          # nothing until gear --apply
    st.set_meta(gear.CONFIG_KEY, json.dumps({"policy": "intervals", "map": {"u-shoe": "s-zoom"}, "signatures": {}}))
    out = gear.sync_recent(settings, st, iv, apply=True, now=now)
    assert out == {"checked": 2, "to_assign": 1, "written": 1, "failed": 0}
    assert iv.assigned == [("i105", "s-zoom")] and iv.recalculated == []          # Intervals counts it itself
    st.close()


def test_gear_command_plans_without_garmin_and_applies_on_request(tmp_path, monkeypatch, capsys):
    from garmin_intervals_bridge import cli
    st, iv = scene(tmp_path)
    st.close()
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GARMIN_TOKEN_DIR", str(tmp_path / "tokens"))
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    monkeypatch.setattr(cli, "IntervalsClient", lambda *a, **k: iv)
    monkeypatch.setattr(cli, "GarminSource", lambda *a, **k: pytest.fail("gear must not touch Garmin"))
    assert cli.main(["gear", "--map", "Zoom Fly Orange=Nike Zoom Fly - Rot"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["apply"] is False and sum(g["count"] for g in out["assign"]) == 2 and iv.assigned == []
    assert cli.main(["gear", "--prefer", "evidence", "--apply"]) == 0                # a dry run saves nothing
    assert json.loads(capsys.readouterr().out)["result"]["written"] == 2
    assert cli.main(["gear", "--map", "Zoom Fly Orange=Nike Zoom Fly - Rot", "--prefer", "evidence", "--apply"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["result"]["written"] == 1 and sorted(iv.assigned) == [("i101", "b-hai"), ("i102", "b-hai"),
                                                                       ("i105", "s-zoom")]
    st = Store(tmp_path)
    assert gear.load_config(st)["policy"] == "evidence"          # the scheduled runs keep to it
    st.close()


def test_recount_covers_the_bike_s_components_and_writes_only_what_drifted():
    gear_list = [{"id": "b-grail", "name": "Grail", "distance": 11021000.0, "activities": 209, "time": 3600.0,
                  "component_ids": ["c-chain", "c-tyre"]},
                 {"id": "c-chain", "name": "Chain", "component": True, "distance": 4556000.0, "activities": 108,
                  "time": 3600.0},
                 {"id": "c-tyre", "name": "Tyre", "component": True, "distance": 0.0, "activities": 0, "time": 0.0}]
    iv = IntervalsFake([], gear_list)
    assert gear.refresh_totals(iv, ["b-grail"], apply=False) == [
        {"gear": "Grail", "km": [11021, 4556], "activities": [209, 108]},
        {"gear": "Tyre", "km": [0, 4556], "activities": [0, 108]}]          # the chain was right already
    assert iv.recalculated == ["b-grail", "c-chain", "c-tyre"] and iv.updated == []
    gear.refresh_totals(iv, ["b-grail"])
    assert [u[0] for u in iv.updated] == ["b-grail", "c-tyre"]


def test_plan_points_at_activities_from_before_a_gear_was_bought(tmp_path):
    st, iv = scene(tmp_path)
    next(g for g in iv.gear_list if g["id"] == "b-grail")["purchased"] = "2023-06-02"
    for a in iv.remote:
        a["start_date_local"] = a["start_date"][:19]
    out = gear.report(gear.build_plan(st, iv))
    assert out["before_purchase"]["Canyon Grail CF SLX 8 Di2"] == 1           # i102, 2023-05-06
    st.close()


def test_gear_runs_next_to_a_running_bridge(tmp_path, monkeypatch, capsys):
    from garmin_intervals_bridge import cli
    from garmin_intervals_bridge.store import single_instance
    st, iv = scene(tmp_path)
    st.close()
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GARMIN_TOKEN_DIR", str(tmp_path / "tokens"))
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    monkeypatch.setattr(cli, "IntervalsClient", lambda *a, **k: iv)
    with single_instance(tmp_path, ("activities", "wellness")):                # what `run` holds
        assert cli.main(["gear"]) == 0
    assert json.loads(capsys.readouterr().out)["apply"] is False


def test_retired_garmin_gear_is_pointed_out_and_created_on_request(tmp_path):
    st, iv = scene(tmp_path)
    archive(st, "108", "2023-01-02", "hiking", [OLD_SHOES])
    iv.remote.append(remote("i108", "108", "2023-01-02"))
    out = gear.report(gear.build_plan(st, iv, create=True))
    assert out["retired_not_created"]["gear"] == ["Salewa Wildfire"] and "--include-retired" in \
        out["retired_not_created"]["hint"]
    plan = gear.build_plan(st, iv, create=True, include_retired=True)
    assert {"name": "Salewa Wildfire", "type": "Shoes", "purchased": "2020-09-11", "retired": "2024-06-06"} in \
        [c["payload"] for c in plan["create"]] and not plan["retired_not_created"]
    st.close()


def test_once_create_was_chosen_the_scheduled_runs_create_new_garmin_gear(tmp_path):
    st, iv = scene(tmp_path)
    settings = SimpleNamespace(timezone=ZoneInfo("Europe/Vienna"))
    now = datetime(2025, 6, 5, 12, tzinfo=ZoneInfo("Europe/Vienna"))
    st.set_meta(gear.CONFIG_KEY, json.dumps({"policy": "intervals", "map": {}, "signatures": {}, "create": True}))
    out = gear.sync_recent(settings, st, iv, apply=True, now=now)          # a new pair, first run with it
    assert out["created"] == ['"Zoom Fly" Orange'] and iv.assigned == [("i105", "g1")]
    assert gear.load_config(st)["map"] == {"u-shoe": "g1"}                  # remembered
    out = gear.sync_recent(settings, st, iv, apply=True, now=now)
    assert "created" not in out and len(iv.created) == 1                    # once
    st.close()


def test_create_is_remembered_until_no_create(tmp_path, monkeypatch, capsys):
    from garmin_intervals_bridge import cli
    st, iv = scene(tmp_path)
    st.close()
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GARMIN_TOKEN_DIR", str(tmp_path / "tokens"))
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    monkeypatch.setattr(cli, "IntervalsClient", lambda *a, **k: iv)

    def run(*args):
        assert cli.main(["gear", "--apply", *args]) == 0
        out = json.loads(capsys.readouterr().out)
        st = Store(tmp_path)
        config = gear.load_config(st)
        st.close()
        return out["scheduled_runs_create_new_gear"], config["create"]

    assert run() == (False, False)
    assert run("--create") == (True, True)
    assert run() == (True, True)                       # a later plain --apply does not switch it off
    assert run("--no-create") == (False, False)


# ---- right after an activity arrived (the one-minute watch) ----

class GearGarmin:
    """Garmin for the watch's gear check: the summary and the gear of one activity."""

    def __init__(self, day, gear_items):
        self.day, self.gear_items, self.calls = day, gear_items, []

    def activity(self, gid):
        self.calls.append(("activity", gid))
        return {"activityId": int(gid), "activityTypeDTO": {"typeKey": "indoor_cycling"},
                "startTimeGMT": f"{self.day} 08:00:00", "summaryDTO": {"startTimeLocal": f"{self.day}T10:00:00.0"}}

    def activity_extras(self, activity, keys=None):
        self.calls.append(("extras", str(activity["activityId"]), keys))
        out = {key: None for key in keys}
        out.update(gear=self.gear_items, errors={})
        return out


def _today():
    return datetime.now(ZoneInfo("Europe/Vienna")).date().isoformat()


def test_the_watch_puts_garmins_bike_on_a_ride_intervals_gave_another_one(tmp_path):
    from garmin_intervals_bridge.sync import archive_activity, gear_now
    day = _today()
    st = Store(tmp_path)
    st.set_meta(gear.CONFIG_KEY, json.dumps({"policy": "garmin", "map": {}, "signatures": {}}))
    iv = IntervalsFake([remote("i500", "500", day, gear_id="b-hai")])      # Intervals' own rule: the Haibike
    g, metrics = GearGarmin(day, [GRAIL]), {}
    gear_now(SimpleNamespace(timezone=ZoneInfo("Europe/Vienna")), ["500"], g, iv, st, metrics, apply=True)
    assert iv.assigned == [("i500", "b-grail")] and metrics["gear"]["written"] == 1
    assert g.calls == [("activity", "500"), ("extras", "500", ("gear",))]
    # the full run later asks Garmin only for what the archive still lacks
    g.calls.clear()
    archive_activity("500", g.activity("500"), SimpleNamespace(
        activity_extras=g.activity_extras, original_fit=lambda gid: b"fit", source="direct"), st)
    (_, (_, _, keys)) = g.calls
    assert "gear" not in keys and "weather" in keys
    st.close()


def test_the_watch_keeps_nothing_when_no_gear_is_chosen_in_garmin_yet(tmp_path):
    from garmin_intervals_bridge.sync import gear_now
    day = _today()
    st = Store(tmp_path)
    st.set_meta(gear.CONFIG_KEY, json.dumps({"policy": "garmin", "map": {}, "signatures": {}}))
    iv = IntervalsFake([remote("i500", "500", day, gear_id="b-hai")])
    gear_now(SimpleNamespace(timezone=ZoneInfo("Europe/Vienna")), ["500"], GearGarmin(day, []), iv, st, {},
             apply=True)
    assert iv.assigned == [] and not st.activity_extras_path("500").exists()     # the full run asks again
    st.close()


def test_the_watch_asks_garmin_nothing_for_gear_before_gear_apply_ran(tmp_path):
    from garmin_intervals_bridge.sync import gear_now
    st, g = Store(tmp_path), GearGarmin(_today(), [GRAIL])
    gear_now(SimpleNamespace(timezone=ZoneInfo("Europe/Vienna")), ["500"], g, IntervalsFake([]), st, {}, apply=True)
    st.set_meta(gear.CONFIG_KEY, json.dumps({"policy": "garmin", "map": {}, "signatures": {}}))
    gear_now(SimpleNamespace(timezone=ZoneInfo("Europe/Vienna")), ["500"], g, IntervalsFake([]), st, {}, apply=False)
    assert g.calls == []
    st.close()


def test_a_failed_gear_check_never_fails_the_watch(tmp_path, caplog):
    from garmin_intervals_bridge.sync import gear_now

    class Down(GearGarmin):
        def activity(self, gid):
            raise ConnectionError("down")

    st = Store(tmp_path)
    st.set_meta(gear.CONFIG_KEY, json.dumps({"policy": "garmin", "map": {}, "signatures": {}}))
    with caplog.at_level("WARNING"):
        gear_now(SimpleNamespace(timezone=ZoneInfo("Europe/Vienna")), ["500"], Down(_today(), [GRAIL]),
                 IntervalsFake([]), st, {}, apply=True)
    assert "gear not checked this time (ConnectionError)" in caplog.text
    st.close()


def test_the_watch_checks_the_gear_of_the_garmin_activities_it_saw_first(tmp_path, monkeypatch):
    from datetime import date

    from test_sync_enrich import GarminFake
    from test_watch_backfill import PollingIntervals, settings

    from garmin_intervals_bridge import sync
    seen = []
    monkeypatch.setattr(sync, "gear_now", lambda s, gids, *a, **k: seen.append(list(gids)))
    st = Store(tmp_path)
    sync.watch_once(settings(tmp_path), GarminFake(), PollingIntervals(), st, apply=True, today=date(2026, 10, 8))
    sync.watch_once(settings(tmp_path), GarminFake(), PollingIntervals(), st, apply=True, today=date(2026, 10, 8))
    assert len(seen[0]) == 1 and seen[0][0].isdecimal() and seen[1] == []     # the upload of a file is not one
    st.close()
