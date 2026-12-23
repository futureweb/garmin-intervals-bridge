# Field mapping

Two very different mechanisms, deliberately.

## Activities: your custom items are the mapping

The bridge does not carry a table of Garmin FIT fields. It reads the
definitions of your own Intervals custom items (`GET /athlete/{id}/custom-item`)
and uses them exactly as Intervals does when it processes a file itself:

| Custom item | Definition field | Example | Bridge reads |
| --- | --- | --- | --- |
| `ACTIVITY_FIELD` | `content.fit_session_field` | `"total_training_effect"` | that `session` field |
| | | `"178"` | `session` field number 178 |
| | | `"140.9"` | message 140, field 9 (last non-null) |
| | `content.script` (optional) | `activity.isNew ? activity.RecoveryTime / 60 : activity.RecoveryTime` | first-import conversion `/ 60` |
| | | `activity.LTHRdetected == 0 ? NaN : activity.LTHRdetected` | `0` means "no value" |
| `ACTIVITY_STREAM` | `content.fit_record_field` | `"stance_time"` | that `record` field, per record |
| | `content.script` | `for (let m of icu.fit.record) { let f = m.f_138; if (f) data.setAt(m.timestamp.value, f.value/1000) }` | record field 138, `/ 1000` |

Definitions the bridge cannot interpret safely (scripts over other
messages, arithmetic beyond constant factors, fields computed from other
fields) are reported as *unsupported* in every plan and never written. A
stream script counts only when it is exactly the form above: one record
field, written at the record's time, as it is or multiplied/divided by
constants – a condition, a value changed before it is written, a second field
or a FIT field *and* a script make it unsupported.
Select fields accept only their configured option values.

Values are aligned to the activity's `time` stream by timestamp and refused
when fewer than 95 % of the points line up. Streams already present on the
activity are skipped unless `--refresh-own-streams` names one the bridge
wrote itself.

Public community items such as *Recovery Time*, *Sweat loss*, *Stamina at
start/end*, *Minimum Stamina* and the *Stamina* / *Potential Stamina*
streams carry the Garmin-internal IDs (message 140, session fields 178 and
205–207, record fields 137/138); adding them to your account is all it
takes for the bridge to fill them.

### Training Effect and load from Garmin's summary

Some devices write no Training Effect and no training load into their file – an Edge 510, say –
and Garmin Connect computes them afterwards. For a field that reads `total_training_effect`,
`total_anaerobic_training_effect` or `training_load_peak` without a conversion (a script that only
turns 0 into "no value" is fine), the bridge then takes Garmin's own summary of the activity:
`trainingEffect`, `anaerobicTrainingEffect` and `activityTrainingLoad`, in the same units as the
session fields. Only when the original lacks the field, and only values above 0. The rules are those
for a value from the file: an empty field is filled, and so is a 0 Intervals stored for it while
Garmin's copy lacks the field, or a value the bridge wrote there itself; any other value stays. The
file's own value always comes first.

The Training Effect label (Recovery, Base, Tempo, Threshold, VO2 Max, Anaerobic, Sprint) comes from
the summary too, for a field that reads session field 188 (`188` or `18.188`) – where the device
writes the label as a number – without a conversion. Garmin's summary names it (`trainingEffectLabel`): `RECOVERY` 1,
`AEROBIC_BASE` 2, `TEMPO` 3, `LACTATE_THRESHOLD` 4, `VO2MAX` 5, `ANAEROBIC_CAPACITY` 6, `SPEED` 7
(checked against 350 files that carry both); any other name fills nothing, and a select field takes
only one of its own options. This only for a file without a Training Effect of its own: a device that
writes the effect but no label, a Forerunner 620 say, gets none from Garmin either.

In enrich mode a new activity's summary counts as final in the next activity scan of a scheduled run
at least twelve hours after the start (for an activity the scan still lists, the same look that reads
its fluid and food). An activity the scan no longer lists by then is done by its mark, a few per run,
the longest waiting first. A value from an earlier summary goes in at once and is corrected then if
Garmin changed it. `enrich <id or link>` asks Garmin for the summary right away unless the archived
one is final and has every value.

### Fluid and food logged for an activity

Garmin keeps what you logged during or after an activity in its activity
summary: `waterConsumed` (ml) and `caloriesConsumed` (kcal), next to its
sweat loss estimate `waterEstimated` (ml). The bridge writes them into private
activity fields it creates itself, only where the activity has no value yet:

