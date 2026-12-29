"""The web page: access (key, password, host, CSRF), Garmin sign-in with MFA, settings, actions, log."""
import http.client
import json
import re
import threading
import time
from datetime import date
from urllib.parse import urlencode

import pytest
import requests

from garmin_intervals_bridge import config, notices, webui
from garmin_intervals_bridge.store import Store


class FakeIntervals:
    def __init__(self, key, athlete_id="0"):
        self.key = key

    def athlete(self):
        if self.key not in ("k", "new-key"):
            response = requests.Response()
            response.status_code = 401
            raise requests.HTTPError("401", response=response)
        return {"name": "Ann"}


GARMIN_PASSWORD = "Garmin-Secret-7f3k"        # distinctive: a random CSRF token never contains it


class FakeGarmin:
    def __init__(self, token_dir, delay):
        self.token_dir = token_dir

    def start_login(self, email, password):
        assert password == GARMIN_PASSWORD and email == "ann@example.com"
        return "mfa"

    def finish_login(self, code):
        if code != "123456":
            raise RuntimeError("wrong code")
        self.token_dir.mkdir(parents=True, exist_ok=True)
        (self.token_dir / "garmin_tokens.json").write_text("{}")


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text("INTERVALS_API_KEY=k\nBRIDGE_TIMEZONE=Europe/Vienna\nBRIDGE_LOG_FILE=bridge.log\n")
    monkeypatch.setenv("BRIDGE_ENV_FILE", str(path))
    for name in ("INTERVALS_API_KEY", "BRIDGE_TIMEZONE", "BRIDGE_DATA_DIR", "GARMIN_TOKEN_DIR", "BRIDGE_LOG_FILE",
                 "BRIDGE_IMREADY4_ENABLED", "BRIDGE_HRVTREND_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(webui.autostart, "platform", lambda: "linux")
    monkeypatch.setattr(webui.autostart, "status", lambda env: {"installed": False, "kind": "linux", "detail": ""})
    config.Settings.from_env().ensure_data_dir()
    return path


def serve(ui):
    server = webui.make_server(ui)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def page(env):
    ui = webui.UI(host="127.0.0.1", port=0, key="the-key", intervals_client=FakeIntervals, garmin_source=FakeGarmin,
                  release_check=lambda: None)
    server = serve(ui)
    yield ui
    server.shutdown()
    server.server_close()


def call(ui, method, path, body=None, cookie=None, host=None, origin=None):
    conn = http.client.HTTPConnection("127.0.0.1", ui.port, timeout=10)
    headers = {"Host": host or f"127.0.0.1:{ui.port}"}
    if cookie:
        headers["Cookie"] = cookie
    if origin:
        headers["Origin"] = origin
    data = None
    if body is not None:
        data = urlencode(body).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    conn.request(method, path, body=data, headers=headers)
    response = conn.getresponse()
    text = response.read().decode()
    conn.close()
    return response.status, {k.lower(): v for k, v in response.getheaders()}, text


def signed_in(ui):
    status, headers, _ = call(ui, "GET", "/?key=the-key")
    assert status == 303 and headers["location"] == "/"
    cookie = headers["set-cookie"].split(";", 1)[0]
    assert "HttpOnly" in headers["set-cookie"] and "SameSite=Strict" in headers["set-cookie"]
    return cookie


def csrf(text):
    return re.search(r'name="csrf" value="([^"]+)"', text).group(1)


def test_the_page_opens_only_with_the_key_from_the_terminal(page):
    assert call(page, "GET", "/")[0] == 403
    assert call(page, "GET", "/?key=wrong")[0] == 403
    cookie = signed_in(page)
    status, headers, text = call(page, "GET", "/", cookie=cookie)
    assert status == 200 and "Status" in text and "Not running" in text
    assert "default-src 'none'" in headers["content-security-policy"] and headers["cache-control"] == "no-store"
    assert headers["x-frame-options"] == "DENY"


def test_a_foreign_host_name_is_refused_dns_rebinding(page):
    cookie = signed_in(page)
    assert call(page, "GET", "/", cookie=cookie, host=f"evil.example:{page.port}")[0] == 403
    assert call(page, "GET", "/", cookie=cookie, host=f"localhost:{page.port}")[0] == 200


def test_forms_need_their_token_and_this_origin(page, env):
    cookie = signed_in(page)
    form = {"timezone": "Europe/Dublin"}
    assert call(page, "POST", "/settings", form, cookie=cookie)[0] == 403                     # no token
    token = csrf(call(page, "GET", "/settings", cookie=cookie)[2])
    assert call(page, "POST", "/settings", {**form, "csrf": token}, cookie=cookie,
                origin="https://evil.example")[0] == 403
    assert "Europe/Vienna" in env.read_text()                                               # nothing changed


def test_garmin_sign_in_with_mfa_ends_the_login_episode(page, env):
    settings = config.Settings.from_env()
    store = Store(settings.data_dir)
    store.set_meta(notices.LOGIN_NOTE_KEY, "2026-10-12")                  # the calendar note is out
    store.close()
    cookie = signed_in(page)
    text = call(page, "GET", "/", cookie=cookie)[2]
    assert "sign-in needed" in text
    token = csrf(call(page, "GET", "/garmin", cookie=cookie)[2])
    status, _, text = call(page, "POST", "/garmin", {"csrf": token, "email": "ann@example.com", "password": GARMIN_PASSWORD},
                           cookie=cookie)
    assert status == 200 and 'name="code"' in text and GARMIN_PASSWORD not in text            # never echoed
    text = call(page, "POST", "/garmin/mfa", {"csrf": token, "code": "000000"}, cookie=cookie)[2]
    assert "did not accept the code" in text and 'name="code"' in text                   # try again
    text = call(page, "POST", "/garmin/mfa", {"csrf": token, "code": "123456"}, cookie=cookie)[2]
    assert "Signed in" in text
    store = Store(settings.data_dir)
    assert not store.get_meta(notices.LOGIN_NOTE_KEY) and store.meta_updated("garmin_last_ok")
    store.close()


def test_a_slow_garmin_sign_in_shows_a_page_that_waits_for_it(page, env, monkeypatch):
    gate = threading.Event()

    class SlowGarmin(FakeGarmin):
        def start_login(self, email, password):
            gate.wait(10)
            return super().start_login(email, password)

    page.garmin_source = SlowGarmin
    monkeypatch.setattr(webui, "GARMIN_WAIT", 0.05)
    cookie = signed_in(page)
    token = csrf(call(page, "GET", "/garmin", cookie=cookie)[2])
    status, headers, _ = call(page, "POST", "/garmin", {"csrf": token, "email": "ann@example.com",
                                                        "password": GARMIN_PASSWORD}, cookie=cookie)
    assert status == 303 and headers["location"] == "/garmin"            # a GET to reload, never the form again
    text = call(page, "GET", "/garmin", cookie=cookie)[2]
    assert "Signing in to Garmin Connect" in text and 'http-equiv=refresh' in text and GARMIN_PASSWORD not in text
    assert call(page, "POST", "/garmin", {"csrf": token, "email": "x@example.com", "password": "x"},
                cookie=cookie)[0] == 303                                 # one sign-in at a time
    gate.set()
    for _ in range(100):
        text = call(page, "GET", "/garmin", cookie=cookie)[2]
        if "Signing in" not in text:
            break
        time.sleep(0.05)
    assert "accepted the e-mail and password" in text and 'name="code"' in text and "http-equiv" not in text
    assert 'name="code"' in call(page, "GET", "/garmin", cookie=cookie)[2]   # a reload keeps asking for the code


def test_two_requests_at_once_start_one_sign_in_and_take_its_answer_once(page):
    session = webui.Session()
    job = page._garmin_start(session, "password", lambda: (None, "ok"))
    assert job.done.wait(5)
    page._garmin_take(session, job)                                     # the first reload answers
    with pytest.raises(webui.Reply) as second:
        page._garmin_take(session, job)                                 # the other one shows the page anew
    assert second.value.status == 303 and session.garmin_job is None
    gate = threading.Event()
    page._garmin_start(session, "password", lambda: gate.wait(5))
    with pytest.raises(webui.Reply):
        page._garmin_start(session, "password", lambda: None)          # a second click while Garmin answers
    gate.set()


def test_settings_are_saved_and_the_key_is_checked_but_never_shown(page, env):
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "Europe/Vienna" in text and "INTERVALS_API_KEY" not in text and 'value="k"' not in text
    token = csrf(text)
    text = call(page, "POST", "/settings", {"csrf": token, "timezone": "Atlantis"}, cookie=cookie)[2]
    assert "is not a time zone name" in text
    text = call(page, "POST", "/settings", {"csrf": token, "timezone": "Europe/Dublin", "api_key": "bad"},
                cookie=cookie)[2]
    assert "did not accept this key" in text and "Europe/Vienna" in env.read_text()
    text = call(page, "POST", "/settings", {"csrf": token, "timezone": "Europe/Dublin", "imready4": "1",
                                            "api_key": "new-key"}, cookie=cookie)[2]
    assert "Saved" in text and "new-key" not in text
    values = config.parse_env_file(env)
    assert values["BRIDGE_TIMEZONE"] == "Europe/Dublin" and values["INTERVALS_API_KEY"] == "new-key"
    assert values["BRIDGE_IMREADY4_ENABLED"] == "true" and values["BRIDGE_HRVTREND_ENABLED"] == "false"
    assert values["BRIDGE_LOG_FILE"] == "bridge.log"                                     # other lines kept


def test_settings_from_a_container_are_shown_not_edited(page, env, monkeypatch, tmp_path):
    monkeypatch.setattr(webui.autostart, "platform", lambda: "container")
    monkeypatch.delenv("BRIDGE_ENV_FILE")
    monkeypatch.chdir(tmp_path / "data")
    monkeypatch.setenv("INTERVALS_API_KEY", "k")
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "container" in text and "<form" not in text


def test_the_log_page_shows_the_end_of_the_log_escaped(page, env):
    (env.parent / "bridge.log").write_text("".join(f"line {n}\n" for n in range(500)) + "<script>x</script>\n")
    cookie = signed_in(page)
    text = call(page, "GET", "/log", cookie=cookie)[2]
    assert "line 499" in text and "line 100\n" not in text and "&lt;script&gt;" in text and "<script>" not in text


def test_gear_applies_exactly_the_plan_that_was_shown(page, env, monkeypatch):
    shown = {"policy": "intervals", "activities": 1, "without_gear_info": 0, "pairs": {}, "unpaired": {},
             "create": [], "assign": [{"garmin": "Bike", "target": "b1", "intervals": None, "type": "Ride",
                                       "day": "2026-10-11", "km": 40.0, "reason": "gap", "intervals_id": "i1"}],
             "kept": [], "intervals_only": {}, "skipped": {}, "_names": {"b1": "Bike"}}
    applied = []
    monkeypatch.setattr(webui, "build_gear_plan", lambda *a, **k: shown)
    monkeypatch.setattr(webui, "apply_gear_plan",
                        lambda plan, iv: applied.append(plan) or {"written": 1, "created": [], "failed": 0, "ids": {}})
    cookie = signed_in(page)
    token = csrf(call(page, "GET", "/actions", cookie=cookie)[2])
    assert "Show the plan first" in call(page, "POST", "/actions/gear-apply", {"csrf": token}, cookie=cookie)[2]
    text = call(page, "POST", "/actions/gear", {"csrf": token, "create": "1"}, cookie=cookie)[2]
    assert "Apply this plan" in text and "Bike" in text and not applied
    text = call(page, "POST", "/actions/gear-apply", {"csrf": token}, cookie=cookie)[2]
    assert applied == [shown] and "1 activities" in text
    settings = config.Settings.from_env()
    store = Store(settings.data_dir)
    assert webui.load_gear_config(store)["create"] is True
    store.close()


def test_password_mode_for_a_page_on_the_network(env, monkeypatch):
    with pytest.raises(ValueError, match="BRIDGE_UI_PASSWORD"):
        webui.check("0.0.0.0", None, in_run=False)
    with pytest.raises(ValueError, match="8 characters"):
        webui.check("0.0.0.0", "short", in_run=False)
    with pytest.raises(ValueError, match="placeholder"):
        webui.check("0.0.0.0", webui.PLACEHOLDER, in_run=True)                # what the templates ship
    with pytest.raises(ValueError, match="next to `run`"):
        webui.check("127.0.0.1", None, in_run=True)                      # never a key in a log file
    monkeypatch.setattr(webui.time, "sleep", lambda s: None)
    ui = webui.UI(host="127.0.0.1", port=0, password="long enough", in_run=True, intervals_client=FakeIntervals,
                  garmin_source=FakeGarmin, release_check=lambda: None)
    server = serve(ui)
    try:
        status, headers, _ = call(ui, "GET", "/")
        assert status == 303 and headers["location"] == "/login"
        assert "Wrong password" in call(ui, "POST", "/login", {"password": "nope"})[2]
        status, headers, _ = call(ui, "POST", "/login", {"password": "long enough"})
        assert status == 303
        cookie = headers["set-cookie"].split(";", 1)[0]
        assert "Waiting for the Garmin sign-in" in call(ui, "GET", "/", cookie=cookie)[2]    # runs, no session yet
        assert call(ui, "GET", "/logout", cookie=cookie)[0] == 303
        assert call(ui, "GET", "/", cookie=cookie)[0] == 303                        # signed out
    finally:
        server.shutdown()
        server.server_close()


def test_home_assistant_options_file(tmp_path, monkeypatch):
    options = tmp_path / "options.json"
    options.write_text(json.dumps({"intervals_api_key": "from-ha", "timezone": "Europe/Berlin", "imready4": True,
                                   "ui_password": ""}))
    monkeypatch.delenv("INTERVALS_API_KEY", raising=False)
    monkeypatch.delenv("BRIDGE_TIMEZONE", raising=False)
    monkeypatch.setenv("BRIDGE_IMREADY4_ENABLED", "false")                      # set already: wins
    assert config.load_options_file(options) == ["INTERVALS_API_KEY", "BRIDGE_TIMEZONE"]
    assert config._flag("BRIDGE_IMREADY4_ENABLED") is False


def test_ui_port_setting(monkeypatch):
    monkeypatch.setenv("BRIDGE_UI_PORT", "8765")
    assert config._port("BRIDGE_UI_PORT") == 8765
    monkeypatch.setenv("BRIDGE_UI_PORT", "http")
    with pytest.raises(ValueError, match="port number"):
        config._port("BRIDGE_UI_PORT")


def test_a_web_sign_in_ends_the_wait_but_a_rate_limit_never_does(monkeypatch):
    from garmin_intervals_bridge import cli
    from garmin_intervals_bridge.garmin import GarminBlocked, GarminLoginNeeded
    notices.SIGNED_IN.set()                                   # an old sign-in must not count
    timer = threading.Timer(0.2, notices.SIGNED_IN.set)
    timer.start()
    assert cli.wait_after_block(GarminLoginNeeded("login needed"), seconds=5) is True
    slept = []
    monkeypatch.setattr(cli.time, "sleep", slept.append)
    notices.SIGNED_IN.set()
    assert cli.wait_after_block(GarminBlocked("429"), seconds=900) is False and slept == [900]
    notices.SIGNED_IN.clear()


def test_alerts_are_set_on_the_settings_page_and_tested(page, env, monkeypatch):
    tested = []
    monkeypatch.setattr(webui.alerts, "test", lambda s: tested.append(s.alert_email) or {"e-mail": "sent",
                                                                                       "push": "HTTP 502"})
    cookie = signed_in(page)
    token = csrf(call(page, "GET", "/settings", cookie=cookie)[2])
    form = {"csrf": token, "timezone": "Europe/Vienna", "alert_email": "ann@gmail.com",
            "smtp_password": "abcd efgh ijkl mnop", "push": "1"}
    text = call(page, "POST", "/settings", form, cookie=cookie)[2]
    assert "Saved" in text and "abcd efgh" not in text and "app password" in text          # Gmail's hint
    values = config.parse_env_file(env)
    assert values["BRIDGE_ALERT_EMAIL"] == "ann@gmail.com" and values["BRIDGE_SMTP_PASSWORD"] == "abcd efgh ijkl mnop"
    topic = values["BRIDGE_NTFY_URL"]
    assert topic.startswith("https://ntfy.sh/garmin-bridge-") and topic in text           # to subscribe to
    text = call(page, "POST", "/settings/test", {"csrf": token}, cookie=cookie)[2]
    assert tested == ["ann@gmail.com"] and "e-mail: sent" in text and "push: HTTP 502" in text
    # saved again without a password: the password stays; push off clears the topic
    call(page, "POST", "/settings", {**form, "smtp_password": "", "push": ""}, cookie=cookie)
    values = config.parse_env_file(env)
    assert values["BRIDGE_SMTP_PASSWORD"] == "abcd efgh ijkl mnop" and values["BRIDGE_NTFY_URL"] == ""


def test_one_activity_again_shows_what_it_gets_then_writes(page, env, monkeypatch):
    calls = []
    monkeypatch.setattr(webui, "resolve_one", lambda iv, ref: ("42", "i42") if "i42" in ref else
                        (_ for _ in ()).throw(ValueError("Intervals activity i9 did not come from Garmin")))

    def enrich(gid, garmin, iv, store, *, apply, intervals_id, refresh_own, recheck):
        calls.append((gid, intervals_id, apply, refresh_own, recheck))
        return {"outcome": "enriched" if apply else "planned",
                "fields": {"writes": {"AerobicEffect": 3.2}}, "streams": {"writes": [{"type": "Stamina"}]}}
    monkeypatch.setattr(webui, "enrich_activity", enrich)
    cookie = signed_in(page)
    token = csrf(call(page, "GET", "/actions", cookie=cookie)[2])
    assert "did not come from Garmin" in call(page, "POST", "/actions/enrich", {"csrf": token, "activity": "i9"},
                                              cookie=cookie)[2]
    text = call(page, "POST", "/actions/enrich", {"csrf": token, "activity": "https://intervals.icu/activities/i42"},
                cookie=cookie)[2]
    assert "AerobicEffect" in text and "Stamina" in text and "Write these values" in text
    assert calls == [("42", "i42", False, True, True)]
    text = call(page, "POST", "/actions/enrich-apply", {"csrf": token}, cookie=cookie)[2]
    assert calls[-1] == ("42", "i42", True, True, True) and "written" in text
    assert "Choose the activity first" in call(page, "POST", "/actions/enrich-apply", {"csrf": token},
                                               cookie=cookie)[2]


def test_check_now_on_the_status_page(page, env):
    from garmin_intervals_bridge import polling
    cookie = signed_in(page)
    text = call(page, "GET", "/", cookie=cookie)[2]
    assert "New activities" in text and "every 5 min" in text and "Check now" in text
    polling.POLL_NOW.clear()
    text = call(page, "POST", "/poll-now", {"csrf": csrf(text)}, cookie=cookie)[2]
    assert "looks for new activities within a minute" in text and polling.POLL_NOW.is_set()
    assert "Last night's values, if they are not in yet, are asked for too" in text
    polling.POLL_NOW.clear()
    st = Store(config.Settings.from_env().data_dir)
    assert polling.due(config.Settings.from_env(), st, float(st.get_meta(polling.NOW_KEY)), 300) == (
        True, "asked on the web page")
    st.close()


def test_when_to_look_is_set_on_the_settings_page(page, env):
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "Looking for new activities" in text and "Beta: learn when my activities usually end" in text
    form = {"csrf": csrf(text), "timezone": "Europe/Vienna"}
    for wrong, says in (({"poll_hours": "7-"}, "is no range"), ({"poll_minutes": "soon"}, "is no number"),
                        ({"poll_minutes": "2", "poll_quiet_minutes": "1"}, "only look less often"),
                        ({"poll_minutes": "0.2"}, "between 1 and 1440")):
        text = call(page, "POST", "/settings", {**form, **wrong}, cookie=cookie)[2]
        assert says in text and "nothing was changed" in text
    assert "BRIDGE_POLL" not in env.read_text()
    text = call(page, "POST", "/settings", {**form, "poll_minutes": "1", "poll_hours": "7-23",
                                            "poll_quiet_minutes": "30", "poll_adaptive": "1"}, cookie=cookie)[2]
    assert "Saved" in text
    values = config.parse_env_file(env)
    assert (values["BRIDGE_POLL_SECONDS"], values["BRIDGE_POLL_HOURS"], values["BRIDGE_POLL_QUIET_SECONDS"],
            values["BRIDGE_POLL_MODE"]) == ("60", "7-23", "1800", "adaptive")
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert 'name="poll_minutes" value="1"' in text and 'name="poll_quiet_minutes" value="30"' in text
    assert 'name="poll_hours" value="7-23"' in text and 'name="poll_adaptive" value="1" checked' in text


def test_how_to_swap_is_set_on_the_settings_page(page, env):
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert 'name="swap_method"' in text and '<option value="replace" selected>' in text
    call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna", "swap": "1",
                                     "swap_method": "upload"}, cookie=cookie)
    values = config.parse_env_file(env)
    assert values["BRIDGE_SWAP"] == "true" and values["BRIDGE_SWAP_METHOD"] == "upload"



