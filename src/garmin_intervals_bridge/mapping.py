"""Explicit, unit-checked Garmin -> Intervals DAILY wellness field mapping.

Only scalar values with known meaning are mapped. We never convert Garmin's
0-100 stress to Intervals' categorical stress or Garmin training load to CTL.
All unrepresentable Garmin data stays in the local raw archive.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any


@dataclass(frozen=True)
class CustomField:
    name: str
    units: str | None = None
    maximum: float | None = None


# Stable, public CamelCase codes. Existing Intervals fields of these codes win.
CUSTOM_FIELDS: dict[str, CustomField] = {
    "BodyBatteryMax": CustomField("Body Battery Max", None, 100),
    "BodyBatteryMin": CustomField("Body Battery Min", None, 100),
    "GarminBodyBatteryCharged": CustomField("Garmin Body Battery Charged", None, 100),
    "GarminBodyBatteryDrained": CustomField("Garmin Body Battery Drained", None, 100),
    "GarminTrainingReadiness": CustomField("Garmin Morning Training Readiness", None, 100),
    "GarminRecoveryTimeMinutes": CustomField("Garmin Recovery Time", "min"),
    "GarminRecoveryTimeHours": CustomField("Garmin Recovery Time (h)", "h"),
    "GarminHRV5MinHigh": CustomField("Garmin HRV 5-min High", "ms"),
    "GarminHRV7DayAvg": CustomField("Garmin HRV 7-day Average", "ms"),
    "GarminEnduranceScore": CustomField("Garmin Endurance Score"),
    "GarminHillScore": CustomField("Garmin Hill Score", None, 100),
    "GarminHillStrength": CustomField("Garmin Hill Strength", None, 100),
    "GarminHillEndurance": CustomField("Garmin Hill Endurance", None, 100),
    "GarminStressAvg": CustomField("Garmin Stress Average", None, 100),
    "GarminStressMax": CustomField("Garmin Stress Max", None, 100),
    "GarminStressRestMinutes": CustomField("Garmin Rest Stress", "min"),       # the day in Garmin's four levels
    "GarminStressLowMinutes": CustomField("Garmin Low Stress", "min"),
    "GarminStressMediumMinutes": CustomField("Garmin Medium Stress", "min"),
    "GarminStressHighMinutes": CustomField("Garmin High Stress", "min"),
    "GarminStressActivityMinutes": CustomField("Garmin Activity Time (stress)", "min"),     # no stress measured
    "GarminStressUnmeasuredMinutes": CustomField("Garmin Unmeasured Time (stress)", "min"),
    "GarminActiveCalories": CustomField("Garmin Active Calories", "kcal"),
    "GarminTotalCalories": CustomField("Garmin Total Calories", "kcal"),       # BMR + active, Garmin's daily burn
    "GarminCarbsKcal": CustomField("Garmin Carbs Energy", "kcal"),             # grams x 4 (Atwater), for energy share
    "GarminProteinKcal": CustomField("Garmin Protein Energy", "kcal"),         # grams x 4
    "GarminFatKcal": CustomField("Garmin Fat Energy", "kcal"),                 # grams x 9
    "GarminKcalBalance": CustomField("Garmin kcal Balance", "kcal"),           # consumed - total burn
    "GarminIntensityModerateMinutes": CustomField("Garmin Moderate Intensity", "min"),
    "GarminIntensityVigorousMinutes": CustomField("Garmin Vigorous Intensity", "min"),
    "GarminStepsGoal": CustomField("Garmin Daily Steps Goal", "steps"),
    "GarminAcuteLoad": CustomField("Garmin Acute Training Load"),
    # Garmin's load model from its training status: the chronic load, the acute:chronic ratio and the
    # optimal range of the acute load (Garmin draws it from the chronic load)
    "GarminChronicLoad": CustomField("Garmin Chronic Training Load"),
    "GarminLoadRatio": CustomField("Garmin Acute:Chronic Load Ratio"),
    "GarminAcuteLoadOptimalLow": CustomField("Garmin Acute Load Optimal Low"),
    "GarminAcuteLoadOptimalHigh": CustomField("Garmin Acute Load Optimal High"),
    "GarminVO2MaxCycling": CustomField("Garmin Cycling VO2max", "ml/kg/min"),
    "GarminSleepDeepMinutes": CustomField("Garmin Deep Sleep", "min"),
    "GarminSleepREMMinutes": CustomField("Garmin REM Sleep", "min"),
    "GarminSleepLightMinutes": CustomField("Garmin Light Sleep", "min"),
    "GarminSleepAwakeMinutes": CustomField("Garmin Awake During Sleep", "min"),
    # The night's timing in hours from midnight, counted as Garmin does: 23:30 = -0.5, 01:15 = 1.25, so
    # that a bedtime around midnight stays one line in a chart instead of jumping between 23.9 and 0.1
    "GarminBedtime": CustomField("Garmin Bedtime (h, -1 = 23:00)", "h"),
    "GarminWakeTime": CustomField("Garmin Wake Time (h)", "h"),
    "GarminSleepMidpoint": CustomField("Garmin Sleep Midpoint (h, -1 = 23:00)", "h"),
    # Garmin's sleep alignment (newer watches): the window its sleep need and your recent nights suggest,
    # and how far the night's midpoint was from its midpoint (+ later, - earlier)
    "GarminOptimalSleepStart": CustomField("Garmin Optimal Sleep Start (h, -1 = 23:00)", "h"),
    "GarminOptimalSleepEnd": CustomField("Garmin Optimal Sleep End (h)", "h"),
    "GarminOptimalSleepMidpoint": CustomField("Garmin Optimal Sleep Midpoint (h, -1 = 23:00)", "h"),
    "GarminSleepTimingOffsetMinutes": CustomField("Garmin Sleep Midpoint vs. Optimal (min, + = later)", "min"),
    # Garmin's sleep coach: how much sleep it recommended for the night, and when to go to bed for it
    "GarminSleepNeedMinutes": CustomField("Garmin Sleep Need", "min"),
    "GarminRecommendedBedtimeStart": CustomField("Garmin Recommended Bedtime from (h, -1 = 23:00)", "h"),
    "GarminRecommendedBedtimeEnd": CustomField("Garmin Recommended Bedtime to (h, -1 = 23:00)", "h"),
    "GarminSleepStressAvg": CustomField("Garmin Sleep Stress Avg", None, 100),
    "GarminSleepSpO2Avg": CustomField("Garmin Sleep SpO2 Avg", "%", 100),
    "GarminSleepRespirationAvg": CustomField("Garmin Sleep Respiration Avg", "breaths/min"),
    "GarminSkinTempDeviationC": CustomField("Garmin Skin Temperature Deviation", "°C"),
    "GarminFitnessAge": CustomField("Garmin Fitness Age", "years"),
    "GarminAchievableFitnessAge": CustomField("Garmin Achievable Fitness Age", "years"),
    "GarminPredicted5KSeconds": CustomField("Garmin Predicted 5K", "s"),
    "GarminPredicted10KSeconds": CustomField("Garmin Predicted 10K", "s"),
    "GarminPredictedHalfSeconds": CustomField("Garmin Predicted Half Marathon", "s"),
    "GarminPredictedMarathonSeconds": CustomField("Garmin Predicted Marathon", "s"),
    "GarminHydrationGoalLitres": CustomField("Garmin Daily Hydration Goal", "L"),
    "GarminSweatLossLitres": CustomField("Garmin Estimated Sweat Loss", "L"),
    # the night beyond its averages
    "GarminSleepSpO2Lowest": CustomField("Garmin Sleep SpO2 Lowest", "%", 100),
    "GarminSleepRespirationLowest": CustomField("Garmin Sleep Respiration Lowest", "breaths/min"),
    "GarminSleepRespirationHighest": CustomField("Garmin Sleep Respiration Highest", "breaths/min"),
    "GarminSleepBodyBatteryChange": CustomField("Garmin Body Battery Change During Sleep"),
    "GarminHRVBaselineLow": CustomField("Garmin HRV Baseline Low", "ms"),
    "GarminHRVBaselineHigh": CustomField("Garmin HRV Baseline High", "ms"),
    # the day's first Health Snapshot (two minutes at rest), from the device's original files
    "GarminSnapshotHR": CustomField("Garmin Health Snapshot Heart Rate", "bpm"),
    "GarminSnapshotRMSSD": CustomField("Garmin Health Snapshot HRV (RMSSD)", "ms"),
    "GarminSnapshotSDRR": CustomField("Garmin Health Snapshot HRV (SDRR)", "ms"),
    "GarminSnapshotRespiration": CustomField("Garmin Health Snapshot Respiration", "breaths/min"),
    "GarminSnapshotSpO2": CustomField("Garmin Health Snapshot SpO2", "%", 100),
    "GarminSnapshotStress": CustomField("Garmin Health Snapshot Stress", None, 100),
}

# The fields of 0.14.6 and 0.14.7. A bridge from 0.14.7 on notes which fields it has written so far
# ("wellness:fields"); one updated from an older version has no note and lacks at most these.
RECENT_FIELDS = frozenset({
    "GarminBedtime", "GarminWakeTime", "GarminSleepMidpoint", "GarminOptimalSleepStart", "GarminOptimalSleepEnd",
    "GarminOptimalSleepMidpoint", "GarminSleepTimingOffsetMinutes", "GarminSleepNeedMinutes",
    "GarminRecommendedBedtimeStart", "GarminRecommendedBedtimeEnd",
})

# Garmin's sleep score rating on Intervals' 1-4 sleepQuality scale, as the official import maps it
SLEEP_QUALITY = {"EXCELLENT": 1, "GOOD": 2, "FAIR": 3, "POOR": 4}

# Values written for the running day from the morning's readings and replaced by the day's last
# at its final read: the bridge's own fields, so replacing them is allowed (natives only as below).
PROVISIONAL_CODES = frozenset({
    "GarminRecoveryTimeMinutes", "GarminRecoveryTimeHours", "GarminAcuteLoad", "GarminVO2MaxCycling",
    "GarminEnduranceScore", "GarminHillScore", "GarminHillStrength", "GarminHillEndurance",
    "GarminFitnessAge", "GarminAchievableFitnessAge", "GarminPredicted5KSeconds", "GarminPredicted10KSeconds",
    "GarminPredictedHalfSeconds", "GarminPredictedMarathonSeconds",
})

# Native fields written for the running day from the morning's values, and the dataset and key that
# carry the day's value. Only what the bridge wrote into an empty field is replaced, at a final read
# that has that value, and only while Intervals still holds exactly the bridge's (sync remembers it).
PROVISIONAL_NATIVE = {"restingHR": ("stats", "restingHeartRate")}

# Index key of a Health Snapshot -> custom code, and native fields a snapshot import overwrites
SNAPSHOT_CODES = {"hr_avg": "GarminSnapshotHR", "hrv_rmssd": "GarminSnapshotRMSSD", "hrv_sdrr": "GarminSnapshotSDRR",
                  "respiration_avg": "GarminSnapshotRespiration", "spo2_avg": "GarminSnapshotSpO2",
                  "stress_avg": "GarminSnapshotStress"}
SNAPSHOT_NATIVE = {"restingHR": "hr_avg", "hrv": "hrv_rmssd", "spO2": "spo2_avg"}


# Custom codes the "recommended" profile leaves out: duplicates of native fields,
# goals rather than measurements, and sub-scores of a score that is kept.
RECOMMENDED_EXCLUDES = frozenset({
    "GarminStepsGoal", "GarminHydrationGoalLitres",         # targets, not measurements
    "GarminAchievableFitnessAge",                           # derived from GarminFitnessAge
})


def get(obj: Any, *path: str, default: Any = None) -> Any:
    for key in path:
        if not isinstance(obj, dict):
            return default
        obj = obj.get(key)
    return obj if obj is not None else default


def number(value: Any, *, low: float = 0, high: float = 1000000) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not low <= value <= high:
        return None
    return value


def clock_hours(local_ms: Any, *, evening_negative: bool) -> float | None:
    """A Garmin `...TimestampLocal` (milliseconds; the local clock time written as if it were UTC) as
    hours from midnight. With `evening_negative`, noon and later count before midnight (23:30 = -0.5),
    as Garmin's sleep alignment counts its window."""
    ms = number(local_ms, low=1, high=1e14)
    if ms is None:
        return None
    t = datetime.fromtimestamp(ms / 1000, timezone.utc)
    hours = t.hour + t.minute / 60 + t.second / 3600
    return round(hours - 24 if evening_negative and hours >= 12 else hours, 2)


