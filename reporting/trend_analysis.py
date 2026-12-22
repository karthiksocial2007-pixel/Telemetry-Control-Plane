def service_metric_trend(
    telemetry_repo,
    tenant_id,
    service_name,
    metric_name,
    start_time=None,
    end_time=None,
):
    """Return oldest-first trend points for a tenant's service metric."""
    if start_time or end_time:
        records = telemetry_repo.get_telemetry_by_time_range(
            tenant_id, start_time, end_time
        )
        records = [r for r in records if r.get("service_name") == service_name]
    else:
        records = telemetry_repo.get_telemetry_by_service(tenant_id, service_name)

    return [
        {"timestamp": r["timestamp"], "value": r[metric_name]}
        for r in records
        if metric_name in r and r[metric_name] is not None
    ]
