"""Forum #240-#243 (0.13.0b2 in use): the virtual ride's name (Maryka_Sennema) and laps (MedTechCD) on the
Garmin activity, and the Garmin rides of virtual rides in upload mode – a virtual ride that reached Intervals
first counted as a copy, so the Garmin ride never went in – also back for the past."""
from datetime import date
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from garmin_fit_sdk import Encoder
from test_sync import GarminFake
from test_sync import IntervalsFake as UploadFake
from test_vmerge import MESG, R0, Intervals, Ride, http_error, setup
from test_webui import FakeProcess, call, csrf, env, page, signed_in  # noqa: F401  (fixtures)

from garmin_intervals_bridge import cli, config, sync, vmerge, webui
from garmin_intervals_bridge.fit import FIT_EPOCH
from garmin_intervals_bridge.store import Store
from garmin_intervals_bridge.vmerge import build_intervals, laps_from_fit, merge_activity, merge_state

# the virtual ride's laps, seconds from its start: a workout player's steps
LAPS = [(0, 600, "warmup"), (600, 900, "active"), (900, 1200, "rest"), (1200, 2600, "active")]


def fit_with_laps(ride, laps=LAPS):
    enc = Encoder()
    enc.write_mesg({"mesg_num": MESG["FILE_ID"], "type": "activity", "manufacturer": "zwift", "product": 0,
                    "time_created": R0 - FIT_EPOCH})
    streams = {s["type"]: s for s in ride.partner_streams}
    for k in range(2600):
        enc.write_mesg({"mesg_num": MESG["RECORD"], "timestamp": R0 - FIT_EPOCH + k,
                        "position_lat": round(streams["latlng"]["data"][k] / vmerge.SEMICIRCLES),
                        "position_long": round(streams["latlng"]["data2"][k] / vmerge.SEMICIRCLES),
                        "distance": streams["distance"]["data"][k], "speed": streams["velocity_smooth"]["data"][k],
                        "altitude": streams["altitude"]["data"][k], "power": streams["watts"]["data"][k],
                        "cadence": streams["cadence"]["data"][k], "heart_rate": streams["heartrate"]["data"][k]})
    for start, end, intensity in laps:
        enc.write_mesg({"mesg_num": MESG["LAP"], "timestamp": R0 - FIT_EPOCH + end - 1,
                        "start_time": R0 - FIT_EPOCH + start, "total_elapsed_time": end - start - 1,
                        "total_timer_time": end - start - 1, "intensity": intensity})
    return enc.close()


class WithFiles(Intervals):
    """Intervals that also keeps the virtual ride's file and takes intervals."""

    def __init__(self, ride, file=None):
        super().__init__(ride)
        self.file, self.interval_puts, self.order, self.intervals_error = file, [], [], None

    def activity_file(self, iid):
        if self.file is None:
            raise http_error(404)
        return self.file

    def put_streams(self, iid, body):
        self.order.append("streams")
        return super().put_streams(iid, body)

    def put_intervals(self, iid, body):
        if self.intervals_error:
            raise self.intervals_error
        self.order.append("intervals")
        self.interval_puts.append((iid, body))
        return {"id": iid, "icu_intervals": body}


# --- laps into intervals ----------------------------------------------------------------------

def test_laps_run_from_one_start_to_the_next():
    messages = {"lap": [{"start_time": 151, "total_elapsed_time": 49, "intensity": "rest"},
                        {"start_time": 100, "total_elapsed_time": 50, "intensity": "active"},
                        {"start_time": None, "total_elapsed_time": 10},
                        {"start_time": 300, "timestamp": 340}]}
    assert laps_from_fit(messages) == [[100.0 + FIT_EPOCH, 151.0 + FIT_EPOCH, "active"],
                                       [151.0 + FIT_EPOCH, 300.0 + FIT_EPOCH, "rest"],
                                       [300.0 + FIT_EPOCH, 340.0 + FIT_EPOCH, ""]]


def test_laps_become_intervals_on_the_garmin_streams_shifted_by_the_offset():
    t0 = 1000.0
    laps = [[t0 + 25, t0 + 60, "warmup"], [t0 + 60, t0 + 90, "active"], [t0 + 90, t0 + 120, "active"]]
    watts = [100] * 40 + [300] * 30 + [100] * 30
    out = build_intervals(laps, list(range(100)), t0, 20, watts=watts, threshold=187.5)
    # Garmin second = virtual second - 20: 5..40, 40..70, 70..100 (the first stretched to the start)
    assert out == [{"start_index": 0, "end_index": 40, "type": "RECOVERY"},
                   {"start_index": 40, "end_index": 70, "type": "WORK"},
                   {"start_index": 70, "end_index": 100, "type": "RECOVERY"}]
    no_ftp = build_intervals(laps, list(range(100)), t0, 20, watts=watts, threshold=None)
    assert [i["type"] for i in no_ftp] == ["RECOVERY", "WORK", "WORK"]       # the warm-up says so itself


