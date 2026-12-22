def incident_summary(alert_repo, tenant_id):
    """Return incident counts by status and severity scoped to a single tenant."""
    incidents = alert_repo.get_incidents_by_tenant(tenant_id)
    summary = {
        "tenant_id": tenant_id,
        "total_incidents": len(incidents),
        "by_severity": {"WARNING": 0, "CRITICAL": 0},
        "by_status": {"OPEN": 0, "ACKNOWLEDGED": 0, "RESOLVED": 0},
    }

    for inc in incidents:
        sev = inc.get("severity")
        if sev in summary["by_severity"]:
            summary["by_severity"][sev] += 1
        st = inc.get("status")
        if st in summary["by_status"]:
            summary["by_status"][st] += 1

    return summary
