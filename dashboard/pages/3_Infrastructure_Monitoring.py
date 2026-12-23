"""Module 3 — Microservice Monitoring: Transaction, Payment, Auth & Account Services."""

import pandas as pd
import streamlit as st

from dashboard.components.charts import comparison_bar_chart, metric_trend_chart
from dashboard.components.metric_cards import (
    format_metric_value,
    render_empty_state,
    render_kpi_row,
    render_mode_banner,
    render_storage_error,
    status_badge_html,
)
from dashboard.components.sidebar import render_service_filter, render_time_range_filter
from dashboard.services.demo_store import DEMO_MICROSERVICES
from dashboard.shared import (
    apply_theme_styles,
    format_telemetry_table,
    resolve_dashboard_context,
    select_tenant,
)

apply_theme_styles()
service, telemetry_repo, alert_repo, institution_repo, live_error = resolve_dashboard_context()

selected_tenant = select_tenant(institution_repo, allow_all=True, label="Institution Filter")
if selected_tenant is None:
    st.stop()

selected_service = render_service_filter(
    DEMO_MICROSERVICES, allow_all=True, key="ms_service_filter", label="Microservice Filter"
)
time_window = render_time_range_filter(default="All", key="ms_time_window")

st.title("Microservice Monitoring")
st.caption("Service-level health, resource utilization, latency, error rates, and incident correlation")
render_mode_banner(service.mode, live_error=live_error)

snapshots = service.get_microservice_snapshots(
    tenant_filter=selected_tenant,
    service_filter=selected_service,
    time_window=time_window,
)
if service.had_storage_error:
    render_storage_error(service.last_storage_errors, context="Microservice Monitoring")

if not snapshots:
    if not service.had_storage_error:
        render_empty_state(
            "No Microservice Telemetry",
            "No microservice records are available for the selected institution and service filters.",
        )
    st.stop()

if any(s["service_name"] == "Account Service" for s in snapshots):
    if service.is_demo:
        st.info(
            "**Demonstration Adapter Notice:** `Account Service` is powered by a local simulated "
            "service adapter (`SIMULATED`) because the Phase B production schema defines "
            "`PAYMENT_GATEWAY`, `TRANSACTION_PROCESSOR`, `AUTHENTICATION_SERVICE`, `BANKING_API`, and `DATABASE_SERVICE`. "
            "No production DynamoDB schema was modified."
        )
    else:
        st.info(
            "**Live Schema Mapping Notice:** `Account Service` is not a native Phase B DynamoDB service; "
            "in Live mode it safely maps to `BANKING_API` telemetry without modifying production schemas."
        )

healthy_svc = sum(1 for s in snapshots if s["health_status"] == "HEALTHY")
degraded_svc = sum(1 for s in snapshots if s["health_status"] in ("WARNING", "CRITICAL"))
unavailable_svc = sum(1 for s in snapshots if s["health_status"] == "UNAVAILABLE")
nodata_svc = sum(1 for s in snapshots if s["health_status"] == "NO_DATA")
inc_unavailable = any(s["active_incidents"] is None for s in snapshots)
total_inc = None if inc_unavailable else sum(s["active_incidents"] for s in snapshots)

render_kpi_row(
    [
        ("Monitored Service Instances", format_metric_value(len(snapshots), decimals=0)),
        ("Healthy Services", format_metric_value(healthy_svc, decimals=0)),
        ("Warning / Critical", format_metric_value(degraded_svc, decimals=0)),
        ("Unavailable / No Data", f"{unavailable_svc} / {nodata_svc}"),
        ("Active Service Incidents", format_metric_value(total_inc, decimals=0, empty="Unavailable")),
    ]
)

st.divider()

