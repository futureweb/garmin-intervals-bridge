"""The night asked for by hand: `sync --force-wellness`, "Check now", and when a run says it asks again.

Michael.0000 in the forum (29.12.2026): the official link off, `sync` by hand after the watch had synced too late
for the morning's run – nothing happened and nothing was logged; --force-wellness left the advice fields empty.
"""
import logging
from datetime import timedelta
from types import SimpleNamespace

import pytest
from test_imready4 import FIELD_ITEM, history
from test_wellness_schedule import TODAY, TZ, YESTERDAY, Garmin, at, fresh, run
from test_wellness_schedule import Intervals as WellnessIntervals

from garmin_intervals_bridge import polling
from garmin_intervals_bridge.garmin import GarminBlocked
from garmin_intervals_bridge.store import Store
from garmin_intervals_bridge.sync import MORNING_ENDPOINTS, sync_wellness

TOMORROW = TODAY + timedelta(days=1)


class Intervals(WellnessIntervals):
    def custom_items(self):
        return [FIELD_ITEM]

    def wellness_range(self, oldest, newest, cols=None):
        return [{**r, "id": d.isoformat()} for d, r in sorted(self.records.items()) if oldest <= d <= newest]


@pytest.fixture
def world(tmp_path, caplog):
    """The official link is off, Garmin delivers the nights, ImReady4's advice is switched on."""
    caplog.set_level(logging.INFO)
    st, g, _ = fresh(tmp_path)
    i = Intervals()
    st.set_meta("wellness:official_sleep", "2026-10-01")
    st.set_meta(f"wellness:morning:{YESTERDAY}", "ok")
    for r in history(day=TODAY)[1:]:
        i.records[TODAY.fromisoformat(r["id"])] = {k: v for k, v in r.items() if k != "id"}
    i.records.pop(TODAY, None)
    s = SimpleNamespace(data_dir=tmp_path, timezone=TZ, wellness_days=2, wellness_profile="all", activity_days=3,
                        wellness_refresh_hours=4, imready4=True)
    yield SimpleNamespace(s=s, st=st, g=g, i=i, log=caplog)
    st.close()


def sync(w, now, *, force=False, apply=True):
    return sync_wellness(w.s, w.g, w.i, w.st, apply=apply, force=force, now=now, today=now.date())


def reads_of(w, day=TODAY):
    return [r for r in w.g.reads if r[0] == day]


def press(w, now):
    w.st.set_meta(polling.NOW_KEY, f"{now.timestamp():.3f}")


# ---- sync --force-wellness ----

def test_a_forced_sync_is_the_morning_read_and_writes_the_advice(world):
    w = world
    sync(w, at(8, 35))
    assert "no sleep for 2026-10-10 yet; asking again from 10:00" in w.log.text
    w.g.sleep = w.g.readiness = True                                         # the watch has synced
    m = sync(w, at(8, 55), force=True)
    assert m["advice"]["action"] == "written" and w.i.records[TODAY]["TrainingAdvice"] in (1, 2, 3, 4)
    assert w.i.records[TODAY]["sleepSecs"] == 28080
    asked = len(reads_of(w))
    for now in (at(9, 15), at(10, 1), at(12, 1)):
        sync(w, now)
    assert len(reads_of(w)) == asked                                         # nothing left to read today
    assert len([x for x in w.i.writes if "TrainingAdvice" in x[1]]) == 1


def test_the_sleep_the_bridge_wrote_is_no_sign_of_the_official_link(world):
    w = world
    w.g.sleep = w.g.readiness = True
    sync(w, at(8, 55), force=True)
    sync(w, at(16, 5))
    assert w.st.get_meta("wellness:official_sleep") == "2026-10-01"
    sync(w, at(6, 30, day=TOMORROW))
    assert reads_of(w, TOMORROW) == [(TOMORROW, MORNING_ENDPOINTS)]          # at the first time, not at noon


def test_nor_is_the_sleep_of_a_backfill_that_took_today_along(world):
    w = world
    w.g.sleep = w.g.readiness = True
    sync_wellness(w.s, w.g, w.i, w.st, apply=True, force=True, days=[TODAY], today=TODAY)
    assert w.i.records[TODAY]["sleepSecs"] == 28080 and not w.st.get_meta(f"wellness:morning:{TODAY}")
    sync(w, at(9, 0))
    assert w.st.get_meta("wellness:official_sleep") == "2026-10-01"


def test_the_official_links_sleep_still_counts_as_one(world):
    w = world
    w.i.records[TODAY] = {"sleepSecs": 28080}
    w.g.sleep = w.g.readiness = True
    sync(w, at(9, 0))
    assert w.st.get_meta("wellness:official_sleep") == TODAY.isoformat()


