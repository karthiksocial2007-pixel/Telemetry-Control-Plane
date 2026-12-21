
import unittest

from config.schema import TENANTS, RESOURCES, METRICS
from ingestion.telemetry_generator import (
    generate_event,
    generate_multiple_events,
)
from ingestion.event_validator import validate_event
from ingestion.normalizer import normalize_event
from ingestion.ingestion_pipeline import process_telemetry_batch


class TestTelemetryGenerator(unittest.TestCase):

    def test_all_tenants_and_scenarios(self):
        for tenant in TENANTS:
            for metric in METRICS:
                for scenario in ("normal", "high", "random"):
                    resource = RESOURCES[tenant][0]

                    event = generate_event(
                        tenant, resource, metric, scenario
                    )

                    self.assertEqual(validate_event(event), [])

    def test_invalid_tenant(self):
        with self.assertRaises(ValueError):
            generate_event(
                "COMPANY_X", "EC2_001", "CPU"
            )

    def test_invalid_resource(self):
        with self.assertRaises(ValueError):
            generate_event(
                "COMPANY_A", "EC2_003", "CPU"
            )

    def test_invalid_metric(self):
        with self.assertRaises(ValueError):
            generate_event(
                "COMPANY_A", "EC2_001", "UNKNOWN"
            )

    def test_invalid_scenario(self):
        with self.assertRaises(ValueError):
            generate_event(
                "COMPANY_A", "EC2_001", "CPU", "invalid"
            )

    def test_invalid_count(self):
        with self.assertRaises(ValueError):
            generate_multiple_events(-1)

    def test_unique_event_ids(self):
        events = generate_multiple_events(100)

        ids = [event["event_id"] for event in events]

        self.assertEqual(len(ids), 100)
        self.assertEqual(len(set(ids)), 100)


class TestEventValidator(unittest.TestCase):

    def setUp(self):
        self.event = generate_event(
            "COMPANY_A", "EC2_001", "CPU", "normal"
        )

    def test_valid_event(self):
        self.assertEqual(validate_event(self.event), [])

    def test_wrong_resource_owner(self):
        event = self.event.copy()
        event["resource_id"] = "EC2_003"

        self.assertTrue(validate_event(event))

    def test_negative_value(self):
        event = self.event.copy()
        event["metric_value"] = -10

        self.assertTrue(validate_event(event))

    def test_unknown_metric(self):
        event = self.event.copy()
        event["metric_name"] = "UNKNOWN"

        self.assertTrue(validate_event(event))

    def test_bad_timestamp(self):
        event = self.event.copy()
        event["timestamp"] = "invalid-time"

        self.assertTrue(validate_event(event))

    def test_boolean_value(self):
        event = self.event.copy()
        event["metric_value"] = True

        self.assertTrue(validate_event(event))

    def test_missing_fields(self):
        self.assertTrue(validate_event({}))

    def test_non_dictionary(self):
        self.assertTrue(validate_event("invalid"))


class TestNormalizer(unittest.TestCase):

    def test_alias_normalization_and_utc(self):
        raw = {
            "tenant": "company_a",
            "server": "ec2_001",
            "metric": "cpu_usage",
            "value": "85",
            "timestamp": "2026-12-21T10:30:00+05:30",
        }

        original = raw.copy()
        result = normalize_event(raw)

        self.assertEqual(result["tenant_id"], "COMPANY_A")
        self.assertEqual(result["resource_id"], "EC2_001")
        self.assertEqual(result["metric_name"], "CPU")
        self.assertEqual(result["metric_value"], 85)
        self.assertEqual(result["unit"], "percentage")
        self.assertEqual(
            result["timestamp"],
            "2026-12-21T05:00:00.000000Z"
        )

        self.assertEqual(raw, original)
        self.assertEqual(len(result), 7)

    def test_missing_id_timestamp_and_unit(self):
        raw = {
            "tenant": "company_a",
            "server": "ec2_001",
            "metric": "cpu",
            "value": "50",
        }

        result = normalize_event(raw)

        self.assertTrue(result["event_id"].startswith("EVT_"))
        self.assertTrue(result["timestamp"].endswith("Z"))
        self.assertEqual(result["unit"], "percentage")

    def test_invalid_unit(self):
        raw = {
            "tenant": "company_a",
            "server": "ec2_001",
            "metric": "cpu",
            "value": "50",
            "unit": "milliseconds",
        }

        with self.assertRaises(ValueError):
            normalize_event(raw)

    def test_invalid_numeric_value(self):
        raw = {
            "tenant": "company_a",
            "server": "ec2_001",
            "metric": "cpu",
            "value": "hello",
        }

        with self.assertRaises(ValueError):
            normalize_event(raw)

    def test_invalid_timestamp(self):
        raw = {
            "tenant": "company_a",
            "server": "ec2_001",
            "metric": "cpu",
            "value": "50",
            "timestamp": "bad-time",
        }

        with self.assertRaises(ValueError):
            normalize_event(raw)


class TestIngestionPipeline(unittest.TestCase):

    def test_batch_processing(self):
        result = process_telemetry_batch(10, "random")

        self.assertEqual(len(result["accepted"]), 10)
        self.assertEqual(len(result["rejected"]), 0)

    def test_empty_batch(self):
        result = process_telemetry_batch(0)

        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["rejected"], [])


if __name__ == "__main__":
    unittest.main()
