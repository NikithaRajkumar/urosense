"""Simulated unit tests for urine analysis and KDIGO screening."""

import unittest
from datetime import datetime, timedelta

from ai_module.kdigo_engine import assess_kdigo
from ai_module.urine_analysis import UrineMeasurement, analyze_urine_output


START = datetime(2026, 1, 1, 0, 0, 0)


def hourly_measurements(
    rates: list[float | None],
    weight: float = 60.0,
    start: datetime = START,
) -> list[UrineMeasurement]:
    """Build simulated one-hour production volumes from mL/kg/hr rates."""
    return [
        UrineMeasurement(
            timestamp=start + timedelta(hours=index + 1),
            volume_ml=None if rate is None else rate * weight,
        )
        for index, rate in enumerate(rates)
    ]


class UrineAnalysisTests(unittest.TestCase):
    def test_weight_based_rate_and_complete_rolling_windows(self) -> None:
        measurements = hourly_measurements([1.0] * 24)
        result = analyze_urine_output("normal", 60, measurements)

        self.assertEqual(result["current_output_ml_kg_hr"], 1.0)
        for window in ("6h", "12h", "24h"):
            self.assertTrue(result["rolling_output"][window]["complete"])
            self.assertAlmostEqual(
                result["rolling_output"][window]["output_rate_ml_kg_hr"], 1.0
            )
        self.assertEqual(result["data_quality"], "Valid")

    def test_missing_measurement_does_not_count_as_zero(self) -> None:
        measurements = hourly_measurements([1.0] * 23 + [None])
        result = analyze_urine_output("missing", 60, measurements)

        self.assertIsNone(result["current_output_ml_kg_hr"])
        self.assertIsNone(result["sustained_low_output"])
        self.assertFalse(result["rolling_output"]["24h"]["complete"])

    def test_detects_declining_trend_and_sustained_low_output(self) -> None:
        declining = analyze_urine_output(
            "declining", 60, hourly_measurements([1.2, 1.0, 0.8])
        )
        sustained = analyze_urine_output(
            "sustained", 60, hourly_measurements([0.4] * 6)
        )

        self.assertEqual(declining["trend"], "Declining")
        self.assertTrue(sustained["sustained_low_output"])
        self.assertEqual(sustained["low_output_duration_hours"], 6.0)

    def test_rejects_invalid_weight(self) -> None:
        with self.assertRaises(ValueError):
            analyze_urine_output("invalid", 0, [])

    def test_rejects_invalid_measurement_values(self) -> None:
        with self.assertRaises(ValueError):
            analyze_urine_output(
                "invalid-volume",
                60,
                [UrineMeasurement(START + timedelta(hours=1), -1.0)],
            )
        with self.assertRaises(ValueError):
            analyze_urine_output(
                "invalid-duration",
                60,
                [UrineMeasurement(START + timedelta(hours=1), 60.0, 0.0)],
            )


