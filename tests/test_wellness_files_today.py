"""Today's original wellness files once the night is read: the night's sleep file the same morning.

Garmin files a night under the day you wake up, so SLEEP_DATA.fit (the sleep scores) of last night is in
today's files. They are kept as a partial while the day runs and replaced by the complete files after it."""
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from test_fit import build_fit
from test_wellness_files import FilesGarmin, bundle, snapshot_fit
from test_wellness_schedule import TODAY, Garmin, at, fresh, run

from garmin_intervals_bridge import backup
from garmin_intervals_bridge.garmin import GarminBlocked
from garmin_intervals_bridge.store import Store
from garmin_intervals_bridge.sync import (
    files_missing,
    keep_running_day_files,
    mirror_wellness_files,
    sync_wellness_files,
)

TZ = ZoneInfo("Europe/Vienna")
NIGHT = bundle([("1_SLEEP_DATA.fit", build_fit()), ("2_WELLNESS.fit", build_fit())])
NO_NIGHT = bundle([("1_WELLNESS.fit", build_fit())])
COMPLETE = bundle([("1_SLEEP_DATA.fit", build_fit()), ("2_WELLNESS.fit", build_fit()), ("3_WELLNESS.fit", build_fit()),
                   ("4_ACTIVITY.fit", snapshot_fit())])


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


class TodayGarmin(Garmin):
    """Garmin with the night read; today's files as given, yesterday's none."""

    def __init__(self, today_files):
        super().__init__()
        self.sleep = self.readiness = True
        self.today_files = today_files
        self.asked = []

    def wellness_files(self, day):
        if day != TODAY:
            return None
        self.asked.append(day)
        if isinstance(self.today_files, Exception):
            raise self.today_files
        return self.today_files


def night_read(tmp_path, files):
    st, g, i = fresh(tmp_path)
    g = TodayGarmin(files)
    i.records[TODAY] = {"sleepSecs": 28080}             # the official integration delivered the night
    return st, g, i


# ---- the partial on disk ----

def test_the_files_of_the_running_day_count_as_missing_once_the_day_is_over(tmp_path):
    st, day = Store(tmp_path), date(2026, 10, 25)          # the day the clocks go back: 25 hours
    assert keep_running_day_files(day, NIGHT, st, TZ, utc(2026, 10, 25, 6, 0)) == "night"
    index = st.load_wellness_index(day)
    assert index["partial"] and index["until"] == "2026-10-26T00:00:00+01:00" and index["kinds"]["SLEEP_DATA"] == 1
    assert not files_missing(st, day, now=utc(2026, 10, 25, 22, 59))              # 23:59 in Vienna
    assert files_missing(st, day, now=utc(2026, 10, 25, 23, 0))                   # midnight: the complete files
    st.close()


def test_a_later_download_replaces_the_morning_files_only_with_at_least_as_many(tmp_path):
    st = Store(tmp_path)
    keep_running_day_files(TODAY, NIGHT, st, TZ)
    assert keep_running_day_files(TODAY, NO_NIGHT, st, TZ) == "night"           # fewer files: the night's stay
    assert st.load_wellness_index(TODAY)["files"] == 2
    keep_running_day_files(TODAY, COMPLETE, st, TZ)
    assert st.load_wellness_index(TODAY)["files"] == 4 and st.wellness_files_path(TODAY).read_bytes() == COMPLETE
    assert keep_running_day_files(TODAY, None, st, TZ) == "night"
    st.close()


def test_the_final_read_replaces_the_morning_files_with_the_complete_ones(tmp_path):
    st, g = Store(tmp_path), FilesGarmin(COMPLETE)
    keep_running_day_files(TODAY, NIGHT, st, TZ)
    assert mirror_wellness_files(TODAY, g, st, now=at(22, 0)) == "on_disk" and g.asked == []   # the day still runs
    assert mirror_wellness_files(TODAY, g, st, now=at(0, 30, day=TODAY + timedelta(days=1))) == "saved"
    index = st.load_wellness_index(TODAY)
    assert index["files"] == 4 and "partial" not in index and index["health_snapshots"][0]["hrv_rmssd"] == 37
    assert st.wellness_files_path(TODAY).read_bytes() == COMPLETE
    st.close()