def test_a_garmin_recording_well_beyond_the_laps_gets_intervals_of_its_own_there():
    t0 = 1000.0
    out = build_intervals([[t0 + 30, t0 + 50, "active"], [t0 + 50, t0 + 70, "active"]], list(range(100)), t0, 0)
    # the last lap keeps the sample at its very end; the rest of the Garmin recording is an interval of its own
    assert [(i["start_index"], i["end_index"]) for i in out] == [(0, 30), (30, 50), (50, 71), (71, 100)]
    assert build_intervals([[t0, t0 + 100, "active"]], list(range(100)), t0, 0) == []          # one lap: nothing
    assert build_intervals([], list(range(100)), t0, 0) == []


def test_work_starts_where_zone_3_does():
    assert vmerge.work_threshold({"icu_ftp": 200, "icu_power_zones": [55, 75, 90, 105, 120, 150, 999]}) == 150
    assert vmerge.work_threshold({"icu_ftp": 200, "icu_power_zones": [60, 80, 90]}) == 160
    assert vmerge.work_threshold({"icu_ftp": 200}) == 150
    assert vmerge.work_threshold({}) is None


def test_the_laps_go_in_after_the_route_from_the_garmin_original(tmp_path):
    r, _, st = setup(tmp_path, clock=4)
    i = WithFiles(r)
    st.atomic_save(st.fit_path("777"), fit_with_laps(r))
    st.record_enrichment("777", "i200", "sha", [], [])
    plan = merge_activity("i100", i, st, apply=False, laps=True)
    assert plan["laps"] == 4 and i.interval_puts == []
    out = merge_activity("i100", i, st, apply=True, laps=True)
    assert out["outcome"] == "merged" and out["laps"] == "4 intervals" and i.order == ["streams", "intervals"]
    body = i.interval_puts[0][1]
    # virtual 0/600/900/1200/2600 s = Garmin -100/500/800/1100/2500 s (it started 100 s later)
    assert [(x["start_index"], x["end_index"]) for x in body] == [(0, 500), (500, 800), (800, 1100), (1100, 2400)]
    assert [x["type"] for x in body] == ["RECOVERY", "WORK", "RECOVERY", "WORK"]
    assert merge_state(st, "i100")["laps"] == "4 intervals"
    st.close()


def test_the_laps_come_from_intervals_file_and_go_in_again_after_a_reprocess(tmp_path):
    r, _, st = setup(tmp_path, clock=4)
    i = WithFiles(r, file=fit_with_laps(r))
    assert merge_activity("i100", i, st, apply=True, laps=True)["laps"] == "4 intervals"
    i.deleted.append("i200")                       # the virtual ride gone: the copy on disk has the laps
    i.reprocess("i100")
    out = merge_activity("i100", i, st, apply=True, laps=True)
    assert out["outcome"] == "reapplied" and out["laps"] == "4 intervals" and len(i.interval_puts) == 2
    st.close()


def test_laps_never_go_over_edited_intervals_and_a_refusal_keeps_the_route(tmp_path):
    r, _, st = setup(tmp_path)
    i = WithFiles(r, file=fit_with_laps(r))
    i.objs["i100"]["icu_intervals_edited"] = True
    out = merge_activity("i100", i, st, apply=True, laps=True)
    assert out["outcome"] == "merged" and out["laps"].startswith("kept") and i.interval_puts == []
    r, _, st2 = setup(tmp_path / "b")
    i = WithFiles(r, file=fit_with_laps(r))
    i.intervals_error = http_error(422)
    out = merge_activity("i100", i, st2, apply=True, laps=True)
    assert out["outcome"] == "merged" and out["laps"] == "failed: HTTPError" and len(i.puts) == 1
    st.close()
    st2.close()


def test_without_laps_in_the_file_nothing_is_written(tmp_path):
    r, _, st = setup(tmp_path)
    i = WithFiles(r, file=b"not a fit file")
    out = merge_activity("i100", i, st, apply=True, laps=True)
    assert out["outcome"] == "merged" and out["laps"] == "none: fewer than two laps" and i.interval_puts == []
    i2 = WithFiles(Ride())
    assert "laps" not in merge_activity("i100", i2, Store(tmp_path / "c"), apply=True)   # not asked: no request
    st.close()


# --- the name ---------------------------------------------------------------------------------