def test_virtual_rides_are_merged_when_the_settings_page_says_so(page, env):
    cookie = signed_in(page)
    text = call(page, "GET", "/settings", cookie=cookie)[2]
    assert 'name="virtual_merge"' in text and 'name="virtual_merge_trainer_power"' in text
    call(page, "POST", "/settings", {"csrf": csrf(text), "timezone": "Europe/Vienna", "virtual_merge": "1",
                                     "virtual_merge_delete": "1"}, cookie=cookie)
    values = config.parse_env_file(env)
    assert values["BRIDGE_VIRTUAL_MERGE"] == "true" and values["BRIDGE_VIRTUAL_MERGE_DELETE"] == "true"
    assert values["BRIDGE_VIRTUAL_MERGE_TRAINER_POWER"] == "false"

# ---- after an update: the page that still runs the old version says so ----

def test_a_page_older_than_what_is_installed_says_so(page, monkeypatch, a_release):
    monkeypatch.setattr(webui, "installed_version", lambda: "99.0.0")
    text = call(page, "GET", "/", cookie=signed_in(page))[2]
    assert "This page still runs" in text and "99.0.0 is installed" in text
    assert "Ctrl+C in the window where it runs" in text and " ui</code> again" in text
    monkeypatch.setattr(webui, "installed_version", lambda: "0.1.1")    # an editable install's stale number
    assert "This page still runs" not in call(page, "GET", "/", cookie=signed_in(page))[2]