def test_none_after_the_day_keeps_the_morning_files_and_asks_once_more_later(tmp_path):
    st, g = Store(tmp_path), FilesGarmin(None)
    keep_running_day_files(TODAY, NIGHT, st, TZ)
    assert mirror_wellness_files(TODAY, g, st, now=at(1, 0, day=TODAY + timedelta(days=1))) == "none"
    index = st.load_wellness_index(TODAY)
    assert st.wellness_files_path(TODAY).read_bytes() == NIGHT and index["partial"] and index["final_none"]
    assert index["files"] == 2 and index["kinds"]["SLEEP_DATA"] == 1
    assert not files_missing(st, TODAY, now=at(10, 0, day=TODAY + timedelta(days=1)))
    later = at(10, 0, day=TODAY + timedelta(days=2))                              # after a late device sync
    assert files_missing(st, TODAY, now=later)
    assert mirror_wellness_files(TODAY, g, st, now=later) == "none" and len(g.asked) == 2
    assert not files_missing(st, TODAY, now=at(10, 0, day=TODAY + timedelta(days=5)))   # asked late: final
    assert st.wellness_files_path(TODAY).read_bytes() == NIGHT
    st.close()


def test_backfill_and_backup_mode_replace_the_morning_files_of_a_past_day(tmp_path):
    st, day = Store(tmp_path), date(2026, 10, 5)
    keep_running_day_files(day, NIGHT, st, TZ)
    g = FilesGarmin(COMPLETE)
    out = sync_wellness_files(None, g, st, days=[day])
    assert out["saved"] == 1 and "partial" not in st.load_wellness_index(day)
    keep_running_day_files(date(2026, 10, 6), NIGHT, st, TZ)
    metrics = backup.new_metrics()
    backup._files(date(2026, 10, 6), g, st, metrics)
    assert metrics["file_days"] == 1 and st.load_wellness_index(date(2026, 10, 6))["files"] == 4
    st.close()


# ---- the scheduled run ----

def test_the_morning_read_brings_todays_files_once(tmp_path):
    st, g, i = night_read(tmp_path, NIGHT)
    m = run(tmp_path, st, g, i, at(8, 0))
    assert m["morning"] == 1 and m["files_today"] == 1 and g.asked == [TODAY]
    index = st.load_wellness_index(TODAY)
    assert index["partial"] and index["kinds"]["SLEEP_DATA"] == 1
    for hour in (9, 11, 15, 23):
        run(tmp_path, st, g, i, at(hour))
    assert g.asked == [TODAY]                                  # one request a day
    st.close()


@pytest.mark.parametrize("files", [NO_NIGHT, None])
def test_without_the_nights_file_asked_again_after_60_and_120_minutes_then_left(tmp_path, files):
    st, g, i = night_read(tmp_path, files)
    run(tmp_path, st, g, i, at(8, 0))
    for when, asks in ((at(8, 30), 1), (at(9, 0), 2), (at(10, 0), 2), (at(11, 0), 3), (at(14, 0), 3), (at(20, 0), 3)):
        run(tmp_path, st, g, i, when)
        assert len(g.asked) == asks, when
    index = st.load_wellness_index(TODAY)
    if files is None:
        assert index is None                                   # nothing to keep: the final read records it
    else:
        assert index["partial"] and "SLEEP_DATA" not in index["kinds"]
    st.close()


def test_the_retries_keep_to_the_ten_minute_check_cadence(tmp_path):
    st, g, i = night_read(tmp_path, NO_NIGHT)
    run(tmp_path, st, g, i, at(8, 0), throttle=True)
    run(tmp_path, st, g, i, at(8, 52), throttle=True)          # not due yet
    run(tmp_path, st, g, i, at(8, 57), throttle=True)          # due, but the last check is five minutes ago
    assert len(g.asked) == 1
    run(tmp_path, st, g, i, at(9, 3), throttle=True)
    assert len(g.asked) == 2
    st.close()


def test_a_blocked_garmin_ends_the_run_after_the_morning_write(tmp_path):
    st, g, i = night_read(tmp_path, GarminBlocked("429"))
    with pytest.raises(GarminBlocked):
        run(tmp_path, st, g, i, at(8, 0))
    assert i.writes and i.writes[-1][0] == TODAY               # the morning values are in Intervals
    st.close()