def test_the_garmin_activity_takes_the_virtual_rides_name(tmp_path):
    r, i, st = setup(tmp_path)
    i.objs["i100"]["name"] = "Indoor Cycling"
    i.objs["i200"]["name"] = "MyWhoosh - Tempo Tuesday"
    plan = merge_activity("i100", i, st, apply=False, name=True)
    assert plan["name"] == "MyWhoosh - Tempo Tuesday" and i.updates == []
    out = merge_activity("i100", i, st, apply=True, name=True, delete_partner=True)
    assert out["name"] == "MyWhoosh - Tempo Tuesday" and i.deleted == ["i200"]
    assert ("i100", {"name": "MyWhoosh - Tempo Tuesday"}) in i.updates
    assert merge_state(st, "i100")["name_was"] == "Indoor Cycling"
    st.close()


def test_no_name_to_give_or_the_same_name_writes_nothing(tmp_path):
    r, i, st = setup(tmp_path)
    out = merge_activity("i100", i, st, apply=True, name=True)                 # the virtual ride has none
    assert "name" not in out and i.updates == []
    st.close()


def test_the_pass_takes_name_and_laps_from_the_settings(tmp_path):
    from test_vmerge import on
    r = Ride(clock=4)
    i, st = WithFiles(r, file=fit_with_laps(r)), Store(tmp_path)
    i.objs["i200"]["name"] = "Zwift - Ramp"
    m: dict = {}
    vmerge.merge_pass(on(virtual_merge_name=True, virtual_merge_laps=True), i, st, date(2026, 5, 27),
                      date(2026, 5, 29), apply=True, metrics=m)
    assert m == {"vmerge_merged": 1} and i.objs["i100"]["name"] == "Zwift - Ramp" and len(i.interval_puts) == 1
    st.close()


# --- upload mode: a virtual ride is not a copy of the Garmin ride ------------------------------

INDOOR = {"activityId": 777, "startTimeGMT": "2026-05-28 20:00:00", "elapsedDuration": 3600.0,
          "activityType": {"typeKey": "indoor_cycling"}, "hasPolyline": False}
VIRTUAL = {"id": "i500", "type": "VirtualRide", "device_name": "MyWhoosh", "source": "OAUTH_CLIENT",
           "start_date": "2026-05-28T19:59:30Z", "elapsed_time": 3700,
           "stream_types": ["time", "watts", "distance", "latlng"]}


def upload(tmp_path, activity, remote, *, merge_on):
    st, i = Store(tmp_path), UploadFake(remote)
    metrics = {"downloaded": 0, "pending": 0, "remote_exists": 0, "would_upload": 0, "uploaded": 0}
    sync._sync_one_activity(activity, "777", GarminFake(), i, st, remote, metrics, apply=True, allow_upload=True,
                            virtual_merge=merge_on)
    st.close()
    return i.uploads, metrics


def test_a_virtual_ride_beside_an_indoor_garmin_ride_no_longer_stops_its_upload(tmp_path):
    uploads, m = upload(tmp_path / "on", INDOOR, [VIRTUAL], merge_on=True)
    assert len(uploads) == 1 and m["uploaded"] == 1
    uploads, m = upload(tmp_path / "off", INDOOR, [VIRTUAL], merge_on=False)       # merge off: as before
    assert uploads == [] and m["remote_exists"] == 1


@pytest.mark.parametrize("activity, remote", [
    ({**INDOOR, "activityType": {"typeKey": "road_biking"}, "hasPolyline": True, "startLatitude": 47.2}, [VIRTUAL]),
    (INDOOR, [{**VIRTUAL, "device_name": "GARMIN EDGE_1040"}]),        # the same recording, imported: a copy
    (INDOOR, [{**VIRTUAL, "source": "STRAVA"}]),                       # through Strava: no merge, stays a copy
    (INDOOR, [{**VIRTUAL, "stream_types": ["time", "watts"]}]),       # no route: not a virtual ride
    ({**INDOOR, "activityType": {"typeKey": "indoor_rowing"}}, [VIRTUAL]),
])
def test_everything_else_near_the_garmin_activity_still_stops_the_upload(tmp_path, activity, remote):
    uploads, m = upload(tmp_path, activity, remote, merge_on=True)
    assert uploads == [] and m["remote_exists"] == 1


class Rides(GarminFake):
    def __init__(self):
        super().__init__()
        self.acts = [INDOOR,
                     {**INDOOR, "activityId": 778, "activityType": {"typeKey": "road_biking"}, "hasPolyline": True,
                      "startLatitude": 47.2},
                     {**INDOOR, "activityId": 779, "startTimeGMT": "2026-05-29 18:00:00"}]


def settings(tmp_path, **extra):
    return SimpleNamespace(**{"data_dir": tmp_path, "timezone": ZoneInfo("Europe/Vienna"), "activity_days": 3,
                              "wellness_days": 3, "wellness_refresh_hours": 8, "virtual_merge": True, **extra})


