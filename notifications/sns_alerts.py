import time

SUPPRESSION_SECONDS = 300
MAX_SUBJECT_LENGTH = 99


def _format_subject(alert):
    """Build an ASCII subject strictly under 100 characters."""
    raw_subject = (
        f"[{alert['severity']}] {alert['tenant_id']} "
        f"{alert['resource_id']} {alert['metric_name']}"
    )
    ascii_subject = raw_subject.encode("ascii", errors="replace").decode("ascii")
    return ascii_subject[:MAX_SUBJECT_LENGTH]


def _format_message(alert):
    """Build the standardized alert notification message body."""
    recurring_text = "yes" if alert["recurring"] else "no"
    correlated = alert.get("correlated_metrics") or []
    correlated_text = ", ".join(correlated) if correlated else "none"

    if alert["severity"] == "CRITICAL":
        action = "Check the resource and its running processes."
    else:
        action = "Monitor the resource closely and investigate if the trend continues."

    return "\n".join(
        [
            f"Tenant: {alert['tenant_id']}",
            f"Resource: {alert['resource_id']}",
            f"Metric: {alert['metric_name']}",
            f"Value: {alert['metric_value']}",
            f"Threshold: {alert['threshold']}",
            f"Severity: {alert['severity']}",
            f"Recurring: {recurring_text}",
            f"Correlated: {correlated_text}",
            f"Time: {alert['timestamp']}",
            f"Action: {action}",
        ]
    )


class _BaseNotifier:
    """Shared suppression logic for alert notifiers."""

    def __init__(self):
        # Key: (tenant_id, resource_id, metric_name, severity) -> last successful send epoch seconds
        self._last_sent = {}

    def _suppression_key(self, alert):
        return (
            alert["tenant_id"],
            alert["resource_id"],
            alert["metric_name"],
            alert["severity"],
        )

    def _is_suppressed(self, alert, now=None):
        current = time.monotonic() if now is None else now
        key = self._suppression_key(alert)
        last = self._last_sent.get(key)
        if last is not None and (current - last) < SUPPRESSION_SECONDS:
            return True
        return False

    def _record_sent(self, alert, now=None):
        current = time.monotonic() if now is None else now
        self._last_sent[self._suppression_key(alert)] = current


class SnsNotifier(_BaseNotifier):
    """Publishes alerts to tenant-specific AWS SNS topics with retries and suppression."""

    def __init__(self, topic_arns, client=None, max_attempts=3):
        super().__init__()
        self.topic_arns = dict(topic_arns) if topic_arns else {}
        self.client = client
        self.max_attempts = max(1, int(max_attempts))

    def send(self, alert):
        """Send an alert to its tenant's SNS topic.

        Returns {"sent": bool, "message_id": str|None, "error": str|None} and never raises.
        """
        tenant_id = alert.get("tenant_id")
        topic_arn = self.topic_arns.get(tenant_id)
        if not topic_arn:
            return {
                "sent": False,
                "message_id": None,
                "error": f"Missing SNS topic ARN for tenant: {tenant_id}",
            }

        if self._is_suppressed(alert):
            return {"sent": False, "message_id": None, "error": "suppressed"}

        if self.client is None:
            return {
                "sent": False,
                "message_id": None,
                "error": "SNS client is not configured",
            }

        subject = _format_subject(alert)
        message = _format_message(alert)
        last_error = None

        for attempt in range(self.max_attempts):
            try:
                response = self.client.publish(
                    TopicArn=topic_arn,
                    Subject=subject,
                    Message=message,
                )
                message_id = response.get("MessageId") if isinstance(response, dict) else None
                self._record_sent(alert)
                return {
                    "sent": True,
                    "message_id": message_id or "unknown",
                    "error": None,
                }
            except Exception as exc:
                last_error = str(exc)
                if attempt < self.max_attempts - 1:
                    time.sleep(0.1 * (2 ** attempt))

        return {"sent": False, "message_id": None, "error": last_error or "publish failed"}


class ConsoleNotifier(_BaseNotifier):
    """Prints formatted alert notifications to the console with duplicate suppression."""

    def send(self, alert):
        if self._is_suppressed(alert):
            return {"sent": False, "message_id": None, "error": "suppressed"}

        subject = _format_subject(alert)
        message = _format_message(alert)
        print(subject)
        print(message)
        self._record_sent(alert)
        return {"sent": True, "message_id": "console", "error": None}
