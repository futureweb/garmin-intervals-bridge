"""Forum #228 (the first test of the virtual-ride merge): deleting switched on after a merge leaves that
virtual ride – the page lists it with a button instead of deleting by itself; and a Windows task switched
off in Task Scheduler was shown as "starts when you log in: yes"."""
from types import SimpleNamespace

import pytest
import requests
from test_webui import call, csrf, env, page, signed_in  # noqa: F401  (fixtures)

from garmin_intervals_bridge import autostart, cli, vmerge, webui
from garmin_intervals_bridge.enrich import intervals_id_from, intervals_id_of
from garmin_intervals_bridge.store import Store

# ---- the page: virtual rides of merges made while deleting was off ----


class Rides:
    def __init__(self):
        self.deleted, self.comments = [], {}

    def activity(self, iid):
        if iid in self.deleted:
            response = requests.Response()
            response.status_code = 404
            raise requests.HTTPError("404", response=response)
        return {"id": iid, "stream_types": ["time", "watts", "latlng"]}

    def activity_messages(self, iid):
        return self.comments.get(iid, [])

    def update_activity(self, iid, fields):
        return {"id": iid}

    def delete_activity(self, iid):
        self.deleted.append(iid)


def merged(ui, base, partner, device="RideCave"):
    store = Store(ui.settings().data_dir)
    vmerge.save_track(store, partner, vmerge.Track(ts=[1.0, 2.0], series={}, origin="intervals"), {})
    vmerge._save_state(store, base, {"partner": partner, "device": device, "at": 1.0})
    store.set_meta(vmerge.PARTNER_KEY + partner, base)
    store.close()


def test_virtual_rides_merged_before_deleting_was_on_are_deleted_only_from_the_button(page, env):  # noqa: F811
    rides = Rides()
    page.intervals_client = lambda *a, **k: rides
    merged(page, "i100", "i200")
    merged(page, "i101", "i201", device="ZWIFT")
    rides.comments["i201"] = [{"content": "great ride"}]
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "merged before deleting was on" not in text                   # deleting off: no offer
    text = call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna", "virtual_merge": "1",
                                            "virtual_merge_delete": "1"}, cookie=cookie)[2]
    assert rides.deleted == []                                           # ticking the box deletes nothing
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "2 virtual rides whose route is already in the Garmin activity are still in Intervals" in text
    assert 'href="https://intervals.icu/activities/i200"' in text and "(RideCave)" in text
    assert "Delete these 2 virtual rides" in text and 'action="/settings/vmerge-delete"' in text
    text = call(page, "POST", "/settings/vmerge-delete", {"csrf": csrf(text)}, cookie=cookie)[2]
    assert rides.deleted == ["i200"]
    assert "deleted: i200" in text and "kept: it has comments: i201" in text
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "merged before deleting was on" not in text                   # done; the commented one stays for good


def test_the_delete_button_does_nothing_while_deleting_is_off(page, env):  # noqa: F811
    rides = Rides()
    page.intervals_client = lambda *a, **k: rides
    merged(page, "i100", "i200")
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    text = call(page, "POST", "/settings/vmerge-delete", {"csrf": csrf(text)}, cookie=cookie)[2]
    assert "Deleting virtual rides is off; nothing was deleted" in text and rides.deleted == []


# ---- Windows: a task switched off in Task Scheduler ----

XML_ON = ('<?xml version="1.0" encoding="UTF-16"?>\n<Task><Triggers><LogonTrigger><Enabled>true</Enabled>'
          '</LogonTrigger></Triggers><Settings><StartWhenAvailable>true</StartWhenAvailable>'
          '<Enabled>true</Enabled></Settings></Task>')
XML_OFF = XML_ON.replace("<Enabled>true</Enabled></Settings>", "<Enabled>false</Enabled></Settings>")
LISTED = "Hostname: PC\nTaakNaam: \\Garmin Intervals Bridge\nStatus: Uitgeschakeld"     # a Dutch Windows


def windows(tmp_path, home, xml):
    def run(cmd):
        if "/XML" in cmd:
            if isinstance(xml, Exception):
                raise xml
            return SimpleNamespace(stdout=xml)
        return SimpleNamespace(stdout=LISTED)
    return autostart.status(tmp_path / ".env", runner=run, home=home, kind="windows")


