import pandas as pd
import streamlit as st
from dashboard.shared import (
    apply_theme_styles,
    compute_error_rate,
    evaluate_service_health,
    format_telemetry_table,
    get_repositories,
    select_tenant,
)

apply_theme_styles()
telemetry_repo, alert_repo, institution_repo = get_repositories()
tenant_id = select_tenant(institution_repo)
inst = institution_repo.get_institution(tenant_id)
services = institution_repo.get_services(tenant_id)

st.title(f"{inst['institution_name']} ({tenant_id})")
st.caption("System online · Institution monitoring overview")

events = telemetry_repo.get_telemetry_by_tenant(tenant_id)
incidents = alert_repo.get_incidents_by_tenant(tenant_id)

# Compute health for each of the 5 registered services
service_statuses = {}
for svc in services:
    svc_events = [e for e in events if e.get("service_name") == svc]
    latest = svc_events[-1] if svc_events else None
    service_statuses[svc] = evaluate_service_health(latest)

healthy_count = sum(1 for status, _ in service_statuses.values() if status == "HEALTHY")
open_count = sum(1 for i in incidents if i.get("status") == "OPEN")
crit_count = sum(1 for i in incidents if i.get("severity") == "CRITICAL")

# Top KPI Cards
k1, k2, k3, k4 = st.columns(4)
k1.metric("Telemetry records", f"{len(events):,}")
k2.metric("Open incidents", open_count)
k3.metric("Critical incidents", crit_count)
k4.metric("Healthy services", f"{healthy_count}/{len(services)}")

# Service Health Indicators
st.subheader("Service Health")
cols = st.columns(len(services))
for col, svc in zip(cols, services):
    status, _ = service_statuses[svc]
    css_cls = status.lower()
    col.markdown(
        f"**{svc}**<br><span class='status-badge {css_cls}'>{status}</span>",
        unsafe_allow_html=True,
    )

# Error Rate Trend Chart (above raw table)
st.subheader("Error Rate Trend")
if events:
    df = pd.DataFrame(events)
    df["error_rate"] = df.apply(
        lambda r: compute_error_rate(r.get("failed_requests", 0), r.get("total_requests", 0)),
        axis=1,
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True)
    st.line_chart(df.sort_values("timestamp").set_index("timestamp")[["error_rate"]])

st.subheader("Recent Telemetry")
if events:
    st.dataframe(format_telemetry_table(events), use_container_width=True)
else:
    st.info("No telemetry records found for this institution.")