def sleep_timing(sleep: dict) -> dict[str, float]:
    """Bedtime, wake time and midpoint of the night, and Garmin's optimal sleep window where the watch
    has sleep alignment (none while it is still learning: status ONBOARDING, no window)."""
    out: dict[str, float] = {}
    start, end = (number(sleep.get(k), low=1, high=1e14) for k in ("sleepStartTimestampLocal",
                                                                     "sleepEndTimestampLocal"))
    if start is not None and end is not None and 0 < end - start <= 86400000:
        for code, ms, evening in (("GarminBedtime", start, True), ("GarminWakeTime", end, False),
                                  ("GarminSleepMidpoint", (start + end) / 2, True)):
            value = clock_hours(ms, evening_negative=evening)
            if value is not None:
                out[code] = value
    alignment = sleep.get("sleepAlignment")
    if isinstance(alignment, dict):
        for code, key in (("GarminOptimalSleepStart", "optimalSleepWindowStartMins"),
                          ("GarminOptimalSleepEnd", "optimalSleepWindowEndMins"),
                          ("GarminOptimalSleepMidpoint", "optimalSleepWindowMidpointMins")):
            minutes = choose(alignment, (key,), low=-720, high=1440)
            if minutes is not None:
                out[code] = round(minutes / 60, 2)
        last = choose(alignment, ("lastSleepMidpointMins",), low=-720, high=1440)
        best = choose(alignment, ("optimalSleepWindowMidpointMins",), low=-720, high=1440)
        if last is not None and best is not None and abs(last - best) <= 720:
            out["GarminSleepTimingOffsetMinutes"] = last - best
    return out