def test_a_task_switched_off_in_task_scheduler_is_told_apart_in_every_language(tmp_path, _empty_home):
    assert windows(tmp_path, _empty_home, XML_ON)["enabled"] is True
    off = windows(tmp_path, _empty_home, XML_OFF)
    assert off["installed"] is True and off["enabled"] is False
    assert windows(tmp_path, _empty_home, "\x00".join(XML_OFF))["enabled"] is False     # UTF-16 read byte by byte
    trigger_off = XML_ON.replace("<LogonTrigger><Enabled>true", "<LogonTrigger><Enabled>false")
    assert windows(tmp_path, _empty_home, trigger_off)["enabled"] is True               # only the task's own switch
    unknown = windows(tmp_path, _empty_home, RuntimeError("access denied"))
    assert unknown["installed"] is True and unknown["enabled"] is None                  # as before: "yes"
    linux = autostart.status(tmp_path / ".env", runner=lambda cmd: SimpleNamespace(stdout="active"),
                             home=_empty_home, kind="linux")
    assert "enabled" not in linux


def test_the_page_says_a_switched_off_task_does_not_start_and_offers_no_restart(page, env, monkeypatch):  # noqa: F811
    state = {"installed": True, "enabled": False, "kind": "windows", "detail": ""}
    monkeypatch.setattr(webui.autostart, "status", lambda env_file: state)
    cookie = signed_in(page)
    text = call(page, "GET", "/", cookie=cookie)[2]
    assert "switched off in Task Scheduler" in text and "<code>autostart</code> switches it on again" in text
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    saved = call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna"}, cookie=cookie)[2]
    assert "Saved." in saved and "Restart the background bridge now" not in saved
    state["enabled"] = True
    text = call(page, "GET", "/", cookie=cookie)[2]
    assert "switched off in Task Scheduler" not in text
    saved = call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna"}, cookie=cookie)[2]
    assert "Restart the background bridge now" in saved


# ---- the Garmin Connect link, pasted where the Intervals one belongs (forum #230) ----

LINK = "https://connect.garmin.com/modern/activity/25280441183"


class Listed:
    def __init__(self):
        self.lists = 0

    def activities(self, start, end, fields=None, limit=None):
        self.lists += 1
        return [{"id": "i5", "external_id": "111"}, {"id": "i217873607", "external_id": "25280441183"}]


def test_a_garmin_connect_link_finds_the_intervals_activity_that_came_from_it(tmp_path):
    with pytest.raises(ValueError, match="Garmin Connect link; give its Intervals link"):
        intervals_id_from(LINK)                                          # the commands without the lookup say so
    store, listed = Store(tmp_path), Listed()
    assert intervals_id_of(LINK, store, listed) == "i217873607" and listed.lists == 1
    assert intervals_id_of("https://intervals.icu/activities/i42", store, listed) == "i42" and listed.lists == 1
    store.record_enrichment("25280441183", "i217873607", "sha", [], [])
    assert intervals_id_of(LINK + "?share=1", store, listed) == "i217873607" and listed.lists == 1   # known: no request
    with pytest.raises(ValueError, match="No Intervals activity of the last 90 days came from Garmin activity 999"):
        intervals_id_of("https://connect.garmin.com/modern/activity/999", store, listed)
    store.close()


def test_merge_virtual_takes_the_garmin_connect_link(tmp_path, monkeypatch, capsys):
    import json

    from test_vmerge import Intervals, Ride
    i = Intervals(Ride(clock=4))
    i.objs["i100"]["external_id"] = "25280441183"
    for name, value in (("BRIDGE_DATA_DIR", str(tmp_path)), ("GARMIN_TOKEN_DIR", str(tmp_path / "tokens")),
                        ("INTERVALS_API_KEY", "not-a-real-key"), ("BRIDGE_TIMEZONE", "Europe/Vienna")):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(cli, "IntervalsClient", lambda *a, **k: i)
    assert cli.main(["merge-virtual", LINK]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["intervals_id"] == "i100" and out["outcome"] == "planned"