def test_the_update_hint_names_the_steps_and_the_bridges_own_version_shows(page, monkeypatch):
    monkeypatch.setenv("BRIDGE_UPDATE_CHECK", "true")
    monkeypatch.setattr(webui, "installed_version", lambda: None)
    page.release_check = lambda: notices.Release(latest="99.0.0")
    store = Store(page.settings().data_dir)
    store.record_run("watch", {})
    assert store.recent_runs(1)[-1]["metrics"]["version"] == webui.__version__     # each run says which version
    store.db.execute("INSERT INTO runs (command, started, metrics) VALUES ('watch', ?, ?)",
                     (time.time() + 1, json.dumps({"version": "0.11.2"})))
    store.db.commit()
    store.close()
    text = call(page, "GET", "/", cookie=signed_in(page))[2]
    assert "Version 99.0.0 is out" in text and "-m pip install --upgrade garmin-intervals-bridge</code>" in text
    assert " autostart</code> (restarts the background bridge)" in text and "this page: Ctrl+C" in text
    assert "the bridge's last run: 0.11.2" in text


def test_a_release_can_be_skipped_on_the_page_and_told_again(page, monkeypatch, a_release):
    monkeypatch.setenv("BRIDGE_UPDATE_CHECK", "true")
    monkeypatch.setattr(webui, "installed_version", lambda: None)
    page.release_check = lambda: notices.Release(latest="99.0.0")
    cookie = signed_in(page)
    text = call(page, "GET", "/", cookie=cookie)[2]
    assert "Version 99.0.0 is out" in text and notices.RELEASE_URL.format("99.0.0") in text
    assert 'action="/update/skip"' in text and 'name="version" value="99.0.0"' in text
    assert call(page, "POST", "/update/skip", {"version": "99.0.0", "csrf": csrf(text)}, cookie=cookie)[0] == 200
    text = call(page, "GET", "/", cookie=cookie)[2]
    assert "Version 99.0.0 is out" not in text
    settings = call(page, "GET", "/settings", cookie=cookie)[2]
    assert "Skipped: 99.0.0" in settings and 'action="/update/unskip"' in settings
    page._update = (0.0, None)
    page.release_check = lambda: notices.Release(latest="99.0.1")             # a newer one is told again
    assert "Version 99.0.1 is out" in call(page, "GET", "/", cookie=cookie)[2]
    assert call(page, "POST", "/update/skip", {"version": "<b>", "csrf": csrf(settings)}, cookie=cookie)[0] == 400
    assert call(page, "POST", "/update/unskip", {"csrf": csrf(settings)}, cookie=cookie)[0] == 200
    assert "Skipped:" not in call(page, "GET", "/settings", cookie=cookie)[2]


