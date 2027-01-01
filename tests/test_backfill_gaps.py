"""A backfill whose connection broke in the middle of a day (01.01.2027, Polderrunner in the forum: a laptop that goes
to sleep): started again, it reads what is missing of that day, and only that."""
import logging
from datetime import date
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import requests
from test_mapping import sample
from test_watch_backfill import WellnessIntervals, settings

from garmin_intervals_bridge import backup, sync
from garmin_intervals_bridge.garmin import (
    DAY_ENDPOINTS,
    ESSENTIAL_ENDPOINTS,
    STANDARD_ENDPOINTS,
    GarminBlocked,
    GarminSource,
)
from garmin_intervals_bridge.store import Store
from garmin_intervals_bridge.sync import sync_wellness

DAYS = [date(2026, 9, n) for n in range(1, 6)]
TODAY = date(2026, 10, 8)
GONE = requests.ConnectionError("Max retries exceeded")


class ServerError(Exception):
    status_code = 500


class Client:
    """Garmin's library: answers with the sample day, except where `broken` says otherwise."""

    def __init__(self):
        self.calls, self.broken = [], {}

    def __getattr__(self, name):
        key = next((k for k, method in DAY_ENDPOINTS.items() if method == name), None)
        if key is None:
            raise AttributeError(name)

        def call(*args, **kwargs):
            day = date.fromisoformat(args[0] if args else kwargs.get("startdate") or kwargs["start_date"])
            self.calls.append((day, key))
            error = self.broken.get((day, key)) or self.broken.get(day) or self.broken.get(key)
            if error:
                raise error
            return sample()["data"].get(key)
        return call


@pytest.fixture
def world(tmp_path):
    client = Client()
    garmin = GarminSource(tmp_path / "tokens", 0)
    garmin.client = client
    store = Store(tmp_path)
    w = SimpleNamespace(client=client, garmin=garmin, intervals=WellnessIntervals(), store=store)

    def run(apply=True, **options):
        client.calls.clear()
        w.intervals.writes.clear()
        return sync_wellness(settings(tmp_path), garmin, w.intervals, store, **{
            "apply": apply, "days": DAYS, "today": TODAY, "endpoints": STANDARD_ENDPOINTS, **options})
    w.run = run
    yield w
    store.close()


def test_started_again_it_reads_only_what_failed(world, caplog):
    caplog.set_level(logging.INFO)
    world.client.broken = {(DAYS[2], "hrv"): GONE, (DAYS[2], "sleep"): GONE}
    m = world.run()
    assert m["days_checked"] == 5 and m["days_incomplete"] == 1
    assert "Garmin did not answer everything for 1 days (2026-09-03)" in caplog.text
    first = dict(world.intervals.writes)[DAYS[2]]

    world.client.broken = {}
    m = world.run()
    assert sorted(world.client.calls) == [(DAYS[2], "hrv"), (DAYS[2], "sleep")]
    assert m["days_checked"] == 1 and m["days_skipped_recent"] == 4 and "days_incomplete" not in m
    (day, second), = world.intervals.writes
    assert day == DAYS[2] and "hrv" not in first and "hrv" in second

    m = world.run()                                        # complete now: skipped like the others
    assert m["days_skipped_recent"] == 5 and not world.client.calls and not world.intervals.writes


def test_still_no_answer_writes_nothing_and_stays_open(world):
    world.client.broken = {(DAYS[2], "hrv"): GONE}
    world.run()
    m = world.run()
    assert world.client.calls == [(DAYS[2], "hrv")] and not world.intervals.writes and m["days_incomplete"] == 1
    world.client.broken = {}
    assert world.run()["writes"] and world.client.calls == [(DAYS[2], "hrv")]


def test_a_connection_that_is_gone_ends_it_and_the_next_start_goes_on_there(world):
    world.client.broken = {d: GONE for d in DAYS[2:]}
    with pytest.raises(GarminBlocked):
        world.run()
    assert [d for d, _ in world.intervals.writes] == DAYS[:2]
    world.client.broken = {}
    world.run()
    assert {d for d, _ in world.client.calls} == set(DAYS[2:]) == {d for d, _ in world.intervals.writes}


def test_a_dry_run_reads_the_rest_too_and_the_write_takes_it_from_the_archive(world):
    world.client.broken = {(DAYS[1], "hrv"): GONE}
    world.run(apply=False)
    world.client.broken = {}
    world.run(apply=False)
    assert world.client.calls == [(DAYS[1], "hrv")]
    m = world.run()
    assert not world.client.calls and m["days_from_archive"] == 5
    assert "hrv" in dict(world.intervals.writes)[DAYS[1]]


