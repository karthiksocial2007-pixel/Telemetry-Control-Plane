import unittest

from processing.correlation_engine import CorrelationEngine


class TestCorrelationEngine(unittest.TestCase):
    def test_dependent_services_correlate_within_window(self):
        engine = CorrelationEngine(window_seconds=300)
        findings = [
            {
                "tenant_id": "BANK_A",
                "service_name": "Database Service",
                "metric_name": "response_time_ms",
                "severity": "CRITICAL",
                "timestamp": "2026-12-22T09:30:00Z",
            },
            {
                "tenant_id": "BANK_A",
                "service_name": "Transaction Processor",
                "metric_name": "response_time_ms",
                "severity": "WARNING",
                "timestamp": "2026-12-22T09:31:00Z",
            },
            {
                "tenant_id": "BANK_A",
                "service_name": "Payment Gateway",
                "metric_name": "failed_requests",
                "severity": "CRITICAL",
                "timestamp": "2026-12-22T09:32:00Z",
            },
        ]
        groups = engine.correlate(findings)
        self.assertEqual(len(groups), 1)
        self.assertTrue(groups[0]["is_correlated"])
        self.assertEqual(
            groups[0]["services"],
            ["Database Service", "Payment Gateway", "Transaction Processor"],
        )

    def test_other_tenant_never_correlates(self):
        engine = CorrelationEngine(window_seconds=300)
        findings = [
            {
                "tenant_id": "BANK_A",
                "service_name": "Database Service",
                "metric_name": "response_time_ms",
                "severity": "CRITICAL",
                "timestamp": "2026-12-22T09:30:00Z",
            },
            {
                "tenant_id": "BANK_B",
                "service_name": "Payment Gateway",
                "metric_name": "failed_requests",
                "severity": "CRITICAL",
                "timestamp": "2026-12-22T09:31:00Z",
            },
        ]
        groups = engine.correlate(findings)
        self.assertEqual(len(groups), 2)
        self.assertFalse(groups[0]["is_correlated"])
        self.assertFalse(groups[1]["is_correlated"])


if __name__ == "__main__":
    unittest.main()