def test_a_withdrawn_version_shows_on_the_page_even_when_skipped(page, monkeypatch, a_release):
    monkeypatch.setenv("BRIDGE_UPDATE_CHECK", "true")
    monkeypatch.setattr(webui, "installed_version", lambda: None)
    store = Store(page.settings().data_dir)
    notices.skip(store, "1.2.4")
    store.close()
    page.release_check = lambda: notices.Release(latest="1.2.4", withdrawn="breaks <the> gear sync")
    text = call(page, "GET", "/", cookie=signed_in(page))[2]
    assert "This version (1.2.3) was withdrawn" in text and "(breaks &lt;the&gt; gear sync)" in text
    assert "Go to 1.2.4" in text and "install --upgrade garmin-intervals-bridge" in text
    page._update = (0.0, None)
    page.release_check = lambda: notices.Release(latest="1.2.2", withdrawn="")
    text = call(page, "GET", "/", cookie=signed_in(page))[2]
    assert "Go back to 1.2.2" in text and "install garmin-intervals-bridge==1.2.2" in text


def test_a_container_waiting_for_its_image_asks_again_within_the_hour(page, monkeypatch):
    monkeypatch.setenv("BRIDGE_UPDATE_CHECK", "true")
    answers = [notices.Release(waiting="99.0.0"), notices.Release(latest="99.0.0")]
    page.release_check = lambda: answers.pop(0)
    assert page.update_available() == notices.Release(waiting="99.0.0")
    assert page.update_available() == notices.Release(waiting="99.0.0")      # cached ...
    page._update = (time.time() - 3601, page._update[1])
    assert page.update_available() == notices.Release(latest="99.0.0")      # ... for an hour, not a day


