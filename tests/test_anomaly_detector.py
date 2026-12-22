import unittest

from processing.anomaly_detector import AnomalyDetector


class TestAnomalyDetector(unittest.TestCase):
    def test_unusual_response_time_spike_flagged_after_consecutive_hits(self):
        detector = AnomalyDetector(
            window_size=5, z_threshold=3.0, min_observations=4, consecutive_required=2
        )
        baseline = [200, 220, 210, 230]
        for i, val in enumerate(baseline):
            res = detector.check_metric(
                "BANK_A",
                "Payment Gateway",
                "response_time_ms",
                val,
                f"2026-12-22T09:0{i}:00Z",
            )
            self.assertIsNone(res)

        # First spike should not fire yet (false-positive guard)
        first_spike = detector.check_metric(
            "BANK_A",
            "Payment Gateway",
            "response_time_ms",
            1200,
            "2026-12-22T09:05:00Z",
        )
        self.assertIsNone(first_spike)

        # Second consecutive spike flags anomaly
        second_spike = detector.check_metric(
            "BANK_A",
            "Payment Gateway",
            "response_time_ms",
            1250,
            "2026-12-22T09:06:00Z",
        )
        self.assertIsNotNone(second_spike)
        self.assertEqual(second_spike["type"], "ANOMALY")
        self.assertEqual(second_spike["direction"], "increase")

    def test_tenant_isolation(self):
        detector = AnomalyDetector(min_observations=3, consecutive_required=1)
        for i in range(3):
            detector.check_metric(
                "BANK_A", "Payment Gateway", "response_time_ms", 200, f"2026-12-22T09:0{i}:00Z"
            )
        # BANK_B has no baseline yet so high value is not compared against BANK_A
        res = detector.check_metric(
            "BANK_B", "Payment Gateway", "response_time_ms", 1200, "2026-12-22T09:05:00Z"
        )
        self.assertIsNone(res)


if __name__ == "__main__":
    unittest.main()
