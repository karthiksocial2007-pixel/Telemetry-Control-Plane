"""Module 2 — Banking Institutions: Per-bank health, comparison & detailed drill-down."""

import pandas as pd
import streamlit as st

from dashboard.components.alert_table import render_incident_table
from dashboard.components.charts import comparison_bar_chart, metric_trend_chart
from dashboard.components.metric_cards import (
    format_metric_value,
    render_empty_state,
    render_kpi_row,
    render_mode_banner,
    render_storage_error,
    status_badge_html,
)
from dashboard.components.sidebar import render_time_range_filter
from dashboard.shared import (
    apply_theme_styles,
    compute_error_rate,
    format_telemetry_table,
    resolve_dashboard_context,
    select_tenant,
)

apply_theme_styles()
service, telemetry_repo, alert_repo, institution_repo, live_error = resolve_dashboard_context()

selected_tenant = select_tenant(institution_repo, allow_all=False, label="Inspect Institution")
if selected_tenant is None:
    st.stop()

time_window = render_time_range_filter(default="All", key="inst_time_window")
health_filter = st.sidebar.selectbox(
    "Filter Comparison by Health",
    options=["All", "HEALTHY", "WARNING", "CRITICAL", "UNAVAILABLE", "NO_DATA"],
    key="inst_health_filter",
)

st.title("Banking Institutions Monitoring")
st.caption("Institution-level health status, SLA performance, and cross-bank comparison (BANK_A, BANK_B, BANK_C)")
render_mode_banner(service.mode, live_error=live_error)

all_rows = service.get_institutions_overview(time_window=time_window, tenant_filter="All")
if service.had_storage_error:
    render_storage_error(service.last_storage_errors, context="Institution Overview")

filtered_rows = (
    all_rows
    if health_filter == "All"
    else [r for r in all_rows if r["health_status"] == health_filter]
)

st.subheader("Institution Health Portfolio")
if not filtered_rows:
    render_empty_state("No Matching Institutions", f"No banking institutions match health status '{health_filter}'.")
else:
    cols = st.columns(len(filtered_rows))
    for col, row in zip(cols, filtered_rows):
        tel_empty = "Unavailable" if not row.get("telemetry_available", True) else "N/A"
        inc_empty = "Unavailable" if not row.get("incidents_available", True) else "0"
        last_tel_text = (
            "Storage unavailable"
            if not row.get("telemetry_available", True)
            else (row["last_telemetry_at"] or "No telemetry received")
        )
        with col:
            st.markdown(
                f"<div class='section-card'>"
                f"<div style='display:flex;justify-content:space-between;align-items:center;'>"
                f"<strong>{row['institution_name']} ({row['tenant_id']})</strong>"
                f"{status_badge_html(row['health_status'])}"
                f"</div>"
                f"<div style='margin-top:10px;font-size:0.85rem;color:#CBD5E1;'>"
                f"Transactions: <strong>{format_metric_value(row['transaction_volume'], decimals=0, empty=tel_empty)}</strong> · "
                f"Success: <strong>{format_metric_value(row['success_rate_pct'], suffix='%', empty=tel_empty)}</strong> · "
                f"Failure: <strong>{format_metric_value(row['failure_rate_pct'], suffix='%', empty=tel_empty)}</strong><br>"
                f"Avg Latency: <strong>{format_metric_value(row['avg_latency_ms'], suffix=' ms', empty=tel_empty)}</strong> · "
                f"CPU: <strong>{format_metric_value(row['cpu_utilization_pct'], suffix='%', empty=tel_empty)}</strong> · "
                f"Memory: <strong>{format_metric_value(row['memory_utilization_pct'], suffix='%', empty=tel_empty)}</strong><br>"
                f"Active Incidents: <strong>{format_metric_value(row['active_incidents'], decimals=0, empty=inc_empty)}</strong> · "
                f"Last Telemetry: <strong>{last_tel_text}</strong>"
                f"</div></div>",
                unsafe_allow_html=True,
            )

    comp_df = pd.DataFrame(filtered_rows)
    display_df = comp_df[
        [
            "tenant_id",
            "institution_name",
            "health_status",
            "data_status",
            "transaction_volume",
            "success_rate_pct",
            "failure_rate_pct",
            "avg_latency_ms",
            "cpu_utilization_pct",
            "memory_utilization_pct",
            "active_incidents",
            "last_telemetry_at",
            "data_source",
        ]
    ].rename(
        columns={
            "tenant_id": "Tenant ID",
            "institution_name": "Institution",
            "health_status": "Health Status",
            "data_status": "Read Status",
            "transaction_volume": "Transactions",
            "success_rate_pct": "Success Rate (%)",
            "failure_rate_pct": "Failure Rate (%)",
            "avg_latency_ms": "Avg Latency (ms)",
            "cpu_utilization_pct": "CPU (%)",
            "memory_utilization_pct": "Memory (%)",
            "active_incidents": "Active Incidents",
            "last_telemetry_at": "Last Telemetry (UTC)",
            "data_source": "Source",
        }
    )
    st.dataframe(display_df, use_container_width=True, hide_index=True)

    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(
            comparison_bar_chart(
                comp_df,
                x_col="tenant_id",
                y_col="avg_latency_ms",
                title="Average Latency Comparison by Institution (ms)",
                yaxis_title="Latency (ms)",
            ),
            use_container_width=True,
        )
    with c2:
        st.plotly_chart(
            comparison_bar_chart(
                comp_df,
                x_col="tenant_id",
                y_col="cpu_utilization_pct",
                title="CPU Utilization Comparison by Institution (%)",
                yaxis_title="CPU (%)",
            ),
            use_container_width=True,
        )