def test_ui_says_when_its_port_is_taken(capsys):
    import socket
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen(1)
    try:
        assert webui.serve(port=taken.getsockname()[1], open_browser=False) == 1
    finally:
        taken.close()
    assert "is in use – most likely by a page of the bridge that is still open" in capsys.readouterr().err


# ---- a sign-in Garmin did not let through is not a wrong password ----

class GarminConnectConnectionError(Exception):
    pass


class GarminConnectAuthenticationError(Exception):
    pass


def test_a_sign_in_garmin_did_not_let_through_says_why_not_password(page):
    from garmin_intervals_bridge.garmin import sign_in_problem
    exhausted = GarminConnectConnectionError("All login strategies exhausted: portal+requests failed: 403 for "
                                             "https://sso.garmin.com/sso/signin?ticket=ST-secret")
    text = sign_in_problem(exhausted)
    assert "not about your password" in text and "All login strategies exhausted" in text
    assert "ST-secret" not in text and "wait an hour" in text
    assert sign_in_problem(GarminConnectAuthenticationError("401")) == "Garmin did not accept this e-mail and password."

    class Refused(FakeGarmin):
        def start_login(self, email, password):
            raise exhausted
    page.garmin_source = Refused
    cookie = signed_in(page)
    token = csrf(call(page, "GET", "/garmin", cookie=cookie)[2])
    status, _, text = call(page, "POST", "/garmin", {"csrf": token, "email": "ann@example.com",
                                                     "password": GARMIN_PASSWORD}, cookie=cookie)
    for _ in range(100):                          # a quick answer comes at once, a slow one on the waiting page
        if status != 303 and "Signing in" not in text:
            break
        status, _, text = call(page, "GET", "/garmin", cookie=cookie)
        time.sleep(0.05)
    assert "Garmin did not let the sign-in through" in text and "not about your password" in text
    assert "ST-secret" not in text and GARMIN_PASSWORD not in text


