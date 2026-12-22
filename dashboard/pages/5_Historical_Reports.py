from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from dashboard.shared import (
    DEFAULT_THRESHOLDS,
    apply_theme_styles,
    get_repositories,
    select_tenant,
)
from reporting.incident_reports import incident_summary
from reporting.trend_analysis import service_metric_trend

apply_theme_styles()
telemetry_repo, alert_repo, institution_repo = get_repositories()
tenant_id = select_tenant(institution_repo)
services = institution_repo.get_services(tenant_id)

st.title(f"Historical Reports — {tenant_id}")

# --- Incident Summary KPIs ---
summary = incident_summary(alert_repo, tenant_id)
c1, c2, c3 = st.columns(3)
c1.metric("Total Incidents", summary["total_incidents"])
c2.metric("Open", summary["by_status"]["OPEN"])
c3.metric("Critical", summary["by_severity"]["CRITICAL"])

st.divider()

# --- Trend Filters ---
st.subheader("Metric Trend")
f1, f2, f3 = st.columns(3)

svc = f1.selectbox("Service", services)
metric = f2.selectbox(
    "Metric",
    ["response_time_ms", "cpu_usage", "memory_usage", "failed_requests", "availability"],
    format_func=lambda m: {
        "response_time_ms": "Response Time (ms)",
        "cpu_usage": "CPU Usage (%)",
        "memory_usage": "Memory Usage (%)",
        "failed_requests": "Failed Requests",
        "availability": "Availability (%)",
    }.get(m, m),
)
time_window = f3.selectbox(
    "Time Range",
    ["All", "Last 15 minutes", "Last 1 hour", "Last 24 hours", "Last 7 days"],
)

window_map = {
    "Last 15 minutes": timedelta(minutes=15),
    "Last 1 hour": timedelta(hours=1),
    "Last 24 hours": timedelta(hours=24),
    "Last 7 days": timedelta(days=7),
}
start_time = (
    (datetime.now(timezone.utc) - window_map[time_window]).strftime("%Y-%m-%dT%H:%M:%SZ")
    if time_window in window_map
    else None
)

# --- Trend Chart ---
points = service_metric_trend(
    telemetry_repo, tenant_id, svc, metric, start_time=start_time
)
if points:
    df = pd.DataFrame(points)
    df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True)
    st.line_chart(df.sort_values("timestamp").set_index("timestamp")[["value"]])

    with st.expander("View Raw Data & Export"):
        st.dataframe(df, use_container_width=True)
        st.download_button(
            label="Download CSV",
            data=df.to_csv(index=False).encode("utf-8"),
            file_name=f"{tenant_id}_{svc}_{metric}.csv".replace(" ", "_").lower(),
            mime="text/csv",
        )
else:
    st.info("No historical points found for this metric and time range.")

# --- Configurable Alert Thresholds ---
st.divider()
active_thresholds = st.session_state.get("thresholds", DEFAULT_THRESHOLDS)

with st.expander("Configure Alert Thresholds"):
    t1, t2 = st.columns(2)
    with t1:
        cpu_warn = st.number_input("CPU Warning (%)", value=active_thresholds["cpu_usage"]["warning"])
        cpu_crit = st.number_input("CPU Critical (%)", value=active_thresholds["cpu_usage"]["critical"])
    with t2:
        err_warn = st.number_input("Error Rate Warning (%)", value=active_thresholds["error_rate"]["warning"])
        err_crit = st.number_input("Error Rate Critical (%)", value=active_thresholds["error_rate"]["critical"])

    if st.button("Save Thresholds"):
        st.session_state["thresholds"] = {
            **active_thresholds,
            "cpu_usage": {"warning": cpu_warn, "critical": cpu_crit},
            "error_rate": {"warning": err_warn, "critical": err_crit},
        }
        st.success("Thresholds updated for this session.")
