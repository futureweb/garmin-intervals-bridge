from datetime import date

from garmin_intervals_bridge.mapping import CUSTOM_FIELDS, map_wellness, merge_wellness


def sample():
    return {"data": {
        "stats": {"totalSteps": 9001, "restingHeartRate": 49, "bodyBatteryHighestValue": 91,
                  "bodyBatteryLowestValue": 19, "averageStressLevel": 38, "maxStressLevel": 99,
                  "restStressDuration": 30060, "lowStressDuration": 28380, "mediumStressDuration": 7800,
                  "highStressDuration": 8220, "activityStressDuration": 3840, "uncategorizedStressDuration": 3480,
                  "activeKilocalories": 455, "totalKilocalories": 2355, "dailyStepGoal": 10000},
        "hrv": {"hrvSummary": {"lastNightAvg": 40, "lastNight5MinHigh": 78,
                               "weeklyAvg": 38}},
        "sleep": {"dailySleepDTO": {"sleepTimeSeconds": 27600,
                                     "sleepScores": {"overall": {"value": 88}}}},
        "morning_readiness": {"score": 72, "recoveryTime": 1440, "acuteLoad": 422},
        "endurance_score": [{"calendarDate": "2026-10-07", "overallScore": 5320}],
        "hill_score": [{"calendarDate": "2026-10-07", "overallScore": 73,
                        "strengthScore": 68, "enduranceScore": 80}],
        "body_battery": [{"date": "2026-10-07", "charged": 73, "drained": 64}],
        "nutrition": {"dailyNutritionContent": {"calories": 2410, "carbs": 280.5, "fat": 90.2, "protein": 118.0}},
    }}


def test_wellness_maps_scales_without_conflation():
    nat, custom = map_wellness(sample(), date(2026, 10, 7), date(2026, 10, 8))
    assert nat["sleepSecs"] == 27600
    assert nat["readiness"] == 72
    assert nat["hrv"] == 40
    assert nat["steps"] == 9001
    assert "stress" not in nat  # Garmin 0..100 != Intervals 0..4
    assert custom["GarminStressAvg"] == 38 and custom["GarminStressMax"] == 99
    levels = ("Rest", "Low", "Medium", "High", "Activity", "Unmeasured")
    assert [custom[f"GarminStress{level}Minutes"] for level in levels] == [501, 473, 130, 137, 64, 58]
    assert custom["GarminEnduranceScore"] == 5320
    assert custom["GarminHillScore"] == 73
    assert custom["GarminRecoveryTimeMinutes"] == 1440
    assert custom["GarminTotalCalories"] == 2355 and custom["GarminKcalBalance"] == 55
    assert custom["BodyBatteryMax"] == 91
    assert custom["GarminHRV5MinHigh"] == 78
    assert nat["kcalConsumed"] == 2410 and nat["carbohydrates"] == 280.5
    assert nat["protein"] == 118.0 and nat["fatTotal"] == 90.2
    assert custom["GarminCarbsKcal"] == 1122 and custom["GarminProteinKcal"] == 472 and custom["GarminFatKcal"] == 812


def test_sleep_quality_follows_the_official_imports_scale():
    for key, quality in (("EXCELLENT", 1), ("GOOD", 2), ("FAIR", 3), ("POOR", 4)):
        src = sample()
        src["data"]["sleep"]["dailySleepDTO"]["sleepScores"]["overall"]["qualifierKey"] = key
        nat, _ = map_wellness(src, date(2026, 10, 8), date(2026, 10, 8))     # the night counts today
        assert nat["sleepQuality"] == quality
    assert "sleepQuality" not in map_wellness(sample(), date(2026, 10, 7), date(2026, 10, 8))[0]


def test_status_metrics_of_the_running_day_come_from_this_mornings_records():
    src = sample()
    src["data"].update({"endurance_score": {"calendarDate": "2026-10-08", "overallScore": 6942},
                        "race_predictions": [{"calendarDate": "2026-10-08", "time10K": 3228}],
                        "fitness_age": {"fitnessAge": 39.7}})
    nat, custom = map_wellness(src, date(2026, 10, 8), date(2026, 10, 8))
    assert custom["GarminEnduranceScore"] == 6942 and custom["GarminPredicted10KSeconds"] == 3228
    assert custom["GarminFitnessAge"] == 39.7 and "vo2max" not in nat           # the native field waits


