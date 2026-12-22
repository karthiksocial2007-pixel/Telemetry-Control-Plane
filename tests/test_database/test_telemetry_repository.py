import unittest

from database.telemetry_repository import TelemetryRepository
from reporting.trend_analysis import service_metric_trend


class TestTelemetryRepository(unittest.TestCase):
    def setUp(self):
        self.repo = TelemetryRepository()

    def test_save_and_tenant_isolation(self):
        self.repo.save_telemetry(
            {
                "event_id": "EVT-1",
                "tenant_id": "BANK_A",
                "service_name": "Payment Gateway",
                "cpu_usage": 85,
                "response_time_ms": 1200,
                "timestamp": "2026-12-22T09:30:00Z",
            }
        )
        self.repo.save_telemetry(
            {
                "event_id": "EVT-2",
                "tenant_id": "BANK_B",
                "service_name": "Payment Gateway",
                "cpu_usage": 40,
                "response_time_ms": 200,
                "timestamp": "2026-12-22T09:31:00Z",
            }
        )

        bank_a = self.repo.get_telemetry_by_tenant("BANK_A")
        self.assertEqual(len(bank_a), 1)
        self.assertEqual(bank_a[0]["tenant_id"], "BANK_A")

    def test_service_filter_and_time_range(self):
        self.repo.save_telemetry(
            {
                "tenant_id": "BANK_A",
                "service_name": "Payment Gateway",
                "response_time_ms": 250,
                "timestamp": "2026-12-22T09:00:00Z",
            }
        )
        self.repo.save_telemetry(
            {
                "tenant_id": "BANK_A",
                "service_name": "Payment Gateway",
                "response_time_ms": 1500,
                "timestamp": "2026-12-22T09:30:00Z",
            }
        )
        self.repo.save_telemetry(
            {
                "tenant_id": "BANK_A",
                "service_name": "Database Service",
                "response_time_ms": 900,
                "timestamp": "2026-12-22T09:15:00Z",
            }
        )

        pg = self.repo.get_telemetry_by_service("BANK_A", "Payment Gateway")
        self.assertEqual(len(pg), 2)

        in_range = self.repo.get_telemetry_by_time_range(
            "BANK_A", "2026-12-22T09:10:00Z", "2026-12-22T09:35:00Z"
        )
        self.assertEqual(len(in_range), 2)

        trend = service_metric_trend(
            self.repo, "BANK_A", "Payment Gateway", "response_time_ms"
        )
        self.assertEqual(trend[0]["value"], 250)
        self.assertEqual(trend[1]["value"], 1500)

    def test_invalid_tenant_and_missing_fields_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.save_telemetry(
                {
                    "tenant_id": "UNKNOWN_BANK",
                    "service_name": "Payment Gateway",
                    "timestamp": "2026-12-22T09:30:00Z",
                }
            )
        with self.assertRaises(ValueError):
            self.repo.save_telemetry(
                {
                    "tenant_id": "BANK_A",
                    "timestamp": "2026-12-22T09:30:00Z",
                }
            )


if __name__ == "__main__":
    unittest.main()
