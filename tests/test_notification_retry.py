"""Durable notification lease, retry and stale-worker regression tests."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from database.alert_repository import AlertRepository, IncidentConflict
from tests.fake_incident_table import FakeIncidentTable

BASE = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)


def new_repo():
    repo = AlertRepository(table=FakeIncidentTable())
    repo.save_incident({
        "incident_id": "INC_RETRY", "tenant_id": "BANK_A",
        "service_name": "BANKING_API", "severity": "CRITICAL",
        "description": "test breach", "status": "OPEN",
        "notification_status": "PENDING", "notification_retry_version": 1,
        "notification_attempt_count": 0, "notification_cycle": 1,
    }, conditional=True)
    return repo


class NotificationRetryTests(unittest.TestCase):
    def setUp(self):
        self.repo = new_repo()

    def claim(self, now=BASE):
        return self.repo.claim_notification("BANK_A", "INC_RETRY", now, 120)

    def test_two_workers_cannot_own_same_valid_claim(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda _: self.claim(), range(2)))
        self.assertEqual(sum(c is not None for c in claims), 1)

    def test_expired_claim_is_recovered_and_crashed_attempt_counted(self):
        first = self.claim()
        second = self.claim(BASE + timedelta(seconds=121))
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertNotEqual(first["claim_id"], second["claim_id"])
        self.assertEqual(second["attempt"], 2)


    def test_expired_worker_cannot_finish_even_before_replacement_claim(self):
        first = self.claim()
        with self.assertRaises(IncidentConflict):
            self.repo.finish_notification(
                "BANK_A", "INC_RETRY", first["claim_id"], True,
                message_id="late", now=BASE + timedelta(seconds=121),
            )

    def test_crash_after_sns_acceptance_can_cause_duplicate_on_recovery(self):
        accepted = []
        first = self.claim()
        accepted.append("sns-message-1")  # SNS accepted; process crashes before finish.
        second = self.claim(BASE + timedelta(seconds=121))
        accepted.append("sns-message-2")
        self.repo.finish_notification(
            "BANK_A", "INC_RETRY", second["claim_id"], True,
            message_id="sns-message-2", now=BASE + timedelta(seconds=122),
        )
        self.assertEqual(len(accepted), 2)
        self.assertEqual(self.repo.get_incidents_by_tenant("BANK_A")[0]["notification_status"], "SENT")

    def test_stale_worker_cannot_overwrite_new_claim_result(self):
        first = self.claim()
        second = self.claim(BASE + timedelta(seconds=121))
        with self.assertRaises(IncidentConflict):
            self.repo.finish_notification(
                "BANK_A", "INC_RETRY", first["claim_id"], True,
                message_id="stale", now=BASE + timedelta(seconds=122),
            )
        self.repo.finish_notification(
            "BANK_A", "INC_RETRY", second["claim_id"], True,
            message_id="current", now=BASE + timedelta(seconds=123),
        )
        item = self.repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "SENT")
        self.assertEqual(item["notification_message_id"], "current")

    def test_retry_delay_and_five_attempt_limit(self):
        now = BASE
        for attempt, delay in enumerate((60, 300, 900, 3600), start=1):
            claim = self.claim(now)
            self.assertEqual(claim["attempt"], attempt)
            self.repo.finish_notification(
                "BANK_A", "INC_RETRY", claim["claim_id"], False,
                error="temporary", now=now,
            )
            item = self.repo.get_incidents_by_tenant("BANK_A")[0]
            due = datetime.fromisoformat(item["notification_next_retry_at"])
            self.assertEqual((due - now).total_seconds(), delay)
            self.assertIsNone(self.claim(now + timedelta(seconds=delay - 1)))
            now += timedelta(seconds=delay)
        fifth = self.claim(now)
        self.assertEqual(fifth["attempt"], 5)
        item = self.repo.finish_notification(
            "BANK_A", "INC_RETRY", fifth["claim_id"], False,
            error="still failing", now=now,
        )
        self.assertEqual(item["notification_status"], "GAVE_UP")
        self.assertIsNone(self.claim(now + timedelta(days=2)))

    def test_expired_fifth_claim_is_marked_gave_up(self):
        now = BASE
        for _ in range(5):
            claim = self.claim(now)
            now += timedelta(seconds=121)
        self.assertEqual(claim["attempt"], 5)
        self.assertIsNone(self.claim(now))
        item = self.repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "GAVE_UP")
        self.assertNotIn("notification_claim_id", item)
        self.assertNotIn("notification_claim_expires_at", item)

    def test_resolved_incident_remains_eligible(self):
        self.repo.update_incident_status("INC_RETRY", "RESOLVED", "BANK_A")
        claim = self.claim()
        self.assertIsNotNone(claim)
        self.assertEqual(claim["incident"]["status"], "RESOLVED")


    def test_retry_worker_sends_without_new_readings(self):
        from tools.retry_notifications import run_once
        class RecordingNotifier:
            def __init__(self):
                self.sent = []
            def send(self, incident):
                self.sent.append(dict(incident))
                return {"sent": True, "message_id": "retry-message", "error": None}
        notifier = RecordingNotifier()
        result = run_once(self.repo, notifier=notifier)
        self.assertEqual(result["sent"], 1)
        self.assertEqual(len(notifier.sent), 1)
        self.assertEqual(self.repo.get_incidents_by_tenant("BANK_A")[0]["notification_status"], "SENT")

    def test_historical_failed_without_retry_marker_is_not_claimed(self):
        self.repo.update_incident_fields(
            "BANK_A", "INC_RETRY",
            {"notification_status": "FAILED", "notification_attempt_count": 1},
            expected={"notification_status": "PENDING"},
        )
        self.repo.update_incident_fields(
            "BANK_A", "INC_RETRY", {}, remove=("notification_retry_version",),
        )
        self.assertIsNone(self.claim())

    def test_suppressed_notification_is_terminal_not_retried(self):
        claim = self.claim()
        item = self.repo.finish_notification(
            "BANK_A", "INC_RETRY", claim["claim_id"], False,
            error="suppressed", now=BASE,
        )
        self.assertEqual(item["notification_status"], "SUPPRESSED")
        self.assertIsNone(self.claim(BASE + timedelta(days=1)))


    def test_stale_worker_aba_cannot_reclaim_failed_item_or_rewind_attempt_count(self):
        # Attempt 1 fails -> FAILED with next_retry_at = BASE + 60s.
        first = self.claim(BASE)
        self.repo.finish_notification(
            "BANK_A", "INC_RETRY", first["claim_id"], False,
            error="err1", now=BASE,
        )
        due_time = BASE + timedelta(seconds=60)

        # Simulate Worker A reading the due FAILED item (attempt=1), then pausing
        # while Worker B claims attempt 2 and fails it (attempt=2, next_retry=+300s).
        def worker_b_intervenes():
            second = self.repo.claim_notification("BANK_A", "INC_RETRY", due_time, 120)
            self.assertIsNotNone(second)
            self.assertEqual(second["attempt"], 2)
            self.repo.finish_notification(
                "BANK_A", "INC_RETRY", second["claim_id"], False,
                error="err2", now=due_time,
            )

        self.repo.table.before_update = worker_b_intervenes
        stale_claim = self.repo.claim_notification("BANK_A", "INC_RETRY", due_time, 120)
        self.assertIsNone(stale_claim)
        item = self.repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "FAILED")
        self.assertEqual(item["notification_attempt_count"], 2)
        self.assertEqual(
            datetime.fromisoformat(item["notification_next_retry_at"]),
            due_time + timedelta(seconds=300),
        )

    def test_concurrent_expired_fifth_claim_gave_up_does_not_crash(self):
        now = BASE
        for _ in range(5):
            self.claim(now)
            now += timedelta(seconds=121)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.claim(now), range(2)))
        self.assertEqual(results, [None, None])
        item = self.repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "GAVE_UP")
        self.assertNotIn("notification_claim_id", item)
        self.assertNotIn("notification_claim_expires_at", item)

    def test_escalation_during_expired_fifth_claim_does_not_corrupt_new_cycle(self):
        now = BASE
        for _ in range(5):
            self.claim(now)
            now += timedelta(seconds=121)

        def escalate_before_gave_up():
            self.repo.update_incident_fields(
                "BANK_A", "INC_RETRY",
                {
                    "severity": "CRITICAL",
                    "notification_status": "PENDING",
                    "notification_attempt_count": 0,
                    "notification_cycle": 2,
                },
                remove=("notification_claim_id", "notification_claim_expires_at"),
            )

        self.repo.table.before_update = escalate_before_gave_up
        self.assertIsNone(self.claim(now))
        item = self.repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "PENDING")
        self.assertEqual(item["notification_cycle"], 2)
        self.assertEqual(item["notification_attempt_count"], 0)

    def test_remove_only_update_omits_empty_expression_attribute_values(self):
        self.repo.update_incident_fields(
            "BANK_A", "INC_RETRY", {}, remove=("notification_retry_version",),
        )
        self.assertNotIn("ExpressionAttributeValues", self.repo.table.last_update_kwargs)
        self.assertIn("ExpressionAttributeNames", self.repo.table.last_update_kwargs)

    def test_in_memory_concurrent_claims_are_thread_safe(self):
        mem_repo = AlertRepository()
        mem_repo.save_incident({
            "incident_id": "INC_MEM", "tenant_id": "BANK_A",
            "service_name": "BANKING_API", "severity": "CRITICAL",
            "description": "mem test", "status": "OPEN",
            "notification_status": "PENDING", "notification_retry_version": 1,
            "notification_attempt_count": 0, "notification_cycle": 1,
        }, conditional=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = list(pool.map(
                lambda _: mem_repo.claim_notification("BANK_A", "INC_MEM", BASE, 120),
                range(4),
            ))
        self.assertEqual(sum(c is not None for c in claims), 1)

    def test_retry_worker_clamps_injected_sns_notifier_to_one_attempt(self):
        from notifications.sns_alerts import SnsNotifier
        from tools.retry_notifications import run_once

        class FailingClient:
            def __init__(self):
                self.calls = 0
            def publish(self, **kwargs):
                self.calls += 1
                raise RuntimeError("boom")

        client = FailingClient()
        notifier = SnsNotifier(
            topic_arns={"BANK_A": "arn:aws:sns:ap-south-1:123456789012:BANK_A-test"},
            client=client,
            max_attempts=3,
        )
        counts = run_once(self.repo, notifier=notifier, now=BASE)
        self.assertEqual(client.calls, 1)
        self.assertEqual(notifier.max_attempts, 1)
        self.assertEqual(counts["failed"], 1)

    def test_retry_worker_avoids_extra_queries_for_non_due_failed_items(self):
        from tools.retry_notifications import run_once

        claim = self.claim(BASE)
        self.repo.finish_notification(
            "BANK_A", "INC_RETRY", claim["claim_id"], False,
            error="temporary", now=BASE,
        )
        self.repo.table.query_calls = 0
        counts = run_once(self.repo, now=BASE + timedelta(seconds=10))
        self.assertEqual(counts, {"claimed": 0, "sent": 0, "failed": 0, "gave_up": 0})
        # One query per tenant (3 tenants total), zero extra queries for the non-due item.
        self.assertEqual(self.repo.table.query_calls, 3)

    def test_retry_worker_counts_gave_up_on_fifth_failure(self):
        from tools.retry_notifications import run_once

        now = BASE
        for delay in (60, 300, 900, 3600):
            claim = self.claim(now)
            self.repo.finish_notification(
                "BANK_A", "INC_RETRY", claim["claim_id"], False,
                error="err", now=now,
            )
            now += timedelta(seconds=delay)

        class AlwaysFailNotifier:
            def send(self, incident):
                return {"sent": False, "message_id": None, "error": "still failing"}

        counts = run_once(self.repo, notifier=AlwaysFailNotifier(), now=now)
        self.assertEqual(counts["claimed"], 1)
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(counts["gave_up"], 1)
        item = self.repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "GAVE_UP")

    def test_retry_worker_does_not_downgrade_sent_notification_when_finish_fails(self):
        from tools.retry_notifications import run_once

        finish_calls = []

        def flaky_finish(*args, **kwargs):
            finish_calls.append(kwargs.get("sent"))
            raise RuntimeError("db unavailable")

        class OkNotifier:
            def send(self, incident):
                return {"sent": True, "message_id": "msg-ok", "error": None}

        self.repo.finish_notification = flaky_finish
        counts = run_once(self.repo, notifier=OkNotifier(), now=BASE)
        self.assertEqual(finish_calls, [True])
        self.assertEqual(counts["failed"], 0)
        item = self.repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "SENDING")

    def test_retry_worker_lazy_initializes_sns_notifier_without_type_error(self):
        from unittest.mock import patch
        from notifications.sns_client import SnsClient
        from tools.retry_notifications import run_once

        fake_config = {
            "sns_topic_arns": {
                "BANK_A": "arn:aws:sns:ap-south-1:123456789012:BANK_A-test",
                "BANK_B": None,
                "BANK_C": None,
            }
        }
        with patch("tools.retry_notifications.load_aws_config", return_value=fake_config),                 patch.object(SnsClient, "publish", return_value={"sent": True, "message_id": "m1", "error": None}):
            counts = run_once(self.repo, notifier=None, now=BASE)
        self.assertEqual(counts["sent"], 1)
        self.assertEqual(counts["failed"], 0)

    def test_retry_worker_loop_survives_transient_cycle_error(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import sys
        from tools import retry_notifications

        attempts = {"count": 0}

        def flaky_run_once(repo):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("transient network error")
            return {"claimed": 0, "sent": 0, "failed": 0, "gave_up": 0}

        sleeps = []

        def fake_sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) >= 2:
                raise KeyboardInterrupt()

        class FakeResource:
            def Table(self, name):
                return object()

        fake_boto3 = SimpleNamespace(resource=lambda *a, **kw: FakeResource())
        fake_cfg = {"region": "ap-south-1", "alerts_table": "BankingIncidents-test"}
        with patch.dict(sys.modules, {"boto3": fake_boto3}),                 patch.object(retry_notifications, "load_aws_config", return_value=fake_cfg),                 patch.object(retry_notifications, "run_once", side_effect=flaky_run_once),                 patch.object(retry_notifications.time, "sleep", side_effect=fake_sleep):
            retry_notifications.main(["--loop"])
        self.assertEqual(attempts["count"], 2)
        self.assertEqual(sleeps, [60, 60])


    def test_retry_worker_uses_fresh_timestamps_across_long_batch_over_120s(self):
        from tools.retry_notifications import run_once

        self.repo.save_incident({
            "incident_id": "INC_RETRY_2", "tenant_id": "BANK_A",
            "service_name": "BANKING_API", "severity": "CRITICAL",
            "description": "second breach", "status": "OPEN",
            "notification_status": "PENDING", "notification_retry_version": 1,
            "notification_attempt_count": 0, "notification_cycle": 1,
        }, conditional=True)

        current = {"t": BASE}

        class SlowBatchNotifier:
            def __init__(self):
                self.sent_ids = []

            def send(self, incident):
                self.sent_ids.append(incident["incident_id"])
                # First notification takes 125s? No — simulate 65s for first item,
                # so second item starts >120s after batch start if two prior items take 65s each.
                current["t"] += timedelta(seconds=125 if len(self.sent_ids) == 1 else 2)
                return {"sent": True, "message_id": f"msg-{incident['incident_id']}", "error": None}

        # Add a third incident so item 2 starts at BASE+125s (>120s after batch start)
        notifier = SlowBatchNotifier()
        # Item 1 stalls past its own 120s lease (BASE -> BASE+125s): its finish MUST fail
        # with IncidentConflict (preserving expiry safety), while Item 2 claimed fresh at
        # BASE+125s and finished at BASE+127s MUST succeed as SENT!
        counts = run_once(self.repo, notifier=notifier, clock=lambda: current["t"])
        self.assertEqual(counts["claimed"], 2)
        self.assertEqual(counts["sent"], 1)
        by_id = {i["incident_id"]: i for i in self.repo.get_incidents_by_tenant("BANK_A")}
        first_id, second_id = notifier.sent_ids[0], notifier.sent_ids[1]
        self.assertEqual(by_id[first_id]["notification_status"], "SENDING")
        self.assertEqual(by_id[second_id]["notification_status"], "SENT")

    def test_retry_worker_long_batch_succeeds_for_all_items_with_fresh_per_item_leases(self):
        from tools.retry_notifications import run_once

        for idx in (2, 3):
            self.repo.save_incident({
                "incident_id": f"INC_RETRY_{idx}", "tenant_id": "BANK_A",
                "service_name": "BANKING_API", "severity": "CRITICAL",
                "description": f"breach {idx}", "status": "OPEN",
                "notification_status": "PENDING", "notification_retry_version": 1,
                "notification_attempt_count": 0, "notification_cycle": 1,
            }, conditional=True)

        current = {"t": BASE}

        class ModeratelySlowNotifier:
            def send(self, incident):
                # Each send takes 50s (<120s lease), so 3 items take 150s total (>120s batch).
                current["t"] += timedelta(seconds=50)
                return {"sent": True, "message_id": f"msg-{incident['incident_id']}", "error": None}

        counts = run_once(self.repo, notifier=ModeratelySlowNotifier(), clock=lambda: current["t"])
        self.assertEqual(counts, {"claimed": 3, "sent": 3, "failed": 0, "gave_up": 0})
        for item in self.repo.get_incidents_by_tenant("BANK_A"):
            self.assertEqual(item["notification_status"], "SENT")

    def test_retry_worker_failure_backoff_uses_fresh_finish_timestamp(self):
        from tools.retry_notifications import run_once

        current = {"t": BASE}

        class SlowFailingNotifier:
            def send(self, incident):
                current["t"] += timedelta(seconds=45)
                return {"sent": False, "message_id": None, "error": "sns timeout"}

        counts = run_once(self.repo, notifier=SlowFailingNotifier(), clock=lambda: current["t"])
        self.assertEqual(counts, {"claimed": 1, "sent": 0, "failed": 1, "gave_up": 0})
        item = self.repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "FAILED")
        # 60s retry delay measured from finish_now (BASE + 45s), not BASE
        self.assertEqual(
            datetime.fromisoformat(item["notification_next_retry_at"]),
            BASE + timedelta(seconds=105),
        )

if __name__ == "__main__":
    unittest.main()