def test_a_forced_sync_without_a_night_says_so_and_moves_nothing(world):
    w = world
    sync(w, at(8, 35))
    postponed = w.st.get_meta(f"wellness:next:{TODAY}")
    w.log.clear()
    m = sync(w, at(8, 45), force=True)
    assert "asking again from 10:00" in w.log.text and "advice" not in m
    assert not w.st.get_meta(f"wellness:morning:{TODAY}")
    assert w.st.get_meta(f"wellness:next:{TODAY}") == postponed


def test_a_forced_dry_run_leaves_the_writing_to_the_next_applied_run(world):
    w = world
    w.g.sleep = w.g.readiness = True
    m = sync(w, at(8, 55), force=True, apply=False)
    assert w.i.writes == [] and m["advice"]["action"] == "wait"             # nothing in Intervals to advise from
    asked = len(reads_of(w))
    sync(w, at(9, 15))
    assert w.i.records[TODAY]["sleepSecs"] == 28080 and "TrainingAdvice" in w.i.records[TODAY]
    assert len(reads_of(w)) == asked                                         # written from the archive


def test_a_forced_sync_does_not_leave_a_waiting_advice_waiting(world):
    w = world
    w.g.sleep = w.g.readiness = True
    w.i.write_wellness, write = (lambda day, changes: write(day, {k: v for k, v in changes.items() if k != "hrv"})
                                 ), w.i.write_wellness                       # the HRV is late
    assert sync(w, at(8, 30))["advice"]["action"] == "wait"
    w.i.write_wellness = write
    assert "advice" not in sync(w, at(8, 35))                                # its next try is at 08:40
    assert sync(w, at(8, 36), force=True)["advice"]["action"] == "written"


def test_a_day_exactly_at_the_mean_is_no_failed_advice(world):
    """z = 0.0 was dropped from the result; the value was written, the run logged "failed: KeyError"."""
    w = world
    w.g.sleep = w.g.readiness = True
    for day, record in w.i.records.items():
        record["restingHR"] = 47 if day.toordinal() % 2 else 51               # today's 49 is the mean
    m = sync(w, at(8, 55), force=True)
    assert m["advice"]["action"] == "written" and m["advice"]["z_resting_hr"] == 0.0
    assert "resting HR z +0.00" in w.log.text and "failed" not in w.log.text


def test_a_forced_sync_after_a_miss_reads_the_scores_of_the_morning_too(world):
    w = world
    sync(w, at(8, 35))                                                       # read today already, without a night
    w.g.sleep = w.g.readiness = True
    sync(w, at(8, 55), force=True)
    assert set(MORNING_ENDPOINTS) <= set(reads_of(w)[-1][1])
    sync(w, at(11, 0), force=True)                                           # the morning is read: measurements only
    assert "endurance_score" not in reads_of(w)[-1][1]


def test_a_forced_sync_looks_for_a_health_snapshot_before_the_advice(world, monkeypatch):
    """The official link wrote a Health Snapshot over the night's HRV: no advice from it that then stays."""
    from garmin_intervals_bridge import sync as module
    w = world
    w.g.sleep = w.g.readiness = True
    w.i.records[TODAY] = {"sleepSecs": 28080, "hrv": 61.0, "restingHR": 63}  # the night's HRV is 38
    order, advice = [], module.imready4.morning
    files = w.g.wellness_files
    monkeypatch.setattr(w.g, "wellness_files", lambda day: order.append("files") or files(day))
    monkeypatch.setattr(module.imready4, "morning", lambda *a, **k: order.append("advice") or advice(*a, **k))
    m = sync(w, at(9, 0), force=True)
    assert order[0] == "files" and order.count("advice") == 1                # and no scheduled run needed for either
    assert m["snapshot_checks"] == 1 and m["advice"]["action"] == "written" and m["days_checked"] >= 2
    assert sync(w, at(10, 0), force=True).get("advice") is None              # done for today


def test_a_daily_forced_sync_keeps_the_official_link_known(world):
    w = world
    w.i.records[TODAY] = {"sleepSecs": 28080}                                # came through the official link
    w.g.sleep = w.g.readiness = True
    sync(w, at(9, 0), force=True)
    assert w.st.get_meta("wellness:official_sleep") == TODAY.isoformat()


def test_a_forced_read_without_the_direct_login_takes_the_morning_not_back(world):
    w = world
    w.g.sleep = w.g.readiness = True
    sync(w, at(8, 30))
    snapshot = w.g.snapshot
    w.g.snapshot = lambda day, endpoints=None: {**snapshot(day, endpoints), "deferred": ["sleep"]}
    sync(w, at(9, 0), force=True)
    assert w.st.get_meta(f"wellness:morning:{TODAY}") == "ok"