def test_today_not_written_incomplete_daily_totals():
    nat, custom = map_wellness(sample(), date(2026, 10, 8), date(2026, 10, 8))
    assert "steps" not in nat and "kcalConsumed" not in nat
    assert "BodyBatteryMax" not in custom
    assert "GarminEnduranceScore" not in custom
    assert nat["readiness"] == 72


def test_merge_preserves_manual_and_custom_values():
    # Custom codes are top-level keys in the live API (verified 2026-10-08).
    existing = {"locked": False, "restingHR": 47, "BodyBatteryMax": 88, "TrainingAdvice": 3,
                "BodyBatteryMin": None}
    patch = merge_wellness(existing, {"restingHR": 49, "hrv": 40},
                          {"BodyBatteryMax": 91, "BodyBatteryMin": 20, "GarminTrainingReadiness": 72})
    assert "restingHR" not in patch and "BodyBatteryMax" not in patch
    assert patch == {"hrv": 40, "BodyBatteryMin": 20, "GarminTrainingReadiness": 72}
    assert "customFields" not in patch
    assert merge_wellness({"locked": True}, {"hrv": 30}, {"GarminHillScore": 70}) == {}


def test_no_steps_from_a_day_without_a_device():
    source = sample()
    source["data"]["stats"]["totalSteps"] = 0                    # Intervals answers a 0 with HTTP 422
    nat, custom = map_wellness(source, date(2026, 10, 7), date(2026, 10, 8))
    assert "steps" not in nat and nat["restingHR"] == 49


def test_prevent_invalid_numeric_data_and_out_of_range():
    source = sample()
    source["data"]["stats"]["totalSteps"] = "9001"
    source["data"]["morning_readiness"]["score"] = 999
    source["data"]["stats"]["averageStressLevel"] = 99.99999
    nat, custom = map_wellness(source, date(2026, 10, 7), date(2026, 10, 8))
    assert "steps" not in nat
    assert "readiness" not in nat
    assert "GarminTrainingReadiness" not in custom
    assert custom["GarminStressAvg"] == 99.99999


def test_stable_camelcase_custom_codes():
    assert len(CUSTOM_FIELDS) >= 15
    assert all(k[0].isupper() and k.isalnum() for k in CUSTOM_FIELDS)


def test_extended_metrics_known_units():
    source = sample()
    source["data"].update({
        "max_metrics": [{"calendarDate": "2026-10-07", "generic": {"vo2MaxPreciseValue": 48.8},
                         "cycling": {"vo2MaxPreciseValue": 51.2}}],
        "sleep": {"dailySleepDTO": {"sleepTimeSeconds": 27500,
                                     "deepSleepSeconds": 5400,
                                     "remSleepSeconds": 4500,
                                     "avgSleepStress": 17,
                                     "averageSpO2Value": 96.7,
                                     "averageRespirationValue": 13.5},
                  "avgSkinTempDeviationC": -0.7},
        "fitness_age": {"fitnessAge": 32.5, "achievableFitnessAge": 30.0},
        "race_predictions": [{"calendarDate": "2026-10-07", "time5K": 1320,
                              "time10K": 2860, "timeHalfMarathon": 6200,
                              "timeMarathon": 13340}],
        "hydration": {"valueInML": 2100, "sweatLossInML": 1675, "goalInML": 2800},
    })
    nat, custom = map_wellness(source, date(2026, 10, 7), date(2026, 10, 8))
    assert nat["vo2max"] == 48.8
    assert custom["GarminVO2MaxCycling"] == 51.2
    assert custom["GarminSleepDeepMinutes"] == 90
    assert custom["GarminSkinTempDeviationC"] == -0.7
    assert custom["GarminFitnessAge"] == 32.5
    assert custom["GarminPredicted10KSeconds"] == 2860
    assert nat["hydrationVolume"] == 2.1
    assert nat["spO2"] == 96.7 and nat["respiration"] == 13.5
    assert custom["GarminSweatLossLitres"] == 1.675


