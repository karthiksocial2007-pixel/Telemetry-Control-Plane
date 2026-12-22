import unittest

from processing.threshold_engine import ThresholdEngine


class TestThresholdEngine(unittest.TestCase):
    def setUp(self):
        self.engine = ThresholdEngine(
            thresholds_config={
                "tenants": ["BANK_A", "BANK_B", "BANK_C"],
                "default": {
                    "cpu_usage": {"warning": 70, "critical": 90, "direction": "high"},
                    "response_time_ms": {"warning": 1000, "critical": 2000, "direction": "high"},
                    "availability": {"warning": 99.5, "critical": 99.0, "direction": "low"},
                },
                "service_overrides": {
                    "Payment Gateway": {
                        "response_time_ms": {"warning": 900, "critical": 1800, "direction": "high"}
                    }
                },
            }
        )

    def test_normal_metrics_no_finding(self):
        event = {
            "event_id": "EVT-1",
            "tenant_id": "BANK_A",
            "service_name": "Banking API",
            "cpu_usage": 45,
            "response_time_ms": 250,
            "availability": 99.9,
            "timestamp": "2026-12-22T09:30:00Z",
        }
        self.assertEqual(self.engine.evaluate_event(event), [])

    def test_warning_and_critical_detection(self):
        warn_event = {
            "event_id": "EVT-2",
            "tenant_id": "BANK_A",
            "service_name": "Banking API",
            "cpu_usage": 80,
            "timestamp": "2026-12-22T09:31:00Z",
        }
        findings = self.engine.evaluate_event(warn_event)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["severity"], "WARNING")
        self.assertTrue(findings[0]["should_alert"])

        crit_event = {
            "event_id": "EVT-3",
            "tenant_id": "BANK_A",
            "service_name": "Banking API",
            "cpu_usage": 95,
            "timestamp": "2026-12-22T09:32:00Z",
        }
        findings = self.engine.evaluate_event(crit_event)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["severity"], "CRITICAL")
        self.assertTrue(findings[0]["should_alert"])

    def test_service_override_and_low_direction_availability(self):
        event = {
            "event_id": "EVT-4",
            "tenant_id": "BANK_A",
            "service_name": "Payment Gateway",
            "response_time_ms": 1900,
            "availability": 98.5,
            "timestamp": "2026-12-22T09:33:00Z",
        }
        findings = self.engine.evaluate_event(event)
        by_metric = {f["metric_name"]: f for f in findings}
        self.assertEqual(by_metric["response_time_ms"]["severity"], "CRITICAL")
        self.assertEqual(by_metric["availability"]["severity"], "CRITICAL")

    def test_duplicate_event_and_unknown_tenant_ignored(self):
        event = {
            "event_id": "EVT-DUP",
            "tenant_id": "BANK_A",
            "service_name": "Banking API",
            "cpu_usage": 95,
            "timestamp": "2026-12-22T09:34:00Z",
        }
        self.assertEqual(len(self.engine.evaluate_event(event)), 1)
        self.assertEqual(self.engine.evaluate_event(event), [])

        unknown = {
            "event_id": "EVT-UNK",
            "tenant_id": "UNKNOWN_BANK",
            "service_name": "Banking API",
            "cpu_usage": 99,
            "timestamp": "2026-12-22T09:35:00Z",
        }
        self.assertEqual(self.engine.evaluate_event(unknown), [])


if __name__ == "__main__":
    unittest.main()
