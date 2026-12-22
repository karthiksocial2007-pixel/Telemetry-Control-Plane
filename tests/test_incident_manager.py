import unittest
from unittest.mock import patch

from notifications.sns_alerts import SnsNotifier
from processing.incident_manager import IncidentManager


class FakeRepository:
    def __init__(self):
        self.saved = []
        self.status_updates = []

    def save_incident(self, incident):
        self.saved.append(incident)

    def update_incident_status(self, incident_id, status):
        self.status_updates.append((incident_id, status))


class FakeSnsClient:
    def __init__(self, always_fail=False):
        self.always_fail = always_fail
        self.calls = []

    def publish(self, TopicArn, Subject, Message):
        self.calls.append({"TopicArn": TopicArn, "Subject": Subject, "Message": Message})
        if self.always_fail:
            raise RuntimeError("SNS unavailable")
        return {"MessageId": f"msg-{len(self.calls)}"}


class TestIncidentManager(unittest.TestCase):
    def setUp(self):
        self.repo = FakeRepository()
        self.sns_client = FakeSnsClient()
        self.notifier = SnsNotifier(
            topic_arns={
                "BANK_A": "arn:aws:sns:ap-south-1:123456789012:banking-bank-a",
                "BANK_B": "arn:aws:sns:ap-south-1:123456789012:banking-bank-b",
            },
            client=self.sns_client,
        )
        self.manager = IncidentManager(repository=self.repo, notifier=self.notifier)

    def test_create_deduplicate_and_escalate(self):
        r1 = self.manager.create_or_update_incident(
            tenant_id="BANK_A",
            service_name="Payment Gateway",
            severity="WARNING",
            description="High latency",
            observed_value="1200 ms",
        )
        self.assertTrue(r1["created"])
        self.assertEqual(r1["incident"]["incident_id"], "INC-001")
        self.assertTrue(r1["notification"]["sent"])

        # Duplicate WARNING updates existing incident without new ID
        r2 = self.manager.create_or_update_incident(
            tenant_id="BANK_A",
            service_name="Payment Gateway",
            severity="WARNING",
            description="Still high latency",
        )
        self.assertFalse(r2["created"])
        self.assertEqual(r2["incident"]["incident_id"], "INC-001")
        self.assertIsNone(r2["notification"])

        # Escalation to CRITICAL updates severity
        r3 = self.manager.create_or_update_incident(
            tenant_id="BANK_A",
            service_name="Payment Gateway",
            severity="CRITICAL",
            description="Critical latency",
            observed_value="2500 ms",
        )
        self.assertFalse(r3["created"])
        self.assertEqual(r3["incident"]["severity"], "CRITICAL")

    def test_tenant_isolation_and_resolve_lifecycle(self):
        r = self.manager.create_or_update_incident(
            tenant_id="BANK_A",
            service_name="Payment Gateway",
            severity="CRITICAL",
            description="Outage",
        )
        inc_id = r["incident"]["incident_id"]

        self.assertIsNone(self.manager.get_incident("BANK_B", inc_id))
        with self.assertRaises(PermissionError):
            self.manager.update_status("BANK_B", inc_id, "RESOLVED")

        resolved = self.manager.update_status("BANK_A", inc_id, "RESOLVED")
        self.assertEqual(resolved["status"], "RESOLVED")
        self.assertIsNotNone(resolved["resolved_at"])
        self.assertEqual(self.repo.status_updates, [(inc_id, "RESOLVED")])

    @patch("notifications.sns_client.time.sleep", return_value=None)
    def test_sns_unavailable_handled_gracefully(self, _mock_sleep):
        failing_notifier = SnsNotifier(
            topic_arns={"BANK_A": "arn:aws:sns:ap-south-1:123456789012:banking-bank-a"},
            client=FakeSnsClient(always_fail=True),
            max_attempts=2,
        )
        manager = IncidentManager(repository=self.repo, notifier=failing_notifier)
        result = manager.create_or_update_incident(
            tenant_id="BANK_A",
            service_name="Database Service",
            severity="CRITICAL",
            description="DB saturated",
        )
        self.assertTrue(result["created"])
        self.assertFalse(result["notification"]["sent"])
        self.assertIn("SNS unavailable", result["notification"]["error"])


if __name__ == "__main__":
    unittest.main()