def sleep_need(sleep: dict) -> dict[str, float]:
    """The sleep Garmin's sleep coach recommended for this night and the bedtime window that goes with it.
    `sleepNeed` of a day is the night that ends on it (`nextSleepNeed` the coming one, which still
    changes). Only with a recorded night: Garmin also has a need for nights without the watch.

    The window comes in minutes of the day (23:50 = 1430), unlike the one of the sleep alignment; here
    it counts from midnight like the bedtime (23:50 = -0.17)."""
    out: dict[str, float] = {}
    need = sleep.get("sleepNeed")
    if not isinstance(need, dict) or choose(sleep, ("sleepTimeSeconds",), low=1, high=86400) is None:
        return out
    actual = choose(need, ("actual",), low=1, high=1440)
    if actual is not None:
        out["GarminSleepNeedMinutes"] = actual
    for code, key in (("GarminRecommendedBedtimeStart", "recommendedBedtimeStartMins"),
                      ("GarminRecommendedBedtimeEnd", "recommendedBedtimeEndMins")):
        minutes = choose(need, (key,), low=-720, high=1440)
        if minutes is not None:
            out[code] = round((minutes - 1440 if minutes >= 720 else minutes) / 60, 2)
    return out


def choose(obj: Any, *paths: tuple[str, ...], low=0, high=1000000) -> float | int | None:
    for path in paths:
        v = number(get(obj, *path), low=low, high=high)
        if v is not None:
            return v
    return None


