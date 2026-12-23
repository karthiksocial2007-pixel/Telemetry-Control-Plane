"""Formatted tables for Incidents (Module 6) and Alerts (Module 7)."""

import pandas as pd


def _fmt_ts(val):
    if not val:
        return "—"
    try:
        return pd.to_datetime(val, format="mixed", utc=True).strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return str(val)


def format_incident_dataframe(incidents):
    if not incidents:
        return pd.DataFrame(
            columns=[
                "Incident ID", "Institution", "Resource", "Service", "Metric",
                "Severity", "Status", "First Detected", "Last Updated", "Description", "Source",
            ]
        )
    rows = []
    for inc in incidents:
        rows.append(
            {
                "Incident ID": inc.get("incident_id", "—"),
                "Institution": inc.get("tenant_id", "—"),
                "Resource": inc.get("resource_id", "—"),
                "Service": inc.get("service_name", "—"),
                "Metric": inc.get("metric_name", "—"),
                "Severity": inc.get("severity", "—"),
                "Status": inc.get("status", "—"),
                "First Detected": _fmt_ts(inc.get("detected_at") or inc.get("timestamp")),
                "Last Updated": _fmt_ts(inc.get("updated_at") or inc.get("last_seen_at") or inc.get("detected_at")),
                "Description": inc.get("description", ""),
                "Source": inc.get("data_source", "LIVE_AWS"),
            }
        )
    return pd.DataFrame(rows)


def format_alert_dataframe(alerts):
    if not alerts:
        return pd.DataFrame(
            columns=[
                "Alert ID", "Institution", "Incident Ref", "Service", "Severity",
                "Delivery Status", "Attempts", "Last Attempt", "Next Retry", "Delivery Error", "Source",
            ]
        )
    rows = []
    for a in alerts:
        rows.append(
            {
                "Alert ID": a.get("alert_id", "—"),
                "Institution": a.get("tenant_id", "—"),
                "Incident Ref": a.get("incident_id", "—"),
                "Service": a.get("service_name", "—"),
                "Severity": a.get("severity", "—"),
                "Delivery Status": a.get("delivery_status", "—"),
                "Attempts": a.get("attempt_count", 0),
                "Last Attempt": _fmt_ts(a.get("last_attempt")),
                "Next Retry": _fmt_ts(a.get("next_retry")),
                "Delivery Error": a.get("delivery_error") or "—",
                "Source": a.get("data_source", "LIVE_AWS"),
            }
        )
    return pd.DataFrame(rows)


def render_incident_table(incidents):
    import streamlit as st

    df = format_incident_dataframe(incidents)
    if df.empty:
        st.info("No incidents match the current filters.")
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)


def render_alert_table(alerts):
    import streamlit as st

    df = format_alert_dataframe(alerts)
    if df.empty:
        st.info("No notification alerts match the current filters.")
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)
