
import unittest
from unittest.mock import Mock
from types import SimpleNamespace

# Phase A imports
from config.schema import TENANTS, RESOURCES, METRICS
from ingestion.telemetry_generator import (
    generate_event,
    generate_multiple_events,
)
from ingestion.event_validator import validate_event
from ingestion.normalizer import normalize_event
from ingestion.ingestion_pipeline import process_telemetry_batch

# Phase B banking imports
from config.banking_schema import (
    TENANTS as BANKING_TENANTS,
    SERVICE_NAMES as BANKING_SERVICE_NAMES,
    RESOURCES as BANKING_RESOURCES,
    SERVICE_METRICS as BANKING_SERVICE_METRICS,
    METRIC_CATALOGUE,
    get_thresholds,
    classify_value,
)

from ingestion.banking_event_generator import (
    generate_event as generate_banking_event,
    generate_events,
)

from ingestion.banking_ingestion_pipeline import (
    process_banking_telemetry_batch,
)

# CloudWatch publisher
from ingestion.cloudwatch_publisher import publish


# ============================================================
# PHASE A TESTS - ORIGINAL TELEMETRY
# ============================================================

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


# ============================================================
# PHASE B TESTS - BANKING TELEMETRY
# ============================================================

class TestBankingTelemetryGenerator(unittest.TestCase):

    def test_all_banks_and_services(self):
        for tenant in BANKING_TENANTS:
            for resource_id, service_name in BANKING_RESOURCES[tenant].items():
                for metric_name in BANKING_SERVICE_METRICS[service_name]:

                    event = generate_banking_event(
                        tenant,
                        resource_id,
                        service_name,
                        metric_name,
                        "normal",
                    )

                    self.assertEqual(validate_event(event), [])

    def test_normal_warning_and_critical_scenarios(self):
        for scenario in ("normal", "warning", "critical"):

            events = generate_events(
                count=100,
                scenario=scenario,
            )

            self.assertEqual(len(events), 100)

            for event in events:
                limits = get_thresholds(event["metric_name"])

                actual = classify_value(
                    event["metric_name"],
                    event["metric_value"],
                )

                if limits["direction"] == "none":
                    self.assertEqual(actual, "NORMAL")
                else:
                    self.assertEqual(actual, scenario.upper())

    def test_invalid_tenant(self):
        with self.assertRaises(ValueError):
            generate_banking_event(
                "BANK_X",
                "PAYMENT_001",
                "PAYMENT_GATEWAY",
                "RESPONSE_TIME",
            )

    def test_invalid_resource(self):
        with self.assertRaises(ValueError):
            generate_banking_event(
                "BANK_A",
                "PAYMENT_002",
                "PAYMENT_GATEWAY",
                "RESPONSE_TIME",
            )

    def test_wrong_service_for_resource(self):
        with self.assertRaises(ValueError):
            generate_banking_event(
                "BANK_A",
                "PAYMENT_001",
                "BANKING_API",
                "RESPONSE_TIME",
            )

    def test_invalid_service(self):
        with self.assertRaises(ValueError):
            generate_banking_event(
                "BANK_A",
                "PAYMENT_001",
                "UNKNOWN_SERVICE",
                "RESPONSE_TIME",
            )

    def test_invalid_metric_for_service(self):
        with self.assertRaises(ValueError):
            generate_banking_event(
                "BANK_A",
                "PAYMENT_001",
                "PAYMENT_GATEWAY",
                "DB_LATENCY",
            )

    def test_invalid_scenario(self):
        with self.assertRaises(ValueError):
            generate_banking_event(
                "BANK_A",
                "PAYMENT_001",
                "PAYMENT_GATEWAY",
                "RESPONSE_TIME",
                "invalid",
            )

    def test_invalid_count(self):
        with self.assertRaises(ValueError):
            generate_events(-1)

    def test_unique_banking_event_ids(self):
        events = generate_events(100)

        ids = [event["event_id"] for event in events]

        self.assertEqual(len(ids), 100)
        self.assertEqual(len(set(ids)), 100)