def test_the_direct_login_back_after_a_forced_sync_costs_one_more_morning_read(world):
    """Hybrid: the full read left more to the direct login than a morning read asks for; it read the night all day."""
    w = world
    w.g.sleep = w.g.readiness = True
    snapshot = w.g.snapshot

    def without_direct(day, endpoints=None):
        out = snapshot(day, endpoints)
        out["data"].pop("training_readiness", None)
        return {**out, "source": "hybrid", "deferred": ["training_readiness", "training_status", "stress"]}
    w.g.snapshot, w.g.source, w.g.direct_unavailable = without_direct, "hybrid", True
    sync(w, at(8, 0), force=True)
    assert w.st.get_meta(f"wellness:morning:{TODAY}") == "direct-pending"
    w.g.snapshot, w.g.direct_unavailable = snapshot, False
    asked = len(reads_of(w))
    for hour in range(9, 24):
        sync(w, at(hour))
    assert len([r for r in reads_of(w)[asked:] if r[1] and "sleep" in r[1]]) == 1
    assert w.st.get_meta(f"wellness:morning:{TODAY}") == "ok"


def test_a_forced_sync_reads_garmin_when_intervals_does_not_answer(world):
    w = world
    w.g.sleep = w.g.readiness = True
    answer, calls = w.i.wellness, []

    def first_fails(day):
        calls.append(day)
        if day == TODAY and calls.count(TODAY) == 1:
            raise ConnectionError
        return answer(day)
    w.i.wellness = first_fails
    assert sync(w, at(9, 0), force=True)["advice"]["action"] == "written"


# ---- when it asks again ----

@pytest.mark.parametrize("official, misses, now, text", [
    ("2026-10-01", [], (5, 0), "asking Garmin from 06:30"),
    ("2026-10-01", [(8, 35)], (8, 50), "asking Garmin from 10:00"),
    ("2026-10-01", [(9, 50)], (9, 55), "asking Garmin from 10:20"),          # half an hour after a miss at least
    ("2026-10-01", [(6, 30), (7, 30), (8, 30)], (9, 0), "asking Garmin from 10:30"),
    ("2026-10-01", [(20, 5)], (20, 30), "not asking Garmin again today"),
    ("2026-10-09", [], (7, 0), None),                                        # the official link: waiting is normal
    ("2026-10-09", [(12, 5)], (12, 10), "asking Garmin once Intervals has it, or from 16:00"),
    ("2026-10-09", [(20, 5)], (20, 30), "asking Garmin once Intervals has it"),
])
def test_a_sync_that_does_not_ask_says_when_it_will(world, official, misses, now, text):
    w = world
    w.st.set_meta("wellness:official_sleep", official)
    for miss in misses:
        assert "night" not in sync(w, at(*miss))                             # it asked: the log says the rest
    asked = len(w.g.reads)
    assert sync(w, at(*now)).get("night") == text and len(w.g.reads) == asked


def test_a_sleep_in_intervals_that_garmin_does_not_have_names_the_waiting_time(world):
    w = world
    w.i.records[TODAY] = {"sleepSecs": 25000}                                # another device's, say
    sync(w, at(7, 0))
    assert "asking again from 07:30" in w.log.text
    assert sync(w, at(7, 10))["night"] == "asking Garmin from 07:30"
    asked = len(w.g.reads)
    sync(w, at(7, 30))
    assert len(w.g.reads) == asked + 1


def test_a_forced_sync_before_any_scheduled_one_names_no_past_time(world):
    w = world
    sync(w, at(9, 0), force=True)
    assert "asking again with the next run" in w.log.text


def test_the_time_it_names_is_the_time_it_asks(world):
    w = world
    for hour, minute in ((6, 30), (7, 30), (8, 30)):
        sync(w, at(hour, minute))
    asked = len(w.g.reads)
    sync(w, at(10, 20))
    assert len(w.g.reads) == asked
    sync(w, at(10, 30))
    assert len(w.g.reads) == asked + 1


@pytest.mark.parametrize("terminal", [True, False])
def test_the_sync_command_logs_it_in_a_terminal_not_for_a_timer(tmp_path, monkeypatch, caplog, capsys, terminal):
    from garmin_intervals_bridge import cli
    monkeypatch.setattr("sys.stderr.isatty", lambda: terminal)
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("INTERVALS_API_KEY", "test-key")
    monkeypatch.setattr(cli, "sync_wellness", lambda *a, **k: {"night": "asking Garmin from 10:00"})
    with caplog.at_level(logging.INFO):
        assert cli.main(["sync", "--scope", "wellness", "--apply"]) == 0
    assert (("Last night's values are not in yet: asking Garmin from 10:00; at once with sync --scope wellness "
             "--force-wellness --apply") in caplog.text) is terminal
    assert '"night": "asking Garmin from 10:00"' in capsys.readouterr().out


