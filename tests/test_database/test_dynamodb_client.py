import unittest

from database.alert_repository import AlertRepository
from database.institution_repository import InstitutionRepository
from database.telemetry_repository import TelemetryRepository


class FailingTable:
    """Simulates DynamoDB being unavailable or raising an exception."""

    def put_item(self, Item):
        raise RuntimeError("DynamoDB unavailable")

    def query(self, **kwargs):
        raise RuntimeError("DynamoDB unavailable")

    def get_item(self, **kwargs):
        raise RuntimeError("DynamoDB unavailable")

    def scan(self):
        raise RuntimeError("DynamoDB unavailable")

    def update_item(self, **kwargs):
        raise RuntimeError("DynamoDB unavailable")


class TestDynamoDbClientErrors(unittest.TestCase):
    def test_telemetry_repo_propagates_storage_error(self):
        repo = TelemetryRepository(table=FailingTable())
        with self.assertRaises(RuntimeError):
            repo.save_telemetry(
                {
                    "tenant_id": "BANK_A",
                    "service_name": "Payment Gateway",
                    "cpu_usage": 50,
                    "timestamp": "2026-12-22T09:30:00Z",
                }
            )

    def test_alert_repo_propagates_storage_error(self):
        repo = AlertRepository(table=FailingTable())
        with self.assertRaises(RuntimeError):
            repo.save_incident(
                {
                    "incident_id": "INC-001",
                    "tenant_id": "BANK_A",
                    "service_name": "Payment Gateway",
                    "severity": "CRITICAL",
                    "description": "High latency",
                    "status": "OPEN",
                }
            )

    def test_institution_repo_propagates_storage_error(self):
        repo = InstitutionRepository(table=FailingTable(), seed_defaults=False)
        with self.assertRaises(RuntimeError):
            repo.get_all_institutions()


if __name__ == "__main__":
    unittest.main()
