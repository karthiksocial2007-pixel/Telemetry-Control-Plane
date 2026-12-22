import unittest

from processing.severity_classifier import SeverityClassifier


class TestSeverityClassifier(unittest.TestCase):
    def setUp(self):
        self.classifier = SeverityClassifier(allowed_severities=("WARNING", "CRITICAL"))

    def test_threshold_warning_and_critical(self):
        warn = self.classifier.classify_finding(
            {
                "metric_name": "cpu_usage",
                "metric_value": 80,
                "threshold": 70,
                "severity": "WARNING",
            }
        )
        self.assertEqual(warn["severity"], "WARNING")

        crit = self.classifier.classify_finding(
            {
                "metric_name": "cpu_usage",
                "metric_value": 95,
                "threshold": 90,
                "severity": "CRITICAL",
            }
        )
        self.assertEqual(crit["severity"], "CRITICAL")

    def test_warning_escalates_with_correlated_services(self):
        result = self.classifier.classify_finding(
            {
                "metric_name": "response_time_ms",
                "metric_value": 1200,
                "threshold": 1000,
                "severity": "WARNING",
            },
            correlated_services=["Database Service", "Payment Gateway"],
        )
        self.assertEqual(result["severity"], "CRITICAL")
        self.assertIn("correlated impact", result["reason"])


if __name__ == "__main__":
    unittest.main()
