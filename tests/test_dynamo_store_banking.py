"""DynamoStore with banking events, using the fake tables from test_database."""
import unittest

from database.dynamodb_client import DynamoStore
from tests.test_database import FakeResource


def event(**changes):
    item = {"event_id": "EVT_1", "tenant_id": "BANK_A",
            "resource_id": "API_001", "service_name": "BANKING_API",
            "metric_name": "CPU", "metric_value": 50, "unit": "percentage",
            "timestamp": "2026-12-22T10:00:00.000000Z"}
    item.update(changes)
    return item


class BankingStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = DynamoStore("ap-south-1", "TelemetryEvents",
                                 "ThresholdPolicies", resource=FakeResource())

    def test_round_trip_keeps_eight_fields(self):
        self.assertTrue(self.store.save_event(event()))
        self.assertFalse(self.store.save_event(event()))
        self.assertEqual(self.store.get_events("BANK_A", "API_001"), [event()])

    def test_tenant_isolation_and_unknown_tenant(self):
        for changes in ({"resource_id": "API_002"}, {"tenant_id": "BANK_Z"}):
            with self.assertRaises(ValueError):
                self.store.save_event(event(**changes))
        with self.assertRaises(ValueError):
            self.store.get_events("BANK_A", "API_002")


if __name__ == "__main__":
    unittest.main()
