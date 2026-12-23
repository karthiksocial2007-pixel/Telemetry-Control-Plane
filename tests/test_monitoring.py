import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from notifications.sns_alerts import ConsoleNotifier, SnsNotifier
from processing.threshold_engine import MonitoringEngine


def make_event(
    event_id,
    tenant_id="COMPANY_A",
    resource_id="EC2_001",
    metric_name="CPU",
    metric_value=50,
    unit="percentage",
    timestamp="2026-12-21T10:30:00.000000Z",
):
    return {
        "event_id": event_id,
        "tenant_id": tenant_id,
        "resource_id": resource_id,
        "metric_name": metric_name,
        "metric_value": metric_value,
        "unit": unit,
        "timestamp": timestamp,
    }


def make_alert(
    event_id="EVT_001",
    tenant_id="COMPANY_A",
    resource_id="EC2_001",
    metric_name="CPU",
    metric_value=95,
    threshold=90,
    severity="CRITICAL",
    recurring=False,
    correlated_metrics=None,
    timestamp="2026-12-21T10:30:00.000000Z",
):
    return {
        "alert_id": "00000000-0000-4000-8000-000000000001",
        "event_id": event_id,
        "tenant_id": tenant_id,
        "resource_id": resource_id,
        "metric_name": metric_name,
        "metric_value": metric_value,
        "threshold": threshold,
        "severity": severity,
        "recurring": recurring,
        "correlated_metrics": correlated_metrics if correlated_metrics is not None else [],
        "timestamp": timestamp,
    }


class FakeSnsClient:
    def __init__(self, fail_times=0, always_fail=False):
        self.fail_times = fail_times
        self.always_fail = always_fail
        self.calls = []

    def publish(self, TopicArn, Subject, Message):
        self.calls.append(
            {"TopicArn": TopicArn, "Subject": Subject, "Message": Message}
        )
        if self.always_fail or len(self.calls) <= self.fail_times:
            raise RuntimeError("SNS publish failed")
        return {"MessageId": f"msg-{len(self.calls)}"}