def test_setup_says_what_the_garmin_sign_in_was_about():
    from types import SimpleNamespace

    from garmin_intervals_bridge import wizard

    class Source:
        def __init__(self, token_dir, delay):
            pass

        def login(self, interactive):
            if not interactive:
                raise wizard.GarminLoginNeeded("no session")
            raise GarminConnectConnectionError("All login strategies exhausted: mobile+cffi failed")
    said = []
    p = SimpleNamespace(say=said.append)
    settings = SimpleNamespace(token_dir="t", garmin_request_delay=0.5)
    assert wizard._garmin(p, settings, Source) is None
    assert "not about your password" in said[-1] and "mobile+cffi failed" in said[-1]
    assert "check e-mail and password" not in said[-1]


def test_read_only_settings_say_where_they_come_from(monkeypatch):
    monkeypatch.setattr(webui.autostart, "platform", lambda: "linux")
    monkeypatch.setenv("INVOCATION_ID", "a-systemd-service")              # the shipped ui unit
    assert "/etc/garmin-intervals-bridge/env" in webui.settings_source(False)
    monkeypatch.delenv("INVOCATION_ID")
    assert webui.settings_source(False) == "the environment the bridge runs with"
    monkeypatch.setattr(webui.autostart, "platform", lambda: "container")
    assert "container" in webui.settings_source(False) and "Home Assistant" in webui.settings_source(True)


