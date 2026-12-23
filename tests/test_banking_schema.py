"""Tests for the Phase B banking contract (Member 1)."""
import json
import math
import os
import re
import tempfile
import unittest
from datetime import datetime

from config import aws_config, banking_schema as b
from config import schema as phase_a

CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config")


def event_problems(event):
    """Check an event against the contract. Member 2's validator does the real work."""
    problems = []
    for name in b.EVENT_FIELDS:
        if name not in event:
            problems.append("missing " + name)
    if problems:
        return problems
    if extra := set(event) - set(b.EVENT_FIELDS):
        problems.append("unexpected " + ", ".join(sorted(extra)))
    if not re.match(r"^EVT_[A-Z0-9]+$", event["event_id"]):
        problems.append("event_id format")
    service = b.service_for_resource(event["tenant_id"], event["resource_id"])
    if service is None:
        problems.append("resource not owned by tenant")
    elif service != event["service_name"]:
        problems.append("service_name does not match resource")
    elif not b.metric_applies(service, event["metric_name"]):
        problems.append("metric does not apply to service")
    else:
        info = b.METRIC_CATALOGUE[event["metric_name"]]
        value = event["metric_value"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            problems.append("metric_value not numeric")
        else:
            if value < info["min"] or (info["max"] is not None and value > info["max"]):
                problems.append("metric_value out of range")
            if info["value_type"] == "integer" and value != int(value):
                problems.append("metric_value must be whole")
        if event["unit"] != info["unit"]:
            problems.append("wrong unit")
    try:
        datetime.strptime(event["timestamp"], b.TIMESTAMP_FORMAT)
    except ValueError:
        problems.append("timestamp format")
    return problems


class ConfigFileTests(unittest.TestCase):
    def test_all_json_files_are_valid(self):
        for name in os.listdir(CONFIG_DIR):
            if name.endswith(".json"):
                with open(os.path.join(CONFIG_DIR, name), encoding="utf-8") as file:
                    json.load(file)

    def test_settings_keep_phase_a_keys(self):
        with open(os.path.join(CONFIG_DIR, "settings.json"), encoding="utf-8") as file:
            settings = json.load(file)
        for key in ("region", "events_table", "policies_table"):
            self.assertIn(key, settings)


class BankingSchemaTests(unittest.TestCase):
    def test_institutions(self):
        self.assertEqual(b.TENANTS, ["BANK_A", "BANK_B", "BANK_C"])
        self.assertEqual(b.INSTITUTIONS["BANK_A"], "ABC Bank")

    def test_five_services(self):
        self.assertEqual(len(b.SERVICE_NAMES), 5)

    def test_every_service_metric_is_in_catalogue_and_thresholds(self):
        for service, metrics in b.SERVICE_METRICS.items():
            for metric in metrics:
                self.assertIn(metric, b.METRIC_CATALOGUE, service)
                self.assertIn(metric, b.BANKING_THRESHOLDS, metric)

    def test_threshold_order(self):
        for metric, limits in b.BANKING_THRESHOLDS.items():
            if limits["direction"] == "higher_is_worse":
                self.assertLess(limits["warning"], limits["critical"], metric)
            elif limits["direction"] == "lower_is_worse":
                self.assertGreater(limits["warning"], limits["critical"], metric)
            else:
                self.assertEqual(limits["direction"], "none")

    def test_resources_unique_and_complete(self):
        seen = set()
        for tenant, resources in b.RESOURCES.items():
            self.assertEqual(sorted(resources.values()), sorted(b.SERVICE_NAMES))
            for resource_id in resources:
                self.assertNotIn(resource_id, seen)
                seen.add(resource_id)

    def test_example_event_follows_contract(self):
        self.assertEqual(event_problems(b.EVENT_EXAMPLE), [])

    def test_contract_checker_catches_problems(self):
        base = dict(b.EVENT_EXAMPLE)
        cases = [
            {"tenant_id": "BANK_B"},
            {"service_name": "BANKING_API"},
            {"metric_name": "AUTH_FAILURES"},
            {"unit": "count"},
            {"metric_value": -1},
            {"metric_value": True},
            {"timestamp": "2026-12-22T10:30:00Z"},
        ]
        for change in cases:
            self.assertNotEqual(event_problems({**base, **change}), [], change)

    def test_example_alert_follows_contract(self):
        alert = b.ALERT_EXAMPLE
        for name in b.ALERT_REQUIRED_FIELDS:
            self.assertIn(name, alert)
        self.assertIn(alert["severity"], b.SEVERITIES)
        self.assertIn(alert["status"], b.STATUSES)
        self.assertIn(alert["tenant_id"], b.TENANTS)
        self.assertIn(alert["service_name"], b.SERVICE_NAMES)
        self.assertRegex(alert["incident_id"], r"^INC_[A-Z0-9]+$")
        datetime.strptime(alert["timestamp"], b.TIMESTAMP_FORMAT)

    def test_phase_a_schema_is_unchanged(self):
        self.assertEqual(phase_a.TENANTS, ["COMPANY_A", "COMPANY_B", "COMPANY_C"])
        self.assertEqual(len(phase_a.EVENT_FIELDS), 7)
        self.assertEqual(phase_a.TIMESTAMP_FORMAT, b.TIMESTAMP_FORMAT)


class ClassifyValueTests(unittest.TestCase):
    def test_higher_is_worse_boundaries(self):
        self.assertEqual(b.classify_value("CPU", 70), "NORMAL")
        self.assertEqual(b.classify_value("CPU", 71), "WARNING")
        self.assertEqual(b.classify_value("CPU", 90), "WARNING")
        self.assertEqual(b.classify_value("CPU", 91), "CRITICAL")

    def test_availability_is_lower_is_worse(self):
        self.assertEqual(b.classify_value("AVAILABILITY", 99.5), "NORMAL")
        self.assertEqual(b.classify_value("AVAILABILITY", 99.4), "WARNING")
        self.assertEqual(b.classify_value("AVAILABILITY", 99.0), "WARNING")
        self.assertEqual(b.classify_value("AVAILABILITY", 98.9), "CRITICAL")

    def test_metrics_without_threshold_are_normal(self):
        self.assertEqual(b.classify_value("REQUEST_VOLUME", 1000000), "NORMAL")
        self.assertEqual(b.classify_value("THROUGHPUT", 0), "NORMAL")

    def test_custom_thresholds_and_unknown_metric(self):
        limits = {"direction": "higher_is_worse", "warning": 10, "critical": 20}
        self.assertEqual(b.classify_value("CPU", 15, limits), "WARNING")
        with self.assertRaises(ValueError):
            b.classify_value("NOT_A_METRIC", 1)


class AwsConfigTests(unittest.TestCase):
    def test_reads_settings_and_topics(self):
        # A temporary settings file keeps the test independent of the ARNs
        # configured in config/settings.json.
        settings = {"region": "ap-south-1", "events_table": "TelemetryEvents"}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "settings.json")
            with open(path, "w", encoding="utf-8") as file:
                json.dump(settings, file)
            config = aws_config.load_aws_config(
                settings_path=path, environ={"SNS_TOPIC_BANK_A": "arn:a"})
        self.assertEqual(config["region"], "ap-south-1")
        self.assertEqual(config["events_table"], "TelemetryEvents")
        self.assertEqual(config["sns_topic_arns"]["BANK_A"], "arn:a")
        self.assertEqual(aws_config.missing_topics(config), ["BANK_B", "BANK_C"])

    def test_settings_file_arns_are_not_used_as_fallback(self):
        settings = {
            "region": "ap-south-1",
            "sns_topic_arns": {"BANK_A": "arn:aws:sns:old-account:old-topic"},
        }
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "settings.json")
            with open(path, "w", encoding="utf-8") as file:
                json.dump(settings, file)
            config = aws_config.load_aws_config(settings_path=path, environ={})
        self.assertIsNone(config["sns_topic_arns"]["BANK_A"])


if __name__ == "__main__":
    unittest.main()