def test_unlogged_nutrition_day_is_not_written_as_zero():
    source = sample()
    source["data"]["nutrition"] = {"dailyNutritionContent": {"calories": 0, "carbs": 0, "fat": 0, "protein": 0}}
    source["data"]["stats"]["consumedKilocalories"] = 0
    nat, _ = map_wellness(source, date(2026, 10, 7), date(2026, 10, 8))
    assert not {"kcalConsumed", "carbohydrates", "protein", "fatTotal"} & set(nat)


def test_sleep_heart_rate_floors_and_scale_natives():
    source = sample()
    source["data"]["sleep"]["dailySleepDTO"]["avgHeartRate"] = 52
    source["data"]["stats"]["floorsAscended"] = 14
    source["data"]["body_composition"] = {"dateWeightList": [{"calendarDate": "2026-10-07", "weight": 78400, "bodyFat": 17.3}]}
    nat, _ = map_wellness(source, date(2026, 10, 7), date(2026, 10, 8))
    assert nat["avgSleepingHR"] == 52 and nat["floorsClimbed"] == 14
    assert nat["weight"] == 78.4 and nat["bodyFat"] == 17.3


def test_recommended_profile_drops_duplicates_goals_and_subscores():
    source = sample()
    source["data"].update({"hill_score": [{"calendarDate": "2026-10-07", "overallScore": 73, "strengthScore": 68, "enduranceScore": 80}],
                           "hydration": {"valueInML": 2100, "goalInML": 2800},
                           "sleep": {"dailySleepDTO": {"sleepTimeSeconds": 27500, "averageSpO2Value": 96.7}}})
    _, all_custom = map_wellness(source, date(2026, 10, 7), date(2026, 10, 8), "all")
    nat, rec = map_wellness(source, date(2026, 10, 7), date(2026, 10, 8), "recommended")
    assert {"GarminHydrationGoalLitres", "GarminStepsGoal", "GarminSleepSpO2Avg"} <= set(all_custom)
    assert not {"GarminHydrationGoalLitres", "GarminStepsGoal"} & set(rec)
    assert rec["GarminSleepSpO2Avg"] == 96.7                  # the night's averages under Garmin's name too
    assert rec["GarminHillScore"] == 73 and rec["GarminHillStrength"] == 68 and nat["spO2"] == 96.7


def test_readiness_is_the_mornings_recovery_the_days_last_reading():
    from garmin_intervals_bridge.mapping import map_wellness, merge_wellness
    src = sample()
    src["data"].pop("morning_readiness", None)
    src["data"]["training_readiness"] = [
        {"timestampLocal": "2026-08-08T21:01:50.0", "inputContext": "AFTER_POST_EXERCISE_RESET", "score": 5,
         "recoveryTime": 5757, "acuteLoad": 795},
        {"timestampLocal": "2026-08-08T09:33:10.0", "inputContext": "AFTER_WAKEUP_RESET", "score": 85,
         "recoveryTime": 1, "acuteLoad": 192},
    ]
    nat, custom = map_wellness(src, date(2026, 8, 8), date(2026, 8, 9))
    assert custom["GarminTrainingReadiness"] == 85                       # the morning
    assert custom["GarminRecoveryTimeMinutes"] == 5757 and custom["GarminRecoveryTimeHours"] == 96.0
    assert custom["GarminAcuteLoad"] == 795                              # the evening
    _, today = map_wellness(src, date(2026, 8, 8), date(2026, 8, 8))
    assert today["GarminTrainingReadiness"] == 85
    assert today["GarminRecoveryTimeMinutes"] == 1 and today["GarminAcuteLoad"] == 192   # the morning, provisionally
    # a mapping correction may replace the bridge's own values, never native ones
    existing = {"GarminRecoveryTimeMinutes": 1, "GarminAcuteLoad": 192, "restingHR": 44}
    patch = merge_wellness(existing, {"restingHR": 50}, custom, rewrite={"GarminRecoveryTimeMinutes", "restingHR"})
    assert patch["GarminRecoveryTimeMinutes"] == 5757 and "restingHR" not in patch and "GarminAcuteLoad" not in patch


