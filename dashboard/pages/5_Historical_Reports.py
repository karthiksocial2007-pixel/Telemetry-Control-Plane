"""Module 5 — Telemetry Analytics: Multi-metric time-series, comparisons & anomalies."""

import pandas as pd
import streamlit as st

from dashboard.components.charts import (
    comparison_bar_chart,
    metric_trend_chart,
    multi_series_trend_chart,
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
    DEFAULT_THRESHOLDS,
    apply_theme_styles,
    resolve_dashboard_context,
    select_tenant,
)

apply_theme_styles()
service, telemetry_repo, alert_repo, institution_repo, live_error = resolve_dashboard_context()

selected_tenant = select_tenant(institution_repo, allow_all=True, label="Institution Filter")
if selected_tenant is None:
    st.stop()

time_window = render_time_range_filter(default="All", key="analytics_time_window")

st.title("Telemetry Analytics & Historical Trends")
st.caption("Deep-dive time-series metrics, cross-institution comparisons, abnormality indicators, and CSV export")
render_mode_banner(service.mode, live_error=live_error)

df = service.get_analytics_dataset(tenant_filter=selected_tenant, time_window=time_window)
analytics_errors = list(service.last_storage_errors)
if analytics_errors:
    render_storage_error(analytics_errors, context="Telemetry Analytics")

METRIC_CATALOG = {
    "cpu_usage": ("CPU Utilization (%)", "%", 70, 90),
    "memory_usage": ("Memory Utilization (%)", "%", 75, 90),
    "response_time_ms": ("Latency / Response Time (ms)", "ms", 1000, 2000),
    "error_rate_pct": ("Error Rate (%)", "%", 5, 15),
    "total_requests": ("Request Count / Transaction Volume", "req", None, None),
    "network_usage": ("Network Utilization (%)", "%", 75, 90),
    "availability": ("Service Availability (%)", "%", 99.5, 99.0),
}

available_services = sorted(df["service_name"].dropna().unique().tolist()) if not df.empty else []

f1, f2, f3 = st.columns([1.4, 1.4, 1.0])
chosen_metric = f1.selectbox(
    "Primary Metric",
    options=list(METRIC_CATALOG.keys()),
    format_func=lambda m: METRIC_CATALOG[m][0],
    key="analytics_metric",
)
chosen_service = f2.selectbox(
    "Service Filter",
    options=["All"] + available_services,
    key="analytics_service",
)
show_thresholds = f3.checkbox("Show Abnormality Thresholds", value=True, key="analytics_show_thresh")

if chosen_service != "All" and not df.empty:
    df = df[df["service_name"] == chosen_service]

metric_label, metric_unit, warn_val, crit_val = METRIC_CATALOG[chosen_metric]

active_thresholds = st.session_state.get("thresholds", DEFAULT_THRESHOLDS)
if chosen_metric == "cpu_usage":
    warn_val = active_thresholds["cpu_usage"]["warning"]
    crit_val = active_thresholds["cpu_usage"]["critical"]
elif chosen_metric == "error_rate_pct":
    warn_val = active_thresholds["error_rate"]["warning"]
    crit_val = active_thresholds["error_rate"]["critical"]

if df.empty or chosen_metric not in df.columns or df[chosen_metric].dropna().empty:
    if analytics_errors:
        render_storage_error(analytics_errors, context=metric_label)
    else:
        render_empty_state(
            "No Historical Telemetry",
            f"No {metric_label} readings exist for the selected filters. "
            "Historical production data is never fabricated.",
        )