def test_the_shipped_ui_unit_asks_for_the_password_and_listens_for_the_network():
    from pathlib import Path
    unit = (Path(__file__).parent.parent / "deploy" / "systemd" / "garmin-intervals-bridge-ui.service").read_text()
    assert "ui --host 0.0.0.0" in unit and "--no-browser" in unit and "BRIDGE_UI_PASSWORD" in unit
    assert "User=gib" in unit and "ReadWritePaths=/var/lib/garmin-intervals-bridge" in unit
    assert "Restart=on-abnormal" in unit                                    # no restart loop without a password


# ---- the past: a backfill started from the page (Home Assistant has no terminal) ----

class FakeProcess:
    started: list = []

    def __init__(self, cmd, **kwargs):
        self.cmd, self.code = cmd, None
        FakeProcess.started.append(self)

    def poll(self):
        return self.code


def test_the_past_shows_the_plan_first_and_starts_one_backfill_in_the_background(page, monkeypatch):
    FakeProcess.started = []
    monkeypatch.setattr(webui.subprocess, "Popen", FakeProcess)
    cookie = signed_in(page)
    text = call(page, "GET", "/actions", cookie=cookie)[2]
    assert "The past" in text and 'name="start"' in text and "Show what it will do" in text
    token = csrf(text)
    plan = call(page, "POST", "/actions/backfill", {"csrf": token, "scope": "wellness", "start": "2026-01-01",
                                                   "end": "2026-01-10"}, cookie=cookie)[2]
    assert "Wellness for 10 days" in plan and "Start it" in plan and FakeProcess.started == []   # nothing yet
    form = {"csrf": token, "scope": "activities", "start": "2026-09-01", "end": "2026-10-01", "swap": "1"}
    text = call(page, "POST", "/actions/backfill-start", form, cookie=cookie)[2]
    assert "Started" in text and "Running" in text and len(FakeProcess.started) == 1
    cmd = FakeProcess.started[0].cmd
    assert cmd[1:4] == ["-m", "garmin_intervals_bridge", "backfill"] and "--apply" in cmd and "--swap" in cmd
    assert cmd[cmd.index("--from") + 1] == "2026-09-01" and cmd[cmd.index("--scope") + 1] == "activities"
    again = call(page, "POST", "/actions/backfill-start", form, cookie=cookie)[2]
    assert "still running" in again and len(FakeProcess.started) == 1                # one at a time
    FakeProcess.started[0].code = 0
    assert "Done" in call(page, "GET", "/actions", cookie=cookie)[2]


def test_the_past_fills_in_a_training_advice_after_showing_the_comparison(page, monkeypatch):
    FakeProcess.started = []
    monkeypatch.setattr(webui.subprocess, "Popen", FakeProcess)
    calls = []

    def run_days(intervals, start, end, *, apply, compare=False, today=None, **kwargs):
        calls.append((start, end, apply, compare))
        return {"apply": apply, "actions": {"would write": 40, "none": 3, "keep": 2},
                "fields": {"would create": ["HRVTrendAdvice", "HRVTrendCV"]},
                "comparison": {"days_with_both": 42, "same_advice": 30, "trend": {"3 Planned": 35, "2 LIT": 7},
                               "imready4": {"3 Planned": 31, "2 LIT": 11}, "changes_day_to_day": {"trend": 4,
                               "imready4": 15}, "pairs": {"2 LIT/3 Planned": 6}, "pairs_note": "ImReady4/trend"}}
    monkeypatch.setattr(webui.hrvtrend, "run_days", run_days)
    cookie = signed_in(page)
    text = call(page, "GET", "/actions", cookie=cookie)[2]
    assert 'value="hrvtrend"' in text and 'value="imready4"' in text
    token = csrf(text)
    form = {"csrf": token, "scope": "hrvtrend", "start": "2026-09-01", "end": "2026-10-15"}
    plan = call(page, "POST", "/actions/backfill", form, cookie=cookie)[2]
    assert calls == [(date(2026, 9, 1), date(2026, 10, 15), False, True)]          # a dry run, compared
    assert "<b>40</b> empty days" in plan and "3 without enough nights" in plan and "2 keep" in plan
    assert "HRVTrendAdvice" in plan and "Compared with ImReady4" in plan and "the same advice on 30" in plan
    assert "Start it" in plan and FakeProcess.started == []
    text = call(page, "POST", "/actions/backfill-start", form, cookie=cookie)[2]
    assert "Started" in text and "HRV trend advice 2026-09-01 to 2026-10-15" in text
    cmd = FakeProcess.started[0].cmd
    assert cmd[1:4] == ["-m", "garmin_intervals_bridge", "hrvtrend"] and "--apply" in cmd
    assert cmd[cmd.index("--from") + 1] == "2026-09-01" and cmd[cmd.index("--to") + 1] == "2026-10-15"