def test_values_final_only_at_the_end_of_the_day_and_unlogged_hydration_stays_empty():
    from garmin_intervals_bridge.mapping import map_wellness
    src = sample()
    src["data"]["hydration"] = {"calendarDate": "2026-10-07", "valueInML": 0.0, "goalInML": 3000.0, "sweatLossInML": 722.0}
    src["data"]["stats"]["floorsAscended"] = 14.4895
    src["data"]["max_metrics"] = [{"generic": {"vo2MaxPreciseValue": 47.4}, "cycling": {"vo2MaxPreciseValue": 51.2}}]
    src["data"]["body_composition"] = {"dateWeightList": [{"calendarDate": "2026-10-08", "weight": 83350, "bodyFat": 23.5},
                                                          {"calendarDate": "2026-10-07", "weight": 83100, "bodyFat": 23.6}]}
    today, past = date(2026, 10, 8), date(2026, 10, 7)
    nat_today, cus_today = map_wellness(src, today, today)
    nat_past, cus_past = map_wellness(src, past, today)
    assert "vo2max" not in nat_today and "vo2max" in nat_past               # a run later today may revise it
    assert "weight" in nat_today and "weight" in nat_past                    # a weigh-in is final at once
    assert "hydrationVolume" not in nat_past and cus_past["GarminSweatLossLitres"] == 0.722
    assert nat_past["floorsClimbed"] == 14


def test_chronic_load_ratio_and_optimal_range_of_a_finished_day():
    src = sample()

    def entry(day, chronic, primary):
        return {"calendarDate": day, "primaryTrainingDevice": primary, "acuteTrainingLoadDTO": {
            "dailyTrainingLoadAcute": 459, "dailyTrainingLoadChronic": chronic, "dailyAcuteChronicWorkloadRatio": 0.9,
            "minTrainingLoadChronic": 388.8, "maxTrainingLoadChronic": 729.0, "acwrStatus": "OPTIMAL"}}

    src["data"]["daily_training_status"] = {"latestTrainingStatusData": {
        "1": entry("2026-10-07", 999, False), "2": entry("2026-10-07", 486, True)}}
    _, custom = map_wellness(src, date(2026, 10, 7), date(2026, 10, 8))
    assert custom["GarminChronicLoad"] == 486 and custom["GarminLoadRatio"] == 0.9      # the primary device's
    assert (custom["GarminAcuteLoadOptimalLow"], custom["GarminAcuteLoadOptimalHigh"]) == (389, 729)
    _, today = map_wellness(src, date(2026, 10, 7), date(2026, 10, 7))
    assert "GarminChronicLoad" not in today                    # comes with the day's final read
    # one device, no primary flag: its entry; an entry of an earlier day is not this day's load
    src["data"]["daily_training_status"] = {"latestTrainingStatusData": {"1": entry("2026-10-07", 486, None)}}
    assert map_wellness(src, date(2026, 10, 7), date(2026, 10, 8))[1]["GarminChronicLoad"] == 486
    # the acute load comes from Training Readiness; a device without it: from the training status
    assert map_wellness(src, date(2026, 10, 7), date(2026, 10, 8))[1]["GarminAcuteLoad"] == 422
    src["data"].pop("morning_readiness")
    assert map_wellness(src, date(2026, 10, 7), date(2026, 10, 8))[1]["GarminAcuteLoad"] == 459
    src["data"]["daily_training_status"] = {"latestTrainingStatusData": {"1": entry("2026-10-06", 486, True)}}
    assert "GarminChronicLoad" not in map_wellness(src, date(2026, 10, 7), date(2026, 10, 8))[1]


