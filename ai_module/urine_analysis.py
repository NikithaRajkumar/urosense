"""Weight-based urine-output analysis for explicitly timed measurements.

Each measurement is the volume produced during its own interval, ending at
``timestamp``. It is not a cumulative urine-bag reading.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import math
from typing import Any, Iterable, Mapping, Optional, Union

Timestamp = Union[datetime, str]


@dataclass(frozen=True)
class UrineMeasurement:
    """Urine volume produced over an interval ending at ``timestamp``."""

    timestamp: Timestamp
    volume_ml: Optional[float]
    duration_hours: float = 1.0


@dataclass(frozen=True)
class NormalizedMeasurement:
    """Validated interval with a calculated weight-based production rate."""

    start: datetime
    end: datetime
    volume_ml: Optional[float]
    duration_hours: float
    output_rate_ml_kg_hr: Optional[float]


def validate_patient_weight(patient_weight_kg: float) -> float:
    """Return a valid weight or raise ``ValueError`` for unsafe input."""
    if isinstance(patient_weight_kg, bool):
        raise ValueError("Patient weight must be a positive finite number in kg")
    try:
        weight = float(patient_weight_kg)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Patient weight must be a positive finite number in kg") from exc
    if not math.isfinite(weight) or weight <= 0:
        raise ValueError("Patient weight must be a positive finite number in kg")
    return weight


def _parse_timestamp(value: Timestamp) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError("Measurement timestamps must be valid ISO-8601 values") from exc
    raise ValueError("Each measurement must include a datetime or ISO-8601 timestamp")


def _finite_nonnegative(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError("{} must be a finite non-negative number".format(field))
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("{} must be a finite non-negative number".format(field)) from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError("{} must be a finite non-negative number".format(field))
    return number


def normalize_measurements(
    patient_weight_kg: float,
    measurements: Iterable[Union[UrineMeasurement, Mapping[str, Any]]],
) -> list[NormalizedMeasurement]:
    """Validate, sort, and normalize interval measurements.

    ``duration_hours`` defaults to one hour. For an irregular interval, provide
    its actual duration; volume is assumed to have been produced uniformly
    during that interval when a rolling window overlaps it.
    """
    weight = validate_patient_weight(patient_weight_kg)
    normalized: list[NormalizedMeasurement] = []

    try:
        items = list(measurements)
    except TypeError as exc:
        raise ValueError("Measurements must be an iterable of interval records") from exc

    timestamps: set[datetime] = set()
    for item in items:
        if isinstance(item, UrineMeasurement):
            timestamp_value = item.timestamp
            volume_value = item.volume_ml
            duration_value = item.duration_hours
        elif isinstance(item, Mapping):
            if "timestamp" not in item:
                raise ValueError("Each measurement must include timestamp")
            timestamp_value = item["timestamp"]
            volume_value = item.get("volume_ml")
            duration_value = item.get("duration_hours", 1.0)
        else:
            raise ValueError("Measurements must be UrineMeasurement or mapping records")

        end = _parse_timestamp(timestamp_value)
        try:
            if end in timestamps:
                raise ValueError("Measurement timestamps must be unique")
            timestamps.add(end)
        except TypeError as exc:
            raise ValueError("Timestamps must use consistent timezone information") from exc
        duration = _finite_nonnegative(duration_value, "duration_hours")
        if duration == 0:
            raise ValueError("duration_hours must be greater than zero")
        if volume_value is None:
            volume = None
            rate = None
        else:
            volume = _finite_nonnegative(volume_value, "volume_ml")
            rate = volume / (weight * duration)
        try:
            start = end - timedelta(hours=duration)
        except OverflowError as exc:
            raise ValueError("Measurement interval exceeds supported timestamp range") from exc
        normalized.append(
            NormalizedMeasurement(start, end, volume, duration, rate)
        )

    try:
        normalized.sort(key=lambda measurement: measurement.end)
    except TypeError as exc:
        raise ValueError("Timestamps must use consistent timezone information") from exc
    previous_end: Optional[datetime] = None
    for measurement in normalized:
        if previous_end is not None:
            try:
                if measurement.start < previous_end:
                    raise ValueError("Measurement intervals must not overlap")
            except TypeError as exc:
                raise ValueError("Timestamps must use consistent timezone information") from exc
        previous_end = measurement.end

    return normalized


def _window_summary(
    measurements: list[NormalizedMeasurement],
    patient_weight_kg: float,
    hours: int,
) -> dict[str, Any]:
    if not measurements:
        return {
            "window_hours": hours,
            "volume_ml": None,
            "output_rate_ml_kg_hr": None,
            "coverage_hours": 0.0,
            "complete": False,
        }

    window_end = measurements[-1].end
    window_start = window_end - timedelta(hours=hours)
    observed_volume = 0.0
    coverage = 0.0

    for measurement in measurements:
        overlap_start = max(window_start, measurement.start)
        overlap_end = min(window_end, measurement.end)
        overlap_seconds = (overlap_end - overlap_start).total_seconds()
        if overlap_seconds <= 0 or measurement.volume_ml is None:
            continue
        overlap_hours = overlap_seconds / 3600.0
        coverage += overlap_hours
        observed_volume += (
            measurement.volume_ml * overlap_hours / measurement.duration_hours
        )

    complete = math.isclose(coverage, float(hours), rel_tol=0.0, abs_tol=1e-6)
    rate = observed_volume / (patient_weight_kg * hours) if complete else None
    return {
        "window_hours": hours,
        "volume_ml": observed_volume if coverage > 0 else None,
        "output_rate_ml_kg_hr": rate,
        "coverage_hours": coverage,
        "complete": complete,
    }


def _current_low_duration(
    measurements: list[NormalizedMeasurement], threshold: float = 0.5
) -> Optional[float]:
    if not measurements or measurements[-1].output_rate_ml_kg_hr is None:
        return None

    duration = 0.0
    expected_end = measurements[-1].end
    for measurement in reversed(measurements):
        if measurement.end != expected_end:
            break
        rate = measurement.output_rate_ml_kg_hr
        if rate is None or rate >= threshold:
            break
        duration += measurement.duration_hours
        expected_end = measurement.start
    return duration


def _trend(measurements: list[NormalizedMeasurement]) -> str:
    if len(measurements) < 3:
        return "Insufficient data"
    recent = measurements[-3:]
    if any(item.output_rate_ml_kg_hr is None for item in recent):
        return "Insufficient data"
    if any(left.end != right.start for left, right in zip(recent, recent[1:])):
        return "Insufficient data"

    rates = [item.output_rate_ml_kg_hr for item in recent]
    first, middle, last = rates
    if last < middle < first:
        return "Declining"
    if last > middle > first:
        return "Rising"
    return "Stable"


def analyze_urine_output(
    patient_id: str,
    patient_weight_kg: float,
    measurements: Iterable[Union[UrineMeasurement, Mapping[str, Any]]],
) -> dict[str, Any]:
    """Analyze timed urine production and return a JSON-serializable summary."""
    if not isinstance(patient_id, str) or not patient_id.strip():
        raise ValueError("patient_id must be a non-empty string")
    weight = validate_patient_weight(patient_weight_kg)
    normalized = normalize_measurements(weight, measurements)

    current_rate = (
        normalized[-1].output_rate_ml_kg_hr
        if normalized
        else None
    )
    low_duration = _current_low_duration(normalized)
    windows = {
        "{}h".format(hours): _window_summary(normalized, weight, hours)
        for hours in (6, 12, 24)
    }

    return {
        "patient_id": patient_id,
        "patient_weight_kg": weight,
        "current_output_ml_kg_hr": current_rate,
        "rolling_output": windows,
        "trend": _trend(normalized),
        "low_output_duration_hours": low_duration,
        "sustained_low_output": (
            None if low_duration is None else low_duration >= 6.0
        ),
        "data_quality": (
            "Valid" if windows["24h"]["complete"] else "Incomplete"
        ),
        "measurements": [
            {
                "start": item.start.isoformat(),
                "timestamp": item.end.isoformat(),
                "duration_hours": item.duration_hours,
                "volume_ml": item.volume_ml,
                "output_rate_ml_kg_hr": item.output_rate_ml_kg_hr,
            }
            for item in normalized
        ],
    }
