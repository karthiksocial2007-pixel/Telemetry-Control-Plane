import time

from notifications.sns_client import SnsClient

SUPPRESSION_SECONDS = 300
MAX_SUBJECT_LENGTH = 99


def _format_subject(alert):
    """Build an ASCII subject strictly under 100 characters."""
    tenant_id = alert.get("tenant_id", "UNKNOWN")
    severity = alert.get("severity", "WARNING")
    target = alert.get("service_name") or alert.get("resource_id") or "service"
    metric = alert.get("metric_name")
    if metric and "incident_id" not in alert:
        raw_subject = f"[{severity}] {tenant_id} {target} {metric}"
    else:
        raw_subject = f"[{severity}] {tenant_id} {target}"
    ascii_subject = raw_subject.encode("ascii", errors="replace").decode("ascii")
    return ascii_subject[:MAX_SUBJECT_LENGTH]


def _format_incident_message(incident):
    """Format a Phase B banking incident notification."""
    incident_id = incident.get("incident_id", "N/A")
    tenant_id = incident.get("tenant_id", "UNKNOWN")
    service_name = incident.get("service_name", "Unknown Service")
    severity = incident.get("severity", "WARNING")
    status = incident.get("status", "OPEN")
    description = incident.get("description", "Abnormal banking service condition detected.")
    detected_at = incident.get("detected_at") or incident.get("timestamp") or "N/A"
    observed = incident.get("observed_value")
    if observed is None:
        observed = incident.get("metric_value")
    threshold = incident.get("threshold")
    correlated = incident.get("correlated_services") or []

    lines = [
        "Banking Monitoring Alert",
        severity,
        "",
        f"Institution: {tenant_id}",
        f"Service: {service_name}",
        f"Issue: {description}",
    ]
    if observed is not None:
        lines.append(f"Observed value: {observed}")
    if threshold is not None:
        lines.append(f"Threshold: {threshold}")
    if correlated:
        lines.append(f"Correlated services: {', '.join(correlated)}")
    lines.extend(
        [
            f"Incident ID: {incident_id}",
            f"Status: {status}",
            f"Detected at: {detected_at}",
        ]
    )
    if status == "RESOLVED":
        lines.append("This incident occurred and was subsequently resolved.")
        if incident.get("resolved_at"):
            lines.append(f"Resolved at: {incident['resolved_at']}")
    return "\n".join(lines)


def _format_legacy_message(alert):
    """Format a Phase A alert dictionary."""
    recurring_text = "yes" if alert.get("recurring") else "no"
    correlated = alert.get("correlated_metrics") or []
    correlated_text = ", ".join(correlated) if correlated else "none"

    if alert.get("severity") == "CRITICAL":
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


def _format_message(payload):
    if "incident_id" in payload or "service_name" in payload:
        return _format_incident_message(payload)
    return _format_legacy_message(payload)


class _BaseNotifier:
    """Shared duplicate-suppression logic for alert notifiers."""

    def __init__(self, suppression_seconds=SUPPRESSION_SECONDS):
        self.suppression_seconds = suppression_seconds
        self._last_sent = {}

    def _suppression_key(self, alert):
        tenant_id = alert.get("tenant_id")
        severity = alert.get("severity")
        if "incident_id" in alert:
            return (
                tenant_id,
                alert.get("service_name"),
                alert.get("incident_id"),
                severity,
            )
        return (
            tenant_id,
            alert.get("resource_id"),
            alert.get("metric_name"),
            severity,
        )

    def _is_suppressed(self, alert, now=None):
        current = time.monotonic() if now is None else now
        last = self._last_sent.get(self._suppression_key(alert))
        return last is not None and (current - last) < self.suppression_seconds

    def _record_sent(self, alert, now=None):
        current = time.monotonic() if now is None else now
        self._last_sent[self._suppression_key(alert)] = current


class SnsNotifier(_BaseNotifier):
    """Publishes alerts and banking incidents to tenant-specific SNS topics."""

    def __init__(self, topic_arns, client=None, max_attempts=3):
        super().__init__()
        self.topic_arns = dict(topic_arns) if topic_arns else {}
        self.client = client
        self.max_attempts = max(1, int(max_attempts))
        self._sns = SnsClient(
            topic_arns=self.topic_arns,
            client=self.client,
            max_attempts=self.max_attempts,
        )

    def send(self, alert):
        tenant_id = alert.get("tenant_id")
        if not self._sns.get_topic_arn(tenant_id):
            return {
                "sent": False,
                "message_id": None,
                "error": f"Missing SNS topic ARN for tenant: {tenant_id}",
            }

        # Phase B incidents use durable repository claims for deduplication;
        # in-memory suppression would incorrectly block scheduled retries.
        is_incident = "incident_id" in alert
        if not is_incident and self._is_suppressed(alert):
            return {"sent": False, "message_id": None, "error": "suppressed"}

        subject = _format_subject(alert)
        message = _format_message(alert)
        result = self._sns.publish(tenant_id, subject, message)
        if result["sent"] and not is_incident:
            self._record_sent(alert)
        return result


class ConsoleNotifier(_BaseNotifier):
    """Prints formatted alert/incident notifications with duplicate suppression."""

    def send(self, alert):
        if self._is_suppressed(alert):
            return {"sent": False, "message_id": None, "error": "suppressed"}

        print(_format_subject(alert))
        print(_format_message(alert))
        self._record_sent(alert)
        return {"sent": True, "message_id": "console", "error": None}