def test_stress_levels_only_on_a_day_with_stress_data():
    data = sample()
    data["data"]["stats"].update({"averageStressLevel": None, "maxStressLevel": -1,
                                  "restStressDuration": 0, "lowStressDuration": 0})
    _, custom = map_wellness(data, date(2026, 10, 7), date(2026, 10, 8))
    assert not any(code.startswith("GarminStress") for code in custom)
    _, today = map_wellness(sample(), date(2026, 10, 8), date(2026, 10, 8))     # the running day: no totals yet
    assert "GarminStressRestMinutes" not in today and "GarminStressMax" not in today


def test_large_endurance_score():
    data = sample()
    data["data"]["endurance_score"][0]["overallScore"] = 11554        # test a value greater than 10000
    nat, custom = map_wellness(data, date(2026, 10, 7), date(2026, 10, 8))
    assert custom["GarminEnduranceScore"] == 11554


def test_day_totals_past_the_old_limits():
    # Body Battery charged/drained are a day's totals, not a level: a nap charges again what the afternoon
    # drains again (102 charged seen in a real archive); a 100-mile race takes far more than 100,000 steps
    data = sample()
    data["data"]["body_battery"][0].update(charged=102, drained=131)
    data["data"]["stats"]["totalSteps"] = 162000
    native, custom = map_wellness(data, date(2026, 10, 7), date(2026, 10, 8))
    assert custom["GarminBodyBatteryCharged"] == 102 and custom["GarminBodyBatteryDrained"] == 131
    assert native["steps"] == 162000
    data["data"]["body_battery"][0].update(charged=5000)                   # still no garbage
    assert "GarminBodyBatteryCharged" not in map_wellness(data, date(2026, 10, 7), date(2026, 10, 8))[1]


def _local_ms(*clock):
    """A Garmin `...TimestampLocal`: the local clock time written as if it were UTC, in milliseconds."""
    from datetime import datetime, timezone
    return int(datetime(*clock, tzinfo=timezone.utc).timestamp() * 1000)


def test_bedtime_wake_time_and_garmins_optimal_window_in_hours_from_midnight():
    # GitHub #28: a real night (21.12.2026, Personal API and Garmin Connect alike), Garmin's sleep alignment
    data = sample()
    data["data"]["sleep"]["dailySleepDTO"].update(
        sleepStartTimestampLocal=_local_ms(2026, 12, 21, 1, 56, 20), sleepEndTimestampLocal=_local_ms(2026, 12, 21, 10, 0, 20),
        sleepAlignment={"status": "ALIGNED", "sleepNeedBaselineMins": 500, "optimalSleepWindowStartMins": 60,
                        "optimalSleepWindowEndMins": 560, "optimalSleepWindowMidpointMins": 310,
                        "lastSleepMidpointMins": 358})
    _, custom = map_wellness(data, date(2026, 12, 21), date(2026, 12, 22))
    assert (custom["GarminBedtime"], custom["GarminSleepMidpoint"], custom["GarminWakeTime"]) == (1.94, 5.97, 10.01)
    assert (custom["GarminOptimalSleepStart"], custom["GarminOptimalSleepMidpoint"],
            custom["GarminOptimalSleepEnd"]) == (1.0, 5.17, 9.33)
    assert custom["GarminSleepTimingOffsetMinutes"] == 48                 # 48 min later than optimal: still aligned
    assert all(code in CUSTOM_FIELDS for code in custom)


def test_a_bedtime_before_midnight_counts_back_from_it_so_the_line_does_not_jump():
    data = sample()
    data["data"]["sleep"]["dailySleepDTO"].update(
        sleepStartTimestampLocal=_local_ms(2026, 12, 20, 23, 30), sleepEndTimestampLocal=_local_ms(2026, 12, 21, 7, 30),
        sleepAlignment={"status": "BEHIND", "optimalSleepWindowStartMins": -60, "optimalSleepWindowEndMins": 420,
                        "optimalSleepWindowMidpointMins": 180, "lastSleepMidpointMins": 210})
    _, custom = map_wellness(data, date(2026, 12, 21), date(2026, 12, 22))
    assert (custom["GarminBedtime"], custom["GarminSleepMidpoint"], custom["GarminWakeTime"]) == (-0.5, 3.5, 7.5)
    assert custom["GarminOptimalSleepStart"] == -1.0 and custom["GarminSleepTimingOffsetMinutes"] == 30