class TestMonitoringEngine(unittest.TestCase):
    def test_boundary_values_cpu(self):
        engine = MonitoringEngine()
        # Acceptance test 1: CPU 70 NORMAL, 71 WARNING, 90 WARNING, 91 CRITICAL
        self.assertIsNone(engine.evaluate(make_event("E1", metric_value=70)))

        alert_71 = engine.evaluate(make_event("E2", metric_value=71))
        self.assertIsNotNone(alert_71)
        self.assertEqual(alert_71["severity"], "WARNING")
        self.assertEqual(alert_71["threshold"], 70)

        alert_90 = engine.evaluate(make_event("E3", metric_value=90))
        self.assertIsNotNone(alert_90)
        self.assertEqual(alert_90["severity"], "WARNING")
        self.assertEqual(alert_90["threshold"], 70)

        alert_91 = engine.evaluate(make_event("E4", metric_value=91))
        self.assertIsNotNone(alert_91)
        self.assertEqual(alert_91["severity"], "CRITICAL")
        self.assertEqual(alert_91["threshold"], 90)

    def test_recurring_and_reset_on_normal(self):
        engine = MonitoringEngine()
        # Acceptance test 2: 3rd consecutive breach is recurring; NORMAL resets it
        a1 = engine.evaluate(make_event("E1", metric_value=80))
        a2 = engine.evaluate(make_event("E2", metric_value=85))
        a3 = engine.evaluate(make_event("E3", metric_value=95))

        self.assertFalse(a1["recurring"])
        self.assertFalse(a2["recurring"])
        self.assertTrue(a3["recurring"])

        self.assertIsNone(engine.evaluate(make_event("E4", metric_value=50)))

        a4 = engine.evaluate(make_event("E5", metric_value=80))
        self.assertFalse(a4["recurring"])

    def test_correlation_same_tenant_resource_not_other_tenant(self):
        engine = MonitoringEngine()
        # Acceptance test 3: CPU & RESPONSE_TIME on same resource correlate; other tenant does not
        engine.evaluate(
            make_event(
                "E1",
                tenant_id="COMPANY_A",
                resource_id="EC2_001",
                metric_name="CPU",
                metric_value=95,
                timestamp="2026-12-21T10:30:00.000000Z",
            )
        )
        engine.evaluate(
            make_event(
                "E2",
                tenant_id="COMPANY_B",
                resource_id="EC2_003",
                metric_name="MEMORY",
                metric_value=95,
                timestamp="2026-12-21T10:31:00.000000Z",
            )
        )
        alert_resp = engine.evaluate(
            make_event(
                "E3",
                tenant_id="COMPANY_A",
                resource_id="EC2_001",
                metric_name="RESPONSE_TIME",
                metric_value=2500,
                unit="milliseconds",
                timestamp="2026-12-21T10:32:00.000000Z",
            )
        )
        self.assertEqual(alert_resp["correlated_metrics"], ["CPU"])

    def test_duplicate_event_id_ignored_and_state_unchanged(self):
        engine = MonitoringEngine()
        a1 = engine.evaluate(make_event("DUP_1", metric_value=80))
        self.assertIsNotNone(a1)
        self.assertIsNone(engine.evaluate(make_event("DUP_1", metric_value=80)))

        a2 = engine.evaluate(make_event("E2", metric_value=80))
        self.assertFalse(a2["recurring"])

    def test_policy_lookup_and_fallback_on_exception(self):
        def custom_lookup(tenant_id, metric_name):
            return {"warning": 40, "critical": 60}

        engine = MonitoringEngine(policy_lookup=custom_lookup)
        alert = engine.evaluate(make_event("E1", metric_value=50))
        self.assertIsNotNone(alert)
        self.assertEqual(alert["severity"], "WARNING")
        self.assertEqual(alert["threshold"], 40)

        def broken_lookup(tenant_id, metric_name):
            raise RuntimeError("DB down")

        fallback_engine = MonitoringEngine(policy_lookup=broken_lookup)
        self.assertIsNone(fallback_engine.evaluate(make_event("E2", metric_value=50)))


class TestNotifiers(unittest.TestCase):
    @patch("notifications.sns_alerts.time.sleep", return_value=None)
    def test_retry_then_report_and_suppress_duplicates(self, _mock_sleep):
        # Acceptance test 4: failed publish retried then reported; duplicates suppressed
        topics = {"COMPANY_A": "arn:aws:sns:ap-south-1:123456789012:company-a"}
        client = FakeSnsClient(fail_times=2)
        notifier = SnsNotifier(topic_arns=topics, client=client, max_attempts=3)

        alert = make_alert()
        res1 = notifier.send(alert)
        self.assertTrue(res1["sent"])
        self.assertEqual(res1["message_id"], "msg-3")
        self.assertIsNone(res1["error"])
        self.assertEqual(len(client.calls), 3)

        # Duplicate within 300s is suppressed
        res2 = notifier.send(alert)
        self.assertEqual(
            res2, {"sent": False, "message_id": None, "error": "suppressed"}
        )

    @patch("notifications.sns_alerts.time.sleep", return_value=None)
    def test_exhausted_retries_return_error_without_raising(self, _mock_sleep):
        topics = {"COMPANY_A": "arn:aws:sns:ap-south-1:123456789012:company-a"}
        client = FakeSnsClient(always_fail=True)
        notifier = SnsNotifier(topic_arns=topics, client=client, max_attempts=3)

        res = notifier.send(make_alert())
        self.assertFalse(res["sent"])
        self.assertIsNone(res["message_id"])
        self.assertIn("SNS publish failed", res["error"])
        self.assertEqual(len(client.calls), 3)

    def test_missing_topic_returns_error_no_fallback(self):
        topics = {"COMPANY_A": "arn:aws:sns:ap-south-1:123456789012:company-a"}
        client = FakeSnsClient()
        notifier = SnsNotifier(topic_arns=topics, client=client)

        res = notifier.send(make_alert(tenant_id="COMPANY_B"))
        self.assertFalse(res["sent"])
        self.assertIsNone(res["message_id"])
        self.assertIsNotNone(res["error"])
        self.assertEqual(len(client.calls), 0)

    def test_console_notifier_and_suppression(self):
        notifier = ConsoleNotifier()
        buf = io.StringIO()
        with redirect_stdout(buf):
            res1 = notifier.send(make_alert())
            res2 = notifier.send(make_alert())

        output = buf.getvalue()
        self.assertIn("[CRITICAL] COMPANY_A EC2_001 CPU", output)
        self.assertIn("Tenant: COMPANY_A", output)
        self.assertIn("Correlated: none", output)
        self.assertEqual(res1, {"sent": True, "message_id": "console", "error": None})
        self.assertEqual(
            res2, {"sent": False, "message_id": None, "error": "suppressed"}
        )


