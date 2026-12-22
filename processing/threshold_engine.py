from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import uuid

from config.schema import DEFAULT_THRESHOLDS, TIMESTAMP_FORMAT, classify

CORRELATION_WINDOW_SECONDS = 300  # 5 minutes
DEFAULT_THRESHOLDS_PATH = Path("config/banking_thresholds.json")


def _parse_timestamp(timestamp_str):
    """Parse UTC timestamps supporting both fractional seconds and simple 'Z' format."""
    for fmt in (TIMESTAMP_FORMAT, "%Y-%m-%dT%H:%M:%SZ"):
        try:
            dt = datetime.strptime(timestamp_str, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.fromisoformat(timestamp_str.replace("Z", "+00:00")).astimezone(timezone.utc)


def _classify_directional(value, warning, critical, direction="high"):
    """Classify a metric value supporting both high-is-bad and low-is-bad (availability)."""
    if direction == "low":
        if value < critical:
            return "CRITICAL"
        if value < warning:
            return "WARNING"
        return "NORMAL"
    return classify(value, warning, critical)


class ThresholdEngine:
    """Phase B threshold evaluator supporting banking_thresholds.json and per-service overrides."""

    def __init__(self, config_path=DEFAULT_THRESHOLDS_PATH, thresholds_config=None):
        if thresholds_config is not None:
            self.config = thresholds_config
        elif Path(config_path).exists():
            with open(config_path, "r", encoding="utf-8") as f:
                self.config = json.load(f)
        else:
            self.config = {"default": {}, "service_overrides": {}}

        self._seen_event_ids = set()
        # Tracks active breaches to avoid repeating alerts for the same ongoing condition
        # Key: (tenant_id, service_name, metric_name) -> {"severity": str, "count": int}
        self._active_state = {}

    def get_rule(self, service_name, metric_name):
        overrides = self.config.get("service_overrides", {}).get(service_name, {})
        if metric_name in overrides:
            return overrides[metric_name]
        return self.config.get("default", {}).get(metric_name)

    def evaluate_event(self, event):
        """Evaluate a normalized Phase B banking event (wide format).

        Returns a list of breach finding dicts (empty list if normal, duplicate, or invalid).
        """
        event_id = event.get("event_id")
        if event_id and event_id in self._seen_event_ids:
            return []

        tenant_id = event.get("tenant_id")
        service_name = event.get("service_name")
        timestamp_str = event.get("timestamp")
        if not tenant_id or not service_name or not timestamp_str:
            return []

        allowed_tenants = self.config.get("tenants")
        if allowed_tenants and tenant_id not in allowed_tenants:
            return []

        if event_id:
            self._seen_event_ids.add(event_id)

        findings = []
        default_metrics = self.config.get("default", {}).keys()

        for metric_name in default_metrics:
            if metric_name not in event or event[metric_name] is None:
                continue

            value = event[metric_name]
            if not isinstance(value, (int, float)):
                continue

            rule = self.get_rule(service_name, metric_name)
            if not rule:
                continue

            warning = rule["warning"]
            critical = rule["critical"]
            direction = rule.get("direction", "high")
            severity = _classify_directional(value, warning, critical, direction)

            state_key = (tenant_id, service_name, metric_name)
            prev = self._active_state.get(state_key)

            if severity == "NORMAL":
                self._active_state.pop(state_key, None)
                continue

            count = (prev["count"] + 1) if prev else 1
            is_new_or_escalated = (
                prev is None
                or prev["severity"] != severity
            )
            self._active_state[state_key] = {"severity": severity, "count": count}

            threshold_hit = critical if severity == "CRITICAL" else warning
            findings.append(
                {
                    "event_id": event_id,
                    "tenant_id": tenant_id,
                    "service_name": service_name,
                    "metric_name": metric_name,
                    "metric_value": value,
                    "threshold": threshold_hit,
                    "direction": direction,
                    "severity": severity,
                    "recurring": count >= 3,
                    "should_alert": is_new_or_escalated,
                    "timestamp": timestamp_str,
                }
            )

        return findings


class MonitoringEngine:
    """Phase A evaluator (kept intact for backward compatibility)."""

    def __init__(self, policy_lookup=None):
        self.policy_lookup = policy_lookup
        self._seen_event_ids = set()
        self._breach_counts = {}
        self._latest_readings = {}

    def _get_thresholds(self, tenant_id, metric_name):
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
