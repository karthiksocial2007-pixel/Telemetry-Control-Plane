"""DashboardTelemetryRepository tests with an in-memory fake store."""
import unittest

from dashboard.shared import DashboardTelemetryRepository


def event(number, metric, value, minute):
    return {"event_id": f"EVT_{number}", "tenant_id": "BANK_A",
            "resource_id": "API_001", "service_name": "BANKING_API",
            "metric_name": metric, "metric_value": value,
            "timestamp": f"2026-12-22T10:{minute:02d}:00.000000Z"}


class Store:
    def __init__(self, events):
        self.events = events

    def get_events(self, tenant_id, resource_id, start=None, end=None):
        return [e for e in self.events
                if (e["tenant_id"], e["resource_id"]) == (tenant_id, resource_id)
                and (start is None or e["timestamp"] >= start)
                and (end is None or e["timestamp"] <= end)]


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.repo = DashboardTelemetryRepository(Store([
            event(1, "CPU", 99, 1), event(2, "MEMORY", 10, 2)]))

    def test_earlier_critical_metric_is_not_hidden(self):
        status, anomalies = self.repo.get_service_health("BANK_A", "Banking API")
        self.assertEqual((status, anomalies), ("CRITICAL", ["CPU: 99"]))

    def test_display_name(self):
        record = self.repo.get_telemetry_by_tenant("BANK_A")[0]
        self.assertEqual(record["service_name"], "Banking API")

    def test_time_range(self):
        records = self.repo.get_telemetry_by_time_range(
            "BANK_A", "2026-12-22T10:02:00Z", None)
        self.assertEqual([r["event_id"] for r in records], ["EVT_2"])


if __name__ == "__main__":
    unittest.main()