def test_no_window_while_the_watch_is_still_learning_and_no_timing_without_a_night():
    data = sample()
    data["data"]["sleep"]["dailySleepDTO"].update(
        sleepStartTimestampLocal=_local_ms(2026, 2, 21, 0, 10), sleepEndTimestampLocal=_local_ms(2026, 2, 21, 8, 0),
        sleepAlignment={"status": "ONBOARDING", "optimalSleepWindowStartMins": None, "optimalSleepWindowEndMins": None,
                        "optimalSleepWindowMidpointMins": None, "lastSleepMidpointMins": 455})
    _, custom = map_wellness(data, date(2026, 2, 21), date(2026, 2, 22))
    assert custom["GarminBedtime"] == 0.17 and custom["GarminWakeTime"] == 8.0
    assert not {"GarminOptimalSleepStart", "GarminOptimalSleepEnd", "GarminSleepTimingOffsetMinutes"} & set(custom)
    for start, end in ((None, _local_ms(2026, 2, 21, 8, 0)), (_local_ms(2026, 2, 21, 8, 0), _local_ms(2026, 2, 21, 8, 0))):
        data["data"]["sleep"]["dailySleepDTO"].update(sleepStartTimestampLocal=start, sleepEndTimestampLocal=end)
        _, custom = map_wellness(data, date(2026, 2, 21), date(2026, 2, 22))
        assert "GarminBedtime" not in custom and "GarminWakeTime" not in custom


def test_sleep_need_and_recommended_bedtime_of_the_night():
    # a real night (23.12.2026): Garmin's sleep coach, minutes of the day; nextSleepNeed is the coming night
    data = sample()
    sleep = data["data"]["sleep"]["dailySleepDTO"]
    sleep.update(sleepTimeSeconds=26220,
                 sleepNeed={"calendarDate": "2026-12-23", "baseline": 500, "actual": 520, "feedback": "INCREASED",
                            "recommendedBedtimeStartMins": 50, "recommendedBedtimeEndMins": 90},
                 nextSleepNeed={"calendarDate": "2026-12-24", "baseline": 500, "actual": 560,
                                "recommendedBedtimeStartMins": 10, "recommendedBedtimeEndMins": 90})
    _, custom = map_wellness(data, date(2026, 12, 23), date(2026, 12, 24))
    assert custom["GarminSleepNeedMinutes"] == 520
    assert (custom["GarminRecommendedBedtimeStart"], custom["GarminRecommendedBedtimeEnd"]) == (0.83, 1.5)
    assert all(code in CUSTOM_FIELDS for code in custom)
    # 23:50 comes as 1430: before midnight, like the bedtime, so that the window's two lines stay together
    sleep["sleepNeed"].update(recommendedBedtimeStartMins=1430, recommendedBedtimeEndMins=0)
    _, custom = map_wellness(data, date(2026, 12, 23), date(2026, 12, 24))
    assert (custom["GarminRecommendedBedtimeStart"], custom["GarminRecommendedBedtimeEnd"]) == (-0.17, 0.0)


def test_sleep_need_without_a_bedtime_and_none_without_a_night():
    codes = {"GarminSleepNeedMinutes", "GarminRecommendedBedtimeStart", "GarminRecommendedBedtimeEnd"}
    data = sample()
    sleep = data["data"]["sleep"]["dailySleepDTO"]
    sleep.update(sleepTimeSeconds=26220, sleepNeed={"baseline": 480, "actual": 480})   # Garmin until August 2025
    _, custom = map_wellness(data, date(2025, 5, 1), date(2025, 5, 2))
    assert codes & set(custom) == {"GarminSleepNeedMinutes"}
    for change in ({"sleepNeed": None}, {"sleepNeed": {"actual": 480, "recommendedBedtimeStartMins": 60},
                                         "sleepTimeSeconds": None}):                # the watch was not worn
        sleep.update(change)
        assert not codes & set(map_wellness(data, date(2025, 5, 1), date(2025, 5, 2))[1])
