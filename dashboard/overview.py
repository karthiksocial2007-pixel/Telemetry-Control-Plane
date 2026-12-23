"""Module 1 — Executive Overview: Banking infrastructure health, KPIs, trends & alerts."""

import streamlit as st

from dashboard.components.alert_table import render_alert_table, render_incident_table
from dashboard.components.charts import (
    health_distribution_chart,
    metric_trend_chart,
    success_vs_failed_chart,
    transaction_volume_chart,
)
from dashboard.components.metric_cards import (
    format_metric_value,
    render_empty_state,
    render_kpi_row,
    render_mode_banner,
    render_storage_error,
)
from dashboard.components.sidebar import render_time_range_filter
from dashboard.shared import (
    apply_theme_styles,
    resolve_dashboard_context,
    select_tenant,
)

apply_theme_styles()
service, telemetry_repo, alert_repo, institution_repo, live_error = resolve_dashboard_context()

selected_tenant = select_tenant(institution_repo, allow_all=True, label="Institution Filter")
if selected_tenant is None:
    st.stop()

time_window = render_time_range_filter(default="All", key="exec_time_window")

st.title("Executive Overview — Banking Telemetry Control Plane")
st.caption("Multi-tenant banking infrastructure health, transaction performance, and active operational risk")
render_mode_banner(service.mode, live_error=live_error)

kpis = service.get_executive_kpis(time_window=time_window, tenant_filter=selected_tenant)
if kpis["has_storage_error"]:
    render_storage_error(kpis["storage_errors"], context="Executive Overview")

tx_empty = "Unavailable" if kpis["telemetry_unavailable"] else "0"
inc_empty = "Unavailable" if kpis["incidents_unavailable"] else "0"

render_kpi_row(
    [
        ("Total Banking Institutions", format_metric_value(kpis["total_institutions"], decimals=0)),
        ("Healthy Institutions", format_metric_value(kpis["healthy_institutions"], decimals=0)),
        ("Warning Institutions", format_metric_value(kpis["warning_institutions"], decimals=0)),
        ("Critical Institutions", format_metric_value(kpis["critical_institutions"], decimals=0)),
    ]
)
render_kpi_row(
    [
        ("Total Transactions", format_metric_value(kpis["total_transactions"], decimals=0, empty=tx_empty)),
        ("Successful Transactions", format_metric_value(kpis["successful_transactions"], decimals=0, empty=tx_empty)),
        ("Failed Transactions", format_metric_value(kpis["failed_transactions"], decimals=0, empty=tx_empty)),
        ("Active Incidents", format_metric_value(kpis["active_incidents"], decimals=0, empty=inc_empty)),
    ]
)

if kpis["unavailable_institutions"] > 0:
    st.warning(
        f"{kpis['unavailable_institutions']} institution(s) are currently UNAVAILABLE due to storage read errors."
    )
if kpis["no_data_institutions"] > 0:
    st.caption(
        f"Note: {kpis['no_data_institutions']} institution(s) have no telemetry in the selected window "
        "and are classified as NO TELEMETRY (never counted as healthy)."
    )

st.divider()

series = service.get_executive_timeseries(time_window=time_window, tenant_filter=selected_tenant)
tel_df = series["telemetry"]
tx_df = series["transactions"]
ts_errors = series.get("storage_errors") or []

r1_c1, r1_c2 = st.columns(2)
with r1_c1:
    st.plotly_chart(
        health_distribution_chart(kpis["institutions"], title="Banking Health Distribution"),
        use_container_width=True,
    )
with r1_c2:
    if not tx_df.empty:
        st.plotly_chart(
            transaction_volume_chart(tx_df, title="Transaction Volume Over Time"),
            use_container_width=True,
        )
    elif ts_errors:
        render_storage_error(ts_errors, context="Transaction Volume")
    else:
        render_empty_state("Transaction Volume", "No transaction telemetry available for this filter.")

r2_c1, r2_c2 = st.columns(2)
with r2_c1:
    if not tx_df.empty:
        st.plotly_chart(
            success_vs_failed_chart(tx_df, title="Successful vs. Failed Transactions"),
            use_container_width=True,
        )
    elif ts_errors:
        render_storage_error(ts_errors, context="Success vs. Failed")
    else:
        render_empty_state("Success vs. Failed", "No transaction outcome data available for this filter.")
with r2_c2:
    if not tel_df.empty and tel_df["avg_latency_ms"].notna().any():
        st.plotly_chart(
            metric_trend_chart(
                tel_df,
                x_col="bucket",
                y_col="avg_latency_ms",
                title="Average Latency Trends (ms)",
                yaxis_title="Latency (ms)",
                color="#38BDF8",
                warning_line=1000,
                critical_line=2000,
            ),
            use_container_width=True,
        )
    elif ts_errors:
        render_storage_error(ts_errors, context="Latency Trends")
    else:
        render_empty_state("Latency Trends", "No latency readings found for this selection.")

r3_c1, r3_c2 = st.columns(2)
with r3_c1:
    if not tel_df.empty and tel_df["avg_cpu_pct"].notna().any():
        st.plotly_chart(
            metric_trend_chart(
                tel_df,
                x_col="bucket",
                y_col="avg_cpu_pct",
                title="CPU Utilization Trends (%)",
                yaxis_title="CPU (%)",
                color="#818CF8",
                warning_line=70,
                critical_line=90,
            ),
            use_container_width=True,
        )
    elif ts_errors:
        render_storage_error(ts_errors, context="CPU Utilization")
    else:
        render_empty_state("CPU Utilization", "No CPU telemetry found for this selection.")
with r3_c2:
    err_df = tx_df if (not tx_df.empty and "tx_error_rate_pct" in tx_df.columns) else tel_df
    err_col = "tx_error_rate_pct" if (not tx_df.empty and "tx_error_rate_pct" in tx_df.columns) else "avg_error_rate_pct"
    if not err_df.empty and err_df[err_col].notna().any():
        st.plotly_chart(
            metric_trend_chart(
                err_df,
                x_col="bucket",
                y_col=err_col,
                title="Error-Rate Trends (%)",
                yaxis_title="Error Rate (%)",
                color="#F59E0B",
                warning_line=5,
                critical_line=15,
            ),
            use_container_width=True,
        )
    elif ts_errors:
        render_storage_error(ts_errors, context="Error-Rate Trends")
    else:
        render_empty_state("Error-Rate Trends", "No error-rate telemetry found for this selection.")

st.divider()

inc_col, alert_col = st.columns(2)
with inc_col:
    st.subheader("Recent Incidents")
    recent_incidents = service.get_incidents(tenant_filter=selected_tenant)[:8]
    if service.had_storage_error:
        render_storage_error(service.last_storage_errors, context="Recent Incidents")
    else:
        render_incident_table(recent_incidents)

with alert_col:
    st.subheader("Latest Alerts")
    latest_alerts = service.get_alerts(tenant_filter=selected_tenant)[:8]
    if service.had_storage_error:
        render_storage_error(service.last_storage_errors, context="Latest Alerts")
    else:
        render_alert_table(latest_alerts)