st.divider()

selected_row = next((r for r in all_rows if r["tenant_id"] == selected_tenant), None)
try:
    inst_info = institution_repo.get_institution(selected_tenant) or {"institution_name": selected_tenant}
    services = institution_repo.get_services(selected_tenant) or []
except Exception:
    inst_info = {"institution_name": selected_tenant}
    services = []
    render_storage_error("Unable to load institution metadata from backend storage.", context=selected_tenant)

st.subheader(f"Detailed View — {inst_info.get('institution_name', selected_tenant)} ({selected_tenant})")

if selected_row and selected_row["health_status"] == "UNAVAILABLE":
    render_storage_error(selected_row.get("storage_errors") or ["Backend read failed."], context=selected_tenant)
elif selected_row and selected_row["health_status"] == "NO_DATA":
    render_empty_state(
        "Missing Telemetry (Not Healthy)",
        f"No telemetry has been received for {selected_tenant} in the selected window. "
        "Missing telemetry is explicitly flagged as NO TELEMETRY rather than healthy.",
    )
elif selected_row:
    tel_empty = "Unavailable" if not selected_row.get("telemetry_available", True) else "N/A"
    inc_empty = "Unavailable" if not selected_row.get("incidents_available", True) else "0"
    render_kpi_row(
        [
            ("Health Status", selected_row["health_status"]),
            ("Transaction Volume", format_metric_value(selected_row["transaction_volume"], decimals=0, empty=tel_empty)),
            ("Success Rate", format_metric_value(selected_row["success_rate_pct"], suffix="%", empty=tel_empty)),
            ("Avg Latency", format_metric_value(selected_row["avg_latency_ms"], suffix=" ms", empty=tel_empty)),
            ("Active Incidents", format_metric_value(selected_row["active_incidents"], decimals=0, empty=inc_empty)),
        ]
    )

events, tel_err = service._read_telemetry_for_tenant(selected_tenant, time_window=time_window)
incidents = service.get_incidents(tenant_filter=selected_tenant)
inc_errors = list(service.last_storage_errors)

if services:
    st.markdown("**Registered Service Health**")
    svc_cols = st.columns(len(services))
    for col, svc in zip(svc_cols, services):
        if tel_err:
            st_lbl = "UNAVAILABLE"
        else:
            svc_events = [e for e in events if e.get("service_name") == svc]
            st_lbl = service.evaluate_records_health(svc_events)
        col.markdown(
            f"**{svc}**<br>{status_badge_html(st_lbl)}",
            unsafe_allow_html=True,
        )

if tel_err:
    render_storage_error(tel_err, context=f"{selected_tenant} Telemetry")
elif events:
    ev_df = pd.DataFrame(events)
    ev_df["timestamp"] = pd.to_datetime(ev_df["timestamp"], format="mixed", utc=True)
    ev_df["error_rate"] = ev_df.apply(
        lambda r: compute_error_rate(r.get("failed_requests", 0) or 0, r.get("total_requests", 0) or 0),
        axis=1,
    )
    ev_df = ev_df.sort_values("timestamp")
    t_left, t_right = st.columns(2)
    with t_left:
        st.plotly_chart(
            metric_trend_chart(
                ev_df,
                x_col="timestamp",
                y_col="response_time_ms",
                title=f"{selected_tenant} — Response Time Trend (ms)",
                yaxis_title="Response Time (ms)",
                warning_line=1000,
                critical_line=2000,
            ),
            use_container_width=True,
        )
    with t_right:
        st.plotly_chart(
            metric_trend_chart(
                ev_df,
                x_col="timestamp",
                y_col="error_rate",
                title=f"{selected_tenant} — Error Rate Trend (%)",
                yaxis_title="Error Rate (%)",
                color="#F59E0B",
                warning_line=5,
                critical_line=15,
            ),
            use_container_width=True,
        )

    st.markdown("**Recent Institution Telemetry**")
    st.dataframe(format_telemetry_table(events[-50:]), use_container_width=True, hide_index=True)
else:
    render_empty_state("No Telemetry Records", f"No telemetry events available for {selected_tenant}.")

st.markdown("**Institution Incidents**")
if inc_errors:
    render_storage_error(inc_errors, context=f"{selected_tenant} Incidents")
else:
    render_incident_table(incidents)
