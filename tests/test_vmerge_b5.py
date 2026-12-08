"""Forum #252 (MedTechCD): Intervals has a second power stream of its own, "Power2" (secondary_power) – a head
unit recording two power meters fills it. Trainer power goes there now instead of the custom stream
TrainerPower (tested live 08.12.2026: written like any stream, the main power untouched). Rides where
0.13.0b2-b4 wrote the custom stream move over with the same button – one PUT, Power2 written and the custom
stream emptied, so both or neither. A Garmin ride with a Power2 of its own keeps it."""
from types import SimpleNamespace

from test_vmerge import Intervals, Ride, http_error
from test_vmerge_b4 import merged_without_power
from test_webui import call, csrf, env, page, signed_in  # noqa: F401  (fixtures)

from garmin_intervals_bridge import vmerge
from garmin_intervals_bridge.store import Store
from garmin_intervals_bridge.vmerge import (
    POWER2,
    TRAINER_POWER,
    add_trainer_power,
    merge_activity,
    merge_state,
    power_todo,
)


def make_legacy(i, st):
    """What 0.13.0b2-b4 left: trainer power in the custom stream TrainerPower."""
    data = [200 + k % 7 for k in range(2400)]
    i.put_streams("i100", [{"type": TRAINER_POWER, "custom": True, "data": data}])
    state = merge_state(st, "i100")
    vmerge._save_state(st, "i100", {**state, "streams": [*state["streams"], TRAINER_POWER]})
    return data


def legacy(tmp_path, delete=True):
    i, st = merged_without_power(tmp_path, delete=delete)
    return i, st, make_legacy(i, st)


def test_the_custom_stream_moves_into_power2_in_one_put(tmp_path):
    i, st, data = legacy(tmp_path)
    assert [(b["base"], b["custom"]) for b in power_todo(st)] == [("i100", True)]
    puts = len(i.puts)
    assert add_trainer_power("i100", i, st, apply=True) == "moved"
    assert len(i.puts) == puts + 1
    body = i.puts[-1][1]
    assert [(s["type"], bool(s.get("custom"))) for s in body] == [(POWER2, False), (TRAINER_POWER, True)]
    assert body[0]["data"] == data and body[1]["data"] == [None] * 2400        # emptied = removed
    assert TRAINER_POWER not in i.objs["i100"]["stream_types"] and POWER2 in i.objs["i100"]["stream_types"]
    state = merge_state(st, "i100")
    assert POWER2 in state["streams"] and TRAINER_POWER not in state["streams"] and state["trainer_power_moved"]
    assert "latlng" in state["streams"] and power_todo(st) == []
    assert add_trainer_power("i100", i, st, apply=True) == "nothing to add"


def test_a_dry_run_moves_nothing(tmp_path):
    i, st, _ = legacy(tmp_path)
    puts, before = len(i.puts), merge_state(st, "i100")
    assert add_trainer_power("i100", i, st, apply=False) == "planned"
    assert len(i.puts) == puts and merge_state(st, "i100") == before and power_todo(st)


def test_without_its_values_in_intervals_the_copy_gives_them(tmp_path):
    i, st, data = legacy(tmp_path)
    i.stream_data["i100"] = [s for s in i.stream_data["i100"] if s["type"] != TRAINER_POWER]
    assert add_trainer_power("i100", i, st, apply=True) == "moved"
    moved = i.puts[-1][1][0]["data"]
    assert moved != data and len(moved) == 2400 and any(isinstance(v, (int, float)) for v in moved)


def test_a_garmin_ride_with_a_power2_of_its_own_keeps_the_custom_stream(tmp_path):
    i, st, _ = legacy(tmp_path)
    i.objs["i100"]["stream_types"].append(POWER2)                  # its own, from the file
    puts = len(i.puts)
    assert add_trainer_power("i100", i, st, apply=True).startswith("kept: the Garmin ride has a Power2 of its own")
    assert len(i.puts) == puts and power_todo(st) == []
    assert TRAINER_POWER in merge_state(st, "i100")["streams"]


def test_a_refused_move_changes_nothing(tmp_path):
    i, st, _ = legacy(tmp_path)
    i.custom_put_error = http_error(422)
    try:
        add_trainer_power("i100", i, st, apply=True)
        raise AssertionError("expected the error")
    except Exception as exc:
        assert "422" in str(exc)
    assert TRAINER_POWER in merge_state(st, "i100")["streams"] and power_todo(st)


def test_a_reprocess_gets_power2_back(tmp_path):
    i, st = Intervals(Ride()), Store(tmp_path)
    merge_activity("i100", i, st, apply=True, trainer_power=True)
    i.reprocess("i100")
    out = merge_activity("i100", i, st, apply=True, trainer_power=True)
    assert out["outcome"] == "reapplied" and out["streams"][-1] == POWER2
    assert [s["type"] for s in i.puts[-1][1]] == [POWER2] and not i.created_items


def test_merge_virtual_trainer_power_moves_them(tmp_path):
    i, st, _ = legacy(tmp_path)
    on, m = SimpleNamespace(virtual_merge=True, virtual_merge_trainer_power=True), {}
    vmerge.merge_pass(on, i, st, None, None, apply=True, metrics=m)
    assert m == {} and TRAINER_POWER in merge_state(st, "i100")["streams"]   # not by itself
    vmerge.merge_pass(on, i, st, None, None, apply=True, metrics=m, power_merged=True)
    assert m == {"vmerge_already_merged": 1, "vmerge_trainer_power_moved": 1}


# ---- the page ----

def test_the_page_offers_the_move_and_the_button_does_it(page, env):  # noqa: F811
    i = Intervals(Ride())
    page.intervals_client = lambda *a, **k: i
    store = Store(page.settings().data_dir)
    try:
        merge_activity("i100", i, store, apply=True, trainer_power=False, delete_partner=True)
        make_legacy(i, store)
    finally:
        store.close()
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    text = call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna", "virtual_merge": "1",
                                            "virtual_merge_trainer_power": "1"}, cookie=cookie)[2]
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "1 have it in the custom stream Trainer power of an earlier beta" in text
    assert "now in the custom stream Trainer power" in text and "Trainer power into Power2 on this ride" in text
    text = call(page, "POST", "/settings/vmerge-power", {"csrf": csrf(text)}, cookie=cookie)[2]
    assert "moved: i100" in text and [s["type"] for s in i.puts[-1][1]] == [POWER2, TRAINER_POWER]
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "Trainer power into Power2" not in text