| Field | Source | Unit |
|---|---|---|
| `GarminFluidIntake` | `waterConsumed`; FIT session field 179 | ml |
| `GarminCaloriesConsumed` | `caloriesConsumed`; FIT session field 177 | kcal |
| `GarminSweatLoss` | `waterEstimated`; FIT session field 178 – not when a field of your own reads 178 from the file already | ml |
| `GarminFluidBalance` | fluid intake − sweat loss, when both are known | ml |
| `GarminSweatRate` | sweat loss per hour of timer time (activities of 10 minutes or more) | ml/h |

What the device knows – an Edge asks for food and drink right after the ride –
is in the original file too, in session fields the public FIT profile does not
name (177, 178, 179), and is written as soon as the bridge has the original.
A drink logged later in the app is only in the summary, so that is read once
more about twelve hours after the start (one request per activity) and fills
what is still empty; `backfill --scope activities --from DATE --intake` fills
the past from the archive without asking Garmin. It finds the Intervals activity
by the Garmin id in its external id, else – Intervals' first Garmin import names
Garmin's file, not the activity – by start and duration, only when exactly one
copy of the official sync agrees. Garmin records no sodium and
no grams of carbohydrate, and no time of each intake (the eat and drink markers
in the file are the device's reminders).

## Wellness: an explicit, unit-checked table

Only scalars with reviewed meaning are written, and only where the day has
no value yet – except `GarminKcalBalance`, the bridge's own derived field, which
follows the intake in Intervals (see its row). Locked days are skipped. Running totals of the current day
wait until tomorrow. Recovery time, acute load and the status metrics
(endurance and hill scores, cycling VO₂max, fitness age, race predictions)
are written in the morning as Garmin reports them then and replaced by the
day's last values at its final read; they are the bridge's own fields, so
replacing them is allowed. Native fields are never replaced this way – with one
exception: today's `restingHR` is written in the morning as the night's (so
ImReady4 need not wait for tomorrow when the official wellness import is off),
and the final read replaces it with the day's value – only if the bridge wrote it
into an empty field and Intervals still holds exactly that value. A value from the
official import, one you typed in, or the night's put back over a Health Snapshot
stays. The bridge tells its value only by the number: one typed in, or written by
the official import, with exactly the same number counts as the bridge's and gets
Garmin's value of the day at the final read.

*Key alone* says whether the value also comes with a Garmin Personal API key
alone (see [PERSONAL_API.md](PERSONAL_API.md)); everything comes with the
sign-in, and with both (hybrid) nothing is missing.

### Native Intervals fields

| Intervals | Garmin source | Unit / note | Key alone |
| --- | --- | --- | --- |
| `restingHR` | `stats.restingHeartRate` (fallback sleep); today the night's, `sleep.restingHeartRate` (fallback `stats`), replaced at the final read | bpm | ✓ |
| `hrv` | `hrv.hrvSummary.lastNightAvg` | ms (overnight rMSSD average) | ✓ |
| `avgSleepingHR` | `sleep.dailySleepDTO.avgHeartRate` | bpm | ✓ |
| `sleepSecs` | `sleep.dailySleepDTO.sleepTimeSeconds` | s | ✓ |
| `sleepScore` | `sleep.dailySleepDTO.sleepScores.overall.value` | 0–100 | ✓ |
| `sleepQuality` | `sleep.dailySleepDTO.sleepScores.overall.qualifierKey`: Excellent 1, Good 2, Fair 3, Poor 4 | Intervals' 1–4 scale, as the official import maps it | ✓ |
| `spO2` | `sleep.dailySleepDTO.averageSpO2Value` | % | ✓ |
| `respiration` | `sleep.dailySleepDTO.averageRespirationValue` | breaths/min | ✓ |
| `readiness` | morning training readiness `score` | 0–100 | – |
| `vo2max` | `max_metrics.generic.vo2MaxPreciseValue` | ml/kg/min (running) | – |
| `steps` | `stats.totalSteps` | yesterday or older | ✓ |
| `floorsClimbed` | `stats.floorsAscended` | yesterday or older | ✓ |
| `hydrationVolume` | `hydration.valueInML / 1000` | litres | ✓ |
| `kcalConsumed` | nutrition `dailyNutritionContent.calories` (fallback `stats.consumedKilocalories`) | kcal; `0` = not logged, never written | ✓ |
| `carbohydrates`, `protein`, `fatTotal` | nutrition `dailyNutritionContent.carbs/protein/fat` | g | ✓ |
| `GarminCarbsKcal`, `GarminProteinKcal`, `GarminFatKcal` (custom) | the same grams x 4 / 4 / 9 (Atwater factors) | kcal; only for the stacked macro chart, whose percentages are then the energy share Garmin shows | ✓ |
| `GarminTotalCalories` (custom) | `stats.totalKilocalories` (BMR + active) | kcal; the "burn" side of intake vs. burn | ✓ |
| `GarminKcalBalance` (custom) | `kcalConsumed - GarminTotalCalories`, finished days with an intake – the one in Intervals, also from another app or typed in later: the daily run keeps the last 7 days in line, `kcal-balance` older ones | kcal; weekly / monthly totals in the energy-balance charts | ✓ |
| `weight` | `body_composition.dateWeightList[].weight / 1000` | kg | ✓ |
| `bodyFat` | `body_composition.dateWeightList[].bodyFat` | % | ✓ |
| `systolic`, `diastolic` | `blood_pressure.measurementSummaries[].measurements[]` of the day: the first reading (`BRIDGE_BLOOD_PRESSURE=first`, default) or the average (`average`); only from a read after the day ended (usually the next morning), never one half next to a value typed in; a reading with systolic outside 50–300, diastolic outside 20–200 or diastolic not below systolic is left out | mmHg | – |

Deliberately **not** mapped: Garmin stress 0–100 → Intervals `stress`
(a 1–4 subjective scale); Garmin training load → Intervals CTL/ATL
(different models); intraday series of any kind.

### Private custom fields (`Garmin…`, `BodyBattery…`)

Created as private numeric `INPUT_FIELD`s on first `--apply`; existing
definitions with the same code are reused, never changed.

| Code | Source | Profile | Key alone |
| --- | --- | --- | --- |
| `BodyBatteryMax`, `BodyBatteryMin` | `stats.bodyBatteryHighestValue/LowestValue` | both | ✓ |
| `GarminBodyBatteryCharged`, `GarminBodyBatteryDrained` | `body_battery[].charged/drained` | both | ✓ |
| `GarminTrainingReadiness`, `GarminRecoveryTimeMinutes`, `GarminRecoveryTimeHours` (the same in hours, for the chart), `GarminAcuteLoad` | readiness: the morning's score; recovery and load of the morning, replaced by the evening's | both | – |
| `GarminChronicLoad`, `GarminLoadRatio`, `GarminAcuteLoadOptimalLow`, `…High` | Garmin's training status of a finished day, the primary device's entry, of that day (`daily_training_status` → `acuteTrainingLoadDTO`): chronic load, acute:chronic ratio, and the optimal range of the acute load that Garmin draws from the chronic load; a device without Training Readiness gets `GarminAcuteLoad` from there too | both | – |
| `GarminHRV5MinHigh`, `GarminHRV7DayAvg` | `hrv.hrvSummary` | both | ✓ |
| `GarminSleepDeepMinutes`, `…REMMinutes`, `…LightMinutes`, `…AwakeMinutes` | sleep stages / 60 | both | ✓ |
| `GarminBedtime`, `GarminWakeTime`, `GarminSleepMidpoint` | `sleep.dailySleepDTO.sleepStart/EndTimestampLocal`, in hours from midnight (23:30 = −0.5; the wake time 0–24) | both | ✓ |
| `GarminOptimalSleepStart`, `…End`, `…Midpoint` | `sleep.dailySleepDTO.sleepAlignment.optimalSleepWindow…Mins` / 60 (newer watches; none while `status` is `ONBOARDING`) | both | ✓ |
| `GarminSleepTimingOffsetMinutes` | `sleepAlignment.lastSleepMidpointMins − optimalSleepWindowMidpointMins`: + later, − earlier; Garmin calls a night aligned within ±60 | both | ✓ |
| `GarminSleepNeedMinutes` | `sleep.dailySleepDTO.sleepNeed.actual`: what Garmin's sleep coach recommended for the night that ends on this day (only with a recorded night) | both | ✓ |
| `GarminRecommendedBedtimeStart`, `…End` | `sleepNeed.recommendedBedtimeStart/EndMins` / 60, in hours from midnight like `GarminBedtime` (Garmin's 1430 = 23:50 = −0.17); not every watch with a sleep need has it (an Epix Pro Gen 2 does not), on the reference account since August 2025 | both | ✓ |
| `GarminSleepStressAvg`, `GarminSkinTempDeviationC` | sleep | both | stress ✓, skin temperature – |
| `GarminStressAvg`, `GarminActiveCalories`, `GarminTotalCalories`, `GarminIntensityModerateMinutes`, `GarminIntensityVigorousMinutes` | `stats` | both | ✓ |
| `GarminStressMax`, `GarminStressRestMinutes`, `…LowMinutes`, `…MediumMinutes`, `…HighMinutes`, `…ActivityMinutes`, `…UnmeasuredMinutes` | `stats.maxStressLevel`; `stats.rest/low/medium/high/activity/uncategorizedStressDuration` / 60: the day in Garmin Connect's four stress levels, plus the time in activities and the time with too much movement to measure (the six add up to the time the device was worn); finished days with a stress average only | both | ✓ |
| `GarminEnduranceScore`, `GarminHillScore`, `GarminHillStrength`, `GarminHillEndurance` | scores | both | – |
| `GarminFitnessAge` | fitness age | both | ✓ |
| `GarminPredicted5KSeconds`, `…10KSeconds`, `…HalfSeconds`, `…MarathonSeconds` | race predictions | both | – |
| `GarminSweatLossLitres` | `hydration.sweatLossInML / 1000` | both | – |
| `GarminVO2MaxCycling` | `max_metrics.cycling` | both | – |
| `GarminSleepSpO2Lowest` | `sleep.dailySleepDTO.lowestSpO2Value` | both | ✓ |
| `GarminSleepRespirationLowest`, `…Highest` | `sleep.dailySleepDTO.lowest/highestRespirationValue` | both | ✓ (from the hourly averages: 1–2 breaths/min wider than Garmin Connect shows) |
| `GarminSleepBodyBatteryChange` | `sleep.bodyBatteryChange` (may be negative) | both | – |
| `GarminHRVBaselineLow`, `…High` | `hrv.hrvSummary.baseline.balancedLow/balancedUpper` (Garmin's "balanced" band) | both | ✓ |
| `GarminSnapshotHR`, `…RMSSD`, `…SDRR`, `…Respiration`, `…SpO2`, `…Stress` | the day's first Health Snapshot, from the device's original wellness files (session averages); with the day's final read, or the same day once today's files from the morning include it | both | – |
| `GarminSleepSpO2Avg`, `GarminSleepRespirationAvg` | the same night averages as native `spO2` / `respiration`, under Garmin's name | both | ✓ |
| `GarminStepsGoal`, `GarminHydrationGoalLitres` | targets, not measurements | `all` only | ✓ |
| `GarminAchievableFitnessAge` | derived from fitness age | `all` only | ✓ |

Everything Garmin returns is archived as `raw/YYYY-MM-DD.json` regardless
of whether it is mapped, so a future mapping can be added without
re-fetching the past.

### Health Snapshots and the native fields

The official integration writes a Health Snapshot's heart rate, RMSSD and
SpO2 into Intervals' resting HR, HRV and SpO2, replacing the night's values
with two minutes in a chair. When a native value equals one of that day's
snapshots and the night's value differs, the bridge puts the night's value
back (the only case besides a filtered file in which it replaces an existing
value); the snapshot keeps its own `GarminSnapshot…` fields. This happens on
the same day: after the morning read the bridge keeps an eye on today's HRV in
Intervals (no Garmin request), and when it moves away from the night's, it
reads today's files once to see whether a snapshot explains it. Untick SpO2
in Intervals' Garmin wellness settings: the official integration only ever
delivers it from snapshots, the bridge brings the overnight average. Resting
HR and HRV can stay ticked, they bring the night's values early. The bridge
tells a snapshot's value by its number: with a second HRV or resting-HR source
(another app, a value typed in) that happens to equal a snapshot's, that value
is replaced by the night's too.

## Notes on enrich mode

- Where Garmin filtered out a field's FIT source, Intervals stores `0`; the
  bridge replaces that placeholder with the original's value, and its own
  earlier value too when the original now says something else (a changed
  conversion, say). Any other value there may be yours – typed in by hand – and
  stays. Fields whose source the partner copy still carries are never changed.
- Before a stream is written, the bridge aligns a stream both sides already
  have (heart rate, else cadence) the same way and compares it with what
  Intervals holds. A mismatch means the time origins differ; the streams are
  then skipped and the journal says so. Without a shared stream, the streams
  are written only when the original's first record and that of Intervals'
  copy fall on the same second.
- An activity enriched earlier is looked at again when the athlete's field
  definitions change (a new custom field or stream); only what is still
  missing gets added. A long-running `run` reads the definitions again for
  every full run, so a new field needs no restart.
