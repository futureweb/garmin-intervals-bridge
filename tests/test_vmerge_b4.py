"""Forum #246-#248 (0.13.0b3 in use): trainer power ticked after "The past" had merged 18 months – those
rides got the route but no power, and running it again changes nothing (they count as merged). The
bridge kept a copy of every virtual ride, also of the ones deleted since: the power comes from there,
only when asked for (the page's button, `merge-virtual … --trainer-power`), never by ticking the box."""
from types import SimpleNamespace

from test_vmerge import Intervals, Ride, http_error
from test_webui import call, csrf, env, page, signed_in  # noqa: F401  (fixtures)

from garmin_intervals_bridge import vmerge
from garmin_intervals_bridge.store import Store
from garmin_intervals_bridge.vmerge import TRAINER_POWER, add_trainer_power, merge_activity, merge_state, powerless


def merged_without_power(tmp_path, ride=None, delete=True):
    ride = ride or Ride()
    i, st = Intervals(ride), Store(tmp_path)
    out = merge_activity("i100", i, st, apply=True, trainer_power=False, delete_partner=delete)
    assert out["outcome"] == "merged" and TRAINER_POWER not in out["streams"]
    if delete:
        assert out["delete"] == "deleted" and "i200" in i.deleted          # the virtual ride is gone
    return i, st


def test_power_comes_from_the_copy_on_disk_although_the_virtual_ride_is_deleted(tmp_path):
    i, st = merged_without_power(tmp_path)
    assert [b["base"] for b in powerless(st)] == ["i100"]
    puts = len(i.puts)
    assert add_trainer_power("i100", i, st, apply=True) == "added"
    body = i.puts[puts][1]
    assert len(i.puts) == puts + 1 and [s["type"] for s in body] == [TRAINER_POWER] and body[0]["custom"] is True
    assert len(body[0]["data"]) == 2400 and any(isinstance(v, (int, float)) for v in body[0]["data"])
    assert [c["content"]["code"] for c in i.created_items] == [TRAINER_POWER]          # the field, once
    assert TRAINER_POWER in merge_state(st, "i100")["streams"] and powerless(st) == []
    assert add_trainer_power("i100", i, st, apply=True) == "nothing to add"


def test_a_dry_run_only_says_so(tmp_path):
    i, st = merged_without_power(tmp_path)
    puts, before = len(i.puts), merge_state(st, "i100")
    assert add_trainer_power("i100", i, st, apply=False) == "planned"
    assert len(i.puts) == puts and merge_state(st, "i100") == before and powerless(st)


def test_a_virtual_ride_without_power_is_noted_and_not_offered_again(tmp_path):
    i, st = merged_without_power(tmp_path, Ride(partner_watts=False))
    assert add_trainer_power("i100", i, st, apply=True) == "none: the virtual ride has no power"
    assert powerless(st) == [] and not i.created_items


def test_no_copy_and_the_virtual_ride_deleted(tmp_path):
    i, st = merged_without_power(tmp_path)
    vmerge.archive_path(st, "i200").unlink()
    assert add_trainer_power("i100", i, st, apply=True) == "none: no copy of the virtual ride"
    assert powerless(st) == []


def test_without_a_copy_a_virtual_ride_still_in_intervals_gives_it(tmp_path):
    i, st = merged_without_power(tmp_path, delete=False)
    vmerge.archive_path(st, "i200").unlink()
    assert add_trainer_power("i100", i, st, apply=True) == "added"


def test_an_error_reading_the_virtual_ride_is_not_taken_for_none(tmp_path):
    i, st = merged_without_power(tmp_path, delete=False)
    vmerge.archive_path(st, "i200").unlink()
    real = i.activity
    i.activity = lambda iid: (_ for _ in ()).throw(http_error(500)) if iid == "i200" else real(iid)
    try:
        add_trainer_power("i100", i, st, apply=True)
        raise AssertionError("expected the error")
    except Exception as exc:
        assert "500" in str(exc)
    assert [b["base"] for b in powerless(st)] == ["i100"]                  # offered again next time


def test_ticking_the_box_later_adds_nothing_by_itself(tmp_path):
    i, st = merged_without_power(tmp_path)
    puts, m = len(i.puts), {}
    on = SimpleNamespace(virtual_merge=True, virtual_merge_trainer_power=True)
    vmerge.merge_pass(on, i, st, None, None, apply=True, metrics=m)
    assert len(i.puts) == puts and m == {}
    vmerge.merge_pass(on, i, st, None, None, apply=True, metrics=m, power_merged=True)    # merge-virtual --from
    assert m == {"vmerge_already_merged": 1, "vmerge_trainer_power_added": 1}
    assert [s["type"] for s in i.puts[-1][1]] == [TRAINER_POWER]


def test_merge_virtual_on_one_activity_adds_it(tmp_path):
    i, st = merged_without_power(tmp_path)
    out = merge_activity("i100", i, st, apply=True, trainer_power=True, power_merged=True)
    assert out["outcome"] == "already_merged" and out["trainer_power"] == "added"
    out = merge_activity("i100", i, st, apply=True, trainer_power=True)
    assert out["outcome"] == "already_merged" and "trainer_power" not in out


def test_a_refused_trainer_power_at_the_merge_is_not_recorded_as_written(tmp_path):
    ride = Ride()
    i, st = Intervals(ride), Store(tmp_path)
    i.custom_put_error = http_error(422)
    out = merge_activity("i100", i, st, apply=True, trainer_power=True)
    assert out["outcome"] == "merged" and out["result"]["trainer_power"].startswith("failed")
    assert TRAINER_POWER not in merge_state(st, "i100")["streams"]
    i.custom_put_error = None
    assert add_trainer_power("i100", i, st, apply=True) == "added"


# ---- the page ----

def test_the_page_offers_the_earlier_merges_and_the_button_adds_the_power(page, env):  # noqa: F811
    i = Intervals(Ride())
    page.intervals_client = lambda *a, **k: i
    store = Store(page.settings().data_dir)
    try:
        merge_activity("i100", i, store, apply=True, trainer_power=False, delete_partner=True)
    finally:
        store.close()
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "merged before trainer power was on" not in text               # the box is off: no offer
    text = call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna", "virtual_merge": "1",
                                            "virtual_merge_trainer_power": "1"}, cookie=cookie)[2]
    assert not any(s["type"] == TRAINER_POWER for _, body in i.puts for s in body)   # ticking adds nothing
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "1 ride got the route of its virtual ride without the stream Trainer power" in text
    assert 'href="https://intervals.icu/activities/i100"' in text and "(route from ZWIFT)" in text
    assert "Add trainer power to this ride" in text and 'action="/settings/vmerge-power"' in text
    text = call(page, "POST", "/settings/vmerge-power", {"csrf": csrf(text)}, cookie=cookie)[2]
    assert "added: i100" in text and [s["type"] for s in i.puts[-1][1]] == [TRAINER_POWER]
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "merged before trainer power was on" not in text


def test_the_power_button_does_nothing_while_trainer_power_is_off(page, env):  # noqa: F811
    i = Intervals(Ride())
    page.intervals_client = lambda *a, **k: i
    store = Store(page.settings().data_dir)
    try:
        merge_activity("i100", i, store, apply=True, trainer_power=False)
    finally:
        store.close()
    puts = len(i.puts)
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    text = call(page, "POST", "/settings/vmerge-power", {"csrf": csrf(text)}, cookie=cookie)[2]
    assert "Trainer power is off; nothing was added" in text and len(i.puts) == puts