class TestBankingEventValidator(unittest.TestCase):

    def setUp(self):
        self.event = generate_banking_event(
            "BANK_A",
            "PAYMENT_001",
            "PAYMENT_GATEWAY",
            "RESPONSE_TIME",
            "normal",
        )

    def test_valid_banking_event(self):
        self.assertEqual(validate_event(self.event), [])

    def test_wrong_tenant_resource_owner(self):
        event = self.event.copy()
        event["tenant_id"] = "BANK_B"

        self.assertTrue(validate_event(event))

    def test_wrong_service(self):
        event = self.event.copy()
        event["service_name"] = "BANKING_API"

        self.assertTrue(validate_event(event))

    def test_invalid_metric_for_service(self):
        event = self.event.copy()
        event["metric_name"] = "DB_LATENCY"

        self.assertTrue(validate_event(event))

    def test_wrong_unit(self):
        event = self.event.copy()
        event["unit"] = "seconds"

        self.assertTrue(validate_event(event))

    def test_negative_metric_value(self):
        event = self.event.copy()
        event["metric_value"] = -10

        self.assertTrue(validate_event(event))

    def test_boolean_metric_value(self):
        event = self.event.copy()
        event["metric_value"] = True

        self.assertTrue(validate_event(event))

    def test_invalid_event_id(self):
        event = self.event.copy()
        event["event_id"] = "INVALID_ID"

        self.assertTrue(validate_event(event))

    def test_extra_field(self):
        event = self.event.copy()
        event["extra_field"] = "not allowed"

        self.assertTrue(validate_event(event))

    def test_missing_field(self):
        event = self.event.copy()
        del event["service_name"]

        self.assertTrue(validate_event(event))


class TestBankingNormalizer(unittest.TestCase):

    def test_banking_event_normalization(self):
        raw = {
            "tenant": "bank_a",
            "server": "payment_001",
            "service": "payment_gateway",
            "metric": "response_time",
            "value": "500",
            "timestamp": "2026-12-22T10:00:00+05:30",
        }

        result = normalize_event(raw)

        expected_fields = {
            "event_id",
            "tenant_id",
            "resource_id",
            "service_name",
            "metric_name",
            "metric_value",
            "unit",
            "timestamp",
        }

        self.assertEqual(set(result.keys()), expected_fields)
        self.assertEqual(result["tenant_id"], "BANK_A")
        self.assertEqual(result["resource_id"], "PAYMENT_001")
        self.assertEqual(result["service_name"], "PAYMENT_GATEWAY")
        self.assertEqual(result["metric_name"], "RESPONSE_TIME")
        self.assertEqual(result["metric_value"], 500)
        self.assertEqual(result["unit"], "milliseconds")

        self.assertEqual(
            result["timestamp"],
            "2026-12-22T04:30:00.000000Z",
        )

        self.assertEqual(validate_event(result), [])

    def test_banking_normalization_generates_missing_fields(self):
        raw = {
            "tenant": "bank_a",
            "server": "payment_001",
            "service": "payment_gateway",
            "metric": "response_time",
            "value": "500",
        }

        result = normalize_event(raw)

        self.assertTrue(result["event_id"].startswith("EVT_"))
        self.assertTrue(result["timestamp"].endswith("Z"))
        self.assertEqual(result["unit"], "milliseconds")
        self.assertEqual(validate_event(result), [])

    def test_invalid_banking_numeric_value(self):
        raw = {
            "tenant": "bank_a",
            "server": "payment_001",
            "service": "payment_gateway",
            "metric": "response_time",
            "value": "invalid",
        }

        with self.assertRaises(ValueError):
            normalize_event(raw)


