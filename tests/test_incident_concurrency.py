"""Concurrent updates, missing records, pagination and notifications."""
import unittest

from database.alert_repository import (
    AlertRepository, IncidentConflict, IncidentNotFound)
from processing.banking_monitor import process_banking_events
from tests.fake_incident_table import FakeIncidentTable
from tests.test_banking_monitor import Notifier, Store, event


class IncidentConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.table = FakeIncidentTable()
        self.repo = AlertRepository(table=self.table)
        self.store, self.notifier = Store(), Notifier()

    def run_events(self, *events):
        return process_banking_events(
            list(events), self.store, self.repo, self.notifier)

    def incidents(self):
        return self.repo.get_incidents_by_tenant("BANK_A")

    def set_status(self, status, at="2026-12-22T10:30:00Z"):
        self.repo.update_incident_status(
            self.incidents()[0]["incident_id"], status, "BANK_A", at)

    def during_next_update(self, action):
        self.table.before_update = action

    def test_acknowledge_during_recurrence_is_kept(self):
        self.run_events(event(1, 75, 1))
        self.during_next_update(lambda: self.set_status("ACKNOWLEDGED"))
        self.run_events(event(2, 75, 2))
        incident, = self.incidents()
        self.assertEqual(incident["status"], "ACKNOWLEDGED")
        self.assertEqual(incident["occurrence_count"], 2)

    def test_resolve_during_recurrence_is_kept(self):
        self.run_events(event(1, 75, 1))
        self.during_next_update(lambda: self.set_status("RESOLVED"))
        counts = self.run_events(event(2, 99, 2))
        incident, = self.incidents()
        self.assertEqual(incident["status"], "RESOLVED")
        self.assertEqual(incident["severity"], "WARNING")
        self.assertEqual(counts["replays_ignored"], 1)
        self.assertEqual(len(self.notifier.sent), 1)

    def test_resolve_before_a_newer_reading_opens_new_incident(self):
        self.run_events(event(1, 75, 1))
        self.during_next_update(lambda: self.set_status("RESOLVED"))
        self.run_events(event(2, 99, 31))
        self.assertEqual(
            sorted(i["status"] for i in self.incidents()), ["OPEN", "RESOLVED"])
        self.assertEqual(len(self.notifier.sent), 2)

    def test_two_monitors_escalating_send_one_message(self):
        self.run_events(event(1, 75, 1))
        self.during_next_update(lambda: self.run_events(event(3, 99, 3)))
        counts = self.run_events(event(2, 99, 2))
        incident, = self.incidents()
        self.assertEqual(incident["occurrence_count"], 3)
        self.assertEqual(incident["last_seen_at"], event(3, 99, 3)["timestamp"])
        self.assertEqual(counts["escalations"], 0)
        self.assertEqual([s for _, s in self.notifier.sent],
                         ["WARNING", "CRITICAL"])

    def test_resolve_while_sns_is_sending_is_kept(self):
        send = self.notifier.send

        def resolve_then_send(incident):
            self.set_status("RESOLVED")
            return send(incident)

        self.notifier.send = resolve_then_send
        self.run_events(event(1, 99, 1))
        incident, = self.incidents()
        self.assertEqual(incident["status"], "RESOLVED")
        self.assertEqual(incident["notification_status"], "SENT")

    def test_resolved_incident_cannot_be_acknowledged(self):
        self.run_events(event(1, 99, 1))
        self.set_status("RESOLVED")
        with self.assertRaises(IncidentConflict):
            self.set_status("ACKNOWLEDGED")
        with self.assertRaises(IncidentConflict):
            self.set_status("RESOLVED", "2026-12-22T11:00:00Z")
        incident, = self.incidents()
        self.assertEqual(incident["resolved_at"], "2026-12-22T10:30:00Z")

    def test_missing_incident_creates_nothing(self):
        for repo in (self.repo, AlertRepository()):
            with self.assertRaises(IncidentNotFound):
                repo.update_incident_status("NOPE", "RESOLVED", "BANK_A")
        self.assertEqual(self.table.items, {})

    def test_other_bank_cannot_update(self):
        self.run_events(event(1, 99, 1))
        incident_id = self.incidents()[0]["incident_id"]
        with self.assertRaises(IncidentNotFound):
            self.repo.update_incident_status(incident_id, "RESOLVED", "BANK_B")
        self.assertEqual(self.incidents()[0]["status"], "OPEN")

    def test_query_reads_every_page(self):
        self.table.page_size = 2
        for number in range(5):
            self.repo.save_incident({
                "incident_id": f"INC_{number}", "tenant_id": "BANK_A",
                "service_name": "BANKING_API", "severity": "WARNING",
                "description": "test", "status": "OPEN"})
        self.assertEqual(len(self.incidents()), 5)
        self.assertEqual(self.table.query_calls, 3)


    def test_two_different_first_breach_events_create_one_incident(self):
        from concurrent.futures import ThreadPoolExecutor
        events = [event(21, 99, 21), event(22, 98, 22)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda item: self.run_events(item), events))
        self.assertEqual(len(self.incidents()), 1)
        self.assertEqual(len(self.notifier.sent), 1)

    def test_deterministic_generation_two_has_one_incident_under_race(self):
        from concurrent.futures import ThreadPoolExecutor
        self.run_events(event(1, 99, 1))
        first = self.incidents()[0]
        self.repo.update_incident_status(first["incident_id"], "RESOLVED", "BANK_A", "2026-12-22T10:20:00Z")
        events = [event(2, 99, 30), event(3, 99, 31)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda item: self.run_events(item), events))
        active = [i for i in self.incidents() if i["status"] in ("OPEN", "ACKNOWLEDGED")]
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["incident_generation"], 2)
        self.assertEqual(len({i["incident_id"] for i in active}), 1)

    def test_same_event_race_creates_one_incident_and_one_initial_alert(self):
        from concurrent.futures import ThreadPoolExecutor
        same = event(7, 99, 7)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: self.run_events(same), range(2)))
        self.assertEqual(len(self.incidents()), 1)
        self.assertEqual(len(self.notifier.sent), 1)

    def test_escalation_invalidates_inflight_warning_claim(self):
        class EscalatingNotifier:
            def __init__(inner):
                inner.sent = []
                inner.triggered = False
            def send(inner, incident):
                inner.sent.append(incident["severity"])
                if incident["severity"] == "WARNING" and not inner.triggered:
                    inner.triggered = True
                    process_banking_events(
                        [event(2, 99, 2)], self.store, self.repo, inner
                    )
                return {"sent": True, "message_id": incident["severity"], "error": None}
        notifier = EscalatingNotifier()
        counts = process_banking_events([event(1, 75, 1)], self.store, self.repo, notifier)
        incident, = self.incidents()
        self.assertEqual(incident["severity"], "CRITICAL")
        self.assertEqual(incident["notification_status"], "SENT")
        self.assertEqual(incident["notification_message_id"], "CRITICAL")
        self.assertEqual(notifier.sent, ["WARNING", "CRITICAL"])
        self.assertEqual(counts["notifications_failed"], 0)

    def test_successful_send_not_downgraded_to_failed_when_finish_raises(self):
        finish_calls = []

        def flaky_finish(*args, **kwargs):
            finish_calls.append(kwargs.get("sent"))
            raise RuntimeError("transient dynamodb outage")

        self.repo.finish_notification = flaky_finish
        counts = process_banking_events([event(1, 99, 1)], self.store, self.repo, self.notifier)
        incident, = self.incidents()
        self.assertEqual(finish_calls, [True])
        self.assertEqual(incident["notification_status"], "SENDING")
        self.assertEqual(counts["notifications_failed"], 0)


if __name__ == "__main__":
    unittest.main()