def test_another_failure_is_tried_again_later_and_does_not_end_the_run(tmp_path, caplog):
    st, g, i = night_read(tmp_path, ConnectionError("reset"))
    with caplog.at_level(logging.WARNING, logger="garmin_intervals_bridge"):
        m = run(tmp_path, st, g, i, at(8, 0))
    assert m["morning"] == 1 and i.writes[-1][0] == TODAY and g.asked == [TODAY]
    assert any("Today's wellness files (2026-10-10) not downloaded: ConnectionError" in r.getMessage()
               and "from 09:00" in r.getMessage() for r in caplog.records)
    g.today_files = NIGHT
    run(tmp_path, st, g, i, at(8, 30))
    assert g.asked == [TODAY]
    run(tmp_path, st, g, i, at(9, 0))
    assert g.asked == [TODAY, TODAY] and st.load_wellness_index(TODAY)["kinds"]["SLEEP_DATA"] == 1
    st.close()


def test_the_health_snapshot_check_and_the_retry_share_one_download(tmp_path):
    st, g, i = night_read(tmp_path, NO_NIGHT)
    i.records[TODAY] = {"sleepSecs": 28080, "hrv": 38, "restingHR": 49}
    run(tmp_path, st, g, i, at(8, 0))
    assert g.asked == [TODAY]
    g.today_files = bundle([("1_WELLNESS.fit", build_fit()), ("2_ACTIVITY.fit", snapshot_fit())])
    i.records[TODAY].update({"hrv": 37, "restingHR": 63})      # a Health Snapshot came in; the retry is due too
    m = run(tmp_path, st, g, i, at(9, 0))
    assert m["snapshot_fixes"] == 1 and g.asked == [TODAY, TODAY]     # one request for both
    index = st.load_wellness_index(TODAY)
    assert index["partial"] and index["files"] == 2 and index["health_snapshots"][0]["hrv_rmssd"] == 37
    assert st.get_meta(f"wellness:early_files:{TODAY}:tries") == "2"
    st.close()


def test_a_failed_snapshot_write_still_counts_the_shared_download(tmp_path):
    st, g, i = night_read(tmp_path, NO_NIGHT)
    i.records[TODAY] = {"sleepSecs": 28080, "hrv": 38, "restingHR": 49}
    run(tmp_path, st, g, i, at(8, 0))
    g.today_files = bundle([("1_WELLNESS.fit", build_fit()), ("2_ACTIVITY.fit", snapshot_fit())])
    i.records[TODAY].update({"hrv": 37, "restingHR": 63})

    def down(day, changes):
        raise ConnectionError("Intervals down")
    i.write_wellness = down
    m = run(tmp_path, st, g, i, at(9, 0))
    assert m["failed"] >= 1 and g.asked == [TODAY, TODAY]                # one download for both
    assert st.get_meta(f"wellness:early_files:{TODAY}:tries") == "2"     # the retry counted, next one at 11:00
    assert st.load_wellness_index(TODAY)["files"] == 2
    st.close()


def test_no_try_while_the_direct_login_is_down_and_the_files_once_it_is_back(tmp_path):
    st, g, i = night_read(tmp_path, NIGHT)
    g.source, g.direct_unavailable, g.has_wellness_files = "hybrid", True, False
    run(tmp_path, st, g, i, at(8, 0))
    run(tmp_path, st, g, i, at(9, 0))
    assert g.asked == [] and st.get_meta(f"wellness:early_files:{TODAY}:tries") is None
    g.direct_unavailable, g.has_wellness_files = False, True   # the direct login works again the same day
    run(tmp_path, st, g, i, at(12, 0))
    assert g.asked == [TODAY] and st.load_wellness_index(TODAY)["kinds"]["SLEEP_DATA"] == 1
    st.close()


def test_the_personal_api_is_never_asked_for_files(tmp_path):
    st, g, i = night_read(tmp_path, NIGHT)
    g.source, g.has_wellness_files = "personal", False
    m = run(tmp_path, st, g, i, at(8, 0))
    run(tmp_path, st, g, i, at(12, 0))
    assert m["morning"] == 1 and g.asked == [] and st.load_wellness_index(TODAY) is None
    st.close()


def test_the_final_read_the_next_day_keeps_the_complete_files(tmp_path):
    st, g, i = night_read(tmp_path, NIGHT)
    run(tmp_path, st, g, i, at(8, 0))
    tomorrow = TODAY + timedelta(days=1)
    complete = {TODAY: COMPLETE}
    g.wellness_files = lambda day: complete.get(day)
    i.records[tomorrow] = {"sleepSecs": 27000}                 # the next night: the device synced after the day
    run(tmp_path, st, g, i, at(7, 30, day=tomorrow))
    index = st.load_wellness_index(TODAY)
    assert st.get_meta(f"wellness:final:{TODAY}") and index["files"] == 4 and "partial" not in index
    st.close()