class TestBankingIngestionPipeline(unittest.TestCase):

    def test_banking_batch_processing(self):
        result = process_banking_telemetry_batch(
            count=20,
            scenario="random",
        )

        self.assertEqual(len(result["accepted"]), 20)
        self.assertEqual(len(result["rejected"]), 0)

        for event in result["accepted"]:
            self.assertEqual(validate_event(event), [])

    def test_empty_banking_batch(self):
        result = process_banking_telemetry_batch(count=0)

        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["rejected"], [])

    def test_filter_by_tenant(self):
        result = process_banking_telemetry_batch(
            count=20,
            tenant_id="BANK_B",
        )

        self.assertEqual(len(result["accepted"]), 20)

        for event in result["accepted"]:
            self.assertEqual(event["tenant_id"], "BANK_B")

    def test_filter_by_service(self):
        result = process_banking_telemetry_batch(
            count=20,
            service_name="PAYMENT_GATEWAY",
        )

        self.assertEqual(len(result["accepted"]), 20)

        for event in result["accepted"]:
            self.assertEqual(
                event["service_name"],
                "PAYMENT_GATEWAY",
            )

    def test_invalid_tenant_input(self):
        with self.assertRaises(ValueError):
            process_banking_telemetry_batch(
                count=10,
                tenant_id="BANK_X",
            )

    def test_invalid_scenario_input(self):
        with self.assertRaises(ValueError):
            process_banking_telemetry_batch(
                count=10,
                scenario="invalid",
            )


# ============================================================
# CLOUDWATCH PUBLISHER TESTS
# ============================================================

class TestCloudWatchPublisher(unittest.TestCase):

    def setUp(self):
        self.event = generate_banking_event(
            "BANK_A",
            "PAYMENT_001",
            "PAYMENT_GATEWAY",
            "RESPONSE_TIME",
            "normal",
        )

        self.config = {
            "region": "ap-south-1",
            "cloudwatch_namespace": "BankingMonitoring",
            "cloudwatch_log_group": "/banking-monitoring/app",
        }

        self.cloudwatch_client = Mock()
        self.logs_client = Mock()

        self.logs_client.exceptions = SimpleNamespace(
            ResourceAlreadyExistsException=type(
                "ResourceAlreadyExistsException",
                (Exception,),
                {},
            )
        )

    def test_successful_publishing(self):
        result = publish(
            [self.event],
            cloudwatch_client=self.cloudwatch_client,
            logs_client=self.logs_client,
            config=self.config,
        )

        self.assertEqual(result["published"], 1)
        self.assertIsNone(result["error"])

        self.cloudwatch_client.put_metric_data.assert_called_once()
        self.logs_client.create_log_stream.assert_called_once()
        self.logs_client.put_log_events.assert_called_once()

    def test_empty_event_list(self):
        result = publish(
            [],
            cloudwatch_client=self.cloudwatch_client,
            logs_client=self.logs_client,
            config=self.config,
        )

        self.assertEqual(result["published"], 0)
        self.assertIsNone(result["error"])

        self.cloudwatch_client.put_metric_data.assert_not_called()

    def test_invalid_input_does_not_raise(self):
        result = publish(
            "invalid",
            cloudwatch_client=self.cloudwatch_client,
            logs_client=self.logs_client,
            config=self.config,
        )

        self.assertEqual(result["published"], 0)
        self.assertIsNotNone(result["error"])

    def test_aws_failure_does_not_raise(self):
        self.cloudwatch_client.put_metric_data.side_effect = (
            RuntimeError("Simulated AWS failure")
        )

        result = publish(
            [self.event],
            cloudwatch_client=self.cloudwatch_client,
            logs_client=self.logs_client,
            config=self.config,
        )

        self.assertEqual(result["published"], 0)
        self.assertIn("Simulated AWS failure", result["error"])

    def test_large_batch_is_split(self):
        events = [self.event.copy() for _ in range(1001)]

        result = publish(
            events,
            cloudwatch_client=self.cloudwatch_client,
            logs_client=self.logs_client,
            config=self.config,
        )

        self.assertEqual(result["published"], 1001)
        self.assertIsNone(result["error"])

        self.assertEqual(
            self.cloudwatch_client.put_metric_data.call_count,
            2,
        )

        first_call = (
            self.cloudwatch_client.put_metric_data.call_args_list[0]
        )

        second_call = (
            self.cloudwatch_client.put_metric_data.call_args_list[1]
        )

        self.assertEqual(
            len(first_call.kwargs["MetricData"]),
            1000,
        )

        self.assertEqual(
            len(second_call.kwargs["MetricData"]),
            1,
        )


if __name__ == "__main__":
    unittest.main()