def test_the_past_brings_back_only_the_garmin_rides_of_virtual_rides_and_merges_them(tmp_path, monkeypatch):
    passes = []
    monkeypatch.setattr(sync.vmerge, "merge_pass", lambda *a, **k: passes.append((a[3], a[4], k["apply"])))
    st, i = Store(tmp_path), UploadFake([VIRTUAL])
    out = sync.sync_activities(settings(tmp_path), Rides(), i, st, apply=True, allow_upload=True,
                               date_range=(date(2026, 5, 1), date(2026, 5, 31)), virtual_only=True)
    assert [gid for gid, _ in i.uploads] == ["777"] and out["not_beside_virtual"] == 2
    assert passes == [(date(2026, 4, 30), date(2026, 6, 1), True)]       # a backfill merges what it brought
    st.close()


def test_beside_a_virtual_ride_means_covered_by_it():
    assert sync._beside_virtual(INDOOR, [VIRTUAL])
    assert not sync._beside_virtual(INDOOR, [{**VIRTUAL, "elapsed_time": 600}])           # covers too little
    assert not sync._beside_virtual({**INDOOR, "hasPolyline": True}, [VIRTUAL])
    assert not sync._beside_virtual({**INDOOR, "elapsedDuration": None}, [VIRTUAL])


# --- settings, command, page ------------------------------------------------------------------

def test_name_and_laps_are_off_unless_set(monkeypatch):
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    s = config.Settings.from_env()
    assert (s.virtual_merge_name, s.virtual_merge_laps) == (False, False)
    monkeypatch.setenv("BRIDGE_VIRTUAL_MERGE_NAME", "true")
    monkeypatch.setenv("BRIDGE_VIRTUAL_MERGE_LAPS", "true")
    s = config.Settings.from_env()
    assert (s.virtual_merge_name, s.virtual_merge_laps) == (True, True)
    assert config.OPTIONS["virtual_merge_laps"] == "BRIDGE_VIRTUAL_MERGE_LAPS"             # Home Assistant's form


def test_the_command_takes_name_and_laps(tmp_path, monkeypatch, capsys):
    import json
    r = Ride(clock=4)
    i = WithFiles(r, file=fit_with_laps(r))
    i.objs["i200"]["name"] = "RideCave - Sweet Spot"
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GARMIN_TOKEN_DIR", str(tmp_path / "tokens"))
    monkeypatch.setenv("INTERVALS_API_KEY", "not-a-real-key")
    monkeypatch.setenv("BRIDGE_TIMEZONE", "Europe/Vienna")
    monkeypatch.setattr(cli, "IntervalsClient", lambda *a, **k: i)
    assert cli.main(["merge-virtual", "i100", "--name", "--laps", "--apply"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["name"] == "RideCave - Sweet Spot" and out["laps"] == "4 intervals"


def test_the_settings_page_has_the_two_boxes(page, env):  # noqa: F811  (fixtures)
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert 'name="virtual_merge_name"' in text and 'name="virtual_merge_laps"' in text
    call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna", "virtual_merge": "1",
                                     "virtual_merge_laps": "1"}, cookie=cookie)
    values = config.parse_env_file(env)
    assert values["BRIDGE_VIRTUAL_MERGE_LAPS"] == "true" and values["BRIDGE_VIRTUAL_MERGE_NAME"] == "false"


def test_the_past_offers_the_garmin_rides_of_virtual_rides_once_the_merge_is_on(page, env,  # noqa: F811
                                                                                   monkeypatch):
    FakeProcess.started = []
    monkeypatch.setattr(webui.subprocess, "Popen", FakeProcess)
    cookie = signed_in(page)
    text = call(page, "GET", "/actions", cookie=cookie)[2]
    assert 'value="virtual"' not in text
    form = {"csrf": csrf(text), "scope": "virtual", "start": "2026-01-01", "end": "2026-03-01"}
    assert "Switch on the virtual-ride merge" in call(page, "POST", "/actions/backfill", form, cookie=cookie)[2]
    env.write_text(env.read_text() + "BRIDGE_VIRTUAL_MERGE=true\n")
    text = call(page, "GET", "/actions", cookie=cookie)[2]
    assert 'value="virtual"' in text
    plan = call(page, "POST", "/actions/backfill", form, cookie=cookie)[2]
    assert "Indoor Garmin rides from 2026-01-01" in plan and "Nothing else is uploaded" in plan
    assert FakeProcess.started == []
    call(page, "POST", "/actions/backfill-start", form, cookie=cookie)
    cmd = FakeProcess.started[0].cmd
    assert cmd[cmd.index("--scope") + 1] == "activities" and "--virtual-rides" in cmd and "--apply" in cmd
