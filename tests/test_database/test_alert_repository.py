import unittest

from database.alert_repository import AlertRepository
from reporting.incident_reports import incident_summary


class TestAlertRepository(unittest.TestCase):
    def setUp(self):
        self.repo = AlertRepository()
        self.inc_a = {
            "incident_id": "INC-001",
            "tenant_id": "BANK_A",
            "service_name": "Payment Gateway",
            "severity": "CRITICAL",
            "description": "High response time detected",
            "status": "OPEN",
        }
        self.inc_b = {
            "incident_id": "INC-002",
            "tenant_id": "BANK_B",
            "service_name": "Database Service",
            "severity": "WARNING",
            "description": "Elevated CPU usage",
            "status": "OPEN",
        }

    def test_save_filter_and_summary(self):
        self.repo.save_incident(self.inc_a)
        self.repo.save_incident(self.inc_b)

        bank_a = self.repo.get_incidents_by_tenant("BANK_A")
        self.assertEqual(len(bank_a), 1)
        self.assertEqual(bank_a[0]["incident_id"], "INC-001")

        summary = incident_summary(self.repo, "BANK_A")
        self.assertEqual(summary["total_incidents"], 1)
        self.assertEqual(summary["by_severity"]["CRITICAL"], 1)
        self.assertEqual(summary["by_status"]["OPEN"], 1)

    def test_update_status_enforces_tenant_isolation(self):
        self.repo.save_incident(self.inc_a)
        with self.assertRaises(KeyError):
            self.repo.update_incident_status("INC-001", "RESOLVED", tenant_id="BANK_B")

        updated = self.repo.update_incident_status(
            "INC-001", "RESOLVED", tenant_id="BANK_A", updated_at="2026-12-22T10:00:00Z"
        )
        self.assertEqual(updated["status"], "RESOLVED")
        self.assertEqual(updated["resolved_at"], "2026-12-22T10:00:00Z")

    def test_invalid_tenant_or_missing_field_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.save_incident({"incident_id": "INC-003", "tenant_id": "BANK_A"})
        with self.assertRaises(ValueError):
            self.repo.get_incidents_by_tenant("INVALID_TENANT")


if __name__ == "__main__":
    unittest.main()