def test_the_past_puts_the_energy_balance_in_line_with_the_intake(page, monkeypatch):
    FakeProcess.started = []
    monkeypatch.setattr(webui.subprocess, "Popen", FakeProcess)
    seen = []

    def plan(intervals, start, end, *, apply):
        seen.append((start, end, apply))
        return {"days": 5, "would write": {"2026-09-24": 1350, "2026-09-25": 803}, "same": 2, "without": 1,
                "locked": 0}
    monkeypatch.setattr(webui, "kcal_balance", plan)
    cookie = signed_in(page)
    text = call(page, "GET", "/actions", cookie=cookie)[2]
    assert 'value="balance"' in text
    form = {"csrf": csrf(text), "scope": "balance", "start": "2026-09-20", "end": "2026-09-30"}
    out = call(page, "POST", "/actions/backfill", form, cookie=cookie)[2]
    assert seen == [(date(2026, 9, 20), date(2026, 9, 30), False)] and "<b>2</b> days" in out
    assert "2 are right already" in out and "Start it" in out and FakeProcess.started == []
    call(page, "POST", "/actions/backfill-start", form, cookie=cookie)
    cmd = FakeProcess.started[0].cmd
    assert cmd[1:4] == ["-m", "garmin_intervals_bridge", "kcal-balance"] and "--apply" in cmd


def test_the_past_maps_wellness_from_the_archive_without_asking_garmin(page, monkeypatch):
    FakeProcess.started = []
    monkeypatch.setattr(webui.subprocess, "Popen", FakeProcess)
    cookie = signed_in(page)
    text = call(page, "GET", "/actions", cookie=cookie)[2]
    assert 'value="archive"' in text
    form = {"csrf": csrf(text), "scope": "archive", "start": "2026-01-01", "end": "2026-01-31"}
    plan = call(page, "POST", "/actions/backfill", form, cookie=cookie)[2]
    assert "Wellness for 31 days" in plan and "no Garmin request" in plan and FakeProcess.started == []
    text = call(page, "POST", "/actions/backfill-start", form, cookie=cookie)[2]
    assert "wellness from the archive 2026-01-01 to 2026-01-31" in text
    cmd = FakeProcess.started[0].cmd
    assert cmd[cmd.index("--scope") + 1] == "wellness" and "--from-archive" in cmd and "--apply" in cmd


def test_a_training_advice_with_nothing_to_write_offers_no_start(page, monkeypatch):
    monkeypatch.setattr(webui.imready4, "run_days",
                        lambda *a, **k: {"actions": {"keep": 5}, "field": "TrainingAdvice does not exist"})
    cookie = signed_in(page)
    token = csrf(call(page, "GET", "/actions", cookie=cookie)[2])
    plan = call(page, "POST", "/actions/backfill", {"csrf": token, "scope": "imready4", "start": "2026-10-01",
                                                   "end": "2026-10-05"}, cookie=cookie)[2]
    assert "TrainingAdvice does not exist" in plan and "Nothing to write" in plan and "Start it" not in plan


def test_the_past_refuses_what_makes_no_sense(page, monkeypatch):
    FakeProcess.started = []
    monkeypatch.setattr(webui.subprocess, "Popen", FakeProcess)
    cookie = signed_in(page)
    token = csrf(call(page, "GET", "/actions", cookie=cookie)[2])
    for form, why in (({"scope": "wellness", "start": "2026-10-10", "end": "2026-10-01"}, "must not be after"),
                      ({"scope": "wellness", "start": "2099-01-01", "end": "2099-01-02"}, "future"),
                      ({"scope": "everything", "start": "2026-01-01"}, "Choose activities, wellness, a training"),
                      ({"scope": "wellness", "start": "yesterday"}, "YYYY-MM-DD")):
        text = call(page, "POST", "/actions/backfill-start", {"csrf": token, **form}, cookie=cookie)[2]
        assert why in text
    assert FakeProcess.started == []