class KdigoEngineTests(unittest.TestCase):
    def test_normal_output(self) -> None:
        result = assess_kdigo("normal", 60, hourly_measurements([1.0] * 24))

        self.assertEqual(result["screening_status"], "Negative")
        self.assertEqual(result["kdigo_screening_stage"], "No AKI criterion")
        self.assertEqual(result["output_category"], "Normal")

    def test_thresholds_use_strict_less_than_comparisons(self) -> None:
        at_point_five = assess_kdigo(
            "threshold-05", 60, hourly_measurements([0.5] * 24)
        )
        at_point_three = assess_kdigo(
            "threshold-03", 60, hourly_measurements([0.3] * 24)
        )

        self.assertEqual(at_point_five["screening_status"], "Negative")
        self.assertEqual(at_point_three["kdigo_screening_stage"], "Stage 2")
        self.assertEqual(at_point_three["severe_output_duration_hours"], 0.0)

    def test_low_output_for_three_hours_does_not_meet_criterion(self) -> None:
        rates = [1.0] * 21 + [0.4] * 3
        result = assess_kdigo("three-hours", 60, hourly_measurements(rates))

        self.assertEqual(result["screening_status"], "Negative")
        self.assertIsNone(result["criterion"])

    def test_low_output_for_six_hours_is_stage_one(self) -> None:
        rates = [1.0] * 18 + [0.4] * 6
        result = assess_kdigo("stage-one", 60, hourly_measurements(rates))

        self.assertEqual(result["kdigo_screening_stage"], "Stage 1")
        self.assertEqual(result["screening_status"], "Positive")
        self.assertIn("6 to less than 12 hours", result["criterion"])

    def test_low_output_for_twelve_hours_is_stage_two(self) -> None:
        rates = [1.0] * 12 + [0.4] * 12
        result = assess_kdigo("stage-two", 60, hourly_measurements(rates))

        self.assertEqual(result["kdigo_screening_stage"], "Stage 2")
        self.assertIn("at least 12 hours", result["criterion"])

    def test_severe_output_for_twenty_four_hours_is_stage_three(self) -> None:
        result = assess_kdigo("stage-three", 60, hourly_measurements([0.2] * 24))

        self.assertEqual(result["kdigo_screening_stage"], "Stage 3")
        self.assertIn("< 0.3 mL/kg/hr", result["criterion"])

    def test_anuria_for_twelve_hours_is_stage_three(self) -> None:
        rates = [1.0] * 12 + [0.0] * 12
        result = assess_kdigo("anuria", 60, hourly_measurements(rates))

        self.assertEqual(result["kdigo_screening_stage"], "Stage 3")
        self.assertEqual(result["anuria_duration_hours"], 12.0)
        self.assertEqual(result["criterion"], "Anuria for at least 12 hours")

    def test_fluctuating_low_output_does_not_accumulate_across_breaks(self) -> None:
        rates = [1.0] * 12 + [0.4, 1.0] * 6
        result = assess_kdigo("fluctuating", 60, hourly_measurements(rates))

        self.assertEqual(result["screening_status"], "Negative")
        self.assertIsNone(result["criterion"])

    def test_missing_measurement_breaks_continuity(self) -> None:
        rates = [1.0] * 18 + [0.4, 0.4, None, 0.4, 0.4, 0.4]
        result = assess_kdigo("missing", 60, hourly_measurements(rates))

        self.assertEqual(result["screening_status"], "Insufficient data")
        self.assertEqual(result["kdigo_screening_stage"], "Not classified")
        self.assertEqual(result["anuria_duration_hours"], 0.0)

    def test_invalid_weight_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            assess_kdigo("invalid", -1, hourly_measurements([1.0] * 24))

    def test_insufficient_history_is_not_classified(self) -> None:
        result = assess_kdigo("short-history", 60, hourly_measurements([0.4] * 5))

        self.assertEqual(result["screening_status"], "Insufficient data")
        self.assertEqual(result["kdigo_screening_stage"], "Not classified")

    def test_irregular_intervals_use_elapsed_hours(self) -> None:
        measurements = [
            *[
                UrineMeasurement(
                    START + timedelta(hours=3 * (index + 1)),
                    180.0,
                    3.0,
                )
                for index in range(6)
            ],
            UrineMeasurement(START + timedelta(hours=21), 60.0, 3.0),
            UrineMeasurement(START + timedelta(hours=24), 60.0, 3.0),
        ]
        result = assess_kdigo("irregular", 60, measurements)

        self.assertEqual(result["low_output_duration_hours"], 6.0)
        self.assertEqual(result["kdigo_screening_stage"], "Stage 1")

    def test_patients_are_assessed_independently_using_their_weights(self) -> None:
        first = assess_kdigo(
            "patient-a", 60, hourly_measurements([0.4] * 6, weight=60)
        )
        second = assess_kdigo(
            "patient-b", 80, hourly_measurements([1.0] * 24, weight=80)
        )

        self.assertEqual(first["kdigo_screening_stage"], "Stage 1")
        self.assertAlmostEqual(first["current_output"], 0.4)
        self.assertEqual(second["screening_status"], "Negative")
        self.assertAlmostEqual(second["current_output"], 1.0)

    def test_stage_one_event_is_preserved_after_output_normalizes(self) -> None:
        rates = [0.4] * 6 + [1.0] * 24
        result = assess_kdigo("stage-one-recovery", 60, hourly_measurements(rates))

        self.assertEqual(result["current_output_category"], "Normal")
        self.assertEqual(result["current_low_output_duration_hours"], 0.0)
        self.assertEqual(result["historical_screening_stage"], "Stage 1")
        self.assertEqual(result["current_screening_status"], "No active low-output criterion")
        self.assertEqual(result["active_alerts"], [])
        self.assertEqual(len(result["resolved_events"]), 1)
        self.assertEqual(result["resolved_events"][0]["stage"], "Stage 1")

    def test_stage_two_event_is_preserved_after_output_normalizes(self) -> None:
        rates = [0.4] * 12 + [1.0] * 24
        result = assess_kdigo("stage-two-recovery", 60, hourly_measurements(rates))

        self.assertEqual(result["historical_screening_stage"], "Stage 2")
        self.assertEqual(result["current_output_category"], "Normal")
        self.assertEqual(result["active_alerts"], [])
        self.assertEqual(
            {event["stage"] for event in result["resolved_events"]},
            {"Stage 2"},
        )
        self.assertEqual(
            {event["stage"] for event in result["superseded_events"]},
            {"Stage 1"},
        )

    def test_stage_three_event_is_preserved_after_output_normalizes(self) -> None:
        rates = [0.2] * 24 + [1.0] * 24
        result = assess_kdigo("stage-three-recovery", 60, hourly_measurements(rates))

        self.assertEqual(result["historical_screening_stage"], "Stage 3")
        self.assertEqual(result["current_output_category"], "Normal")
        self.assertEqual(result["active_alerts"], [])
        self.assertTrue(
            any(
                event["criterion_id"] == "stage_3_severe_output"
                for event in result["resolved_events"]
            )
        )
        self.assertEqual(
            {event["stage"] for event in result["superseded_events"]},
            {"Stage 1", "Stage 2"},
        )

    def test_anuria_event_is_preserved_after_output_normalizes(self) -> None:
        rates = [0.0] * 12 + [1.0] * 24
        result = assess_kdigo("anuria-recovery", 60, hourly_measurements(rates))

        anuria_events = [
            event for event in result["resolved_events"]
            if event["criterion_id"] == "stage_3_anuria"
        ]
        self.assertEqual(result["historical_screening_stage"], "Stage 3")
        self.assertEqual(len(anuria_events), 1)
        self.assertIsNotNone(anuria_events[0]["resolution_time"])

    def test_resolution_time_is_normal_interval_start(self) -> None:
        rates = [0.4] * 6 + [1.0] * 24
        result = assess_kdigo("resolution-time", 60, hourly_measurements(rates))

        event = result["resolved_events"][0]
        self.assertEqual(
            event["resolution_time"],
            (START + timedelta(hours=6)).isoformat(),
        )

    def test_multiple_historical_episodes_are_kept_separately(self) -> None:
        rates = [0.4] * 6 + [1.0] + [0.4] * 12 + [1.0] * 24
        result = assess_kdigo("multiple-events", 60, hourly_measurements(rates))

        stage_one_events = [
            event for event in result["historical_events"]
            if event["criterion_id"] == "stage_1_low_output"
        ]
        stage_two_events = [
            event for event in result["historical_events"]
            if event["criterion_id"] == "stage_2_low_output"
        ]
        self.assertEqual(len(stage_one_events), 2)
        self.assertEqual(len(stage_two_events), 1)
        self.assertEqual(result["historical_screening_stage"], "Stage 2")
        self.assertEqual(result["active_alerts"], [])

    def test_missing_measurement_breaks_continuity_without_interpolation(self) -> None:
        rates = [0.4] * 6 + [None] + [0.4] * 6
        result = assess_kdigo("interrupted", 60, hourly_measurements(rates))

        stage_one_events = [
            event for event in result["historical_events"]
            if event["criterion_id"] == "stage_1_low_output"
        ]
        self.assertEqual(len(stage_one_events), 2)
        self.assertEqual(stage_one_events[0]["status"], "Interrupted")
        self.assertEqual(stage_one_events[1]["status"], "Active")
        self.assertEqual(result["current_low_output_duration_hours"], 6.0)
        self.assertEqual(len(result["active_alerts"]), 1)

    def test_duplicate_timestamps_are_rejected(self) -> None:
        measurements = [
            UrineMeasurement(START + timedelta(hours=1), 24.0),
            UrineMeasurement(START + timedelta(hours=1), 30.0),
        ]
        with self.assertRaisesRegex(ValueError, "timestamps must be unique"):
            assess_kdigo("duplicate", 60, measurements)

    def test_overlapping_intervals_are_rejected(self) -> None:
        measurements = [
            UrineMeasurement(START + timedelta(hours=2), 48.0, 2.0),
            UrineMeasurement(START + timedelta(hours=2.5), 24.0, 1.0),
        ]
        with self.assertRaisesRegex(ValueError, "must not overlap"):
            assess_kdigo("overlap", 60, measurements)

    def test_invalid_timestamp_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "valid ISO-8601"):
            assess_kdigo(
                "invalid-time",
                60,
                [{"timestamp": "not-a-time", "volume_ml": 30.0}],
            )

    def test_observation_windows_report_individual_completeness(self) -> None:
        result = assess_kdigo("short-window", 60, hourly_measurements([1.0] * 8))

        self.assertTrue(result["observation_windows"]["6h"]["complete"])
        self.assertFalse(result["observation_windows"]["12h"]["complete"])
        self.assertFalse(result["observation_windows"]["24h"]["complete"])
        self.assertEqual(result["historical_screening_stage"], "Not classified")

    def test_patient_assessments_do_not_share_historical_events(self) -> None:
        first = assess_kdigo("event-patient", 60, hourly_measurements([0.4] * 6))
        second = assess_kdigo("normal-patient", 60, hourly_measurements([1.0] * 24))

        self.assertEqual(first["historical_screening_stage"], "Stage 1")
        self.assertEqual(second["historical_events"], [])
        self.assertEqual(second["active_alerts"], [])


if __name__ == "__main__":
    unittest.main()