# ---- "Check now" ----

def check(w, now):
    from garmin_intervals_bridge.sync import wellness_check
    return wellness_check(w.s, w.g, w.i, w.st, apply=True, now=now, throttle=True)


def test_check_now_asks_for_the_night_at_once(world):
    w = world
    check(w, at(8, 35))
    w.g.sleep = w.g.readiness = True
    assert check(w, at(8, 50))["morning"] == 0                               # its next time is 10:00
    press(w, at(8, 52))
    m = check(w, at(8, 52))                                                  # not the ten minutes between checks either
    assert m["morning"] == 1 and m["advice"]["action"] == "written"


def test_check_now_without_a_night_asks_once_and_moves_no_time(world):
    w = world
    check(w, at(8, 35))
    postponed = w.st.get_meta(f"wellness:next:{TODAY}")
    press(w, at(8, 40))
    for minute in (40, 45, 50, 55):
        check(w, at(8, minute))
    assert w.g.reads[1:] == [(TODAY, ("sleep",))]                            # one request, not the whole morning read
    assert w.st.get_meta(f"wellness:next:{TODAY}") == postponed
    w.g.sleep = w.g.readiness = True
    assert check(w, at(10, 0))["morning"] == 1


def test_check_now_costs_no_garmin_request_once_the_night_is_read(world):
    w = world
    w.g.sleep = w.g.readiness = True
    check(w, at(8, 30))
    asked = len(w.g.reads)
    press(w, at(9, 0))
    check(w, at(9, 0))
    assert len(w.g.reads) == asked


def test_check_now_asks_for_a_late_readiness_again(world):
    w = world
    w.g.sleep = True
    check(w, at(8, 30))
    for hour, minute in ((9, 0), (9, 30), (10, 0)):
        check(w, at(hour, minute))                                           # its two tries are used up
    asked = len(w.g.reads)
    w.g.readiness = True
    press(w, at(11, 0))
    check(w, at(11, 0))
    assert w.g.reads[asked:] == [(TODAY, ("training_readiness",))] and w.i.records[TODAY]["readiness"] == 81


def test_check_now_does_not_postpone_an_advice_that_waits(world):
    w = world
    w.g.sleep = w.g.readiness = True
    w.i.write_wellness, write = (lambda day, changes: write(day, {k: v for k, v in changes.items() if k != "hrv"})
                                 ), w.i.write_wellness                       # the HRV is late
    assert check(w, at(8, 30))["advice"]["action"] == "wait"                 # its next try: 08:40
    for minute in (32, 34, 36, 38):
        press(w, at(8, minute))
        assert check(w, at(8, minute))["advice"]["action"] == "wait"
    w.i.records[TODAY]["hrv"] = 38
    assert check(w, at(8, 41))["advice"]["action"] == "written"


def test_check_now_outlasts_an_outage_of_intervals_not_one_of_garmin(world):
    w = world
    check(w, at(8, 35))
    w.g.sleep = w.g.readiness = True
    press(w, at(8, 40))
    answer = w.i.wellness

    def down(day):
        raise ConnectionError
    w.i.wellness = down
    with pytest.raises(ConnectionError):
        check(w, at(8, 40))
    w.i.wellness, snapshot = answer, w.g.snapshot

    def blocked(day, endpoints=None):
        raise GarminBlocked("blocked")
    w.g.snapshot = blocked
    with pytest.raises(GarminBlocked):
        check(w, at(8, 50))                                                  # the press is still there, and Garmin asked
    w.g.snapshot = snapshot
    assert check(w, at(9, 1))["morning"] == 0                                # a blocked Garmin is not asked at each poll
    press(w, at(9, 12))
    assert check(w, at(9, 12))["morning"] == 1


def test_an_old_check_now_is_over(world):
    w = world
    check(w, at(8, 35))
    press(w, at(8, 40))                                                      # then the bridge was down
    check(w, at(9, 45))
    assert len(w.g.reads) == 1


def test_check_now_reaches_the_poll_of_a_running_bridge(tmp_path):
    """The wake-up mark the web page sets is the one the wellness check reads."""
    st, g, i = Store(tmp_path), Garmin(), WellnessIntervals()
    st.set_meta("wellness:since", "test")
    st.set_meta(f"wellness:final:{YESTERDAY}", "test")
    run(tmp_path, st, g, i, at(5, 0), throttle=True)
    g.sleep = g.readiness = True
    st.set_meta(polling.NOW_KEY, f"{at(5, 1).timestamp():.3f}")
    assert polling.due(SimpleNamespace(timezone=TZ), st, at(5, 1).timestamp() + 1, 300) == (True, "asked on the web page")
    assert run(tmp_path, st, g, i, at(5, 1), throttle=True)["morning"] == 1
    st.close()
