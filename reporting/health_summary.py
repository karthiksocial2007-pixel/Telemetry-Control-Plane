"""Health reports built from stored telemetry (Member 3).

    health_summary(store, tenant_id, start=None, end=None) -> dict
    resource_trend(store, tenant_id, resource_id, metric_name,
                   start=None, end=None) -> [{"timestamp", "metric_value"}]

`store` is any object with get_events() and get_policy(), for example
database.dynamodb_client.InMemoryStore or DynamoStore.

Run a small demo with:  python -m reporting.health_summary
"""

from config.schema import DEFAULT_THRESHOLDS, RESOURCES, TENANTS, classify

SEVERITY_RANK = {"NORMAL": 0, "WARNING": 1, "CRITICAL": 2}
STATUS_FOR = {"NORMAL": "healthy", "WARNING": "warning", "CRITICAL": "critical"}


def _thresholds(store, tenant_id, metric_name, cache):
    """Tenant policy from the store, else DEFAULT_THRESHOLDS, else None."""
    if metric_name not in cache:
        policy = None
        if metric_name in DEFAULT_THRESHOLDS:
            policy = store.get_policy(tenant_id, metric_name)
            if policy is None:
                policy = DEFAULT_THRESHOLDS[metric_name]
        cache[metric_name] = policy
    return cache[metric_name]


def health_summary(store, tenant_id, start=None, end=None):
    if tenant_id not in TENANTS:
        raise ValueError(f"Unknown tenant: {tenant_id}")

    resource_ids = RESOURCES[tenant_id]
    summary = {
        "tenant_id": tenant_id,
        "total_resources": len(resource_ids),
        "healthy": 0,
        "warning": 0,
        "critical": 0,
        "no_data": 0,
        "warning_events": 0,
        "critical_events": 0,
        "resources": {},
    }
    policy_cache = {}

    for resource_id in resource_ids:
        events = store.get_events(tenant_id, resource_id, start, end)
        latest = {}
        for event in events:  # oldest first, so later values overwrite
            metric = event["metric_name"]
            value = event["metric_value"]
            latest[metric] = value
            policy = _thresholds(store, tenant_id, metric, policy_cache)
            if policy is None:
                continue
            severity = classify(value, policy["warning"], policy["critical"])
            if severity == "WARNING":
                summary["warning_events"] += 1
            elif severity == "CRITICAL":
                summary["critical_events"] += 1

        if not events:
            status = "no_data"
        else:
            worst = "NORMAL"
            for metric, value in latest.items():
                policy = _thresholds(store, tenant_id, metric, policy_cache)
                if policy is None:
                    continue
                severity = classify(value, policy["warning"], policy["critical"])
                if SEVERITY_RANK[severity] > SEVERITY_RANK[worst]:
                    worst = severity
            status = STATUS_FOR[worst]

        summary[status] += 1
        summary["resources"][resource_id] = {"status": status, "latest": latest}

    return summary


def resource_trend(store, tenant_id, resource_id, metric_name,
                   start=None, end=None):
    events = store.get_events(tenant_id, resource_id, start, end,
                              metric_name=metric_name)
    return [{"timestamp": event["timestamp"],
             "metric_value": event["metric_value"]} for event in events]


def _demo():
    import json

    from database.dynamodb_client import InMemoryStore

    store = InMemoryStore()
    store.save_event({"event_id": "EVT_001", "tenant_id": "COMPANY_A",
                      "resource_id": "EC2_001", "metric_name": "CPU",
                      "metric_value": 60, "unit": "percentage",
                      "timestamp": "2026-12-21T10:29:00.000000Z"})
    store.save_event({"event_id": "EVT_002", "tenant_id": "COMPANY_A",
                      "resource_id": "EC2_001", "metric_name": "CPU",
                      "metric_value": 95, "unit": "percentage",
                      "timestamp": "2026-12-21T10:30:00.000000Z"})
    print(json.dumps(health_summary(store, "COMPANY_A"), indent=2))
    print(json.dumps(resource_trend(store, "COMPANY_A", "EC2_001", "CPU"),
                     indent=2))


if __name__ == "__main__":
    _demo()
