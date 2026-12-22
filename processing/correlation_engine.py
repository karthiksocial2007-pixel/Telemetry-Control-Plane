from datetime import datetime, timedelta, timezone
import uuid

DEFAULT_WINDOW_SECONDS = 300  # 5 minutes

# Directed banking service dependencies: service -> upstream services it depends on
DEFAULT_DEPENDENCIES = {
    "Payment Gateway": ["Transaction Processor", "Authentication Service", "Database Service"],
    "Transaction Processor": ["Database Service"],
    "Banking API": ["Authentication Service", "Database Service", "Transaction Processor"],
    "Authentication Service": ["Database Service"],
    "Database Service": [],
}


def _parse_timestamp(timestamp_str):
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(timestamp_str, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.fromisoformat(timestamp_str.replace("Z", "+00:00")).astimezone(timezone.utc)


class CorrelationEngine:
    """Groups related abnormal events across dependent banking services within a time window."""

    def __init__(self, window_seconds=DEFAULT_WINDOW_SECONDS, dependencies=None):
        self.window = timedelta(seconds=max(1, int(window_seconds)))
        self.dependencies = (
            dict(dependencies) if dependencies is not None else dict(DEFAULT_DEPENDENCIES)
        )
        # Key: tenant_id -> list of active correlation groups
        self._groups = {}

    def _services_related(self, service_a, service_b):
        if service_a == service_b:
            return True
        deps_a = self.dependencies.get(service_a, [])
        deps_b = self.dependencies.get(service_b, [])
        return service_b in deps_a or service_a in deps_b

    def correlate(self, findings):
        """Correlate a list of threshold/anomaly findings for their respective tenants.

        Returns a list of updated correlation group dicts (one per affected group).
        """
        touched_groups = {}

        for finding in findings:
            tenant_id = finding.get("tenant_id")
            service_name = finding.get("service_name")
            timestamp_str = finding.get("timestamp")
            if not tenant_id or not service_name or not timestamp_str:
                continue

            event_dt = _parse_timestamp(timestamp_str)
            tenant_groups = self._groups.setdefault(tenant_id, [])

            # Prune expired groups outside the correlation window
            tenant_groups[:] = [
                g for g in tenant_groups if (event_dt - g["last_dt"]) <= self.window
            ]

            matched = None
            for group in tenant_groups:
                if abs(event_dt - group["last_dt"]) <= self.window:
                    if any(
                        self._services_related(service_name, existing_svc)
                        for existing_svc in group["services"]
                    ):
                        matched = group
                        break

            if matched is None:
                matched = {
                    "correlation_id": f"CORR-{uuid.uuid4().hex[:8].upper()}",
                    "tenant_id": tenant_id,
                    "services": set(),
                    "findings": [],
                    "first_dt": event_dt,
                    "last_dt": event_dt,
                }
                tenant_groups.append(matched)

            matched["services"].add(service_name)
            matched["findings"].append(finding)
            if event_dt < matched["first_dt"]:
                matched["first_dt"] = event_dt
            if event_dt > matched["last_dt"]:
                matched["last_dt"] = event_dt

            touched_groups[matched["correlation_id"]] = matched

        return [
            {
                "correlation_id": g["correlation_id"],
                "tenant_id": g["tenant_id"],
                "services": sorted(g["services"]),
                "is_correlated": len(g["services"]) > 1,
                "finding_count": len(g["findings"]),
                "findings": list(g["findings"]),
                "window_start": g["first_dt"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "window_end": g["last_dt"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "summary": (
                    f"Possible related incident across {', '.join(sorted(g['services']))}"
                    if len(g["services"]) > 1
                    else f"Isolated issue on {next(iter(g['services']))}"
                ),
            }
            for g in touched_groups.values()
        ]
