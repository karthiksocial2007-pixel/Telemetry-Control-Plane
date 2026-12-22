import json
from pathlib import Path

DEFAULT_ALERT_SCHEMA_PATH = Path("config/alert_schema.json")
ALLOWED_SEVERITIES = ("WARNING", "CRITICAL")


class SeverityClassifier:
    """Assigns WARNING or CRITICAL severity matching config/alert_schema.json."""

    def __init__(self, schema_path=DEFAULT_ALERT_SCHEMA_PATH, allowed_severities=None):
        if allowed_severities is not None:
            self.allowed_severities = tuple(allowed_severities)
        elif Path(schema_path).exists():
            with open(schema_path, "r", encoding="utf-8") as f:
                schema = json.load(f)
            self.allowed_severities = tuple(schema.get("severities", ALLOWED_SEVERITIES))
        else:
            self.allowed_severities = ALLOWED_SEVERITIES

    def _normalize_severity(self, severity):
        upper = str(severity or "WARNING").upper()
        if upper in self.allowed_severities:
            return upper
        return "WARNING"

    def classify_finding(self, finding, correlated_services=None):
        """Classify a single threshold or anomaly finding.

        Returns {"severity": str, "reason": str}.
        """
        correlated = correlated_services or []
        is_anomaly = finding.get("type") == "ANOMALY"

        if is_anomaly:
            z_score = finding.get("z_score")
            if z_score is not None and abs(z_score) >= 4.0:
                raw_severity = "CRITICAL"
            elif len(correlated) >= 2:
                raw_severity = "CRITICAL"
            else:
                raw_severity = "WARNING"
            reason = finding.get("reason") or (
                f"Statistical anomaly detected on {finding.get('metric_name')}"
            )
        else:
            raw_severity = finding.get("severity", "WARNING")
            metric = finding.get("metric_name", "metric")
            value = finding.get("metric_value")
            threshold = finding.get("threshold")
            direction = finding.get("direction", "high")
            comparator = "below" if direction == "low" else "above"
            reason = (
                f"{metric} ({value}) is {comparator} "
                f"{raw_severity.lower()} threshold ({threshold})"
            )

        # Escalate WARNING to CRITICAL when multiple dependent services are affected together
        if raw_severity == "WARNING" and len(correlated) >= 2:
            raw_severity = "CRITICAL"
            reason = f"{reason}; escalated due to correlated impact across {len(correlated)} services"

        return {
            "severity": self._normalize_severity(raw_severity),
            "reason": reason,
        }

    def classify_group(self, correlation_group):
        """Classify a correlation group dict produced by CorrelationEngine."""
        findings = correlation_group.get("findings") or []
        services = correlation_group.get("services") or []
        if not findings:
            return {"severity": "WARNING", "reason": "No findings in group"}

        best_severity = "WARNING"
        reasons = []
        for finding in findings:
            result = self.classify_finding(finding, correlated_services=services)
            reasons.append(result["reason"])
            if result["severity"] == "CRITICAL":
                best_severity = "CRITICAL"

        return {
            "severity": self._normalize_severity(best_severity),
            "reason": "; ".join(dict.fromkeys(reasons)),
        }
