"""Module 7 — Alert Center: SNS notification history, retries, failures & suppression."""

import streamlit as st

from dashboard.components.alert_table import render_alert_table
from dashboard.components.charts import alert_status_chart
from dashboard.components.metric_cards import (
    format_metric_value,
    render_empty_state,
    render_kpi_row,
    render_mode_banner,
    render_storage_error,
    status_badge_html,
)
from dashboard.shared import (
    apply_theme_styles,
    resolve_dashboard_context,
    select_tenant,
)

apply_theme_styles()
service, _, alert_repo, institution_repo, live_error = resolve_dashboard_context()

selected_tenant = select_tenant(institution_repo, allow_all=True, label="Institution Filter")
if selected_tenant is None:
    st.stop()

st.title("Alert Center — Notification Delivery & Retry Visibility")
st.caption("Tracks Phase B SNS delivery state, retry attempts, failures, and suppressed notifications")
render_mode_banner(service.mode, live_error=live_error)

f1, f2, f3 = st.columns([1.1, 1.0, 1.6])
status_filter = f1.selectbox(
    "Delivery Status",
    options=["All", "SENT", "FAILED", "PENDING", "SENDING", "GAVE_UP", "SUPPRESSED", "NOT_RECORDED"],
    key="alert_status_filter",
)
sev_filter = f2.selectbox(
    "Severity",
    options=["All", "CRITICAL", "WARNING"],
    key="alert_sev_filter",
)
search_query = f3.text_input("Search Alert ID / Incident / Error", value="", key="alert_search")

all_alerts = service.get_alerts(tenant_filter=selected_tenant)
read_failed = service.had_storage_error
if read_failed:
    render_storage_error(service.last_storage_errors, context="Alert Center")

filtered_alerts = service.filter_alerts(
    all_alerts,
    status_filter=status_filter,
    severity_filter=sev_filter,
    search_query=search_query,
)

if read_failed:
    render_kpi_row(
        [
            ("Total Alerts", "Unavailable"),
            ("Delivered (SENT)", "Unavailable"),
            ("Pending / Retry Queue", "Unavailable"),
            ("Failed / Gave Up", "Unavailable"),
            ("Suppressed", "Unavailable"),
        ]
    )
    st.stop()

sent_cnt = sum(1 for a in all_alerts if a["delivery_status"] == "SENT")
retry_cnt = sum(1 for a in all_alerts if a["delivery_status"] in ("PENDING", "FAILED", "SENDING"))
failed_cnt = sum(1 for a in all_alerts if a["delivery_status"] in ("FAILED", "GAVE_UP"))
suppressed_cnt = sum(1 for a in all_alerts if a["delivery_status"] == "SUPPRESSED")

render_kpi_row(
    [
        ("Total Alerts", format_metric_value(len(all_alerts), decimals=0)),
        ("Delivered (SENT)", format_metric_value(sent_cnt, decimals=0)),
        ("Pending / Retry Queue", format_metric_value(retry_cnt, decimals=0)),
        ("Failed / Gave Up", format_metric_value(failed_cnt, decimals=0)),
        ("Suppressed", format_metric_value(suppressed_cnt, decimals=0)),
    ]
)

st.divider()

if not all_alerts:
    render_empty_state(
        "No Notification History",
        "No SNS notification records exist for this selection. Trigger an abnormal scenario in the "
        "Transaction Simulator (Mode B) or ingest live abnormal telemetry (Mode A).",
    )
    st.stop()

st.plotly_chart(alert_status_chart(all_alerts), use_container_width=True)

tab_all, tab_retry, tab_suppressed = st.tabs(
    [
        f"All Alerts ({len(filtered_alerts)})",
        f"Failed & Retry Queue ({retry_cnt})",
        f"Suppressed Notifications ({suppressed_cnt})",
    ]
)

with tab_all:
    render_alert_table(filtered_alerts)

with tab_retry:
    retry_items = [
        a for a in all_alerts if a["delivery_status"] in ("FAILED", "PENDING", "SENDING", "GAVE_UP")
    ]
    if not retry_items:
        st.success("No notifications are currently failed or waiting for retry.")
    else:
        render_alert_table(retry_items)
        if service.is_demo:
            st.markdown("**Safe Local Retry Demonstration (No AWS SNS calls)**")
            for item in retry_items:
                if item["delivery_status"] in ("FAILED", "PENDING"):
                    c_info, c_ok, c_fail = st.columns([3, 1.1, 1.1])
                    c_info.markdown(
                        f"**{item['incident_id']}** ({item['tenant_id']}) · "
                        f"{status_badge_html(item['delivery_status'])} · "
                        f"Attempts: `{item['attempt_count']}/5` · "
                        f"Error: `{item.get('delivery_error') or 'None'}`",
                        unsafe_allow_html=True,
                    )
                    if c_ok.button(
                        "Simulate Retry (Succeed)",
                        key=f"retry_ok_{item['incident_id']}",
                        use_container_width=True,
                    ):
                        outcome = service.simulate_local_retry(
                            item["tenant_id"], item["incident_id"], behavior="succeed"
                        )
                        if outcome["claimed"]:
                            st.success(f"Local demo retry succeeded for {item['incident_id']}.")
                        else:
                            st.warning(outcome["reason"])
                        st.rerun()
                    if c_fail.button(
                        "Simulate Retry (Fail)",
                        key=f"retry_fail_{item['incident_id']}",
                        use_container_width=True,
                    ):
                        outcome = service.simulate_local_retry(
                            item["tenant_id"], item["incident_id"], behavior="fail"
                        )
                        if outcome["claimed"]:
                            st.warning(f"Local demo retry recorded failure for {item['incident_id']}.")
                        else:
                            st.warning(outcome["reason"])
                        st.rerun()
        else:
            st.info(
                "In Live AWS mode, notification retries are executed safely by the backend worker "
                "(`python -m tools.retry_notifications`). The dashboard intentionally avoids sending "
                "real SNS notifications interactively."
            )

with tab_suppressed:
    sup_items = [a for a in all_alerts if a["delivery_status"] == "SUPPRESSED"]
    if not sup_items:
        st.info("No suppressed notifications recorded.")
    else:
        render_alert_table(sup_items)
