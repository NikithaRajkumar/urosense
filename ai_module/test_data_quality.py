"""Tests for independent urine-observation data-quality monitoring."""

import unittest
from datetime import datetime, timedelta, timezone

from ai_module.data_quality import (
    DataQualityObservation,
    assess_data_quality,
)
from ai_module.urine_analysis import UrineMeasurement


START = datetime(2026, 1, 1, 0, 0, 0)


def hourly_observations(
    count: int = 24,
    *,
    cutoff: datetime | None = None,
    missing_at: int | None = None,
) -> list[DataQualityObservation]:
    records = []
    for index in range(count):
        measured_at = START + timedelta(hours=index + 1)
        volume = None if index == missing_at else 60.0
        records.append(
            DataQualityObservation(
                measurement=UrineMeasurement(
                    timestamp=measured_at,
                    volume_ml=volume,
                    duration_hours=1.0,
                ),
                available_at=measured_at,
                duration_confirmed=True,
            )
        )
    return records


class DataQualityTests(unittest.TestCase):
    def test_complete_history_is_usable_for_screening_and_prediction(self) -> None:
        cutoff = START + timedelta(hours=24)
        result = assess_data_quality(60.0, hourly_observations(), cutoff)

        self.assertEqual(result.overall_status, "valid")
        self.assertTrue(result.screening_usable)
        self.assertTrue(result.prediction_usable)
        self.assertEqual(result.coverage["covered_hours"], 24.0)
        self.assertEqual(len(result.prediction_eligible_observation_indices), 24)
        self.assertEqual(result.to_dict()["overall_status"], "valid")

    def test_empty_observations_are_not_reported_as_valid(self) -> None:
        without_cutoff = assess_data_quality(60.0, [])
        with_cutoff = assess_data_quality(
            60.0, [], START + timedelta(hours=24)
        )

        self.assertEqual(without_cutoff.overall_status, "partial")
        self.assertFalse(without_cutoff.screening_usable)
        self.assertFalse(without_cutoff.prediction_usable)
        self.assertEqual(with_cutoff.overall_status, "insufficient_history")

    def test_missing_weight_and_volume_are_not_replaced_with_zero(self) -> None:
        cutoff = START + timedelta(hours=24)
        observations = hourly_observations(missing_at=10)
        result = assess_data_quality(None, observations, cutoff)

        self.assertFalse(result.screening_usable)
        self.assertFalse(result.prediction_usable)
        self.assertTrue(
            any(item["field"] == "patient_weight_kg" for item in result.missing_measurements)
        )
        self.assertTrue(
            any(
                item.get("field") == "volume_ml" and item["observation_index"] == 10
                for item in result.missing_measurements
            )
        )
        self.assertEqual(result.coverage["covered_hours"], 23.0)

    def test_non_positive_and_non_finite_weights_are_invalid(self) -> None:
        observations = hourly_observations()
        for weight in (0, -60, float("inf")):
            with self.subTest(weight=weight):
                result = assess_data_quality(
                    weight,
                    observations,
                    START + timedelta(hours=24),
                )
                self.assertFalse(result.screening_usable)
                self.assertFalse(result.prediction_usable)
                self.assertTrue(
                    any(
                        item["field"] == "patient_weight_kg"
                        for item in result.invalid_measurements
                    )
                )

    def test_non_finite_and_negative_volumes_are_invalid(self) -> None:
        cutoff = START + timedelta(hours=2)
        for volume, expected_reason in (
            (float("inf"), "non_finite"),
            (-1.0, "must_be_non_negative"),
        ):
            with self.subTest(volume=volume):
                result = assess_data_quality(
                    60,
                    [
                        DataQualityObservation(
                            UrineMeasurement(
                                START + timedelta(hours=1),
                                volume,
                                1.0,
                            ),
                            START + timedelta(hours=1),
                            duration_confirmed=True,
                        ),
                    ],
                    cutoff,
                    prediction_lookback_hours=1,
                )
                self.assertFalse(result.screening_usable)
                self.assertTrue(
                    any(
                        item["field"] == "volume_ml"
                        and item["reason"] == expected_reason
                        for item in result.invalid_measurements
                    )
                )

    def test_nan_values_are_missing_and_not_eligible(self) -> None:
        observation = DataQualityObservation(
            UrineMeasurement(START + timedelta(hours=1), float("nan"), 1.0),
            available_at=START + timedelta(hours=1),
            duration_confirmed=True,
        )
        missing_volume = assess_data_quality(
            60.0,
            [observation],
            START + timedelta(hours=1),
            prediction_lookback_hours=1,
        )
        missing_weight = assess_data_quality(
            float("nan"),
            hourly_observations(),
            START + timedelta(hours=24),
        )

        self.assertTrue(
            any(item["field"] == "volume_ml" for item in missing_volume.missing_measurements)
        )
        self.assertEqual(missing_volume.prediction_eligible_observation_indices, [])
        self.assertEqual(missing_volume.coverage["covered_hours"], 0.0)
        self.assertTrue(
            any(item["field"] == "patient_weight_kg" for item in missing_weight.missing_measurements)
        )
        self.assertFalse(missing_weight.screening_usable)

    def test_boolean_weight_and_volume_are_invalid_numeric_inputs(self) -> None:
        boolean_volume = DataQualityObservation(
            UrineMeasurement(START + timedelta(hours=1), True, 1.0),
            available_at=START + timedelta(hours=1),
            duration_confirmed=True,
        )
        volume_result = assess_data_quality(
            60.0,
            [boolean_volume],
            START + timedelta(hours=1),
            prediction_lookback_hours=1,
        )
        weight_result = assess_data_quality(True, hourly_observations())

        self.assertTrue(
            any(
                item["field"] == "volume_ml" and item["reason"] == "not_numeric"
                for item in volume_result.invalid_measurements
            )
        )
        self.assertTrue(
            any(
                item["field"] == "patient_weight_kg" and item["reason"] == "not_numeric"
                for item in weight_result.invalid_measurements
            )
        )

    def test_duplicate_measurement_timestamps_are_flagged_and_excluded(self) -> None:
        cutoff = START + timedelta(hours=24)
        observations = hourly_observations()
        observations.append(observations[-1])

        result = assess_data_quality(60, observations, cutoff)

        duplicate_indexes = {
            issue["observation_index"]
            for issue in result.timestamp_issues
            if issue["reason"] == "duplicate_timestamp"
        }
        self.assertEqual(duplicate_indexes, {23, 24})
        self.assertFalse(result.screening_usable)
        self.assertFalse(result.prediction_usable)
        self.assertNotIn(23, result.prediction_eligible_observation_indices)
        self.assertNotIn(24, result.prediction_eligible_observation_indices)

    def test_invalid_measurement_timestamp_is_reported(self) -> None:
        observation = DataQualityObservation(
            UrineMeasurement("not-a-timestamp", 60.0, 1.0),
            available_at=START,
            duration_confirmed=True,
        )

        result = assess_data_quality(60, [observation], START + timedelta(hours=1))

        self.assertFalse(result.screening_usable)
        self.assertFalse(result.prediction_usable)
        self.assertTrue(
            any(
                issue["field"] == "measurement_time"
                and issue["reason"] == "invalid_measurement_time"
                for issue in result.timestamp_issues
            )
        )

    def test_unconfirmed_or_invalid_durations_are_not_accepted(self) -> None:
        cases = (
            (1.0, False, "duration_unconfirmed"),
            (0.0, True, "must_be_positive"),
            (float("inf"), True, "non_finite"),
        )
        for duration, confirmed, expected_reason in cases:
            with self.subTest(duration=duration, confirmed=confirmed):
                observation = DataQualityObservation(
                    UrineMeasurement(
                        START + timedelta(hours=1),
                        60.0,
                        duration,
                    ),
                    available_at=START + timedelta(hours=1),
                    duration_confirmed=confirmed,
                )
                result = assess_data_quality(
                    60,
                    [observation],
                    START + timedelta(hours=1),
                    prediction_lookback_hours=1,
                )
                self.assertFalse(result.screening_usable)
                self.assertTrue(
                    any(
                        item["field"] == "duration_hours"
                        and item["reason"] == expected_reason
                        for item in result.invalid_measurements
                    )
                )

    def test_overlapping_intervals_are_flagged_and_not_usable(self) -> None:
        observations = [
            DataQualityObservation(
                UrineMeasurement(START + timedelta(hours=2), 120.0, 2.0),
                available_at=START + timedelta(hours=2),
                duration_confirmed=True,
            ),
            DataQualityObservation(
                UrineMeasurement(START + timedelta(hours=2, minutes=30), 60.0, 1.0),
                available_at=START + timedelta(hours=2, minutes=30),
                duration_confirmed=True,
            ),
        ]

        result = assess_data_quality(
            60,
            observations,
            START + timedelta(hours=3),
            prediction_lookback_hours=3,
        )

        overlap_indexes = {
            issue["observation_index"]
            for issue in result.timestamp_issues
            if issue["reason"] == "overlapping_intervals"
        }
        self.assertEqual(overlap_indexes, {0, 1})
        self.assertFalse(result.screening_usable)
        self.assertFalse(result.prediction_usable)

    def test_short_history_allows_partial_screening_but_not_prediction(self) -> None:
        cutoff = START + timedelta(hours=6)
        result = assess_data_quality(
            60,
            hourly_observations(6),
            cutoff,
        )

        self.assertEqual(result.overall_status, "insufficient_history")
        self.assertTrue(result.screening_usable)
        self.assertFalse(result.prediction_usable)
        self.assertIn("insufficient_history", result.ineligibility_reasons)
        self.assertEqual(result.coverage["covered_hours"], 6.0)

    def test_late_availability_excludes_measurement_from_prediction_inputs(self) -> None:
        cutoff = START + timedelta(hours=24)
        observations = hourly_observations()
        late_index = 23
        late = observations[late_index]
        observations[late_index] = DataQualityObservation(
            measurement=late.measurement,
            available_at=cutoff + timedelta(minutes=5),
            duration_confirmed=True,
        )

        result = assess_data_quality(60, observations, cutoff)

        eligibility = result.observation_eligibility[late_index]
        self.assertLessEqual(late.measurement.timestamp, cutoff)
        self.assertFalse(eligibility["prediction_eligible"])
        self.assertIn("available_after_cutoff", eligibility["reasons"])
        self.assertNotIn(
            late_index, result.prediction_eligible_observation_indices
        )
        self.assertEqual(result.coverage["covered_hours"], 23.0)
        self.assertFalse(result.coverage["complete"])
        self.assertFalse(result.prediction_usable)

    def test_unknown_availability_excludes_interval_from_complete_history(self) -> None:
        cutoff = START + timedelta(hours=24)
        observations = hourly_observations()
        unknown_index = 7
        unknown = observations[unknown_index]
        observations[unknown_index] = DataQualityObservation(
            measurement=unknown.measurement,
            available_at=None,
            duration_confirmed=True,
        )

        result = assess_data_quality(60.0, observations, cutoff)

        self.assertNotIn(
            unknown_index, result.prediction_eligible_observation_indices
        )
        self.assertFalse(result.observation_eligibility[unknown_index]["prediction_eligible"])
        self.assertEqual(result.coverage["covered_hours"], 23.0)
        self.assertFalse(result.coverage["complete"])
        self.assertFalse(result.prediction_usable)

    def test_measurement_after_cutoff_is_not_prediction_eligible(self) -> None:
        cutoff = START + timedelta(hours=1)
        observation = DataQualityObservation(
            UrineMeasurement(START + timedelta(hours=2), 60.0, 1.0),
            available_at=cutoff,
            duration_confirmed=True,
        )

        result = assess_data_quality(
            60, [observation], cutoff, prediction_lookback_hours=1
        )

        self.assertFalse(result.observation_eligibility[0]["prediction_eligible"])
        self.assertIn(
            "measurement_after_cutoff",
            result.observation_eligibility[0]["reasons"],
        )

    def test_missing_availability_time_is_unknown_not_inferred(self) -> None:
        cutoff = START + timedelta(hours=1)
        observation = DataQualityObservation(
            UrineMeasurement(START + timedelta(hours=1), 60.0, 1.0),
            available_at=None,
            duration_confirmed=True,
        )

        result = assess_data_quality(
            60, [observation], cutoff, prediction_lookback_hours=1
        )

        self.assertFalse(result.observation_eligibility[0]["prediction_eligible"])
        self.assertIn(
            "availability_time_unknown",
            result.observation_eligibility[0]["reasons"],
        )
        self.assertFalse(result.prediction_usable)

    def test_invalid_availability_timestamp_is_not_prediction_eligible(self) -> None:
        observation = DataQualityObservation(
            UrineMeasurement(START + timedelta(hours=1), 60.0, 1.0),
            available_at="not-a-timestamp",
            duration_confirmed=True,
        )

        result = assess_data_quality(
            60.0,
            [observation],
            START + timedelta(hours=1),
            prediction_lookback_hours=1,
        )

        self.assertEqual(result.overall_status, "invalid")
        self.assertFalse(result.observation_eligibility[0]["prediction_eligible"])
        self.assertNotIn(0, result.prediction_eligible_observation_indices)
        self.assertIn(
            "invalid_availability_time",
            result.observation_eligibility[0]["reasons"],
        )

    def test_aware_timestamps_with_different_offsets_detect_same_instant(self) -> None:
        utc = timezone.utc
        plus_one = timezone(timedelta(hours=1))
        observations = [
            DataQualityObservation(
                UrineMeasurement(
                    datetime(2026, 1, 1, 1, tzinfo=utc), 60.0, 1.0
                ),
                available_at=datetime(2026, 1, 1, 1, tzinfo=utc),
                duration_confirmed=True,
            ),
            DataQualityObservation(
                UrineMeasurement(
                    datetime(2026, 1, 1, 2, tzinfo=plus_one), 60.0, 1.0
                ),
                available_at=datetime(2026, 1, 1, 2, tzinfo=plus_one),
                duration_confirmed=True,
            ),
        ]

        result = assess_data_quality(
            60.0,
            observations,
            datetime(2026, 1, 1, 2, tzinfo=utc),
            prediction_lookback_hours=2,
        )

        duplicate_indexes = {
            issue["observation_index"]
            for issue in result.timestamp_issues
            if issue["reason"] == "duplicate_timestamp"
        }
        self.assertEqual(duplicate_indexes, {0, 1})
        self.assertFalse(result.screening_usable)

    def test_mixed_aware_and_naive_measurement_times_are_invalid(self) -> None:
        observations = [
            DataQualityObservation(
                UrineMeasurement(START + timedelta(hours=1), 60.0, 1.0),
                available_at=START + timedelta(hours=1),
                duration_confirmed=True,
            ),
            DataQualityObservation(
                UrineMeasurement(
                    datetime(2026, 1, 1, 2, tzinfo=timezone.utc), 60.0, 1.0
                ),
                available_at=datetime(2026, 1, 1, 2, tzinfo=timezone.utc),
                duration_confirmed=True,
            ),
        ]

        result = assess_data_quality(
            60.0,
            observations,
            datetime(2026, 1, 1, 3, tzinfo=timezone.utc),
            prediction_lookback_hours=3,
        )

        self.assertEqual(result.overall_status, "invalid")
        self.assertFalse(result.screening_usable)
        self.assertFalse(result.prediction_usable)
        self.assertTrue(
            any(
                issue["reason"] == "measurement_timezone_awareness_mismatch"
                for issue in result.timestamp_issues
            )
        )

    def test_aware_measurement_availability_and_cutoff_are_comparable(self) -> None:
        plus_two = timezone(timedelta(hours=2))
        observation = DataQualityObservation(
            UrineMeasurement(
                datetime(2026, 1, 1, 3, tzinfo=plus_two), 60.0, 1.0
            ),
            available_at=datetime(2026, 1, 1, 3, tzinfo=plus_two),
            duration_confirmed=True,
        )
        cutoff = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)

        result = assess_data_quality(
            60.0, [observation], cutoff, prediction_lookback_hours=1
        )

        self.assertTrue(result.prediction_usable)
        self.assertEqual(result.prediction_eligible_observation_indices, [0])
        self.assertEqual(result.coverage["covered_hours"], 1.0)

    def test_invalid_volume_does_not_contribute_to_coverage(self) -> None:
        cutoff = START + timedelta(hours=2)
        observations = [
            DataQualityObservation(
                UrineMeasurement(START + timedelta(hours=1), -1.0, 1.0),
                available_at=START + timedelta(hours=1),
                duration_confirmed=True,
            ),
            DataQualityObservation(
                UrineMeasurement(cutoff, 60.0, 1.0),
                available_at=cutoff,
                duration_confirmed=True,
            ),
        ]

        result = assess_data_quality(
            60.0, observations, cutoff, prediction_lookback_hours=2
        )

        self.assertEqual(result.coverage["covered_hours"], 1.0)
        self.assertNotIn(0, result.prediction_eligible_observation_indices)
        self.assertIn(1, result.prediction_eligible_observation_indices)
        self.assertFalse(result.screening_usable)

    def test_missing_intervals_are_reported_as_uncovered_not_zero(self) -> None:
        cutoff = START + timedelta(hours=24)
        observations = hourly_observations()
        observations.pop(11)

        result = assess_data_quality(60, observations, cutoff)

        self.assertEqual(result.coverage["covered_hours"], 23.0)
        self.assertEqual(result.coverage["missing_hours"], 1.0)
        self.assertEqual(len(result.coverage["uncovered_intervals"]), 1)
        self.assertFalse(result.coverage["complete"])
        self.assertFalse(result.prediction_usable)


if __name__ == "__main__":
    unittest.main()