def _training_status(raw: Any, target: date) -> dict:
    """Garmin's training status of the day: the primary training device's entry (without one marked,
    the only device's), of that very day – an entry from an earlier day is that day's load."""
    entries = get(raw, "latestTrainingStatusData")
    entries = [x for x in entries.values() if isinstance(x, dict)] if isinstance(entries, dict) else []
    primary = [x for x in entries if x.get("primaryTrainingDevice") is True]
    chosen = primary if primary else entries if len(entries) == 1 else []
    return chosen[0] if chosen and chosen[0].get("calendarDate") == target.isoformat() else {}


def _day_record(raw: Any, target: date) -> dict:
    """Select a day-specific score rather than an unrelated weekly aggregate."""
    if isinstance(raw, dict):
        for key in ("data", "items", "scores", "metrics", "entries"):
            if isinstance(raw.get(key), list):
                return _day_record(raw[key], target)
        known_date = raw.get("calendarDate") or raw.get("date")
        return raw if known_date in (None, target.isoformat()) else {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and (item.get("calendarDate") or item.get("date")) == target.isoformat():
                return item
        if len(raw) == 1 and isinstance(raw[0], dict):
            return _day_record(raw[0], target)
    return {}


BLOOD_PRESSURE_MODES = ("first", "average", "off")


PAIRED_NATIVE = (("systolic", "diastolic"),)      # written together or not at all


def final_read(snapshot: dict, name: str) -> bool:
    """`name` came in with the day's final read: not kept from an earlier read after a failure."""
    return (snapshot.get("final") is True and name not in (snapshot.get("errors") or {})
            and ((snapshot.get("provenance") or {}).get(name) or {}).get("final") is True)


def _parsed(text: Any) -> datetime | None:
    """A Garmin timestamp with a time ("2026-11-27T07:12:00.0", one to three fraction digits; an offset,
    if any, kept)."""
    if not isinstance(text, str) or "T" not in text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _instant(measurement: dict) -> datetime | None:
    """When a reading was taken, as naive UTC: its GMT time, else a local time that carries an offset."""
    gmt = _parsed(measurement.get("measurementTimestampGMT"))
    if gmt is not None:
        return gmt.astimezone(timezone.utc).replace(tzinfo=None) if gmt.tzinfo else gmt
    local = _parsed(measurement.get("measurementTimestampLocal"))
    return local.astimezone(timezone.utc).replace(tzinfo=None) if local is not None and local.tzinfo else None


def blood_pressure(raw: Any, target: date, mode: str = "first") -> tuple[int, int] | None:
    """The day's (systolic, diastolic) for Intervals: the first reading of the day (usually the morning
    reading, comparable from day to day) or the average of the day's readings. Garmin answers
    {"measurementSummaries": [{"measurements": [{"systolic", "diastolic", "pulse",
    "measurementTimestampLocal", "measurementTimestampGMT", "sourceType" (MANUAL, or the Index BPM's
    one averaged entry per session), ...}]}]}. A reading belongs to the day of its local time. The first
    is the earliest instant when every reading's instant is known (a clock going back does not reorder
    them), else by local time. A reading without a readable local time, outside plausible ranges, or with
    diastolic not below systolic is left out."""
    if mode == "off" or not isinstance(raw, dict) or not isinstance(raw.get("measurementSummaries"), list):
        return None
    readings = []
    for summary in raw["measurementSummaries"]:
        measurements = summary.get("measurements") if isinstance(summary, dict) else None
        for measurement in measurements if isinstance(measurements, list) else []:
            if not isinstance(measurement, dict):
                continue
            local = _parsed(measurement.get("measurementTimestampLocal"))
            if local is None or local.date() != target:
                continue
            systolic = number(measurement.get("systolic"), low=50, high=300)
            diastolic = number(measurement.get("diastolic"), low=20, high=200)
            if systolic is not None and diastolic is not None and diastolic < systolic:
                readings.append((local.replace(tzinfo=None), _instant(measurement), systolic, diastolic))
    if not readings:
        return None
    order = 1 if all(r[1] is not None for r in readings) else 0
    readings = [(r[order], r[2], r[3]) for r in readings]
    if mode == "average":
        pair = (round(sum(r[1] for r in readings) / len(readings)),
                round(sum(r[2] for r in readings) / len(readings)))
    else:
        first = min(readings, key=lambda r: r[0])
        pair = (round(first[1]), round(first[2]))
    return pair if pair[1] < pair[0] else None         # rounding an average can make them equal


def map_wellness(snapshot: dict, target: date, today: date, profile: str = "all",
                 blood_pressure_mode: str = "first", blood_pressure_final: bool | None = None) -> tuple[dict, dict]:
    """Return (native, custom) value dicts; absent/invalid values are omitted.

    Today's accumulating totals are excluded; their final values can be
    imported tomorrow. Sleep/HRV/Readiness may be imported today, and today's
    resting HR as the night's (PROVISIONAL_NATIVE).
    `profile` "recommended" drops the custom codes in RECOMMENDED_EXCLUDES.
    `blood_pressure_mode`: which reading of a day goes into systolic/diastolic (BRIDGE_BLOOD_PRESSURE);
    only from a read after the day ended, as the snapshot's provenance shows (final_read()), unless
    `blood_pressure_final` is given (backfill --from-archive --trust-old-archive).
    """
    data = snapshot.get("data", {})
    stats = data.get("stats") or {}
    sleep = get(data, "sleep", "dailySleepDTO") or {}
    hrv = get(data, "hrv", "hrvSummary") or {}
    # Garmin reports training readiness several times a day: after waking up (the Morning
    # Report), after activities, and on updates in between. The readiness score is the
    # morning's; recovery time and acute load are taken at the end of the day, so a hard
    # session shows its recovery time on its own day, not on the next morning.
    entries = [x for x in (data.get("training_readiness") or []) if isinstance(x, dict)] \
        if isinstance(data.get("training_readiness"), list) else []
    entries.sort(key=lambda x: str(x.get("timestampLocal") or x.get("timestamp") or ""))
    morning = next((x for x in entries if x.get("inputContext") in ("AFTER_WAKEUP_RESET", "MORNING_REPORT")), None)
    if morning is None:
        old_style = data.get("morning_readiness")          # archives from before the list was kept
        morning = old_style if isinstance(old_style, dict) and old_style else (entries[0] if entries else {})
    end_of_day = entries[-1] if entries else morning
    battery = _day_record(data.get("body_battery"), target)
    endurance = _day_record(data.get("endurance_score"), target)
    hill = _day_record(data.get("hill_score"), target)
    maximum = _day_record(data.get("max_metrics"), target)
    race = _day_record(data.get("race_predictions"), target)
    age = _day_record(data.get("fitness_age"), target)
    hydration = _day_record(data.get("hydration"), target)

    native: dict[str, int | float] = {}
    custom: dict[str, int | float] = {}

    def put(target_map: dict, key: str, val: Any, *, low=0, high=1000000) -> None:
        scalar = number(val, low=low, high=high)
        if scalar is not None:
            target_map[key] = scalar

    if target < today:
        put(native, "restingHR", choose(stats, ("restingHeartRate",), high=220)
            or choose(data.get("sleep"), ("restingHeartRate",), high=220), high=220)
    else:                # Garmin revises today's until the day ends: the night's now (PROVISIONAL_NATIVE)
        put(native, "restingHR", choose(data.get("sleep"), ("restingHeartRate",), high=220)
            or choose(stats, ("restingHeartRate",), high=220), high=220)
    put(native, "hrv", choose(hrv, ("lastNightAvg",), high=400), high=400)
    put(native, "avgSleepingHR", choose(sleep, ("avgHeartRate",), low=20, high=220), low=20, high=220)
    put(native, "sleepSecs", choose(sleep, ("sleepTimeSeconds",), high=86400), high=86400)
    sleep_score = choose(sleep, ("sleepScores", "overall", "value"),
                         ("sleepScores", "overall", "score"), high=100)
    put(native, "sleepScore", sleep_score, high=100)
    quality = SLEEP_QUALITY.get(str(get(sleep, "sleepScores", "overall", "qualifierKey") or "").upper())
    if quality is not None:
        native["sleepQuality"] = quality
    put(custom, "GarminHRV5MinHigh", choose(hrv, ("lastNight5MinHigh",), high=500), high=500)
    put(custom, "GarminHRV7DayAvg", choose(hrv, ("weeklyAvg",), high=400), high=400)

    readiness_score = choose(morning, ("score",), high=100)
    if readiness_score is not None:
        put(native, "readiness", readiness_score, high=100)
        put(custom, "GarminTrainingReadiness", readiness_score, high=100)
    # Recovery time and acute load: the day's last reading once the day is over (an old archive only
    # has the morning); while it runs, the wake-up reading, replaced by the evening's at the final read.
    load_source = end_of_day if (target < today or not entries) else morning
    put(custom, "GarminRecoveryTimeMinutes", choose(load_source, ("recoveryTime",), high=30000), high=30000)
    if "GarminRecoveryTimeMinutes" in custom:
        custom["GarminRecoveryTimeHours"] = round(custom["GarminRecoveryTimeMinutes"] / 60, 1)
    put(custom, "GarminAcuteLoad", choose(load_source, ("acuteLoad",)), high=3000)
    if target < today:
        # Garmin's load model as of the day's end: its training status comes with the final read
        load = _training_status(data.get("daily_training_status"), target).get("acuteTrainingLoadDTO") or {}
        if "GarminAcuteLoad" not in custom:            # a device without Training Readiness: the status has it
            put(custom, "GarminAcuteLoad", choose(load, ("dailyTrainingLoadAcute",), high=3000), high=3000)
        put(custom, "GarminChronicLoad", choose(load, ("dailyTrainingLoadChronic",), high=3000), high=3000)
        put(custom, "GarminLoadRatio", choose(load, ("dailyAcuteChronicWorkloadRatio",), high=10), high=10)
        for code, key in (("GarminAcuteLoadOptimalLow", "minTrainingLoadChronic"),
                          ("GarminAcuteLoadOptimalHigh", "maxTrainingLoadChronic")):
            value = choose(load, (key,), high=5000)
            if value is not None:
                custom[code] = round(value)
    if target < today:
        # a run or ride later today may revise the day's estimate; the native field is never replaced
        put(native, "vo2max", choose(maximum, ("generic", "vo2MaxPreciseValue"),
                                      ("generic", "vo2MaxValue"), high=100), high=100)
    # Garmin's status metrics as of this morning; the final read replaces them with the day's last
    put(custom, "GarminVO2MaxCycling", choose(maximum, ("cycling", "vo2MaxPreciseValue"),
                                               ("cycling", "vo2MaxValue"), high=100), high=100)
    put(custom, "GarminEnduranceScore",
        choose(endurance, ("overallScore",), ("enduranceScore",), high=20000), high=20000)
    put(custom, "GarminHillScore", choose(hill, ("overallScore",), high=100), high=100)
    put(custom, "GarminHillStrength", choose(hill, ("strengthScore",), high=100), high=100)
    put(custom, "GarminHillEndurance", choose(hill, ("enduranceScore",), high=100), high=100)
    put(custom, "GarminFitnessAge", choose(age, ("fitnessAge",), high=130), high=130)
    put(custom, "GarminAchievableFitnessAge", choose(age, ("achievableFitnessAge",), high=130), high=130)
    for code, key, max_sec in (
        ("GarminPredicted5KSeconds", "time5K", 15000),
        ("GarminPredicted10KSeconds", "time10K", 30000),
        ("GarminPredictedHalfSeconds", "timeHalfMarathon", 60000),
        ("GarminPredictedMarathonSeconds", "timeMarathon", 120000),
    ):
        put(custom, code, choose(race, (key,), high=max_sec), high=max_sec)
    # Scale data: a weigh-in is final the moment it is taken (the official sync usually brings weight).
    # get_body_composition() answers {"dateWeightList": [{calendarDate, weight (g), bodyFat, ...}], ...}
    composition = (_day_record(get(data, "body_composition", "dateWeightList"), target)
                   or _day_record(data.get("body_composition"), target))
    put(native, "weight", choose(composition, ("weight",), low=20000, high=400000), low=20000, high=400000)
    if "weight" in native:
        native["weight"] = round(native["weight"] / 1000, 2)        # Garmin stores grams
    put(native, "bodyFat", choose(composition, ("bodyFat",), low=1, high=70), low=1, high=70)
    for key, source_name in (
        ("GarminSleepDeepMinutes", "deepSleepSeconds"),
        ("GarminSleepREMMinutes", "remSleepSeconds"),
        ("GarminSleepLightMinutes", "lightSleepSeconds"),
        ("GarminSleepAwakeMinutes", "awakeSleepSeconds"),
    ):
        seconds = choose(sleep, (source_name,), high=86400)
        if seconds is not None:
            put(custom, key, round(seconds / 60, 2), high=1440)
    custom.update(sleep_timing(sleep))
    custom.update(sleep_need(sleep))
    put(custom, "GarminSleepStressAvg", choose(sleep, ("avgSleepStress",), high=100), high=100)
    # Intervals has native fields for these two; use them (only when empty, as always)
    # and keep the Garmin-named copies for people who chart them separately.
    put(native, "spO2", choose(sleep, ("averageSpO2Value",), high=100), high=100)
    put(native, "respiration", choose(sleep, ("averageRespirationValue",), high=60), high=60)
    put(custom, "GarminSleepSpO2Avg", choose(sleep, ("averageSpO2Value",), high=100), high=100)
    put(custom, "GarminSleepRespirationAvg", choose(sleep, ("averageRespirationValue",), high=60), high=60)
    put(custom, "GarminSkinTempDeviationC", choose(data.get("sleep"), ("avgSkinTempDeviationC",),
                                                     low=-20, high=20), low=-20, high=20)
    put(custom, "GarminSleepSpO2Lowest", choose(sleep, ("lowestSpO2Value",), low=50, high=100), low=50, high=100)
    put(custom, "GarminSleepRespirationLowest", choose(sleep, ("lowestRespirationValue",), low=1, high=60),
        low=1, high=60)
    put(custom, "GarminSleepRespirationHighest", choose(sleep, ("highestRespirationValue",), low=1, high=60),
        low=1, high=60)
    put(custom, "GarminSleepBodyBatteryChange", choose(data.get("sleep"), ("bodyBatteryChange",),
                                                         low=-100, high=100), low=-100, high=100)
    put(custom, "GarminHRVBaselineLow", choose(hrv, ("baseline", "balancedLow"), low=1, high=400), low=1, high=400)
    put(custom, "GarminHRVBaselineHigh", choose(hrv, ("baseline", "balancedUpper"), low=1, high=400),
        low=1, high=400)
    # Blood pressure (typed into Garmin Connect, or from an Index BPM): only from a read after the day
    # ended, as the per-endpoint provenance (0.12.0) shows - native fields are filled once and never
    # replaced, so a midday read, or one kept from it after a failed or partial later read, would stay.
    # A snapshot saved by 0.11 or older cannot show it: such days need the blood pressure read again, or
    # the user vouches for the archive (backfill --from-archive --trust-old-archive, days before 0.12.0).
    if blood_pressure_final is None:
        blood_pressure_final = final_read(snapshot, "blood_pressure")
    if target < today and blood_pressure_final:
        reading = blood_pressure(data.get("blood_pressure"), target, blood_pressure_mode)
        if reading is not None:
            native["systolic"], native["diastolic"] = reading
    # Health Snapshots: the first of the day (a morning check is what is comparable from day to day)
    snapshots = [x for x in (data.get("health_snapshots") or []) if isinstance(x, dict)]
    if snapshots:
        first = sorted(snapshots, key=lambda x: str(x.get("start_utc") or ""))[0]
        for key, code in SNAPSHOT_CODES.items():
            put(custom, code, choose(first, (key,), high=400), high=400)

    # Energy totals change all day; only import after the day has finished.
    if target < today:
        # A day without a device reports 0 steps: no measurement, and Intervals refuses it (HTTP 422).
        # a 100-mile race or a 24-hour run takes well over 100,000 steps
        put(native, "steps", choose(stats, ("totalSteps",), low=1, high=300000), low=1, high=300000)
        floors = choose(stats, ("floorsAscended",), high=5000)
        if floors is not None:
            put(native, "floorsClimbed", round(floors), high=5000)      # Garmin reports a fraction
        # Logged food. A day without entries reports 0, which is "not logged", not "ate nothing".
        nutrition = get(data, "nutrition", "dailyNutritionContent") or {}
        put(native, "kcalConsumed", choose(nutrition, ("calories",), low=1, high=20000)
            or choose(stats, ("consumedKilocalories",), low=1, high=20000), low=1, high=20000)
        put(native, "carbohydrates", choose(nutrition, ("carbs",), low=0.1, high=3000), low=0.1, high=3000)
        put(native, "protein", choose(nutrition, ("protein",), low=0.1, high=1500), low=0.1, high=1500)
        put(native, "fatTotal", choose(nutrition, ("fat",), low=0.1, high=1500), low=0.1, high=1500)
        # The same macros as energy (Atwater factors 4/4/9 kcal per g, what Garmin's own percentages use).
        # Intervals shows a stacked bar's share by value, so stacking grams would make a gram share;
        # stacking these gives the energy share nutrition apps display.
        for code, native_key, factor in (("GarminCarbsKcal", "carbohydrates", 4),
                                         ("GarminProteinKcal", "protein", 4), ("GarminFatKcal", "fatTotal", 9)):
            if native_key in native:
                put(custom, code, round(native[native_key] * factor), low=1, high=30000)
        put(custom, "GarminStepsGoal", choose(stats, ("dailyStepGoal",), high=100000), high=100000)
        put(custom, "GarminStressAvg", choose(stats, ("averageStressLevel",), high=100), high=100)
        if "GarminStressAvg" in custom:                  # a day with stress data: no zeros for one without
            put(custom, "GarminStressMax", choose(stats, ("maxStressLevel",), high=100), high=100)
            # the time in Garmin Connect's four levels, and the time it measured no stress: in activities,
            # or too much movement to tell (seconds there; the six add up to the time the device was worn)
            for code, key in (("GarminStressRestMinutes", "restStressDuration"),
                              ("GarminStressLowMinutes", "lowStressDuration"),
                              ("GarminStressMediumMinutes", "mediumStressDuration"),
                              ("GarminStressHighMinutes", "highStressDuration"),
                              ("GarminStressActivityMinutes", "activityStressDuration"),
                              ("GarminStressUnmeasuredMinutes", "uncategorizedStressDuration")):
                seconds = choose(stats, (key,), high=86400)
                if seconds is not None:
                    put(custom, code, round(seconds / 60), high=1440)
        put(custom, "GarminActiveCalories", choose(stats, ("activeKilocalories",), high=30000), high=30000)
        put(custom, "GarminTotalCalories", choose(stats, ("totalKilocalories",), low=1, high=30000), low=1, high=30000)
        # Daily energy balance, for weekly / monthly totals in a chart. Only when food was logged.
        if "kcalConsumed" in native and "GarminTotalCalories" in custom:
            custom["GarminKcalBalance"] = round(native["kcalConsumed"] - custom["GarminTotalCalories"])
        put(custom, "GarminIntensityModerateMinutes",
            choose(stats, ("moderateIntensityMinutes",), high=1440), high=1440)
        put(custom, "GarminIntensityVigorousMinutes",
            choose(stats, ("vigorousIntensityMinutes",), high=1440), high=1440)
        put(custom, "BodyBatteryMax", choose(stats, ("bodyBatteryHighestValue",), high=100), high=100)
        put(custom, "BodyBatteryMin", choose(stats, ("bodyBatteryLowestValue",), high=100), high=100)
        # the day's totals, not a level: a nap charges again what the afternoon drains again, so past 100
        put(custom, "GarminBodyBatteryCharged", choose(battery, ("charged",), high=200), high=200)
        put(custom, "GarminBodyBatteryDrained", choose(battery, ("drained",), high=200), high=200)
        # 0 ml is "nothing logged", not "drank nothing": leave the day empty (as with food)
        volume_ml = choose(hydration, ("valueInML",), low=1, high=30000)
        if volume_ml is not None:
            put(native, "hydrationVolume", round(volume_ml / 1000, 3), high=30)
        goal_ml = choose(hydration, ("goalInML",), high=30000)
        if goal_ml is not None:
            put(custom, "GarminHydrationGoalLitres", round(goal_ml / 1000, 3), high=30)
        sweat_ml = choose(hydration, ("sweatLossInML",), high=30000)
        if sweat_ml is not None:
            put(custom, "GarminSweatLossLitres", round(sweat_ml / 1000, 3), high=30)

    if profile == "recommended":
        custom = {k: v for k, v in custom.items() if k not in RECOMMENDED_EXCLUDES}
    return native, custom


def snapshot_corrections(existing: dict, native: dict, snapshots: list[dict]) -> dict:
    """Native values a Health Snapshot import replaced, put back to the night's.

    The official integration writes a Health Snapshot's heart rate, RMSSD and SpO2 into
    resting HR, HRV and SpO2, so two minutes in a chair overwrite the overnight values.
    A native value is put back only when it equals one of that day's snapshots and the
    night's value differs: that is evidence, not a guess. The snapshot keeps its own fields.
    """
    if existing.get("locked") is True or not snapshots:
        return {}
    fixes: dict = {}
    for field, key in SNAPSHOT_NATIVE.items():
        current, night = existing.get(field), native.get(field)
        if not isinstance(current, (int, float)) or night is None or abs(current - night) < 0.5:
            continue
        if any(isinstance(s.get(key), (int, float)) and abs(current - s[key]) < 0.5 for s in snapshots):
            fixes[field] = night
    return fixes


def merge_wellness(existing: dict, native: dict, custom: dict, rewrite: set[str] | None = None) -> dict:
    """Add missing values only. Never overwrite locked, manually entered, or synced values.

    `rewrite` names the bridge's own `Garmin…` custom fields whose existing value may be
    replaced (after a mapping correction); native fields can never be rewritten.

    Custom wellness fields are ordinary top-level keys named by their code:
    verified against the live API on 2026-10-08, where `BodyBatteryMax` sits
    next to `restingHR` and no `customFields` object exists. v0.1.1 assumed a
    nested object; every custom write would have been silently ignored.
    """
    if existing.get("locked") is True:
        return {}
    patch: dict = {}
    for key, value in {**native, **custom}.items():
        if existing.get(key) is None or (rewrite and key in rewrite and key in custom and existing.get(key) != value):
            patch[key] = value
    for pair in PAIRED_NATIVE:          # one half there already (typed in): no other half that never went with it
        if any(existing.get(key) is not None for key in pair):
            for key in pair:
                patch.pop(key, None)
    return patch