class Phase1cSnsAttemptTests(unittest.TestCase):
    def test_one_application_attempt_makes_one_publish_call_when_configured_for_one(self):
        class FailingClient:
            def __init__(self):
                self.calls = 0
            def publish(self, **kwargs):
                self.calls += 1
                raise RuntimeError("temporary")
        client = FailingClient()
        notifier = SnsNotifier(
            topic_arns={"BANK_A": "arn:test"}, client=client, max_attempts=1
        )
        result = notifier.send({
            "incident_id": "INC_TEST", "tenant_id": "BANK_A",
            "service_name": "BANKING_API", "severity": "CRITICAL",
            "status": "OPEN", "description": "test",
        })
        self.assertFalse(result["sent"])
        self.assertEqual(client.calls, 1)


    def test_phase_b_refuses_injected_botocore_client_with_default_retry_config(self):
        from types import SimpleNamespace
        class Client:
            def __init__(self):
                self.calls = 0
                self.meta = SimpleNamespace(config=SimpleNamespace(retries={}))
            def publish(self, **kwargs):
                self.calls += 1
                return {"MessageId": "unexpected"}
        client = Client()
        result = SnsNotifier(
            topic_arns={"BANK_A": "arn:test"}, client=client, max_attempts=1
        ).send({
            "incident_id": "INC_TEST", "tenant_id": "BANK_A",
            "service_name": "BANKING_API", "severity": "CRITICAL",
            "status": "OPEN", "description": "test",
        })
        self.assertFalse(result["sent"])
        self.assertEqual(client.calls, 0)

    def test_botocore_retry_budget_matches_sns_client_attempt_budget(self):
        from unittest.mock import patch
        from notifications.sns_client import SnsClient
        with patch("boto3.client") as client_factory:
            SnsClient(topic_arns={}, max_attempts=1)._get_client()
        config = client_factory.call_args.kwargs["config"]
        self.assertEqual(config.retries["total_max_attempts"], 1)


    def test_legacy_sns_client_keeps_boto3_default_retry_configuration(self):
        from unittest.mock import patch
        from notifications.sns_client import SnsClient
        with patch("boto3.client") as client_factory:
            SnsClient(topic_arns={}, max_attempts=3)._get_client()
        self.assertNotIn("config", client_factory.call_args.kwargs)

    def test_phase_b_refuses_injected_botocore_client_with_internal_retries(self):
        from types import SimpleNamespace
        class Client:
            def __init__(self):
                self.calls = 0
                self.meta = SimpleNamespace(config=SimpleNamespace(
                    retries={"total_max_attempts": 3}
                ))
            def publish(self, **kwargs):
                self.calls += 1
                return {"MessageId": "unexpected"}
        client = Client()
        result = SnsNotifier(
            topic_arns={"BANK_A": "arn:test"}, client=client, max_attempts=1
        ).send({
            "incident_id": "INC_TEST", "tenant_id": "BANK_A",
            "service_name": "BANKING_API", "severity": "CRITICAL",
            "status": "OPEN", "description": "test",
        })
        self.assertFalse(result["sent"])
        self.assertIn("total_max_attempts=1", result["error"])
        self.assertEqual(client.calls, 0)


if __name__ == "__main__":
    unittest.main()
