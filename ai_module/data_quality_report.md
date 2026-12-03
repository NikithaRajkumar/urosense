# Standalone urine data quality monitoring

## Status

Implemented as `data_quality.py`, independently of any trained model and
without changing `urine_analysis.py`, `kdigo_engine.py`, existing tests, or
dashboard/device/Firebase files. No measurements were imputed, and no clinical
risk score is generated.

## Resolved input ambiguities

Inspection of the existing data structures found that `UrineMeasurement.timestamp`
is the **end** of the urine-production interval, while `duration_hours` defaults
to one hour. The existing type has no separate availability timestamp. The
standalone monitor therefore adds a `DataQualityObservation` wrapper containing
the existing measurement, `available_at`, and an explicit
`duration_confirmed` flag. The default duration is not treated as source
evidence: callers must confirm it before an interval can be considered usable.

The following policies were confirmed before implementation:

- Partial but valid urine history may be usable for screening; coverage and
  history sufficiency are reported separately. This does not mean every
  screening criterion can be assessed.
- Prediction eligibility requires complete coverage of the preceding 24 hours
  by default. The lookback can be set explicitly by the caller.
- A missing availability timestamp is unknown and makes that observation
  ineligible for prediction; it is never inferred from measurement time.
- Measurements with `available_at` or interval-end `timestamp` after the cutoff
  are excluded from prediction-eligible observation indices.

## Implemented behavior

Call `assess_data_quality(patient_weight_kg, observations, prediction_cutoff,
prediction_lookback_hours=24.0)`. Each observation is a
`DataQualityObservation` wrapping a `UrineMeasurement`. The measurement
timestamp is its interval end; duration must be explicitly confirmed, and
availability is tracked independently.

The returned `DataQualityResult` contains:

- `overall_status`: `valid`, `partial`, `insufficient_history`, or `invalid`.
  Empty input is `partial` when no prediction cutoff is requested; with a
  cutoff, it is `insufficient_history`. Empty observations are never `valid`.
- `missing_measurements` and `invalid_measurements`, each with field and
  observation index where applicable.
- `timestamp_issues`, including invalid, duplicate, overlapping,
  unavailable-at-cutoff, and unknown-availability cases.
- `coverage`: requested cutoff/lookback, observed span, covered and missing
  hours, completeness, and explicit uncovered time segments.
- `screening_usable` and `screening_ineligibility_reasons`.
- `prediction_usable` and `ineligibility_reasons`.
- `prediction_eligible_observation_indices` and per-observation eligibility
  explanations. Late, missing-availability, invalid, missing-volume, and
  out-of-window observations are not included as eligible inputs.
- `to_dict()` for a plain serializable result structure.

### Validation and coverage rules

- Missing weight or volume is reported as missing. For compatibility with
  common tabular inputs, `None` and NaN are treated as missing; infinity and
  negative volumes are invalid. Zero volume is a valid observation, not a
  missing-value substitute.
- Weight must be a positive finite value in kg. This module checks the
  numerical value but cannot verify the source unit.
- Durations must be positive, finite, and explicitly confirmed. Unconfirmed
  duration, duplicate measurement timestamps, invalid timestamps, timezone
  awareness mismatches, and overlapping intervals prevent the affected data
  from being eligible.
- Offset-aware timestamps are normalized to UTC for comparisons; naive
  timestamps remain naive and are never assigned an inferred timezone. Mixing
  timezone-aware and naive timestamps is invalid.
- No hourly sampling cadence is assumed. The interval start is calculated
  from the interval-end timestamp and confirmed duration. Coverage is the union
  of valid, nonmissing, prediction-eligible intervals clipped to the configured
  lookback; uncovered segments are reported, not filled.
- `screening_usable` requires a valid weight, at least one valid nonmissing
  measured interval, and no invalid observation or temporal structure. This is
  conservative: an invalid observation makes screening unusable even when
  other observations are valid. Partial history is allowed; this is not a
  statement that all KDIGO windows are complete.
- `prediction_usable` additionally requires a valid cutoff and complete
  lookback coverage. A row is eligible only when its measurement interval ends
  no later than the cutoff and its known availability time is no later than the
  cutoff. Missing-volume, invalid-volume, unknown-availability, invalid-
  availability, and late-availability rows do not contribute to eligible
  indices or coverage.
- Invalid lookback configuration raises `ValueError`; invalid clinical data is
  represented in the structured result.

## Assumptions and limitations

- Inputs use the canonical names/units `volume_ml` and `patient_weight_kg`.
  The monitor does not infer or convert source units; adapters must verify
  semantics before constructing measurements.
- The existing `UrineMeasurement` contract says volume represents production
  over its interval. The monitor cannot prove that a source value is an
  interval volume rather than a cumulative reading.
- Availability timestamps must come from the source. When missing, prediction
  eligibility is denied for that observation.
- `screening_usable` is intentionally a coarse data-readiness flag. The
  existing clinical engine remains responsible for its screening result and
  its own history/criterion interpretation.
- `overall_status` describes the observed input quality; it is not a clinical
  status. A valid or partial result does not mean normal urine output.
- No Firebase, ESP32, dashboard, dataset, model, or live-data integration is
  included. The module does not diagnose AKI or generate probabilities.

## Test results

Added `test_data_quality.py` with 22 tests covering well-formed and empty
history, missing and boolean numeric inputs, invalid weights and volumes,
invalid measurement and availability timestamps, equal instants expressed
with different UTC offsets, mixed aware/naive timestamps, aware cutoff
eligibility, invalid durations, duplicate timestamps, overlapping intervals,
missing intervals, insufficient history, unknown availability, and
post-cutoff measurement/availability handling. Regression checks confirm
invalid or unavailable observations do not inflate coverage or enter
prediction-eligible indices.

Command run:

```text
python -m unittest discover -s ai_module -p "test_*.py" -v
```

Result: **82 tests passed, 0 failed** (60 existing tests and 22
data-quality tests). Tests use simulated values only.
