"""Regression tests for processing/banking_monitor.py. No AWS needed."""
import unittest

from database.alert_repository import AlertRepository
from processing.banking_monitor import process_banking_events


def event(number, value, minute, tenant="BANK_A", resource="API_001"):
    return {"event_id": f"EVT_{number}", "tenant_id": tenant,
            "resource_id": resource, "service_name": "BANKING_API",
            "metric_name": "CPU", "metric_value": value,
            "unit": "percentage",
            "timestamp": f"2026-12-22T10:{minute:02d}:00.000000Z"}


class Store:
    def __init__(self):
        self.ids = set()

    def save_event(self, item):
        new = item["event_id"] not in self.ids
        self.ids.add(item["event_id"])
        return new


class Notifier:
    def __init__(self):
        self.sent = []

    def send(self, incident):
        self.sent.append((incident["tenant_id"], incident["severity"]))
        return {"sent": True, "message_id": "fake", "error": None}


class BankingMonitorTests(unittest.TestCase):
    def setUp(self):
        self.store, self.repo, self.notifier = Store(), AlertRepository(), Notifier()

    def run_events(self, *events):
        return process_banking_events(
            list(events), self.store, self.repo, self.notifier)

    def incidents(self, tenant="BANK_A"):
        return self.repo.get_incidents_by_tenant(tenant)

    def resolve(self, at="2026-12-22T10:30:00Z"):
        self.repo.update_incident_status(
            self.incidents()[0]["incident_id"], "RESOLVED", "BANK_A", at)

    def test_escalation_notifies_once(self):
        self.run_events(event(1, 75, 1), event(2, 99, 2), event(3, 99, 3))
        incident, = self.incidents()
        self.assertEqual(incident["severity"], "CRITICAL")
        self.assertEqual(incident["threshold"], 90)
        self.assertEqual(self.notifier.sent,
                         [("BANK_A", "WARNING"), ("BANK_A", "CRITICAL")])

    def test_lower_reading_keeps_critical_severity(self):
        self.run_events(event(1, 99, 1), event(2, 75, 2))
        incident, = self.incidents()
        self.assertEqual(
            (incident["severity"], incident["threshold"]), ("CRITICAL", 90))
        self.assertEqual(len(self.notifier.sent), 1)

    def test_replay_cannot_reopen_a_resolved_incident(self):
        first, second = event(1, 75, 1), event(2, 99, 2)
        self.run_events(first, second)
        self.resolve()
        counts = self.run_events(first, second)
        self.assertEqual(counts["replays_ignored"], 2)
        self.assertEqual(len(self.incidents()), 1)
        self.assertEqual(self.incidents()[0]["status"], "RESOLVED")
        self.assertEqual(len(self.notifier.sent), 2)

    def test_late_reading_from_before_resolution_is_ignored(self):
        self.run_events(event(1, 99, 1))
        self.resolve()
        self.run_events(event(2, 99, 29))
        self.assertEqual(len(self.incidents()), 1)
        self.assertEqual(len(self.notifier.sent), 1)

    def test_new_breach_after_resolution_opens_incident(self):
        self.run_events(event(1, 99, 1))
        self.resolve()
        self.run_events(event(2, 99, 31))
        self.assertEqual(len(self.incidents()), 2)
        self.assertEqual(len(self.notifier.sent), 2)

    def test_older_replay_is_not_counted_again(self):
        first = event(1, 99, 1)
        self.run_events(first, event(2, 99, 2))
        self.run_events(first)
        self.assertEqual(self.incidents()[0]["occurrence_count"], 2)

    def test_institutions_stay_separate(self):
        self.run_events(event(1, 99, 1),
                        event(2, 99, 1, "BANK_B", "API_002"))
        self.assertEqual(len(self.incidents("BANK_A")), 1)
        self.assertEqual(len(self.incidents("BANK_B")), 1)