else:
    series = df[chosen_metric].dropna()
    anomalies_df = df[df["anomaly_severity"].isin(["WARNING", "CRITICAL"])]

    render_kpi_row(
        [
            ("Data Points", format_metric_value(len(series), decimals=0)),
            (f"Average {metric_label.split(' (')[0]}", format_metric_value(series.mean(), suffix=f" {metric_unit}")),
            ("Peak (Max)", format_metric_value(series.max(), suffix=f" {metric_unit}")),
            ("Minimum", format_metric_value(series.min(), suffix=f" {metric_unit}")),
            ("Abnormal Readings", format_metric_value(len(anomalies_df), decimals=0)),
        ]
    )

    st.divider()

    st.plotly_chart(
        metric_trend_chart(
            df,
            x_col="timestamp",
            y_col=chosen_metric,
            title=f"{metric_label} Over Time ({service.data_source_label})",
            yaxis_title=metric_label,
            warning_line=warn_val if show_thresholds else None,
            critical_line=crit_val if show_thresholds else None,
            anomaly_col="anomaly_severity",
            height=340,
        ),
        use_container_width=True,
    )

    c_left, c_right = st.columns(2)
    with c_left:
        inst_comp = df.groupby("tenant_id", as_index=False)[chosen_metric].mean().round(2)
        st.plotly_chart(
            comparison_bar_chart(
                inst_comp,
                x_col="tenant_id",
                y_col=chosen_metric,
                title=f"Institution Comparison — Mean {metric_label}",
                yaxis_title=metric_label,
            ),
            use_container_width=True,
        )
    with c_right:
        svc_comp = df.groupby("service_name", as_index=False)[chosen_metric].mean().round(2)
        st.plotly_chart(
            comparison_bar_chart(
                svc_comp,
                x_col="service_name",
                y_col=chosen_metric,
                title=f"Service Comparison — Mean {metric_label}",
                yaxis_title=metric_label,
            ),
            use_container_width=True,
        )

    st.plotly_chart(
        multi_series_trend_chart(
            df,
            x_col="timestamp",
            y_col=chosen_metric,
            group_col="tenant_id",
            title=f"{metric_label} Trend by Institution",
            yaxis_title=metric_label,
            warning_line=warn_val if show_thresholds else None,
            critical_line=crit_val if show_thresholds else None,
        ),
        use_container_width=True,
    )

    st.subheader("Abnormality Indicators")
    if anomalies_df.empty:
        st.success("No abnormal threshold breaches detected in the filtered telemetry dataset.")
    else:
        abn_cols = [
            c
            for c in ("timestamp", "tenant_id", "service_name", chosen_metric, "anomaly_severity", "data_source")
            if c in anomalies_df.columns
        ]
        st.dataframe(anomalies_df[abn_cols].tail(30), use_container_width=True, hide_index=True)

    with st.expander("View Raw Telemetry Dataset & Export CSV"):
        st.dataframe(df.tail(100), use_container_width=True, hide_index=True)
        st.download_button(
            label="Download Filtered Telemetry CSV",
            data=df.to_csv(index=False).encode("utf-8"),
            file_name=f"telemetry_analytics_{selected_tenant}_{chosen_metric}.csv".lower(),
            mime="text/csv",
        )

st.divider()
with st.expander("Configure Session Visualization Thresholds"):
    st.caption("Adjusts visual reference lines for this session without modifying AWS ThresholdPolicies.")
    t1, t2 = st.columns(2)
    with t1:
        cpu_warn = st.number_input("CPU Warning (%)", value=active_thresholds["cpu_usage"]["warning"])
        cpu_crit = st.number_input("CPU Critical (%)", value=active_thresholds["cpu_usage"]["critical"])
    with t2:
        err_warn = st.number_input("Error Rate Warning (%)", value=active_thresholds["error_rate"]["warning"])
        err_crit = st.number_input("Error Rate Critical (%)", value=active_thresholds["error_rate"]["critical"])

    if st.button("Save Session Thresholds", key="analytics_save_thresh"):
        st.session_state["thresholds"] = {
            **active_thresholds,
            "cpu_usage": {"warning": cpu_warn, "critical": cpu_crit},
            "error_rate": {"warning": err_warn, "critical": err_crit},
        }
        st.success("Visualization thresholds updated for this session.")
