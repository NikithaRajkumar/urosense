"""Urine-output-only KDIGO screening with historical criterion tracking.

The results are a screening aid based solely on urine output. They neither
confirm nor exclude AKI, and a resolved urine-output event does not establish
clinical recovery. Serum creatinine is outside this module's scope.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable, Iterable, Mapping, Optional, Union

from .urine_analysis import (
    NormalizedMeasurement,
    UrineMeasurement,
    _window_summary,
    normalize_measurements,
    validate_patient_weight,
)

MeasurementInput = Union[UrineMeasurement, Mapping[str, Any]]
RatePredicate = Callable[[float], bool]


def _continuous_duration(
    measurements: list[NormalizedMeasurement],
    predicate: RatePredicate,
) -> Optional[float]:
    """Return the duration of a valid matching run ending at the latest sample."""
    if not measurements:
        return None

    latest = measurements[-1]
    rate = latest.output_rate_ml_kg_hr
    if rate is None or not predicate(rate):
        return 0.0 if rate is not None else None

    duration = latest.duration_hours
    expected_start = latest.start
    for measurement in reversed(measurements[:-1]):
        rate = measurement.output_rate_ml_kg_hr
        if (
            measurement.end != expected_start
            or rate is None
            or not predicate(rate)
        ):
            break
        duration += measurement.duration_hours
        expected_start = measurement.start
    return duration


def _criterion_events(
    measurements: list[NormalizedMeasurement],
    *,
    criterion_id: str,
    stage: str,
    description: str,
    predicate: RatePredicate,
    required_hours: float,
) -> list[dict[str, Any]]:
    """Find every qualifying continuous run and its resolution/interruption."""
    events: list[dict[str, Any]] = []
    run_start: Optional[datetime] = None
    run_end: Optional[datetime] = None
    run_hours = 0.0
    run_is_current = False

    def finish(status: str, resolution_time: Optional[datetime]) -> None:
        nonlocal run_start, run_end, run_hours, run_is_current
        if run_start is not None and run_hours >= required_hours:
            met_at = run_start + timedelta(hours=required_hours)
            events.append(
                {
                    "criterion_id": criterion_id,
                    "stage": stage,
                    "criterion": description,
                    "first_met_at": met_at.isoformat(),
                    "resolution_time": (
                        resolution_time.isoformat() if resolution_time else None
                    ),
                    "status": status,
                    "observed_run_duration_hours": run_hours,
                    "run_started_at": run_start.isoformat(),
                    "run_ended_at": run_end.isoformat(),
                }
            )
        run_start = None
        run_end = None
        run_hours = 0.0
        run_is_current = False

    for measurement in measurements:
        rate = measurement.output_rate_ml_kg_hr
        matches = rate is not None and predicate(rate)
        contiguous = run_end == measurement.start

        if run_start is not None and (not matches or not contiguous):
            # A gap or missing volume interrupts observation; only a measured
            # non-matching interval supplies an observed criterion end time.
            was_observed_end = contiguous and rate is not None and not matches
            finish(
                "Resolved" if was_observed_end else "Interrupted",
                measurement.start if was_observed_end else None,
            )

        if matches:
            if run_start is None:
                run_start = measurement.start
                run_hours = 0.0
            run_end = measurement.end
            run_hours += measurement.duration_hours
            run_is_current = True
        else:
            run_is_current = False

    if run_start is not None:
        finish("Active" if run_is_current else "Interrupted", None)
    return events


def _event_catalog(
    measurements: list[NormalizedMeasurement],
) -> list[dict[str, Any]]:
    """Collect all distinct criterion events in chronological order."""
    definitions = (
        (
            "stage_1_low_output",
            "Stage 1",
            "Urine output < 0.5 mL/kg/hr for 6 to less than 12 hours",
            lambda rate: rate < 0.5,
            6.0,
        ),
        (
            "stage_2_low_output",
            "Stage 2",
            "Urine output < 0.5 mL/kg/hr for at least 12 hours",
            lambda rate: rate < 0.5,
            12.0,
        ),
        (
            "stage_3_severe_output",
            "Stage 3",
            "Urine output < 0.3 mL/kg/hr for at least 24 hours",
            lambda rate: rate < 0.3,
            24.0,
        ),
        (
            "stage_3_anuria",
            "Stage 3",
            "Anuria for at least 12 hours",
            lambda rate: rate == 0.0,
            12.0,
        ),
    )
    events: list[dict[str, Any]] = []
    for criterion_id, stage, description, predicate, hours in definitions:
        events.extend(
            _criterion_events(
                measurements,
                criterion_id=criterion_id,
                stage=stage,
                description=description,
                predicate=predicate,
                required_hours=hours,
            )
        )
    events.sort(key=lambda event: event["first_met_at"])
    return events


def _current_alerts(
    low_duration: Optional[float],
    severe_duration: Optional[float],
    anuria_duration: Optional[float],
    current: Optional[NormalizedMeasurement],
) -> list[dict[str, str]]:
    """Return only the highest currently met stage criterion(s)."""
    if current is None or current.output_rate_ml_kg_hr is None:
        return []

    applicable: list[tuple[str, str, str]] = []
    if severe_duration is not None and severe_duration >= 24.0:
        applicable.append(
            (
                "Stage 3",
                "stage_3_severe_output",
                "Urine output < 0.3 mL/kg/hr for at least 24 hours",
            )
        )
    if anuria_duration is not None and anuria_duration >= 12.0:
        applicable.append(
            ("Stage 3", "stage_3_anuria", "Anuria for at least 12 hours")
        )
    if not applicable and low_duration is not None and low_duration >= 12.0:
        applicable.append(
            (
                "Stage 2",
                "stage_2_low_output",
                "Urine output < 0.5 mL/kg/hr for at least 12 hours",
            )
        )
    elif (
        not applicable
        and low_duration is not None
        and 6.0 <= low_duration < 12.0
    ):
        applicable.append(
            (
                "Stage 1",
                "stage_1_low_output",
                "Urine output < 0.5 mL/kg/hr for 6 to less than 12 hours",
            )
        )
    return [
        {"stage": stage, "criterion_id": criterion_id, "criterion": criterion}
        for stage, criterion_id, criterion in applicable
    ]


def assess_kdigo(
    patient_id: str,
    patient_weight_kg: float,
    measurements: Iterable[MeasurementInput],
) -> dict[str, Any]:
    """Assess one patient's observation history and latest measured status.

    Recomputing from the full supplied observation history preserves prior
    criteria without requiring mutable module-level patient state. Callers
    should provide the full ordered history on each assessment.
    """
    if not isinstance(patient_id, str) or not patient_id.strip():
        raise ValueError("patient_id must be a non-empty string")
    weight = validate_patient_weight(patient_weight_kg)
    normalized = normalize_measurements(weight, measurements)

    current = normalized[-1] if normalized else None
    current_rate = current.output_rate_ml_kg_hr if current else None
    low_duration = _continuous_duration(
        normalized, lambda rate: rate < 0.5
    )
    severe_duration = _continuous_duration(
        normalized, lambda rate: rate < 0.3
    )
    anuria_duration = _continuous_duration(
        normalized, lambda rate: rate == 0.0
    )

    if current_rate is None:
        output_category = "Unknown"
        current_low_duration: Optional[float] = None
    elif current_rate < 0.3:
        output_category = "Severe"
        current_low_duration = low_duration
    elif current_rate < 0.5:
        output_category = "Reduced"
        current_low_duration = low_duration
    else:
        output_category = "Normal"
        current_low_duration = 0.0

    events = _event_catalog(normalized)
    active_alerts = _current_alerts(
        low_duration, severe_duration, anuria_duration, current
    )
    for event in events:
        if event["stage"] == "Stage 1":
            # Stage 1's duration band ends when the low-output run reaches 12h.
            if event["observed_run_duration_hours"] >= 12.0:
                event["status"] = "Superseded"
                event["superseded_at"] = (
                    datetime.fromisoformat(event["first_met_at"])
                    + timedelta(hours=6)
                ).isoformat()
        elif event["stage"] == "Stage 2":
            # A Stage 3 criterion reached within the same low-output run
            # supersedes Stage 2, whether the run is active or later resolved.
            run_start = datetime.fromisoformat(event["run_started_at"])
            run_end = datetime.fromisoformat(event["run_ended_at"])
            higher_stage_times = [
                datetime.fromisoformat(candidate["first_met_at"])
                for candidate in events
                if candidate["stage"] == "Stage 3"
                and run_start
                <= datetime.fromisoformat(candidate["first_met_at"])
                <= run_end
            ]
            if higher_stage_times:
                event["status"] = "Superseded"
                event["superseded_at"] = min(higher_stage_times).isoformat()

    resolved_events = [
        event for event in events if event["status"] == "Resolved"
    ]
    superseded_events = [
        event for event in events if event["status"] == "Superseded"
    ]
    historical_stages = {event["stage"] for event in events}
    if "Stage 3" in historical_stages:
        historical_stage = "Stage 3"
    elif "Stage 2" in historical_stages:
        historical_stage = "Stage 2"
    elif "Stage 1" in historical_stages:
        historical_stage = "Stage 1"
    else:
        historical_stage = None

    windows = {
        "{}h".format(hours): _window_summary(normalized, weight, hours)
        for hours in (6, 12, 24)
    }
    if active_alerts:
        current_status = "Active {} criterion".format(active_alerts[0]["stage"])
        legacy_status = "Positive"
        legacy_stage = active_alerts[0]["stage"]
    elif current_rate is None:
        current_status = "Insufficient current measurement"
        legacy_status = "Insufficient data"
        legacy_stage = "Not classified"
    elif current_rate < 0.5:
        current_status = "Reduced output; no active KDIGO duration criterion"
        legacy_status = (
            "Negative" if windows["24h"]["complete"] else "Insufficient data"
        )
        legacy_stage = (
            "No AKI criterion"
            if windows["24h"]["complete"]
            else "Not classified"
        )
    else:
        current_status = "No active low-output criterion"
        legacy_status = (
            "Negative" if windows["24h"]["complete"] else "Insufficient data"
        )
        legacy_stage = (
            "No AKI criterion"
            if windows["24h"]["complete"]
            else "Not classified"
        )

    if historical_stage is not None:
        historical_stage_label = historical_stage
    elif windows["24h"]["complete"]:
        historical_stage_label = "No criterion met"
    else:
        historical_stage_label = "Not classified"

    criterion_history = [
        {
            "criterion_id": event["criterion_id"],
            "stage": event["stage"],
            "criterion": event["criterion"],
            "first_met_at": event["first_met_at"],
        }
        for event in events
    ]
    active_stage = active_alerts[0]["stage"] if active_alerts else None
    active_criterion = active_alerts[0]["criterion"] if active_alerts else None

    return {
        "patient_id": patient_id,
        "patient_weight": weight,
        "current_output": current_rate,
        "current_output_category": output_category,
        "current_low_output_duration_hours": current_low_duration,
        "current_screening_status": current_status,
        "historical_screening_stage": historical_stage_label,
        "previously_detected_criteria": criterion_history,
        "historical_events": events,
        "active_alerts": active_alerts,
        "resolved_events": resolved_events,
        "superseded_events": superseded_events,
        "observation_windows": windows,
        "data_quality": (
            "Valid" if windows["24h"]["complete"] else "Incomplete"
        ),
        # Legacy fields retained for callers using the original Stage 2 API.
        "output_category": output_category,
        "low_output_duration_hours": low_duration,
        "severe_output_duration_hours": severe_duration,
        "anuria_duration_hours": anuria_duration,
        "kdigo_screening_stage": legacy_stage,
        "screening_status": legacy_status,
        "criterion": active_criterion,
        "alert_message": (
            "Urine output meets the {} urine-output criterion".format(active_stage)
            if active_stage
            else "No active urine-output KDIGO criterion"
        ),
    }