def test_a_dry_run_with_a_gap_then_the_write_reads_the_rest_and_writes_the_day(world):
    world.client.broken = {(DAYS[1], "hrv"): GONE}
    world.run(apply=False)
    m = world.run()                                        # still gone: the day is written with what there is
    assert world.client.calls == [(DAYS[1], "hrv")] and len(world.intervals.writes) == 5 and m["days_incomplete"] == 1


def test_an_answer_that_will_not_change_is_not_asked_for_again(world):
    class NotFound(Exception):
        status_code = 404
    world.client.broken = {(DAYS[0], "hrv"): NotFound(), (DAYS[1], "sleep"): ValueError("no JSON")}
    assert "days_incomplete" not in world.run()
    world.run()
    assert not world.client.calls


def test_endpoints_that_keep_failing_on_one_day_do_not_hold_up_the_days_after_it(world):
    bad = ("stats", "hrv", "spo2", "nutrition")            # not in a row: the first read goes through
    world.client.broken = {(DAYS[0], k): ServerError() for k in bad}
    world.run(days=DAYS[:3])
    m = world.run()                                        # all four in a row would look like an outage
    assert [d for d, _ in world.client.calls].count(DAYS[0]) == 2
    assert {d for d, _ in world.intervals.writes} == set(DAYS[3:]) and m["days_skipped_recent"] == 2


def test_only_among_the_endpoints_asked_for(world):
    world.client.broken = {(DAYS[0], "race_predictions"): GONE}
    world.run()
    world.client.broken = {}
    world.run(endpoints=ESSENTIAL_ENDPOINTS)
    assert not world.client.calls
    world.run()
    assert world.client.calls == [(DAYS[0], "race_predictions")]


def test_what_the_garmin_sign_in_still_owes_comes_once_it_is_there(world):
    """Hybrid: after an outage the sign-in rests for 15 minutes, and the days read meanwhile lack its values."""
    class Hybrid:
        source, direct_unavailable = "hybrid", True

        def __init__(self):
            self.asked = []

        def snapshot(self, day, endpoints=None):
            self.asked.append((day, endpoints))
            data = {k: v for k, v in sample()["data"].items() if k in endpoints}
            if not self.direct_unavailable:
                return {"date": str(day), "data": data, "errors": {}}
            owed = [k for k in endpoints if k == "sleep"]
            return {"date": str(day), "data": {k: v for k, v in data.items() if k != "sleep"}, "errors": {},
                    "deferred": owed}
    g = Hybrid()
    read = dict(apply=True, days=DAYS[:2], today=TODAY, endpoints=STANDARD_ENDPOINTS)
    config = settings(world.store.base)
    assert sync_wellness(config, g, world.intervals, world.store, **read)["days_incomplete"] == 2
    g.asked.clear()
    assert sync_wellness(config, g, world.intervals, world.store, **read)["days_skipped_recent"] == 2
    assert not g.asked                                     # the sign-in is still away: nothing to ask
    g.direct_unavailable = False
    sync_wellness(config, g, world.intervals, world.store, **read)
    assert g.asked == [(d, ("sleep",)) for d in DAYS[:2]]
    assert not world.store.load_snapshot(DAYS[0]).get("deferred")


def test_skipped_days_cost_no_pause(world, monkeypatch):
    slept = []
    world.run(days=DAYS[:3])
    monkeypatch.setattr(sync.time, "sleep", lambda s: slept.append(s) if s else None)   # 0: between requests
    world.run(pause_seconds=2)                             # three days done, two to read
    assert slept == [2]
    slept.clear()
    world.run(pause_seconds=2)
    assert slept == []


def test_the_backup_of_the_past_reads_the_rest_of_a_day_too(world, tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_files", lambda *a: None)
    config = SimpleNamespace(data_dir=tmp_path, timezone=ZoneInfo("Europe/Vienna"))

    def run(**options):
        world.client.calls.clear()
        return backup.backup_range(config, world.garmin, world.store, start=DAYS[0], end=DAYS[2],
                                   scopes={"wellness"}, pause=0, **options)
    world.client.broken = {(DAYS[1], "hrv"): GONE}
    run()
    world.client.broken = {}
    assert run()["wellness_days"] == 1 and world.client.calls == [(DAYS[1], "hrv")]
    assert "hrv" in world.store.load_snapshot(DAYS[1])["data"]
    assert run()["wellness_days"] == 0 and not world.client.calls


def test_an_unreadable_archive_file_does_not_end_the_backfill(world):
    world.run()
    (world.store.base / "raw" / f"{DAYS[0]}.json").write_text("{")
    assert world.run()["days_skipped_recent"] == 5
