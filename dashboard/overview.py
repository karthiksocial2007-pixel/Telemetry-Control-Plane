import pandas as pd
import streamlit as st

from dashboard.shared import (
    apply_theme_styles,
    format_telemetry_table,
    get_repositories,
    select_tenant,
)
from reporting.incident_reports import incident_summary

apply_theme_styles()
telemetry_repo, alert_repo, institution_repo = get_repositories()

# --- Sidebar: Tenant & Service Filters ---
selected_tenant = select_tenant(institution_repo)
institution = institution_repo.get_institution(selected_tenant)
services = institution_repo.get_services(selected_tenant)
selected_service = st.sidebar.selectbox("Service Filter", options=["All"] + services)

st.title(f"{institution['institution_name']} ({selected_tenant})")
st.caption("System online · Institution monitoring overview")

# --- Load tenant-scoped data ---
events = (
    telemetry_repo.get_telemetry_by_tenant(selected_tenant)
    if selected_service == "All"
    else telemetry_repo.get_telemetry_by_service(selected_tenant, selected_service)
)
summary = incident_summary(alert_repo, selected_tenant)

# --- 4 Separate KPI Cards ---
col1, col2, col3, col4 = st.columns(4)
col1.metric("Telemetry Records", f"{len(events):,}")
col2.metric("Total Incidents", summary["total_incidents"])
col3.metric("Open Incidents", summary["by_status"]["OPEN"])
col4.metric("Critical Incidents", summary["by_severity"]["CRITICAL"])

st.divider()

# --- Charts ABOVE the raw telemetry table ---
if events:
    chart_df = pd.DataFrame(events)
    chart_df["timestamp"] = pd.to_datetime(chart_df["timestamp"], format="mixed", utc=True)
    chart_df = chart_df.sort_values("timestamp").set_index("timestamp")

    c_left, c_right = st.columns(2)
    with c_left:
        st.subheader("CPU & Memory Utilization (%)")
        util_cols = [c for c in ("cpu_usage", "memory_usage") if c in chart_df.columns]
        if util_cols:
            st.line_chart(
                chart_df[util_cols].rename(
                    columns={"cpu_usage": "CPU Usage (%)", "memory_usage": "Memory Usage (%)"}
                )
            )
    with c_right:
        st.subheader("Response Time (ms)")
        if "response_time_ms" in chart_df.columns:
            st.line_chart(
                chart_df[["response_time_ms"]].rename(
                    columns={"response_time_ms": "Response Time (ms)"}
                )
            )

    # --- Raw Telemetry Table BELOW the charts ---
    st.subheader("Recent Service Telemetry")
    st.dataframe(format_telemetry_table(events), use_container_width=True, hide_index=True)
else:
    st.info("No telemetry records found for this selection.")