class Phase1cLateReadingTests(unittest.TestCase):
    def setUp(self):
        self.store, self.repo, self.notifier = Store(), AlertRepository(), Notifier()

    def run_events(self, *events):
        return process_banking_events(list(events), self.store, self.repo, self.notifier)

    def test_older_reading_does_not_replace_latest_snapshot(self):
        self.run_events(event(1, 99, 10), event(2, 91, 9))
        incident, = self.repo.get_incidents_by_tenant("BANK_A")
        self.assertEqual(incident["metric_value"], 99)
        self.assertEqual(incident["event_id"], "EVT_1")
        self.assertEqual(incident["last_seen_at"], event(1, 99, 10)["timestamp"])

    def test_equal_timestamp_is_allowed_to_update_snapshot(self):
        self.run_events(event(1, 91, 10), event(2, 99, 10))
        incident, = self.repo.get_incidents_by_tenant("BANK_A")
        self.assertEqual(incident["metric_value"], 99)
        self.assertEqual(incident["event_id"], "EVT_2")

    def test_late_critical_reading_escalates_without_replacing_latest_value(self):
        self.run_events(event(1, 75, 10), event(2, 99, 9))
        incident, = self.repo.get_incidents_by_tenant("BANK_A")
        self.assertEqual(incident["severity"], "CRITICAL")
        self.assertEqual(incident["metric_value"], 75)
        self.assertEqual(incident["event_id"], "EVT_1")

    def test_replay_does_not_increment_occurrence_again(self):
        first, second = event(1, 99, 10), event(2, 99, 11)
        self.run_events(first, second)
        before = self.repo.get_incidents_by_tenant("BANK_A")[0]["occurrence_count"]
        counts = self.run_events(second)
        after = self.repo.get_incidents_by_tenant("BANK_A")[0]["occurrence_count"]
        self.assertEqual(before, after)
        self.assertEqual(counts["replays_ignored"], 1)

class ResolvedNotificationMessageTests(unittest.TestCase):
    def test_resolved_incident_message_explains_subsequent_resolution(self):
        from notifications.sns_alerts import _format_incident_message
        message = _format_incident_message({
            "incident_id": "INC_1", "tenant_id": "BANK_A",
            "service_name": "BANKING_API", "severity": "CRITICAL",
            "description": "CPU breach", "status": "RESOLVED",
            "timestamp": "2026-12-22T10:00:00Z",
            "resolved_at": "2026-12-22T10:10:00Z",
        })
        self.assertIn("This incident occurred and was subsequently resolved.", message)
        self.assertIn("Resolved at: 2026-12-22T10:10:00Z", message)


class Phase1dNotificationMonitorTests(unittest.TestCase):
    def setUp(self):
        self.store, self.repo = Store(), AlertRepository()

    def test_suppressed_notification_not_double_counted_as_failed(self):
        class SuppressingNotifier:
            def send(self, incident):
                return {"sent": False, "message_id": None, "error": "suppressed"}

        counts = process_banking_events(
            [event(1, 99, 10)], self.store, self.repo, SuppressingNotifier()
        )
        self.assertEqual(counts["notifications_suppressed"], 1)
        self.assertEqual(counts["notifications_failed"], 0)
        self.assertEqual(counts["notifications_sent"], 0)
        incident, = self.repo.get_incidents_by_tenant("BANK_A")
        self.assertEqual(incident["notification_status"], "SUPPRESSED")

    def test_lazy_sns_notifier_initialization_succeeds_without_type_error(self):
        from unittest.mock import patch
        from notifications.sns_client import SnsClient

        published = []

        def fake_publish(self_client, tenant_id, subject, message):
            published.append((tenant_id, self_client.max_attempts))
            return {"sent": True, "message_id": "lazy-msg-1", "error": None}

        fake_config = {
            "sns_topic_arns": {
                "BANK_A": "arn:aws:sns:ap-south-1:123456789012:BANK_A-test",
                "BANK_B": None,
                "BANK_C": None,
            }
        }
        with patch("processing.banking_monitor.load_aws_config", return_value=fake_config),                 patch.object(SnsClient, "publish", fake_publish):
            counts = process_banking_events([event(1, 99, 10)], self.store, self.repo, notifier=None)

        self.assertEqual(counts["notifications_sent"], 1)
        self.assertEqual(counts["notifications_failed"], 0)
        self.assertEqual(published, [("BANK_A", 1)])
        incident, = self.repo.get_incidents_by_tenant("BANK_A")
        self.assertEqual(incident["notification_status"], "SENT")
        self.assertEqual(incident["notification_message_id"], "lazy-msg-1")


if __name__ == "__main__":
    unittest.main()
