from datetime import datetime, timedelta, timezone
import uuid

from config.schema import DEFAULT_THRESHOLDS, TIMESTAMP_FORMAT, classify

CORRELATION_WINDOW_SECONDS = 300  # 5 minutes


def _parse_timestamp(timestamp_str):
    """Parse a UTC timestamp matching TIMESTAMP_FORMAT into an aware datetime."""
    dt = datetime.strptime(timestamp_str, TIMESTAMP_FORMAT)
    return dt.replace(tzinfo=timezone.utc)


class MonitoringEngine:
    """Evaluates telemetry events for threshold breaches, recurrence, and correlation."""

    def __init__(self, policy_lookup=None):
        self.policy_lookup = policy_lookup
        self._seen_event_ids = set()
        # Key: (tenant_id, resource_id, metric_name) -> consecutive breach count
        self._breach_counts = {}
        # Key: (tenant_id, resource_id) -> {metric_name: {"severity": str, "timestamp": datetime}}
        self._latest_readings = {}

    def _get_thresholds(self, tenant_id, metric_name):
        """Return threshold dict from policy_lookup, falling back to DEFAULT_THRESHOLDS."""
        if self.policy_lookup is not None:
            try:
                policy = self.policy_lookup(tenant_id, metric_name)
                if (
                    isinstance(policy, dict)
                    and "warning" in policy
                    and "critical" in policy
                    and policy["warning"] is not None
                    and policy["critical"] is not None
                ):
                    return {"warning": policy["warning"], "critical": policy["critical"]}
            except Exception:
                pass
        return DEFAULT_THRESHOLDS[metric_name]

    def _find_correlated_metrics(self, tenant_id, resource_id, metric_name, event_dt):
        """Find other metrics on the same tenant/resource breaching within 5 minutes."""
        resource_key = (tenant_id, resource_id)
        readings = self._latest_readings.get(resource_key, {})
        window = timedelta(seconds=CORRELATION_WINDOW_SECONDS)
        correlated = []

        for other_metric, info in readings.items():
            if other_metric == metric_name:
                continue
            if info["severity"] in ("WARNING", "CRITICAL"):
                if abs(event_dt - info["timestamp"]) <= window:
                    correlated.append(other_metric)

        return sorted(correlated)

    def evaluate(self, event):
        """Evaluate one standard telemetry event.

        Returns an alert dict on WARNING/CRITICAL, or None if NORMAL or duplicate event_id.
        """
        event_id = event["event_id"]
        if event_id in self._seen_event_ids:
            return None

        tenant_id = event["tenant_id"]
        resource_id = event["resource_id"]
        metric_name = event["metric_name"]
        metric_value = event["metric_value"]
        timestamp_str = event["timestamp"]
        event_dt = _parse_timestamp(timestamp_str)

        thresholds = self._get_thresholds(tenant_id, metric_name)
        warning_threshold = thresholds["warning"]
        critical_threshold = thresholds["critical"]
        severity = classify(metric_value, warning_threshold, critical_threshold)

        # Record event_id after required fields and timestamp are validated
        self._seen_event_ids.add(event_id)

        metric_key = (tenant_id, resource_id, metric_name)
        resource_key = (tenant_id, resource_id)

        if resource_key not in self._latest_readings:
            self._latest_readings[resource_key] = {}

        if severity == "NORMAL":
            self._breach_counts[metric_key] = 0
            self._latest_readings[resource_key][metric_name] = {
                "severity": "NORMAL",
                "timestamp": event_dt,
            }
            return None

        # Update consecutive breach count and determine recurrence (3rd+ consecutive breach)
        count = self._breach_counts.get(metric_key, 0) + 1
        self._breach_counts[metric_key] = count
        recurring = count >= 3

        correlated_metrics = self._find_correlated_metrics(
            tenant_id, resource_id, metric_name, event_dt
        )

        self._latest_readings[resource_key][metric_name] = {
            "severity": severity,
            "timestamp": event_dt,
        }

        breached_threshold = critical_threshold if severity == "CRITICAL" else warning_threshold

        return {
            "alert_id": str(uuid.uuid4()),
            "event_id": event_id,
            "tenant_id": tenant_id,
            "resource_id": resource_id,
            "metric_name": metric_name,
            "metric_value": metric_value,
            "threshold": breached_threshold,
            "severity": severity,
            "recurring": recurring,
            "correlated_metrics": correlated_metrics,
            "timestamp": timestamp_str,
        }
