"""Forum #261 (Maryka_Sennema, 0.13.0): The past for older virtual rides failed every ride with ValueError.
An activity imported from Strava comes from the Intervals API as a stub (Strava's terms) – no UTC start,
no external ID – and the upload check stopped at it, for every Garmin activity of the period, not only
the one beside it. Its local start is compared with Garmin's instead; only an activity without any
start stays a stop."""
from datetime import date

import pytest
from test_sync import GarminFake, IntervalsFake, settings
from test_vmerge_b3 import INDOOR, VIRTUAL
from test_vmerge_b3 import settings as merge_settings

from garmin_intervals_bridge import sync
from garmin_intervals_bridge.store import Store
from garmin_intervals_bridge.sync import activity_match, sync_activities


def stub(iid, local):
    """What the API gives for an activity imported from Strava."""
    return {"id": iid, "icu_athlete_id": "i1", "start_date_local": local, "type": "Ride", "name": "Morning Ride",
            "source": "STRAVA", "_note": "STRAVA activities are not available via the API"}


GARMIN = {"activityId": 42, "startTimeGMT": "2026-10-07 08:00:00", "startTimeLocal": "2026-10-07 10:00:00"}


def test_a_strava_ride_elsewhere_is_no_copy_and_no_stop():
    assert activity_match(GARMIN, [stub("s1", "2026-09-01T10:00:00")]) is None
    assert activity_match(GARMIN, [stub("s1", "2026-10-07T08:00:00")]) is None    # the UTC time is not its clock


def test_a_strava_ride_at_the_same_local_start_is_a_copy():
    assert activity_match(GARMIN, [stub("s1", "2026-09-01T10:00:00"), stub("s2", "2026-10-07T10:01:30")])["id"] == "s2"


@pytest.mark.parametrize("garmin, remote", [
    (GARMIN, [{"id": "i9", "type": "Ride"}]),                                   # no start at all
    ({k: v for k, v in GARMIN.items() if k != "startTimeLocal"}, [stub("s1", "2026-10-07T10:00:00")]),
])
def test_without_a_start_to_compare_it_still_stops(garmin, remote):
    with pytest.raises(ValueError, match="without usable UTC start"):
        activity_match(garmin, remote)


def test_upload_mode_with_a_strava_ride_in_the_window(tmp_path):
    g = GarminFake()
    g.acts = [{**g.acts[0], "startTimeLocal": "2026-10-07 10:00:00"}]
    st, i = Store(tmp_path / "other"), IntervalsFake([stub("s1", "2026-10-06T18:00:00")])
    out = sync_activities(settings(tmp_path / "other"), g, i, st, apply=True, allow_upload=True, today=date(2026, 10, 8))
    assert out["uploaded"] == 1 and out["failed"] == 0                         # was: failed with ValueError
    st.close()
    st, i = Store(tmp_path / "same"), IntervalsFake([stub("s1", "2026-10-07T10:00:40")])
    out = sync_activities(settings(tmp_path / "same"), g, i, st, apply=True, allow_upload=True, today=date(2026, 10, 8))
    assert out["remote_exists"] == 1 and i.uploads == [] and out["failed"] == 0
    st.close()


class Ride(GarminFake):
    def __init__(self):
        super().__init__()
        self.acts = [{**INDOOR, "startTimeLocal": "2026-05-28 22:00:00"}]


def test_the_past_with_a_strava_ride_in_the_period_brings_the_garmin_ride_back(tmp_path, monkeypatch):
    monkeypatch.setattr(sync.vmerge, "merge_pass", lambda *a, **k: None)
    st, i = Store(tmp_path), IntervalsFake([stub("s1", "2026-05-03T07:30:00"), VIRTUAL])
    out = sync_activities(merge_settings(tmp_path), Ride(), i, st, apply=True, allow_upload=True,
                          date_range=(date(2026, 5, 1), date(2026, 5, 31)), virtual_only=True)
    assert [gid for gid, _ in i.uploads] == ["777"] and out["failed"] == 0
    st.close()
