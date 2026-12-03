"""Standalone quality checks for timed urine observations.

This module reports data usability only. It does not impute observations,
calculate clinical risk, or change the behavior of the clinical engines.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Iterable, Optional, Union

from .urine_analysis import UrineMeasurement, validate_patient_weight

Timestamp = Union[datetime, str]


@dataclass(frozen=True)
class DataQualityObservation:
    """A urine interval plus source-availability metadata.

    ``measurement.timestamp`` is the interval end according to
    :class:`UrineMeasurement`. Callers must set ``duration_confirmed`` only
    when the interval duration is supported by source semantics; the existing
    measurement type defaults its duration to one hour.
    """

    measurement: UrineMeasurement
    available_at: Optional[Timestamp] = None
    duration_confirmed: bool = False


@dataclass
class DataQualityResult:
    """Structured data-quality and point-in-time eligibility assessment."""

    overall_status: str
    missing_measurements: list[dict[str, Any]]
    invalid_measurements: list[dict[str, Any]]
    timestamp_issues: list[dict[str, Any]]
    coverage: dict[str, Any]
    screening_usable: bool
    prediction_usable: bool
    screening_ineligibility_reasons: list[str]
    ineligibility_reasons: list[str]
    prediction_eligible_observation_indices: list[int]
    observation_eligibility: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        """Return a plain structure suitable for serialization."""
        return asdict(self)


@dataclass
class _ParsedObservation:
    index: int
    measurement_time: Optional[datetime] = None
    available_at: Optional[datetime] = None
    interval_start: Optional[datetime] = None
    volume_ml: Optional[float] = None
    duration_hours: Optional[float] = None
    volume_present: bool = False
    valid: bool = True
    interval_valid: bool = True
    availability_valid: bool = True
    reasons: list[str] = field(default_factory=list)


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError("invalid ISO-8601 timestamp") from exc
    else:
        raise ValueError("timestamp must be a datetime or ISO-8601 string")
    if parsed.tzinfo is not None and parsed.utcoffset() is not None:
        return parsed.astimezone(timezone.utc)
    return parsed


def _is_aware(value: datetime) -> bool:
    try:
        return value.tzinfo is not None and value.utcoffset() is not None
    except (OverflowError, ValueError):
        return False


def _parse_number(
    value: Any, *, nan_is_missing: bool = True
) -> tuple[Optional[float], Optional[str]]:
    if value is None:
        return None, "missing"
    if isinstance(value, bool):
        return None, "not_numeric"
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None, "not_numeric"
    if math.isnan(number):
        return (None, "missing") if nan_is_missing else (None, "non_finite")
    if not math.isfinite(number):
        return None, "non_finite"
    return number, None


def _append_issue(
    issues: list[dict[str, Any]],
    index: int,
    field: str,
    reason: str,
) -> None:
    issues.append(
        {
            "observation_index": index,
            "field": field,
            "reason": reason,
        }
    )


def _merge_coverage_intervals(
    intervals: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    merged: list[tuple[datetime, datetime]] = []
    for start, end in sorted(intervals, key=lambda value: (value[0], value[1])):
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        elif end > merged[-1][1]:
            merged[-1] = (merged[-1][0], end)
    return merged


def _uncovered_intervals(
    start: datetime,
    end: datetime,
    covered: list[tuple[datetime, datetime]],
) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    cursor = start
    for interval_start, interval_end in covered:
        if interval_start > cursor:
            gap_end = min(interval_start, end)
            if gap_end > cursor:
                gaps.append(
                    {
                        "start": cursor.isoformat(),
                        "end": gap_end.isoformat(),
                        "duration_hours": (
                            gap_end - cursor
                        ).total_seconds() / 3600.0,
                    }
                )
        cursor = max(cursor, interval_end)
        if cursor >= end:
            break
    if cursor < end:
        gaps.append(
            {
                "start": cursor.isoformat(),
                "end": end.isoformat(),
                "duration_hours": (end - cursor).total_seconds() / 3600.0,
            }
        )
    return gaps


def _validate_required_hours(value: Any) -> float:
    parsed, error = _parse_number(value)
    if error is not None or parsed is None or parsed <= 0:
        raise ValueError("prediction_lookback_hours must be a positive finite number")
    return parsed


def assess_data_quality(
    patient_weight_kg: Any,
    observations: Iterable[DataQualityObservation],
    prediction_cutoff: Optional[Timestamp] = None,
    prediction_lookback_hours: float = 24.0,
) -> DataQualityResult:
    """Assess measurement integrity, history coverage, and cutoff eligibility.

    Screening is considered usable with a valid weight and at least one valid,
    nonmissing interval, even if the remaining history is partial. Prediction
    eligibility requires complete coverage of the configured lookback ending
    at ``prediction_cutoff``. Measurements without a confirmed duration or a
    known ``available_at`` time are never prediction-eligible.
    """
    required_hours = _validate_required_hours(prediction_lookback_hours)
    try:
        source_observations = list(observations)
    except TypeError as exc:
        raise ValueError("observations must be an iterable of DataQualityObservation") from exc

    missing: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    timestamp_issues: list[dict[str, Any]] = []
    parsed: list[_ParsedObservation] = []
    eligibility: list[dict[str, Any]] = []

    weight, weight_error = _parse_number(patient_weight_kg)
    weight_valid = weight_error is None and weight is not None and weight > 0
    if weight_error == "missing":
        missing.append({"field": "patient_weight_kg", "reason": "missing"})
    elif weight_error == "non_finite":
        invalid.append({"field": "patient_weight_kg", "reason": "non_finite"})
    elif weight_error is not None:
        invalid.append({"field": "patient_weight_kg", "reason": weight_error})
    elif weight is not None and weight <= 0:
        invalid.append({"field": "patient_weight_kg", "reason": "must_be_positive"})
    if weight_valid:
        weight = validate_patient_weight(weight)

    cutoff: Optional[datetime] = None
    cutoff_valid = True
    if prediction_cutoff is not None:
        try:
            cutoff = _parse_timestamp(prediction_cutoff)
        except ValueError as exc:
            cutoff_valid = False
            timestamp_issues.append(
                {
                    "observation_index": None,
                    "field": "prediction_cutoff",
                    "reason": "invalid_prediction_cutoff",
                    "detail": str(exc),
                }
            )

    for index, record in enumerate(source_observations):
        item = _ParsedObservation(index=index)
        parsed.append(item)
        if not isinstance(record, DataQualityObservation):
            item.valid = False
            item.reasons.append("unsupported_observation_type")
            invalid.append(
                {
                    "observation_index": index,
                    "field": "observation",
                    "reason": "expected_DataQualityObservation",
                }
            )
            continue

        measurement = record.measurement
        if not isinstance(measurement, UrineMeasurement):
            item.valid = False
            item.reasons.append("invalid_measurement_object")
            invalid.append(
                {
                    "observation_index": index,
                    "field": "measurement",
                    "reason": "expected_UrineMeasurement",
                }
            )
            continue

        try:
            item.measurement_time = _parse_timestamp(measurement.timestamp)
        except ValueError as exc:
            item.valid = False
            item.interval_valid = False
            item.reasons.append("invalid_measurement_time")
            timestamp_issues.append(
                {
                    "observation_index": index,
                    "field": "measurement_time",
                    "reason": "invalid_measurement_time",
                    "detail": str(exc),
                }
            )

        volume, volume_error = _parse_number(measurement.volume_ml)
        if volume_error == "missing":
            missing.append(
                {
                    "observation_index": index,
                    "field": "volume_ml",
                    "reason": "missing",
                }
            )
            item.reasons.append("volume_missing")
        elif volume_error is not None:
            item.valid = False
            item.reasons.append("volume_{}".format(volume_error))
            invalid.append(
                {
                    "observation_index": index,
                    "field": "volume_ml",
                    "reason": volume_error,
                }
            )
        elif volume is not None and volume < 0:
            item.valid = False
            item.reasons.append("volume_negative")
            invalid.append(
                {
                    "observation_index": index,
                    "field": "volume_ml",
                    "reason": "must_be_non_negative",
                }
            )
        else:
            item.volume_ml = volume
            item.volume_present = volume is not None

        duration, duration_error = _parse_number(
            measurement.duration_hours, nan_is_missing=False
        )
        if duration_error is not None:
            item.valid = False
            item.interval_valid = False
            item.reasons.append("duration_{}".format(duration_error))
            invalid.append(
                {
                    "observation_index": index,
                    "field": "duration_hours",
                    "reason": duration_error,
                }
            )
        elif duration is not None and duration <= 0:
            item.valid = False
            item.interval_valid = False
            item.reasons.append("duration_must_be_positive")
            invalid.append(
                {
                    "observation_index": index,
                    "field": "duration_hours",
                    "reason": "must_be_positive",
                }
            )
        else:
            item.duration_hours = duration
        if record.duration_confirmed is not True:
            item.valid = False
            item.interval_valid = False
            item.reasons.append("duration_unconfirmed")
            invalid.append(
                {
                    "observation_index": index,
                    "field": "duration_hours",
                    "reason": "duration_unconfirmed",
                }
            )

        if item.measurement_time is not None and item.duration_hours is not None:
            try:
                item.interval_start = item.measurement_time - timedelta(
                    hours=item.duration_hours
                )
            except OverflowError:
                item.valid = False
                item.interval_valid = False
                item.reasons.append("duration_out_of_timestamp_range")
                invalid.append(
                    {
                        "observation_index": index,
                        "field": "duration_hours",
                        "reason": "out_of_timestamp_range",
                    }
                )

        if record.available_at is None:
            _append_issue(
                timestamp_issues, index, "available_at", "availability_time_unknown"
            )
            item.reasons.append("availability_time_unknown")
        else:
            try:
                item.available_at = _parse_timestamp(record.available_at)
            except ValueError as exc:
                item.availability_valid = False
                item.reasons.append("invalid_availability_time")
                timestamp_issues.append(
                    {
                        "observation_index": index,
                        "field": "available_at",
                        "reason": "invalid_availability_time",
                        "detail": str(exc),
                    }
                )

    measurement_times = [
        item.measurement_time for item in parsed if item.measurement_time is not None
    ]
    measurement_awareness = {_is_aware(value) for value in measurement_times}
    measurement_timezone_consistent = len(measurement_awareness) <= 1
    if not measurement_timezone_consistent:
        timestamp_issues.append(
            {
                "observation_index": None,
                "field": "measurement_time",
                "reason": "measurement_timezone_awareness_mismatch",
            }
        )
        for item in parsed:
            if item.measurement_time is not None:
                item.valid = False
                item.interval_valid = False
                item.reasons.append("measurement_timezone_awareness_mismatch")

    all_times = [
        value
        for item in parsed
        for value in (item.measurement_time, item.available_at)
        if value is not None
    ]
    if cutoff is not None:
        all_times.append(cutoff)
    awareness = {_is_aware(value) for value in all_times}
    prediction_timezone_consistent = len(awareness) <= 1
    if not prediction_timezone_consistent:
        timestamp_issues.append(
            {
                "observation_index": None,
                "field": "timestamps",
                "reason": "timezone_awareness_mismatch",
            }
        )

    timestamp_groups: dict[datetime, list[int]] = {}
    for item in parsed:
        if item.measurement_time is not None:
            timestamp_groups.setdefault(item.measurement_time, []).append(item.index)
    for indexes in timestamp_groups.values():
        if len(indexes) > 1:
            for index in indexes:
                parsed[index].valid = False
                parsed[index].interval_valid = False
                parsed[index].reasons.append("duplicate_measurement_time")
                _append_issue(
                    timestamp_issues,
                    index,
                    "measurement_time",
                    "duplicate_timestamp",
                )

    valid_intervals = [
        item
        for item in parsed
        if item.interval_valid
        and item.interval_start is not None
        and item.measurement_time is not None
        and item.duration_hours is not None
    ]
    if measurement_timezone_consistent:
        ordered_intervals = sorted(
            valid_intervals,
            key=lambda item: (item.interval_start, item.measurement_time, item.index),
        )
        active: list[_ParsedObservation] = []
        for item in ordered_intervals:
            active = [
                prior
                for prior in active
                if prior.measurement_time is not None
                and prior.measurement_time > item.interval_start
            ]
            for prior in active:
                item.valid = False
                item.interval_valid = False
                prior.valid = False
                prior.interval_valid = False
                item.reasons.append("overlapping_interval")
                if "overlapping_interval" not in prior.reasons:
                    prior.reasons.append("overlapping_interval")
                _append_issue(
                    timestamp_issues,
                    prior.index,
                    "interval",
                    "overlapping_intervals",
                )
                _append_issue(
                    timestamp_issues,
                    item.index,
                    "interval",
                    "overlapping_intervals",
                )
            active.append(item)
        for item in parsed:
            if "overlapping_interval" in item.reasons:
                invalid.append(
                    {
                        "observation_index": item.index,
                        "field": "interval",
                        "reason": "overlapping_intervals",
                    }
                )

    cutoff_awareness_valid = (
        cutoff is None
        or not all_times
        or _is_aware(cutoff) == next(iter(awareness))
    )
    if cutoff is not None and not cutoff_awareness_valid:
        cutoff_valid = False

    window_start: Optional[datetime] = None
    window_end: Optional[datetime] = None
    if (
        cutoff is not None
        and cutoff_valid
        and prediction_timezone_consistent
    ):
        try:
            window_start = cutoff - timedelta(hours=required_hours)
            window_end = cutoff
        except OverflowError:
            cutoff_valid = False
            timestamp_issues.append(
                {
                    "observation_index": None,
                    "field": "prediction_cutoff",
                    "reason": "lookback_out_of_timestamp_range",
                }
            )

    prediction_eligible: list[int] = []
    for item in parsed:
        reasons = list(dict.fromkeys(item.reasons))
        if item.valid and not item.volume_present:
            reasons.append("volume_missing")
        if cutoff is None:
            reasons.append("prediction_cutoff_missing")
        elif not cutoff_valid or not prediction_timezone_consistent:
            reasons.append("prediction_cutoff_invalid")
        elif item.measurement_time is not None and item.measurement_time > cutoff:
            reasons.append("measurement_after_cutoff")
            _append_issue(
                timestamp_issues,
                item.index,
                "measurement_time",
                "measurement_after_cutoff",
            )
        if item.available_at is not None and cutoff is not None and cutoff_valid:
            try:
                if item.available_at > cutoff:
                    reasons.append("available_after_cutoff")
                    _append_issue(
                        timestamp_issues,
                        item.index,
                        "available_at",
                        "available_after_cutoff",
                    )
            except TypeError:
                reasons.append("timezone_awareness_mismatch")
        if not item.availability_valid:
            reasons.append("invalid_availability_time")
        if item.available_at is None:
            reasons.append("availability_time_unknown")
        if (
            window_start is not None
            and item.measurement_time is not None
            and item.measurement_time <= window_start
        ):
            reasons.append("outside_prediction_lookback")
        if item.valid and item.volume_present and not reasons:
            prediction_eligible.append(item.index)
        eligibility.append(
            {
                "observation_index": item.index,
                "measurement_time": (
                    item.measurement_time.isoformat()
                    if item.measurement_time is not None
                    else None
                ),
                "available_at": (
                    item.available_at.isoformat()
                    if item.available_at is not None
                    else None
                ),
                "prediction_eligible": item.index in prediction_eligible,
                "reasons": list(dict.fromkeys(reasons)),
            }
        )

    eligible_intervals: list[tuple[datetime, datetime]] = []
    if window_start is not None and window_end is not None:
        for index in prediction_eligible:
            item = parsed[index]
            if item.interval_start is None or item.measurement_time is None:
                continue
            start = max(window_start, item.interval_start)
            end = min(window_end, item.measurement_time)
            if end > start:
                eligible_intervals.append((start, end))
    merged_coverage = _merge_coverage_intervals(eligible_intervals)

    if window_start is not None and window_end is not None:
        covered_seconds = sum(
            (end - start).total_seconds() for start, end in merged_coverage
        )
        covered_hours = min(required_hours, covered_seconds / 3600.0)
        uncovered = _uncovered_intervals(
            window_start, window_end, merged_coverage
        )
        first_observed_start = (
            min(start for start, _ in merged_coverage)
            if merged_coverage
            else None
        )
        history_span_hours = (
            min(
                required_hours,
                max(
                    0.0,
                    (window_end - first_observed_start).total_seconds() / 3600.0,
                ),
            )
            if first_observed_start is not None
            else 0.0
        )
        coverage_complete = math.isclose(
            covered_hours, required_hours, rel_tol=0.0, abs_tol=1e-6
        )
    else:
        history_intervals = [
            (item.interval_start, item.measurement_time)
            for item in parsed
            if item.valid
            and item.volume_present
            and item.interval_start is not None
            and item.measurement_time is not None
        ]
        history_span_hours = (
            min(
                required_hours,
                (
                    max(end for _, end in history_intervals)
                    - min(start for start, _ in history_intervals)
                ).total_seconds()
                / 3600.0,
            )
            if history_intervals
            else 0.0
        )
        covered_hours = None
        missing_hours = None
        uncovered = []
        coverage_complete = None

    coverage = {
        "prediction_cutoff": cutoff.isoformat() if cutoff is not None else None,
        "lookback_hours": required_hours,
        "window_start": window_start.isoformat() if window_start else None,
        "window_end": window_end.isoformat() if window_end else None,
        "history_span_hours": history_span_hours,
        "covered_hours": covered_hours,
        "missing_hours": (
            missing_hours
            if window_start is None
            else max(0.0, required_hours - covered_hours)
        ),
        "complete": coverage_complete,
        "uncovered_intervals": uncovered,
    }

    invalid_timestamp_codes = {
        "invalid_measurement_time",
        "invalid_availability_time",
        "duplicate_timestamp",
        "overlapping_intervals",
        "timezone_awareness_mismatch",
        "measurement_timezone_awareness_mismatch",
        "invalid_prediction_cutoff",
        "lookback_out_of_timestamp_range",
    }
    screening_timestamp_codes = {
        "invalid_measurement_time",
        "duplicate_timestamp",
        "overlapping_intervals",
        "measurement_timezone_awareness_mismatch",
    }
    has_fatal_timestamp_issue = any(
        issue["reason"] in invalid_timestamp_codes
        for issue in timestamp_issues
    )
    has_invalid_observation = any(
        "observation_index" in item
        for item in invalid
    )
    screening_structure_valid = (
        not has_invalid_observation
        and not any(
            issue["reason"] in screening_timestamp_codes
            for issue in timestamp_issues
        )
        and measurement_timezone_consistent
    )
    prediction_structure_valid = (
        screening_structure_valid
        and not has_fatal_timestamp_issue
        and prediction_timezone_consistent
    )
    screening_has_measurement = any(
        item.valid and item.volume_present for item in parsed
    )
    screening_reasons: list[str] = []
    if not weight_valid:
        screening_reasons.append("valid_patient_weight_required")
    if not screening_structure_valid:
        screening_reasons.append("invalid_or_ambiguous_observation_structure")
    if not screening_has_measurement:
        screening_reasons.append("at_least_one_observed_volume_required")
    screening_usable = not screening_reasons

    prediction_reasons: list[str] = []
    if not weight_valid:
        prediction_reasons.append("valid_patient_weight_required")
    if prediction_cutoff is None:
        prediction_reasons.append("prediction_cutoff_required")
    elif not cutoff_valid or not prediction_timezone_consistent:
        prediction_reasons.append("valid_comparable_prediction_cutoff_required")
    if not prediction_structure_valid:
        prediction_reasons.append("invalid_or_ambiguous_observation_structure")
    if history_span_hours + 1e-6 < required_hours:
        prediction_reasons.append("insufficient_history")
    if not coverage_complete:
        prediction_reasons.append("incomplete_observation_coverage")
    prediction_usable = not prediction_reasons

    if invalid or has_fatal_timestamp_issue or not prediction_timezone_consistent:
        overall_status = "invalid"
    elif (
        cutoff is not None
        and history_span_hours + 1e-6 < required_hours
    ):
        overall_status = "insufficient_history"
    elif not source_observations:
        overall_status = "partial"
    elif (
        missing
        or timestamp_issues
        or (cutoff is not None and not coverage_complete)
    ):
        overall_status = "partial"
    else:
        overall_status = "valid"

    return DataQualityResult(
        overall_status=overall_status,
        missing_measurements=missing,
        invalid_measurements=invalid,
        timestamp_issues=timestamp_issues,
        coverage=coverage,
        screening_usable=screening_usable,
        prediction_usable=prediction_usable,
        screening_ineligibility_reasons=screening_reasons,
        ineligibility_reasons=prediction_reasons,
        prediction_eligible_observation_indices=prediction_eligible,
        observation_eligibility=eligibility,
    )