st.subheader("Service Health Overview")
grid_cols = st.columns(min(4, len(snapshots)))
for idx, snap in enumerate(snapshots):
    col = grid_cols[idx % len(grid_cols)]
    sim_tag = "SIMULATED" if snap["is_simulated"] else "LIVE AWS"
    empty_lbl = "Unavailable" if snap.get("data_status") == "ERROR" else "N/A"
    col.markdown(
        f"<div class='section-card'>"
        f"<div style='display:flex;justify-content:space-between;align-items:center;'>"
        f"<strong>{snap['service_name']}</strong>{status_badge_html(snap['health_status'])}"
        f"</div>"
        f"<div style='font-size:0.78rem;color:#94A3B8;margin-top:2px;'>{snap['tenant_id']} · {sim_tag}</div>"
        f"<div style='margin-top:8px;font-size:0.84rem;color:#CBD5E1;'>"
        f"CPU: <strong>{format_metric_value(snap['cpu_pct'], suffix='%', empty=empty_lbl)}</strong> · "
        f"Memory: <strong>{format_metric_value(snap['memory_pct'], suffix='%', empty=empty_lbl)}</strong><br>"
        f"Latency: <strong>{format_metric_value(snap['avg_latency_ms'], suffix=' ms', empty=empty_lbl)}</strong> · "
        f"Error Rate: <strong>{format_metric_value(snap['error_rate_pct'], suffix='%', empty=empty_lbl)}</strong><br>"
        f"Requests: <strong>{format_metric_value(snap['request_volume'], decimals=0, empty=empty_lbl)}</strong> · "
        f"Incidents: <strong>{format_metric_value(snap['active_incidents'], decimals=0, empty=empty_lbl)}</strong>"
        f"</div></div>",
        unsafe_allow_html=True,
    )

snap_df = pd.DataFrame(
    [
        {
            "Institution": s["tenant_id"],
            "Service": s["service_name"],
            "Health": s["health_status"],
            "Read Status": s.get("data_status", "OK"),
            "CPU (%)": s["cpu_pct"],
            "Memory (%)": s["memory_pct"],
            "Request Volume": s["request_volume"],
            "Error Rate (%)": s["error_rate_pct"],
            "Avg Latency (ms)": s["avg_latency_ms"],
            "Active Incidents": s["active_incidents"],
            "Backend Mapping": s["backend_mapping"],
            "Source": s["data_source"],
        }
        for s in snapshots
    ]
)
st.dataframe(snap_df, use_container_width=True, hide_index=True)

c1, c2 = st.columns(2)
with c1:
    st.plotly_chart(
        comparison_bar_chart(
            snap_df,
            x_col="Service",
            y_col="CPU (%)",
            color_col="Institution",
            title="CPU Utilization by Microservice (%)",
            yaxis_title="CPU (%)",
        ),
        use_container_width=True,
    )
with c2:
    st.plotly_chart(
        comparison_bar_chart(
            snap_df,
            x_col="Service",
            y_col="Avg Latency (ms)",
            color_col="Institution",
            title="Average Latency by Microservice (ms)",
            yaxis_title="Latency (ms)",
        ),
        use_container_width=True,
    )

st.divider()

st.subheader("Recent Service Telemetry Inspection")
option_labels = [f"{s['tenant_id']} · {s['service_name']} ({s['health_status']})" for s in snapshots]
chosen_idx = st.selectbox(
    "Select Service Instance to Inspect",
    options=list(range(len(snapshots))),
    format_func=lambda idx: option_labels[idx],
    key="ms_inspect_select",
)
chosen = snapshots[chosen_idx]
recent = chosen["recent_telemetry"]

if chosen.get("storage_errors"):
    render_storage_error(chosen["storage_errors"], context=f"{chosen['tenant_id']} · {chosen['service_name']}")
elif recent:
    rec_df = pd.DataFrame(recent)
    rec_df["timestamp"] = pd.to_datetime(rec_df["timestamp"], format="mixed", utc=True)
    rec_df = rec_df.sort_values("timestamp")
    d1, d2 = st.columns(2)
    with d1:
        if "cpu_usage" in rec_df.columns and rec_df["cpu_usage"].notna().any():
            st.plotly_chart(
                metric_trend_chart(
                    rec_df,
                    x_col="timestamp",
                    y_col="cpu_usage",
                    title=f"{chosen['tenant_id']} · {chosen['service_name']} — CPU (%)",
                    yaxis_title="CPU (%)",
                    warning_line=70,
                    critical_line=90,
                ),
                use_container_width=True,
            )
    with d2:
        if "response_time_ms" in rec_df.columns and rec_df["response_time_ms"].notna().any():
            st.plotly_chart(
                metric_trend_chart(
                    rec_df,
                    x_col="timestamp",
                    y_col="response_time_ms",
                    title=f"{chosen['tenant_id']} · {chosen['service_name']} — Latency (ms)",
                    yaxis_title="Latency (ms)",
                    color="#818CF8",
                    warning_line=1000,
                    critical_line=2000,
                ),
                use_container_width=True,
            )
    st.dataframe(format_telemetry_table(recent), use_container_width=True, hide_index=True)
else:
    render_empty_state(
        "No Recent Telemetry",
        f"No telemetry points recorded for {chosen['tenant_id']} · {chosen['service_name']} in this window.",
    )
