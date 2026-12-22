from collections import deque
import math


class AnomalyDetector:
    """Statistical rolling-window anomaly detector using moving average and Z-score."""

    def __init__(
        self,
        window_size=10,
        z_threshold=3.0,
        min_observations=4,
        consecutive_required=2,
        monitored_metrics=None,
    ):
        self.window_size = max(2, int(window_size))
        self.z_threshold = float(z_threshold)
        self.min_observations = max(2, int(min_observations))
        self.consecutive_required = max(1, int(consecutive_required))
        self.monitored_metrics = monitored_metrics or (
            "cpu_usage",
            "memory_usage",
            "network_usage",
            "response_time_ms",
            "availability",
            "failed_requests",
        )
        # Key: (tenant_id, service_name, metric_name) -> deque of past values
        self._history = {}
        # Key: (tenant_id, service_name, metric_name) -> consecutive anomalous readings
        self._anomaly_streak = {}

    def _stats(self, values):
        n = len(values)
        mean = sum(values) / n
        variance = sum((x - mean) ** 2 for x in values) / n
        std = math.sqrt(variance)
        return mean, std

    def check_metric(self, tenant_id, service_name, metric_name, value, timestamp):
        """Check one metric reading against its rolling history.

        Returns an anomaly finding dict if flagged, or None otherwise.
        """
        if not isinstance(value, (int, float)):
            return None

        key = (tenant_id, service_name, metric_name)
        history = self._history.setdefault(key, deque(maxlen=self.window_size))

        is_spike = False
        z_score = 0.0
        mean = 0.0
        std = 0.0

        if len(history) >= self.min_observations:
            mean, std = self._stats(history)
            if std > 0:
                z_score = (value - mean) / std
                is_spike = abs(z_score) >= self.z_threshold
            elif value != mean:
                # Flat baseline followed by a sudden jump
                relative_change = abs(value - mean) / max(abs(mean), 1.0)
                if relative_change >= 0.5:
                    z_score = float("inf") if value > mean else float("-inf")
                    is_spike = True

        # Update baseline only when reading is normal so spikes don't skew future averages
        if not is_spike:
            history.append(float(value))
            self._anomaly_streak[key] = 0
            return None

        streak = self._anomaly_streak.get(key, 0) + 1
        self._anomaly_streak[key] = streak

        if streak < self.consecutive_required:
            return None

        direction = "increase" if value > mean else "decrease"
        return {
            "type": "ANOMALY",
            "tenant_id": tenant_id,
            "service_name": service_name,
            "metric_name": metric_name,
            "metric_value": value,
            "moving_average": round(mean, 2),
            "std_dev": round(std, 2),
            "z_score": round(z_score, 2) if math.isfinite(z_score) else None,
            "direction": direction,
            "consecutive_observations": streak,
            "reason": (
                f"Unusual {direction} in {metric_name}: {value} vs rolling average {mean:.2f}"
            ),
            "timestamp": timestamp,
        }

    def evaluate_event(self, event):
        """Evaluate all monitored metrics in a normalized Phase B banking event."""
        tenant_id = event.get("tenant_id")
        service_name = event.get("service_name")
        timestamp = event.get("timestamp")
        if not tenant_id or not service_name or not timestamp:
            return []

        anomalies = []
        for metric_name in self.monitored_metrics:
            if metric_name not in event or event[metric_name] is None:
                continue
            finding = self.check_metric(
                tenant_id, service_name, metric_name, event[metric_name], timestamp
            )
            if finding is not None:
                anomalies.append(finding)
        return anomalies
