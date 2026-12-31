"""`run --scope` / BRIDGE_SCOPE, and VO2max with the Personal API key alone."""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from garmin_intervals_bridge import cli, config, health, personal
from garmin_intervals_bridge.mapping import map_wellness
from garmin_intervals_bridge.personal import PersonalGarminSource
from garmin_intervals_bridge.store import Store, single_instance

DAY = date(2026, 12, 30)
RUNNING = {"generic": {"calendarDate": "2026-12-30", "vo2MaxPreciseValue": 45.6, "vo2MaxValue": 46.0,
                       "sport": "RUNNING", "subSport": "GENERIC"}, "cycling": None}     # the live answer's shape


class Source(PersonalGarminSource):
    def __init__(self, path, answer):
        super().__init__(path, "key", delay=0)
        self.answer, self.gets = answer, []

    def _get(self, path, **params):
        self.gets.append(path)
        return self.answer


@pytest.mark.parametrize("answer, native, custom", [
    ([RUNNING], 45.6, None),
    ([{"generic": None, "cycling": {"calendarDate": "2026-12-30", "vo2MaxPreciseValue": 51.2}}], None, 51.2),
    ([], None, None), (None, None, None)])
def test_vo2max_with_the_key_alone(tmp_path, answer, native, custom):
    source = Source(tmp_path, answer)
    raw = source.snapshot(DAY, endpoints=("max_metrics",))
    assert source.gets == ["/metrics-service/metrics/maxmet/daily/2026-12-30/2026-12-30"]
    assert raw["errors"] == {} and raw["unsupported"] == []
    values, fields = map_wellness(raw, DAY, DAY + timedelta(days=1), "all")
    assert values.get("vo2max") == native and fields.get("GarminVO2MaxCycling") == custom


def test_vo2max_of_another_shape_is_an_error_not_a_value(tmp_path):
    raw = Source(tmp_path, {"message": "no"}).snapshot(DAY, endpoints=("max_metrics",))
    assert raw["data"] == {} and "max_metrics" in raw["errors"]


def test_the_key_alone_text_no_longer_names_vo2max():
    assert "VO2max" not in personal.KEY_ALONE and "endurance and hill scores" in personal.KEY_ALONE


@pytest.mark.parametrize("rest_days", [2, 3])
def test_rest_days_without_vo2max_are_no_dropout(tmp_path, rest_days):
    settings = SimpleNamespace(data_dir=tmp_path, timezone=ZoneInfo("Europe/Vienna"), token_dir=tmp_path / "t",
                               wellness_profile="all", garmin_source="direct", stale_hours=24)
    st = Store(tmp_path)
    (tmp_path / "raw").mkdir(exist_ok=True)
    for back in range(1, 11):
        day = (DAY - timedelta(days=back)).isoformat()
        data = {"hrv": {"hrvSummary": {"lastNightAvg": 50}}}
        if back > rest_days:
            data["max_metrics"] = [{"generic": {"calendarDate": day, "vo2MaxPreciseValue": 45.6}}]
        (tmp_path / "raw" / f"{day}.json").write_text(json.dumps({"date": day, "data": data, "errors": {}}))
    now = datetime(2026, 12, 30, 12, tzinfo=settings.timezone).timestamp()
    assert not [f for f in health.silent_error_checks(settings, st, now=now) if "stopped arriving" in f["what"]]
    st.close()


def _settings(tmp_path):
    return SimpleNamespace(data_dir=tmp_path, token_dir=tmp_path / "tokens", intervals_api_key="k",
                           intervals_athlete_id="0", garmin_request_delay=0.5, timezone=ZoneInfo("Europe/Vienna"),
                           activity_days=3, wellness_days=3, wellness_refresh_hours=4, wellness_profile="all",
                           stale_hours=24)


def _loop(tmp_path, monkeypatch, scope, **kwargs):
    calls, clock = [], [1_000_000.0]
    monkeypatch.setattr(cli, "sync_enrich", lambda *a, **k: calls.append("activities")
                        or {"seen": 0, "enriched": 0, "planned": 0, "scan_skipped": 1})
    monkeypatch.setattr(cli, "sync_wellness", lambda *a, **k: calls.append("wellness") or {"days_checked": 0, "writes": 0})
    monkeypatch.setattr(cli, "watch_once", lambda *a, **k: calls.append("watch") or {"new": 0, "enriched": 0, "planned": 0})
    monkeypatch.setattr(cli, "wellness_check", lambda *a, **k: calls.append("check") or {})
    monkeypatch.setattr(cli, "probe", lambda *a, **k: {})
    monkeypatch.setattr(cli.time, "time", lambda: clock[0])
    monkeypatch.setattr(cli.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + 600))
    st = Store(tmp_path)
    try:
        assert cli.run_loop(_settings(tmp_path), st, apply=False, poll_seconds=300, sync_minutes=30, iterations=5,
                            scope=scope, **kwargs) == 0
        assert st.recent_runs(24 * 365 * 100, "watch")     # with any scope: else "watch ... not running" in health
        return calls, [r["metrics"].get("scope") for r in st.recent_runs(24 * 365 * 100, "sync")]
    finally:
        st.close()


@pytest.mark.parametrize("scope, full, poll", [("all", ["activities", "wellness"], ["watch", "check"]),
                                               ("activities", ["activities"], ["watch"]),
                                               ("wellness", ["wellness"], ["check"])])
def test_run_works_on_its_scope_only_at_the_usual_pace(tmp_path, monkeypatch, scope, full, poll):
    calls, scopes = _loop(tmp_path, monkeypatch, scope)
    assert calls == full + poll * 2 + full + poll              # a full run every 30 minutes, not every busy retry
    assert set(scopes) == {scope}


def test_run_leaves_the_other_part_free_for_another_process(tmp_path, monkeypatch, caplog):
    with caplog.at_level("INFO"), single_instance(tmp_path, ("wellness",)):       # a wellness backfill, say
        calls, _ = _loop(tmp_path, monkeypatch, "activities")
    assert "watch" in calls and "Another bridge process" not in caplog.text
    assert "(enrich mode, activities only)" in caplog.text


@pytest.mark.parametrize("value, expected", [("", "all"), ("Activities", "activities"), ("wellness", "wellness")])
def test_bridge_scope(monkeypatch, value, expected):
    monkeypatch.setenv("BRIDGE_SCOPE", value)
    assert config._scope() == expected


def test_bridge_scope_refuses_anything_else(monkeypatch):
    monkeypatch.setenv("BRIDGE_SCOPE", "sleep")
    with pytest.raises(ValueError, match="BRIDGE_SCOPE must be one of"):
        config._scope()
